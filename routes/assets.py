# summary: HTTP routes — assets (read-only). Shared state and helpers stay in server.py, reached as core.<name> (PH133).
import subprocess
from pathlib import Path
from flask import Blueprint, abort, jsonify, request, send_file

import server as core

bp = Blueprint("assets", __name__)


@bp.get("/api/assets/<asset_id>")
def asset(asset_id):
    return jsonify(core.asset_dto(core._asset(asset_id)))


@bp.get("/api/assets/<asset_id>/video/playback")
def video_playback(asset_id):
    """The phone app: HEVC and other natively playable videos as-is; others from the cached MP4. PH98: no request runs
    the encode (up to 15 min, and the player sends several range requests): a copy not ready after PLAYBACK_WAIT
    answers 503 + Retry-After while it is made; if ffmpeg fails, the original is sent as before."""
    a = core._asset(asset_id)
    if a["kind"] == "VIDEO" and not core.web_playable(Path(core._file(a)), a, core.NATIVE_VCODECS):
        try:
            if core._pb_waiters.acquire(blocking=False):
                try:
                    copy = core._copy_within(a, core.PLAYBACK_WAIT)
                finally:
                    core._pb_waiters.release()
            else:
                copy = core.playback_copy(a, wait=False)
        except (OSError, subprocess.SubprocessError):
            return core.original(asset_id)
        if copy:
            return send_file(copy, mimetype="video/mp4", conditional=True)
        if core._tjobs.get(a["id"], {}).get("state") != "error":
            body, code = core.err("This video is being converted for playback; try again in a minute", 503, "Service Unavailable")
            body.headers["Retry-After"] = "15"
            return body, code
    return core.original(asset_id)


@bp.get("/ui/playback/<asset_id>")
def ui_playback(asset_id):
    """The web app plays the original first and comes here when its <video> fails. ?check=1 says whether the original
    plays as-is; ?state=1 starts the MP4 copy and reports queued/running/ready/error; without either, the MP4 copy
    (or 202 + state while it is made: no request ever waits for an encode)."""
    a = core._asset(asset_id)
    src = Path(core._file(a))
    if request.args.get("check"):
        return jsonify(native=a["kind"] != "VIDEO" or core.web_playable(src, a, core.NATIVE_VCODECS),
                       web=a["kind"] != "VIDEO" or core.web_playable(src, a))
    try:
        copy = core.playback_copy(a, wait=False)
    except (OSError, subprocess.SubprocessError):
        copy = None
    if copy and request.args.get("state"):
        return jsonify(state="ready")
    if copy:
        return send_file(copy, mimetype="video/mp4", conditional=True)
    job = core._tjobs.get(a["id"], {"state": "queued"})
    return jsonify(job), 500 if job["state"] == "error" else 202


@bp.get("/api/assets/<asset_id>/thumbnail")
def thumbnail(asset_id):
    a = core._asset(asset_id)
    deg = core.rot_of(asset_id)
    if request.args.get("size") == "full" and a["kind"] == "IMAGE":
        return core._full_size(a, deg)
    size = 1440 if request.args.get("size") in ("preview", "fullsize") else 250
    out = core.cached_thumb(a, size)
    if out is None:
        try:
            out = core.make_thumb(a, size, deg, core._file(a))
        except core.BAD_IMAGE + (subprocess.SubprocessError,):
            abort(404)  # unreadable or undecodable: the tile shows its placeholder
    # PH108: a day in the browser only for a URL naming this version of the file (?v=<rotation>.<ver>, the timeline's);
    # any other URL (album covers, explore cards, map) is checked again after 5 minutes (a 304 when unchanged), so a
    # file edited in place no longer shows its old picture for a day
    fresh = request.args.get("v", "").endswith("." + core.thumb_ver(a))
    return send_file(out, mimetype="image/webp", max_age=86400 if fresh else 300)


@bp.put("/api/assets")
def update_assets():
    """The app may mark favorites; every other change is refused."""
    b = request.get_json(silent=True) or {}
    keys = set(b) - {"ids"}
    if not keys or keys - {"isFavorite", "visibility"} or not b.get("ids") or b.get("visibility", "timeline") not in ("timeline", "locked"):
        return core.refuse_write()
    if not isinstance(b["ids"], list) or len(b["ids"]) > 1000:
        return core.err("ids must be a list of up to 1000 asset ids", 400, "Bad Request")
    targets = [core._asset(i) for i in b["ids"]]  # every id is checked (404/403) before anything changes: no partial apply
    if "isFavorite" in b:  # PH115: one write of favorites.json / hidden.json for the whole list
        core._mark("favorites.json", targets, bool(b["isFavorite"]))
    if "visibility" in b:  # "locked" is Immich's Locked folder = our Hidden album
        core.set_hidden_many(targets, b["visibility"] == "locked")
    return "", 204


@bp.post("/api/assets/bulk-upload-check")
def bulk_check():
    items = (request.get_json(silent=True) or {}).get("assets", [])
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):  # PH114
        return core.err("assets must be a list of objects", 400, "Bad Request")
    return jsonify(results=[dict(id=i.get("id"), action="reject", reason="duplicate") for i in items])


@bp.get("/api/assets/statistics")
def asset_stats():
    r = core.db().execute("SELECT SUM(kind='IMAGE') i, SUM(kind='VIDEO') v, COUNT(*) t FROM assets WHERE " + core.NOT_LIVE_VIDEO).fetchone()
    return jsonify(images=r["i"] or 0, videos=r["v"] or 0, total=r["t"] or 0)
