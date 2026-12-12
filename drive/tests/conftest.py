"""Test fixtures: a fake `proton-drive` CLI (fake_drive.py) on PATH, with per-account trees on disk.

All data is synthetic (made-up names). Nothing talks to Proton or to the network.
"""

from __future__ import annotations

import base64
import json
import os
import sys
from pathlib import Path

import pytest

os.environ.update(ENABLE_WRITE="1", ENABLE_TRASH="1", ENABLE_FILE_LINKS="1",
                  PUBLIC_HOSTNAME="mcp.example.com", LOG_LEVEL="WARNING")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server as S  # noqa: E402

FAKE = Path(__file__).with_name("fake_drive.py")


class FakeDrive:
    def __init__(self, root: Path, tmp: Path):
        self.root, self.tmp = root, tmp

    def add(self, account="test", files: dict | None = None, logged_in=True) -> Path:
        """An account as `login` leaves it. files: {path: bytes | str (a file) | None (a folder) | dict (a raw node)}."""
        home = self.root / account
        (home / "pass").mkdir(parents=True)
        (home / "pass/.gpg-id").write_text("proton-drive-mcp\n")
        if logged_in:
            (home / S._SESSION).parent.mkdir(parents=True)
            (home / S._SESSION).write_bytes(b"encrypted")
            nodes = {p: {"type": "folder"} for p in ("/", "/my-files", "/shared-with-me", "/trash")}
            for path, content in (files or {}).items():
                for i in range(2, path.count("/") + 1):  # parent folders
                    nodes.setdefault("/".join(path.split("/")[:i]), {"type": "folder"})
                if content is None:
                    nodes[path] = {"type": "folder"}
                elif isinstance(content, dict):
                    nodes[path] = content
                else:
                    data = content.encode() if isinstance(content, str) else content
                    nodes[path] = {"type": "file", "data": base64.b64encode(data).decode()}
            (home / "fake.json").write_text(json.dumps({"nodes": nodes}))
        return home

    def nodes(self, account="test") -> dict:
        return json.loads((self.root / account / "fake.json").read_text())["nodes"]

    def read(self, path: str, account="test") -> bytes:
        return base64.b64decode(self.nodes(account)[path]["data"])

    def calls(self, account="test") -> list[list[str]]:
        f = self.root / account / "calls.jsonl"
        return [json.loads(line) for line in f.read_text().splitlines()] if f.exists() else []


@pytest.fixture
def drive(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "proton-drive"
    exe.write_text(f"#!{sys.executable}\n" + FAKE.read_text())
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(S, "ACCOUNTS_DIR", tmp_path / "accounts")
    tmp = tmp_path / "tmp"
    tmp.mkdir()
    monkeypatch.setattr(S.tempfile, "tempdir", str(tmp))  # temp files land here: tests check it's left empty
    S._LINKS.clear()
    S._UPLOADS.clear()
    return FakeDrive(tmp_path / "accounts", tmp)


@pytest.fixture
def call():
    """Call a tool through the MCP layer and return its structured content (raises on tool errors)."""
    import anyio

    def _call(_tool, **args):
        try:
            result = anyio.run(lambda: S.server.call_tool(_tool, args))
        except S.ToolError as exc:  # what the client sees as an error result
            raise ValueError(str(exc)) from exc
        if result.is_error:
            raise ValueError(result.content[0].text)
        return result.structured_content if result.structured_content is not None else result.content

    return _call


def make_pdf(text: str) -> bytes:
    """A minimal one-page PDF showing `text` (valid xref, readable by pypdf)."""
    stream = f"BT /F1 18 Tf 20 100 Td ({text}) Tj ET".encode()
    objs = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 144]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
        b"<</Length %d>>stream\n" % len(stream) + stream + b"\nendstream",
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for i, obj in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj" % i + obj + b"endobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)


PNG_1PX = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c63f8cfc0f01f0005000201e5270ade0000000049454e44ae426082"
)
