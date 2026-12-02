# summary: HTTP routes — PH81: the library is watched (inotify), so a photo Syncthing drops in shows within seconds. Shared state and helpers stay in server.py, reached as core.<name> (PH133).
import time
import yaml
from pathlib import Path
from flask import Blueprint, Response, jsonify, request

import server as core

bp = Blueprint("library", __name__)


@bp.post("/ui/folders")
def add_folder():
    """Pick a folder: it becomes an album. Own endpoint (the Immich app has no folder picker)."""
    raw = (request.get_json(silent=True) or {}).get("path", "")
    if not isinstance(raw, str) or not raw or "\0" in raw:  # PH109: a number or null was a 500; PH110: so was a NUL
        return core.err("Not a folder inside the library root", 400, "Bad Request")
    path = Path(raw).resolve()
    if not path.is_dir() or not core.inside_root(path):
        return core.err("Not a folder inside the library root", 400, "Bad Request")
    with core._albums_lock:
        core.apply_albums()
        try:
            up, ents = core.read_albums()
        except (OSError, ValueError, yaml.YAMLError) as e:
            return core.err(f"albums.yml cannot be read, fix it first: {e}", 409, "Conflict")
        if all(core.album_path(p) != path for p, _ in ents):
            ents.append((str(path.relative_to(core.browse_root())) if path != core.browse_root() else ".", None))
            core.write_albums(up, ents)
        core.apply_albums(force=True)
    return jsonify(id=core.aid(str(path)), path=str(path), scanning=not core.app.config.get("TESTING")), 202


@bp.post("/ui/upload")
def ui_upload():
    """PH58: one photo or video per request, the raw file as the body (?name=, ?mtime= in ms)."""
    n = request.content_length
    if n is None or n <= 0:
        return core.err("Empty upload", 400, "Bad Request")
    return core._save_upload(request.args.get("name", ""), request.stream, n, request.args.get("mtime", ""))


@bp.post("/ui/share")
def ui_share():
    """PH87: the PWA share target (Android's share sheet -> Photos): multipart files saved like uploads, then back to
    the app with a summary. Its own auth check (a redirect, not JSON: this is a page navigation); the cookie is
    SameSite=Strict, so a cross-site form cannot post here with it."""
    if not core.authed():
        return Response(status=303, headers={"Location": "/#/all"})
    saved = dup = bad = 0
    for f in request.files.getlist("photos"):
        r = core._save_upload(f.filename or "", f.stream, None)
        resp = r[0] if isinstance(r, tuple) else r
        st = (resp.get_json(silent=True) or {}).get("status")
        saved, dup, bad = saved + (st == "saved"), dup + (st == "duplicate"), bad + (st not in ("saved", "duplicate"))
    return Response(status=303, headers={"Location": f"/#/shared/{saved}/{dup}/{bad}"})


@bp.post("/ui/rescan")
def rescan():
    core.rescan_all()
    return jsonify(ok=True), 202


@bp.get("/ui/scan")
def scan_status():
    return jsonify([dict(id=k, name=v["name"], done=v["done"]) for k, v in list(core._jobs.items())])


@bp.get("/ui/scan/info")
def scan_info():
    """PH81: when the library was last fully scanned, and whether it is watched live."""
    return jsonify(lastScan=core.iso(core._last_scan["at"]) if core._last_scan["at"] else None, ago=int(time.time() - core._last_scan["at"]) if core._last_scan["at"] else None,
                   watching=core._watch_state(), running=len(core._jobs))


@bp.get("/api/albums")
def albums():
    if request.args.get("shared") == "true":
        return jsonify([])
    up, covers = core.upload_dir(), core.album_covers()
    return jsonify([core.album_dto(f, up, covers) for f in core.ordered_folders()])


@bp.get("/api/albums/<album_id>")
def album(album_id):
    f = core.folder_by_id(album_id)
    return jsonify(core.album_dto(f, core.upload_dir())) if f else core.err("Not found", 404, "Not Found")


@bp.get("/api/albums/statistics")
def album_stats():
    n = core.db().execute("SELECT COUNT(*) FROM folders").fetchone()[0]
    return jsonify(owned=n, shared=0, notShared=n)
