import ast
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import anyio
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from conftest import S

DRIVE = Path(__file__).resolve().parent.parent
READ = ["get_info", "list_accounts", "list_folder", "read_file"]


def tools_with(**flags):
    env = {**os.environ, "ENABLE_WRITE": "0", "ENABLE_TRASH": "0", "ENABLE_FILE_LINKS": "0", **flags}
    code = "import server, anyio; print(sorted(t.name for t in anyio.run(server.server.list_tools)))"
    out = subprocess.run([sys.executable, "-c", code], cwd=DRIVE, env=env, capture_output=True, text=True, check=True)
    return ast.literal_eval(out.stdout.strip().splitlines()[-1])


def test_write_tools_are_off_by_default():
    assert tools_with() == READ


def test_each_flag_adds_its_tools():
    assert set(tools_with(ENABLE_WRITE="1")) - set(READ) == {"create_folder", "upload_file", "rename", "move", "copy"}
    assert set(tools_with(ENABLE_TRASH="1")) - set(READ) == {"move_to_trash", "restore_from_trash"}
    assert set(tools_with(ENABLE_FILE_LINKS="1")) - set(READ) == {"get_download_link", "get_upload_link"}


def test_nothing_can_delete_permanently():
    names = [t.name for t in anyio.run(S.server.list_tools)]  # every flag is on in the tests
    assert len(names) == 13 and not [n for n in names if "delete" in n or "empty" in n]
    src = (DRIVE / "server.py").read_text()
    for forbidden in ('"delete"', '"empty-trash"', '"-f", "replace"', '"-f", "remove"'):
        assert forbidden not in src  # never passed to the CLI


def test_annotations_and_output_schemas():
    tools = {t.name: t for t in anyio.run(S.server.list_tools)}
    assert {n for n, t in tools.items() if t.annotations.destructive_hint} == {"move_to_trash"}
    assert {n for n, t in tools.items() if t.annotations.read_only_hint} == {
        "list_accounts", "list_folder", "get_info", "read_file", "get_download_link", "get_upload_link"}
    assert [n for n, t in tools.items() if not t.output_schema] == ["read_file"]  # may return an image


# ---------------------------------------------------------------- auth (same as mail/tests/test_server.py)
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def token(**overrides):
    now = int(time.time())
    claims = {"aud": "test-aud", "iss": "https://idp.example.com", "iat": now, "exp": now + 300,
              "email": "user@example.com", **overrides}
    return jwt.encode(claims, KEY, algorithm="RS256")


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(S, "AUTH_JWT_HEADER", "x-auth-jwt")
    monkeypatch.setattr(S, "AUTH_AUDIENCE", "test-aud")
    monkeypatch.setattr(S, "AUTH_ISSUER", "https://idp.example.com")
    monkeypatch.setattr(S, "AUTH_ALGORITHMS", ["RS256"])
    monkeypatch.setattr(S, "ALLOWED_EMAILS", {"user@example.com"})
    monkeypatch.setattr(S, "PyJWKClient", lambda *a, **k: None)
    reached = []

    async def inner(scope, receive, send):
        reached.append(scope["state"]["auth_claims"]["email"])
        await S.JWTAuthMiddleware._respond(send, 200, b"app")

    mw = S.JWTAuthMiddleware(inner)
    mw.jwks = SimpleNamespace(get_signing_key_from_jwt=lambda t: SimpleNamespace(key=KEY.public_key()))

    def request(path="/mcp", jwt_value=None, method="POST"):
        headers = [(b"x-auth-jwt", jwt_value.encode())] if jwt_value else []
        sent = []

        async def send(message):
            sent.append(message)

        async def receive():
            return {"type": "http.request", "body": request.body, "more_body": False}

        anyio.run(mw, {"type": "http", "path": path, "method": method, "headers": headers + request.extra}, receive, send)
        request.sent = sent
        return sent[0]["status"]

    request.reached = reached
    request.body, request.extra = b"", []
    return request


def test_healthz_needs_no_token(app):
    assert app("/healthz") == 200


def test_valid_token_passes(app):
    assert app(jwt_value=token()) == 200 and app.reached == ["user@example.com"]


@pytest.mark.parametrize("bad", [
    None,
    "not-a-jwt",
    {"aud": "other"},
    {"iss": "https://evil.example.com"},
    {"exp": 1},
    {"email": "intruder@example.com"},
])
def test_bad_tokens_are_refused(app, bad):
    value = token(**bad) if isinstance(bad, dict) else bad
    assert app(jwt_value=value) == 403 and app.reached == []


def test_download_link_fetches_the_file_once(app, drive, call):
    drive.add(files={"/my-files/Reports/q3 plan.pdf": b"%PDF-1.4 x"})
    link = call("get_download_link", account="test", path="/my-files/Reports/q3 plan.pdf")
    assert link["size_bytes"] == 10 and link["content_type"] == "application/pdf" and link["single_use"]
    tok = link["url"].removeprefix("https://mcp.example.com/files/")
    assert app(f"/files/{tok}", method="GET") == 200 and app.reached == []
    headers = dict(app.sent[0]["headers"])
    assert headers[b"content-disposition"] == b"attachment; filename*=UTF-8''q3%20plan.pdf"
    assert app.sent[1]["body"] == b"%PDF-1.4 x"
    assert app(f"/files/{tok}", method="GET") == 404  # single use
    assert app("/files/other", method="GET") == 404
    assert app(f"/files/{tok}", method="DELETE") == 403  # other methods still need the JWT
    assert not list(drive.tmp.iterdir())


def test_download_link_refuses_folders(drive, call):
    drive.add(files={"/my-files/Reports": None})
    with pytest.raises(ValueError, match="folder"):
        call("get_download_link", account="test", path="/my-files/Reports")


def test_upload_link_takes_one_file(app, monkeypatch):
    monkeypatch.setattr(S, "MAX_UPLOAD_BYTES", 1000)
    token = S.op_upload_link()["upload_id"]
    app.body, app.extra = b"%PDF-1.4 y", [(b"content-type", b"application/pdf")]
    assert app(f"/files/{token}", method="PUT") == 200 and app.reached == []
    assert S._UPLOADS[token]["data"] == b"%PDF-1.4 y" and S._UPLOADS[token]["ctype"] == "application/pdf"
    assert app(f"/files/{token}", method="PUT") == 404  # single use
    assert app("/files/unknown", method="PUT") == 404
    empty = S.op_upload_link()["upload_id"]
    app.body = b""
    assert app(f"/files/{empty}", method="POST") == 400
    big = S.op_upload_link()["upload_id"]
    app.body = b"x" * 1001
    assert app(f"/files/{big}", method="PUT") == 413


def test_access_log_hides_file_tokens():
    import logging

    rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                            ("1.2.3.4:5", "GET", "/files/s3cret-token", "1.1", 200), None)
    assert logging.getLogger("uvicorn.access").filter(rec)
    assert "s3cret" not in rec.getMessage() and "/files/<redacted>" in rec.getMessage()
