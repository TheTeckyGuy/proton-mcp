import pytest

from conftest import FakeIMAP, S, make_email


@pytest.fixture
def inbox(store):
    store.boxes["Labels/Receipts"] = type(store.boxes["INBOX"])()
    store.boxes["Folders/Work"] = type(store.boxes["INBOX"])()
    return [store.add("INBOX", make_email(f"m{i}")) for i in range(3)]


def test_label_batch_reports_missing(store, inbox, call):
    out = call("label_email", account="test", uids=inbox[:2] + [999], label="Receipts")
    assert out["uids"] == inbox[:2] and out["missing_uids"] == [999]
    assert len(store.boxes["Labels/Receipts"].msgs) == 2 and len(store.boxes["INBOX"].msgs) == 3
    with pytest.raises(ValueError):
        call("label_email", account="test", uids=[999], label="Receipts")


def test_unlabel_only_removes_the_label(store, inbox, call):
    call("label_email", account="test", uids=inbox, label="Receipts")
    in_label = list(store.boxes["Labels/Receipts"].msgs)
    call("unlabel_email", account="test", label="Receipts", uids=in_label[:2])
    assert len(store.boxes["Labels/Receipts"].msgs) == 1 and len(store.boxes["INBOX"].msgs) == 3


def test_move(store, inbox, call):
    out = call("move_email", account="test", uids=inbox[:2], to_folder="Folders/Work")
    assert out["from"] == "INBOX" and out["to"] == "Folders/Work"
    assert len(store.boxes["Folders/Work"].msgs) == 2 and len(store.boxes["INBOX"].msgs) == 1
    for bad in ("Trash", "Drafts", "Sent", "All Mail", "Labels/Receipts", "Folders/"):
        with pytest.raises(ValueError):
            call("move_email", account="test", uids=inbox[2:], to_folder=bad)


def test_mark(store, inbox, call):
    call("mark_email", account="test", uids=inbox, read=True, starred=True)
    assert all({"\\Seen", "\\Flagged"} <= f for f, _ in store.boxes["INBOX"].msgs.values())
    call("mark_email", account="test", uids=inbox[:1], starred=False)
    assert "\\Flagged" not in store.boxes["INBOX"].msgs[inbox[0]][0]
    with pytest.raises(ValueError):
        call("mark_email", account="test", uids=inbox)


def test_labels_and_folders_lifecycle(store, call):
    assert call("create_label", account="test", name="Travel")["mailbox"] == "Labels/Travel"
    assert call("create_label", account="test", name="Projects", kind="folder")["mailbox"] == "Folders/Projects"
    assert call("create_label", account="test", name="Projects/2027", kind="folder")["mailbox"] == "Folders/Projects/2027"
    with pytest.raises(ValueError, match="already exists"):  # labels and folders share names in Proton
        call("create_label", account="test", name="Travel", kind="folder")
    out = call("rename_label", account="test", name="Travel", new_name="Trips")
    assert (out["from"], out["to"]) == ("Labels/Travel", "Labels/Trips")
    assert call("delete_label", account="test", name="Trips")["status"] == "deleted"
    assert "Labels/Trips" not in store.boxes
    with pytest.raises(ValueError):
        call("delete_label", account="test", name="Projects/2027")  # never a folder


def test_only_an_empty_folder_is_deleted(store, inbox, call):
    for name in ("Work/2027", "Workshop"):
        call("create_label", account="test", name=name, kind="folder")
    with pytest.raises(ValueError, match="subfolders.*Folders/Work/2027"):
        call("delete_folder", account="test", name="Work")
    call("move_email", account="test", uids=inbox[:2], to_folder="Folders/Work/2027")
    with pytest.raises(ValueError, match="holds 2 emails"):
        call("delete_folder", account="test", name="Work/2027")
    assert len(store.boxes["Folders/Work/2027"].msgs) == 2
    call("move_email", account="test", uids=list(store.boxes["Folders/Work/2027"].msgs), folder="Folders/Work/2027",
         to_folder="INBOX")
    assert call("delete_folder", account="test", name="Folders/Work/2027")["mailbox"] == "Folders/Work/2027"
    assert call("delete_folder", account="test", name="Work")["status"] == "deleted"  # Workshop isn't inside it
    assert "Folders/Workshop" in store.boxes and "Folders/Work" not in store.boxes


@pytest.mark.parametrize("name", ["Nope", "Labels/Receipts", "Receipts", "INBOX", "Trash", "", "Work/", "Work*"])
def test_delete_folder_takes_nothing_else(store, inbox, call, name):
    before = set(store.boxes)
    with pytest.raises(ValueError):
        call("delete_folder", account="test", name=name)
    assert set(store.boxes) == before


def test_a_folder_that_cannot_be_counted_is_kept(store, inbox, call, monkeypatch):
    monkeypatch.setattr(FakeIMAP, "status", lambda *a: ("NO", [b"busy"]))
    with pytest.raises(ValueError, match="Could not check"):
        call("delete_folder", account="test", name="Work")
    assert "Folders/Work" in store.boxes


@pytest.mark.parametrize("name, wire", [
    ("Reçus", "Re&AOc-us"), ("R&D", "R&-D"), ("Copropriété", "Copropri&AOk-t&AOk-"), ("日本語", "&ZeVnLIqe-"),
    ("台北", "&U,BTFw-"), ("plain 2026", "plain 2026"),  # RFC 3501, 5.1.3
])
def test_names_go_to_bridge_in_modified_utf7(store, inbox, call, name, wire):
    assert S._utf7_encode(name) == wire and S._utf7_decode(wire) == name
    call("create_label", account="test", name=name)
    assert f"Labels/{name}" in [f["folder"] for f in call("list_folders", account="test", with_counts=True)["folders"]]
    call("label_email", account="test", uids=inbox[:1], label=name)
    assert len(call("search_emails", account="test", folder=f"Labels/{name}")["emails"]) == 1
    call("rename_label", account="test", name=name, new_name=f"{name} é")
    assert call("delete_label", account="test", name=f"{name} é")["status"] == "deleted"


def test_a_name_that_is_not_utf7_is_shown_as_it_is():
    assert S._utf7_decode("a &b") == "a &b" and S._utf7_decode("&A-") == "&A-"


def test_trash_batch(store, inbox, call):
    out = call("move_to_trash", account="test", uids=inbox[:2] + [999])
    assert [m["uid"] for m in out["moved"]] == inbox[:2] and out["missing_uids"] == [999]
    assert len(store.boxes["Trash"].msgs) == 2
    with pytest.raises(ValueError):
        call("move_to_trash", account="test", folder="Trash", uids=[1])  # never deletes permanently
