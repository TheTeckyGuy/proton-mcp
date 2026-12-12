"""A fake `proton-drive` CLI for the tests (conftest puts it on PATH): the commands the server uses, with
the real CLI's argument order, JSON shapes and exit codes, on a tree kept in $PROTON_DRIVE_CACHE_DIR/fake.json.
Every call is logged to calls.jsonl. Synthetic data only."""

import base64
import json
import mimetypes
import os
import sys
from pathlib import Path

home = Path(os.environ["PROTON_DRIVE_CACHE_DIR"])
argv = sys.argv[1:]
with open(home / "calls.jsonl", "a") as log:
    log.write(json.dumps(argv) + "\n")


def fail(msg, code=1):
    print(msg)
    sys.exit(code)


state_file = home / "fake.json"
if not state_file.exists():
    fail("You need to login first")
state = json.loads(state_file.read_text())
nodes = state["nodes"]  # path -> {"type", "data" (base64, files), "orig" (trashed)}

cmd, pos, opts = argv[:2], [], {}
rest = iter(argv[2:])
for a in rest:
    if a in ("-f", "-d", "-n"):
        opts[a] = next(rest)
    elif a == "-j":
        opts[a] = True
    else:
        pos.append(a)


def parent(p):
    return p.rsplit("/", 1)[0] or "/"


def base(p):
    return p.rsplit("/", 1)[1]


def need(p, kind=None):
    if p not in nodes or (kind and nodes[p]["type"] != kind):
        fail(f"Node not found: {p}")
    return nodes[p]


def entity(p):
    n, name = nodes[p], base(p)
    e = {"uid": f"uid~{name}", "parentUid": f"uid~{base(parent(p)) or 'root'}", "type": n["type"],
         "isShared": n.get("shared", False), "creationTime": "2026-11-01T09:00:00.000Z",
         "modificationTime": "2026-11-02T09:00:00.000Z", "trashTime": None}
    if n["type"] == "folder":
        e["name"] = name
    else:  # files: name as an SDK result object, revision details
        size = len(base64.b64decode(n.get("data", "")))
        e["name"] = {"ok": True, "value": name}
        e["mediaType"] = mimetypes.guess_type(name)[0] or "application/octet-stream"
        e["activeRevision"] = {"ok": True, "value": {"claimedSize": size, "storageSize": size + 512,
                                                      "claimedModificationTime": 1764666000000}}
    return e


def free(p):
    """-f rename: a unique sibling name instead of the taken one."""
    stem, dot, ext = base(p).partition(".")
    i = 1
    while p in nodes:
        p = f"{parent(p)}/{stem} ({i}){dot}{ext}"
        i += 1
    return p


def relocate(src, dst):
    for k in [k for k in nodes if k == src or k.startswith(src + "/")]:
        nodes[dst + k[len(src):]] = nodes.pop(k)


def write_out(p, dest):
    n = nodes[p]
    if n["type"] == "folder":
        (dest / base(p)).mkdir()
        for c in [c for c in nodes if parent(c) == p]:
            write_out(c, dest / base(p))
    elif n["type"] == "file":  # Proton Docs/Sheets ("document") are skipped, like the real CLI
        (dest / base(p)).write_bytes(base64.b64decode(n.get("data", "")))


if cmd == ["filesystem", "list"]:
    need(pos[0], "folder")
    print("[\n" + ",\n".join(json.dumps(entity(c)) for c in nodes if parent(c) == pos[0] and c != "/") + "\n]")
elif cmd == ["filesystem", "info"]:
    need(pos[0])
    print(json.dumps(entity(pos[0])))
elif cmd in (["filesystem", "download"], ["filesystem", "upload"]) and "-f" not in opts:
    fail("Conflict: choose a strategy [prompt needs a terminal]")
elif cmd == ["filesystem", "download"]:
    need(pos[0])
    write_out(pos[0], Path(pos[1]))
elif cmd == ["filesystem", "upload"]:
    local, dest = Path(pos[0]), pos[1]
    if dest not in nodes:
        fail(f"Cannot upload {local} to {dest}: Node not found")
    target = f"{dest}/{local.name}"
    if target in nodes and opts["-f"] == "rename":
        target = free(target)
    nodes[target] = {"type": "file", "data": base64.b64encode(local.read_bytes()).decode()}
elif cmd == ["filesystem", "create-folder"]:
    need(pos[0], "folder")
    if f"{pos[0]}/{pos[1]}" in nodes:
        fail(f"A node named {pos[1]} already exists")
    nodes[f"{pos[0]}/{pos[1]}"] = {"type": "folder"}
elif cmd == ["filesystem", "rename"]:
    need(pos[0])
    relocate(pos[0], f"{parent(pos[0])}/{pos[1]}")
elif cmd == ["filesystem", "move"]:
    need(pos[-1], "folder")
    for p in pos[:-1]:
        need(p)
        relocate(p, f"{pos[-1]}/{base(p)}")
elif cmd == ["filesystem", "copy"]:
    need(pos[-1], "folder")
    for p in pos[:-1]:
        need(p)
        dst = f"{pos[-1]}/{opts.get('-n', base(p))}"
        for k in [k for k in nodes if k == p or k.startswith(p + "/")]:
            nodes[dst + k[len(p):]] = dict(nodes[k])
elif cmd == ["filesystem", "trash"]:
    for p in pos:
        need(p)
        nodes[p]["orig"] = p
        relocate(p, f"/trash/{base(p)}")
elif cmd == ["filesystem", "restore"]:
    for p in pos:
        relocate(p, need(p).pop("orig"))
else:
    fail(f"Unknown command: {' '.join(argv)}", 2)

state_file.write_text(json.dumps(state))
