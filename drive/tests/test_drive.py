import json

import pytest

from conftest import PNG_1PX, S, make_pdf


# ---------------------------------------------------------------- validation
@pytest.mark.parametrize("good,norm", [("/", "/"), ("/my-files", "/my-files"), ("/my-files/A b/c.txt/", "/my-files/A b/c.txt"),
                                       ("/my-files/foo\\/bar", "/my-files/foo\\/bar")])
def test_paths(good, norm):
    assert S._path(good) == norm


@pytest.mark.parametrize("bad", ["", "my-files", "-j", "/my-files/../x", "/my-files/./x", "/a\nb", "/a\x00b"])
def test_bad_paths(bad):
    with pytest.raises(ValueError):
        S._path(bad)


@pytest.mark.parametrize("bad", ["", " ", "a/b", "..", ".", "-n", "a\x00b", "a\nb", "é" * 128])
def test_bad_names(bad):
    with pytest.raises(ValueError):
        S._name(bad)


def test_batches_are_capped():
    with pytest.raises(ValueError):
        S._paths([])
    with pytest.raises(ValueError):
        S._paths([f"/my-files/{i}" for i in range(S.MAX_BATCH + 1)])
    assert S._paths(["/my-files/a", "/my-files/a/"]) == ["/my-files/a"]


# ---------------------------------------------------------------- node normalization
def test_node_tolerates_variant_shapes():
    assert S._node({"uid": "u1", "name": {"ok": False, "error": "x"}, "type": "FILE", "totalStorageSize": 7,
                    "modificationTime": 1764666000}, "/my-files") == {
        "name": "u1", "path": "/my-files/u1", "type": "file", "size_bytes": 7,
        "modified": "2025-12-02T09:00:00+00:00", "media_type": None, "shared": False}
    wrapped = S._node({"ok": True, "value": {"name": "a/b", "type": "folder", "isShared": True}}, "/")
    assert wrapped["path"] == "/a\\/b" and wrapped["shared"] and wrapped["size_bytes"] is None
    assert S._node("garbage", "/my-files")["name"] == "?"


def test_list_folder(drive, call):
    drive.add(files={"/my-files/Taxes": None, "/my-files/notes.txt": "hello", "/my-files/Taxes/2026.pdf": b"%PDF"})
    out = call("list_folder", account="test")
    assert out["path"] == "/my-files" and not out["truncated"]
    by_name = {i["name"]: i for i in out["items"]}
    assert by_name["Taxes"] == {"name": "Taxes", "path": "/my-files/Taxes", "type": "folder", "size_bytes": None,
                                "modified": "2026-11-02T09:00:00.000Z", "media_type": None, "shared": False}
    notes = by_name["notes.txt"]  # name came as a result object
    assert notes["path"] == "/my-files/notes.txt" and notes["size_bytes"] == 5 and notes["media_type"] == "text/plain"
    assert notes["modified"] == "2025-12-02T09:00:00+00:00"  # the revision's claimed time, in ms
    assert drive.calls()[-1] == ["filesystem", "list", "/my-files", "-j"]
    assert {i["path"] for i in call("list_folder", account="test", path="/")["items"]} >= {"/my-files", "/trash"}


def test_list_folder_is_capped(drive, call, monkeypatch):
    drive.add(files={f"/my-files/{i}.txt": "x" for i in range(3)})
    monkeypatch.setattr(S, "MAX_LIST", 2)
    out = call("list_folder", account="test")
    assert len(out["items"]) == 2 and out["truncated"]


def test_get_info(drive, call):
    drive.add(files={"/my-files/Taxes/2026.pdf": b"%PDF-1"})
    assert call("get_info", account="test", path="/my-files/Taxes/2026.pdf") == {
        "name": "2026.pdf", "path": "/my-files/Taxes/2026.pdf", "type": "file", "size_bytes": 6,
        "modified": "2025-12-02T09:00:00+00:00", "media_type": "application/pdf", "shared": False}


# ---------------------------------------------------------------- reading
def read(call, **args):
    """read_file has no output schema (it may return an image): its JSON comes back as text."""
    return json.loads(call("read_file", account="test", **args)[0].text)


def test_read_text_with_tags_and_truncation(drive, call):
    drive.add(files={"/my-files/story.md": "Once upon a time. " * 100})
    out = read(call, path="/my-files/story.md", max_chars=500)
    assert out["notice"] == S.UNTRUSTED_NOTICE and out["content_truncated"] and out["size_bytes"] == 1800
    tag = out["content"].split()[1].rstrip(">")
    assert out["content"].startswith(f"<<<FILE_START {tag}>>>\nOnce upon") and out["content"].endswith(f"<<<FILE_END {tag}>>>")
    assert ["filesystem", "download", "-f", "rename", "/my-files/story.md"] == drive.calls()[-1][:5]
    assert not list(drive.tmp.iterdir())  # temp files deleted


def test_read_pdf_image_and_binary(drive, call):
    drive.add(files={"/my-files/a.pdf": make_pdf("Invoice 42"), "/my-files/p.png": PNG_1PX,
                     "/my-files/x.bin": b"\x00\xff\x00", "/my-files/Makefile": "all:\n\techo hi\n"})
    assert "Invoice 42" in read(call, path="/my-files/a.pdf")["content"]
    img = call("read_file", account="test", path="/my-files/p.png")
    assert json.loads(img[0].text)["content_type"] == "image/png" and img[1].type == "image"
    assert read(call, path="/my-files/x.bin")["content"] is None
    assert "echo hi" in read(call, path="/my-files/Makefile")["content"]  # clean UTF-8
    assert not list(drive.tmp.iterdir())


def test_read_refuses_large_files_folders_and_docs(drive, call, monkeypatch):
    drive.add(files={"/my-files/big.txt": "x" * 100, "/my-files/Dir": None, "/my-files/Plan": {"type": "document"}})
    monkeypatch.setattr(S, "MAX_READ_BYTES", 50)
    big = read(call, path="/my-files/big.txt")
    assert big["content"] is None and "Too large" in big["note"]
    assert not any(c[1] == "download" for c in drive.calls())  # never downloaded
    with pytest.raises(ValueError, match="folder"):
        call("read_file", account="test", path="/my-files/Dir")
    with pytest.raises(ValueError, match="Proton Docs"):
        call("read_file", account="test", path="/my-files/Plan")
    assert not list(drive.tmp.iterdir())


# ---------------------------------------------------------------- writing
def test_upload_text_never_overwrites(drive, call):
    drive.add(files={"/my-files/Notes/todo.txt": "old"})
    out = call("upload_file", account="test", parent="/my-files/Notes", filename="todo.txt", text="new")
    assert out["paths"] == ["/my-files/Notes/todo.txt"] and out["size_bytes"] == 3
    upload = drive.calls()[-1]
    assert upload[:4] == ["filesystem", "upload", "-f", "rename"] and upload[-1] == "/my-files/Notes"
    assert drive.read("/my-files/Notes/todo.txt") == b"old" and drive.read("/my-files/Notes/todo (1).txt") == b"new"
    assert not list(drive.tmp.iterdir())


def test_upload_from_upload_link(drive, call):
    drive.add()
    token = S.op_upload_link()["upload_id"]
    assert S.store_upload(token, PNG_1PX, "image/png")
    call("upload_file", account="test", parent="/my-files", filename="dot.png", upload_id=token)
    assert drive.read("/my-files/dot.png") == PNG_1PX


@pytest.mark.parametrize("args", [{}, {"text": "a", "upload_id": "b"}, {"upload_id": "unknown"}])
def test_upload_needs_exactly_one_source(drive, call, args):
    drive.add()
    with pytest.raises(ValueError):
        call("upload_file", account="test", parent="/my-files", filename="a.txt", **args)


def test_upload_rejects_bad_filenames(drive, call):
    drive.add()
    for bad in ("../x", "a/b", "-f"):
        with pytest.raises(ValueError, match="filename"):
            call("upload_file", account="test", parent="/my-files", filename=bad, text="x")
    assert drive.calls() == []  # rejected before the CLI


def test_folder_rename_move_copy(drive, call):
    drive.add(files={"/my-files/a.txt": "A", "/my-files/b.txt": "B"})
    call("create_folder", account="test", parent="/my-files", name="Archive")
    call("rename", account="test", path="/my-files/a.txt", new_name="alpha.txt")
    call("move", account="test", paths=["/my-files/alpha.txt", "/my-files/b.txt"], to_folder="/my-files/Archive")
    call("copy", account="test", paths=["/my-files/Archive/b.txt"], to_folder="/my-files", new_name="b copy.txt")
    assert drive.calls() == [
        ["filesystem", "create-folder", "/my-files", "Archive"],
        ["filesystem", "rename", "/my-files/a.txt", "alpha.txt"],
        ["filesystem", "move", "/my-files/alpha.txt", "/my-files/b.txt", "/my-files/Archive"],
        ["filesystem", "copy", "-n", "b copy.txt", "/my-files/Archive/b.txt", "/my-files"],
    ]
    assert {p for p in drive.nodes() if p.startswith("/my-files/")} == {
        "/my-files/Archive", "/my-files/Archive/alpha.txt", "/my-files/Archive/b.txt", "/my-files/b copy.txt"}
    with pytest.raises(ValueError, match="single path"):
        call("copy", account="test", paths=["/my-files/b copy.txt", "/my-files/Archive"], to_folder="/my-files", new_name="x")


def test_trash_and_restore(drive, call):
    drive.add(files={"/my-files/old.txt": "x"})
    call("move_to_trash", account="test", paths=["/my-files/old.txt"])
    assert "/trash/old.txt" in drive.nodes() and "/my-files/old.txt" not in drive.nodes()
    call("restore_from_trash", account="test", paths=["/trash/old.txt"])
    assert "/my-files/old.txt" in drive.nodes()
    assert [c[:2] for c in drive.calls()] == [["filesystem", "trash"], ["filesystem", "restore"]]


# ---------------------------------------------------------------- accounts and errors
def test_accounts(drive, call):
    assert "login" in call("list_accounts")["note"]
    with pytest.raises(ValueError, match="No Proton Drive account"):
        call("list_folder", account="test")
    drive.add("personal")
    drive.add("work", logged_in=False)
    assert call("list_accounts")["accounts"] == [{"account": "personal", "logged_in": True},
                                                 {"account": "work", "logged_in": False}]
    with pytest.raises(ValueError, match="unknown account 'nope'; use one of: personal, work"):
        call("list_folder", account="nope")


def test_cli_errors_are_mapped(drive, call):
    drive.add("work", logged_in=False)
    with pytest.raises(ValueError, match=r"not logged in.*proton-drive-mcp login work"):
        call("list_folder", account="work")
    drive.add()
    with pytest.raises(ValueError, match="Proton Drive: Node not found: /my-files/nope"):
        call("get_info", account="test", path="/my-files/nope")
    with pytest.raises(ValueError) as exc:  # the CLI's message names the temp file: only its name is shown
        call("upload_file", account="test", parent="/my-files/nope", filename="a.txt", text="x")
    assert "Cannot upload a.txt to /my-files/nope" in str(exc.value) and str(drive.tmp) not in str(exc.value)
    assert not list(drive.tmp.iterdir())


def test_cli_timeout(drive, call, monkeypatch):
    drive.add()

    def slow(*a, **k):
        raise S.subprocess.TimeoutExpired("proton-drive", 1)

    monkeypatch.setattr(S.subprocess, "run", slow)
    with pytest.raises(ValueError, match="did not answer"):
        call("list_folder", account="test")
