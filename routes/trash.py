# summary: HTTP routes — trash (PH18): one photo at a time, outside the Syncthing tree, restorable, 30 days. Shared state and helpers stay in server.py, reached as core.<name> (PH133).
import math
import secrets
import shutil
import subprocess
import time
from PIL import ImageOps
from pathlib import Path
from werkzeug.exceptions import HTTPException
from flask import Blueprint, abort, jsonify, request, send_file

import server as core

bp = Blueprint("trash", __name__)


@bp.delete("/ui/assets/<asset_id>")
def ui_delete(asset_id):
    if (request.get_json(silent=True) or {}).get("confirm") is not True:
        return core.err("Deleting needs confirm: true", 400, "Bad Request")
    if not core._delete_asset(asset_id):
        return core.err("File not found", 404, "Not Found")
    return jsonify(ok=True)


@bp.post("/ui/assets/delete")
def ui_delete_many():
    """Several photos picked by hand (never a folder or album) go to the trash; each one is restorable."""
    j = request.get_json(silent=True) or {}
    ids = j.get("ids")
    if j.get("confirm") is not True:
        return core.err("Deleting needs confirm: true", 400, "Bad Request")
    if not isinstance(ids, list) or not ids or len(ids) > 1000 or not all(isinstance(i, str) for i in ids):
        return core.err("ids must be 1 to 1000 asset ids", 400, "Bad Request")
    done = 0
    for i in dict.fromkeys(ids):
        try:
            done += bool(core._delete_asset(i))
        except HTTPException:  # unknown (404) or hidden while locked (403): counts as failed, the rest still go
            pass
    return jsonify(deleted=done, failed=len(set(ids)) - done)


@bp.delete("/ui/assets/<asset_id>/live-video")
def ui_delete_live_video(asset_id):
    """Delete only the clip of a Live Photo (to the trash, restorable); the photo stays and becomes a plain photo."""
    if (request.get_json(silent=True) or {}).get("confirm") is not True:
        return core.err("Deleting needs confirm: true", 400, "Bad Request")
    core._asset(asset_id)
    vid = core.live_video_of(asset_id)
    v = core.db().execute("SELECT * FROM assets WHERE id=?", (vid,)).fetchone() if vid else None
    if v is None:
        return core.err("This photo has no Live Photo video", 404, "Not Found")
    core._trash_asset(v, hidden=core.is_hidden(v["path"]))
    core.db().execute("DELETE FROM live WHERE still_id=?", (asset_id,))
    core.db().commit()
    return jsonify(ok=True)


@bp.get("/ui/trash")
def ui_trash():
    """A read never deletes: expired items are purged by the background worker once a day (PH73)."""
    out = [dict(id=d.name, name=m["name"], path=m["path"], deleted=core.iso(m["deleted"]), kind=m.get("kind"),
                daysLeft=max(0, math.ceil(core.TRASH_DAYS - (time.time() - m["deleted"]) / 86400)))  # PH126: rounded up: 0 only when due
           for m, d in core._trash_items(core.unlocked())]
    return jsonify(sorted(out, key=lambda x: x["deleted"], reverse=True))


@bp.get("/ui/counts")
def ui_counts():
    """PH63: the sidebar numbers: All photos counted like the timeline (nested albums once, no upload album, no hidden)."""
    n = core.db().execute(f"SELECT COUNT(*) FROM assets WHERE {core.NOT_LIVE_VIDEO}").fetchone()[0]
    # PH104: favorites counted like the Favorites view: a hidden, upload-album or no-longer-there favorite is not shown
    # there, so it is not in the number either (it also said a hidden favorite existed without the PIN)
    favs, fav = sorted(core.fav_paths()), 0
    for k in range(0, len(favs), 500):
        part = favs[k:k + 500]
        fav += core.db().execute(f"SELECT COUNT(*) FROM assets WHERE path IN ({','.join('?' * len(part))}) AND {core.NOT_LIVE_VIDEO}",
                            part).fetchone()[0]
    return jsonify(all=n, trash=core.trash_count(), favorites=fav)


@bp.get("/ui/trash/<asset_id>/thumbnail")
def ui_trash_thumb(asset_id):
    """Made once and kept beside meta.json (PH73), so opening Trash is no decode storm."""
    d, m = core._trash_meta(asset_id)
    cached = d / ".thumb.webp"
    if not cached.exists():
        try:
            with core._render_slot:
                src = d / m["name"]
                im = core.video_frame(src, 250) if m.get("kind") == "VIDEO" else core.open_small(src, 250)
                with im:
                    im = ImageOps.exif_transpose(im)
                    im.thumbnail((250, 250))
                    tmp = d / f".thumb.{secrets.token_hex(4)}.tmp"
                    im.convert("RGB").save(tmp, "WEBP", quality=70)
                    tmp.replace(cached)
        except core.BAD_IMAGE + (subprocess.SubprocessError, KeyError):
            abort(404)
    resp = send_file(cached, mimetype="image/webp", max_age=86400)
    resp.headers["Cache-Control"] = "private, max-age=86400"  # _no_store turns it into no-store for a private item
    return resp


@bp.post("/ui/trash/<asset_id>/restore")
def ui_restore(asset_id):
    d, m = core._trash_meta(asset_id)
    rename = bool((request.get_json(silent=True) or {}).get("rename"))
    try:
        dst = core._restore_item(d, m, rename)
    except FileExistsError:
        return core.err("A file with that name is already there", 409, "Conflict")
    except PermissionError:
        return core.err("Original location is outside the library", 400, "Bad Request")
    return jsonify(ok=True, name=dst.name, renamed=dst != Path(m["path"]))


@bp.post("/ui/trash/restore")
def ui_restore_many():
    """PH74: Restore all (no ids) or the selected ones; a taken name is restored under a free one."""
    ok, failed = 0, 0
    for m, d in core._picked_trash((request.get_json(silent=True) or {}).get("ids")):
        try:
            core._restore_item(d, m, rename=True)
            ok += 1
        except (OSError, ValueError, KeyError):
            failed += 1
    return jsonify(restored=ok, failed=failed)


@bp.post("/ui/trash/delete")
def ui_trash_delete():
    """PH74: Delete forever: the selected items, or every visible item with {"all": true, "confirm": "EMPTY"} (typed by
    the user). Hidden/upload items stay unless the album is unlocked. Besides the 30-day purge, the only place a file is destroyed."""
    b = request.get_json(silent=True) or {}
    if b.get("all"):
        if b.get("confirm") != "EMPTY":
            return core.err('Emptying the trash needs confirm: "EMPTY"', 400, "Bad Request")
        items = core._picked_trash(None)
    else:
        if b.get("confirm") is not True:
            return core.err("Deleting forever needs confirm: true", 400, "Bad Request")
        items = core._picked_trash(b.get("ids"))
    n = 0
    for m, d in items:
        if m.get("livePartner"):
            shutil.rmtree(core.trash_dir() / Path(m["livePartner"]).name, ignore_errors=True)
        shutil.rmtree(d, ignore_errors=True)
        n += 1
    return jsonify(deleted=n)
