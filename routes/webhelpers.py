# summary: HTTP routes — web-app helpers. Shared state and helpers stay in server.py, reached as core.<name> (PH133).
import yaml
from pathlib import Path
from flask import Blueprint, abort, jsonify, request

import server as core

bp = Blueprint("webhelpers", __name__)


@bp.post("/ui/favorite")
def ui_favorite():
    b = request.get_json(silent=True) or {}
    if not isinstance(b.get("favorite", False), bool):  # PH126: "false" as text made it a favorite
        return core.err("favorite must be true or false", 400, "Bad Request")
    core.set_favorite(core._asset(b.get("id", "")), bool(b.get("favorite")))
    return jsonify(ok=True)


@bp.get("/ui/tree")
def ui_tree():
    """Sub-folders of a folder inside the library root, for the folder picker."""
    raw = request.args.get("path") or str(core.browse_root())
    if "\0" in raw:  # PH110: a NUL byte made resolve() raise: a 500
        return core.err("Not a folder inside the library root", 400, "Bad Request")
    p = Path(raw).resolve()
    if not p.is_dir() or not core.inside_root(p):
        return core.err("Not a folder inside the library root", 400, "Bad Request")
    picked = {r["path"] for r in core.db().execute("SELECT path FROM folders")}
    dirs = sorted((d for d in p.iterdir() if d.is_dir() and not d.name.startswith(".")), key=lambda d: d.name.lower())
    return jsonify(path=str(p), root=str(core.browse_root()), parent=str(p.parent) if p != core.browse_root() else None,
                   dirs=[dict(name=d.name, path=str(d), picked=str(d) in picked) for d in dirs])


@bp.delete("/ui/folders/<folder_id>")
def ui_unpick(folder_id):
    """Un-pick an album: takes it out of albums.yml and forgets the index only, never touches a file. A scan of it still
    running stops at its next batch (scan_folder checks the folder row)."""
    f = core.folder_by_id(folder_id)
    if f is None:
        return jsonify(ok=True)
    p = Path(f["path"])
    if p == core.upload_dir():
        return core.err("This is the upload folder: change upload_folder in albums.yml to stop showing it", 400, "Bad Request")
    with core._albums_lock:
        try:
            up, ents = core.read_albums()
        except (OSError, ValueError, yaml.YAMLError) as e:
            return core.err(f"albums.yml cannot be read, fix it first: {e}", 409, "Conflict")
        core.write_albums(up, [(q, n) for q, n in ents if core.album_path(q) != p])
        core.apply_albums(force=True)
    return jsonify(ok=True)


@bp.post("/ui/albums")
def ui_new_album():
    """PH61: a new album = a new empty folder under the library root (made here) listed in albums.yml."""
    name = str((request.get_json(silent=True) or {}).get("name", "")).strip()
    if not name or len(name) > 100 or name.startswith(".") or any(c in name for c in '/\\\0'):
        return core.err("Give a plain folder name (no slashes, not starting with a dot)", 400, "Bad Request")
    p = (core.browse_root() / name).resolve()
    if p.parent != core.browse_root().resolve():
        return core.err("Give a plain folder name", 400, "Bad Request")
    try:
        p.mkdir()  # fails if the name is taken, also by a folder made since any check we could do first
    except FileExistsError:
        return core.err("A folder with that name already exists: use Add folder to pick it", 409, "Conflict")
    # PH107: if albums.yml cannot be read or written the album is not made, so its folder goes too: otherwise it stays
    # behind unlisted, and trying the same name again after fixing albums.yml says it "already exists"
    try:
        bad = core._albums_edit(lambda up, ents: (up, ents + [(core._rel(p), None)]))
    except OSError as e:
        bad = core.err(f"albums.yml cannot be written: {e}", 500, "Internal Server Error")
    if bad:
        try:
            p.rmdir()  # only ever the empty folder made just above (rmdir refuses one with anything in it)
        except OSError:
            pass
        return bad
    return jsonify(id=core.aid(str(p)), path=str(p)), 201


@bp.put("/ui/folders/<folder_id>")
def ui_rename_album(folder_id):
    """PH61: show an album under another name (albums.yml `name`); the folder keeps its name. Empty = the folder's own."""
    f = core.folder_by_id(folder_id)
    if f is None:
        return core.err("Not found", 404, "Not Found")
    name = str((request.get_json(silent=True) or {}).get("name", "")).strip()[:100] or None
    p = Path(f["path"])

    def edit(up, ents):
        if p == core.upload_dir() and not any(core.album_path(q) == p for q, _ in ents):
            ents = ents + [(core._rel(p), None)]  # the upload folder is only implicitly listed: naming it lists it
        return up, [(q, name if core.album_path(q) == p else n) for q, n in ents]
    return core._albums_edit(edit) or jsonify(ok=True)


@bp.post("/ui/folders/<folder_id>/upload-folder")
def ui_set_upload_folder(folder_id):
    """PH61: make this album the upload album (uploads land in it, it opens with the PIN). Needs the PIN itself: it moves the lock.
    The old upload folder stays listed as an ordinary album (remove it from the menu if you do not want it)."""
    if not core.unlocked():
        abort(403)
    f = core.folder_by_id(folder_id)
    if f is None:
        return core.err("Not found", 404, "Not Found")
    p, old = Path(f["path"]), core.upload_dir()

    def edit(up, ents):
        if old is not None and old != p and old.is_dir() and not any(core.album_path(q) == old for q, _ in ents):
            ents = ents + [(core._rel(old), None)]
        return core._rel(p), ents
    return core._albums_edit(edit) or jsonify(ok=True)


@bp.post("/ui/albums/order")
def ui_album_order():
    """PH79: the sidebar order (drag and drop): ids of the albums in the wanted order, written to albums.yml."""
    ids = (request.get_json(silent=True) or {}).get("ids")
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        return core.err("ids must be a list of album ids", 400, "Bad Request")
    rank = {i: k for k, i in enumerate(ids)}

    def edit(up, ents):
        return up, sorted(ents, key=lambda e: rank.get(core.aid(str(core.album_path(e[0]))), len(rank)))
    return core._albums_edit(edit) or jsonify(ok=True)


@bp.post("/ui/folders/<folder_id>/cover")
def ui_album_cover(folder_id):
    """PH79: "Use as album cover": the photo must be inside the album; {assetId: null} goes back to the newest photo."""
    f = core.folder_by_id(folder_id) or abort(404)
    a_id = (request.get_json(silent=True) or {}).get("assetId")
    rel = None
    if a_id:
        a = core._asset(a_id)
        if not a["path"].startswith(f["path"].rstrip("/") + "/"):
            return core.err("That photo is not in this album", 400, "Bad Request")
        rel = core._rel(Path(a["path"]))
    key = core._rel(Path(f["path"]))

    def edit(up, ents):
        cv = {k: v for k, v in core.read_covers().items() if str(core.album_path(k)) != f["path"]}
        if rel:
            cv[key] = rel
        if Path(f["path"]) != core.upload_dir() and not any(core.album_path(q) == Path(f["path"]) for q, _ in ents):
            return core.err("Not an album in albums.yml", 409, "Conflict")
        return up, ents, cv
    return core._albums_edit(edit) or jsonify(ok=True)
