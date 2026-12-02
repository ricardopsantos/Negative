# summary: HTTP routes — formats and conversions. Shared state and helpers stay in server.py, reached as core.<name> (PH133).
import convert
import mimetypes
import os
import secrets
import threading
from pathlib import Path
from flask import Blueprint, abort, jsonify, request

import server as core

bp = Blueprint("formats", __name__)


@bp.get("/ui/formats")
def ui_formats():
    """Count per file format in the current scope (album / favorites), ignoring any format filter."""
    sql, par = core._bucket_rows({k: v for k, v in request.args.items() if k != "format"})
    n: dict = {}
    for r in core.db().execute(sql.replace("SELECT *", f"SELECT {core._EXT_SQL} e, COUNT(*) k", 1) + " GROUP BY e", par):  # PH66: counted in SQL
        f = core._EXT_FMT.get("." + (r["e"] or ""))
        if f:
            n[f] = n.get(f, 0) + r["k"]
    return jsonify([dict(format=k, count=n[k]) for k in core.FORMATS if k in n])


@bp.get("/ui/convert/ops")
def ui_convert_ops():
    a = core._asset(request.args.get("id", ""))
    return jsonify(convert.ops_for(os.path.splitext(a["name"])[1]))


@bp.post("/ui/convert")
def ui_convert():
    b = request.get_json(silent=True) or {}
    a = core._asset(b.get("id", ""))
    src = Path(core._file(a))
    video = a["kind"] == "VIDEO"
    try:
        p = convert.check(b.get("op", ""), src.suffix, b, video)
    except convert.BadRequest as e:
        return core.err(str(e), 400, "Bad Request")
    work = core.data_dir() / "convert-tmp"
    work.mkdir(exist_ok=True)
    op, fid, hid = b["op"], a["folder_id"], core.is_hidden(a["path"])
    if not video:
        try:
            with core._img_slot:
                out = convert.convert_image(src, op, p, work)
        except convert.BadRequest as e:
            return core.err(str(e), 400, "Bad Request")
        except core.BAD_IMAGE as e:
            return core.err("Could not convert: %s" % e, 422, "Unprocessable Entity")
        return jsonify(assetId=core._index_new(fid, out, hid, src), name=out.name), 201
    jid = secrets.token_hex(6)
    job = core._cjobs[jid] = {"state": "queued", "progress": 0, "name": src.name}
    for k in [k for k, v in core._cjobs.items() if v["state"] in ("done", "error")][:-20]:
        core._cjobs.pop(k, None)  # keep the last 20 finished jobs

    def run():
        with core._vid_slot:
            job["state"] = "running"
            try:
                out = convert.convert_video(src, op, p, work, lambda n: job.update(progress=n))
                job.update(state="done", progress=100, assetId=core._index_new(fid, out, hid, src), name=out.name)
            except Exception as e:
                core.app.logger.exception("video conversion failed")
                job.update(state="error", error=str(e))
    threading.Thread(target=run, daemon=True).start()
    return jsonify(job=jid), 202


@bp.get("/ui/convert/<jid>")
def ui_convert_job(jid):
    return jsonify(core._cjobs.get(jid) or abort(404))


@bp.post("/ui/rotate")
def ui_rotate():
    """Turn a photo left or right in the app. Stored here only: the file on disk is not modified."""
    b = request.get_json(silent=True) or {}
    a = core._asset(b.get("id", ""))
    if a["kind"] != "IMAGE" or b.get("direction") not in ("left", "right"):
        return core.err("Only photos can be turned, left or right", 400, "Bad Request")
    if not os.path.isfile(a["path"]):  # PH93: turning drops the cached renders, which could not be made again now
        return core.err("The photo's disk is not connected right now; try again when it is", 409, "Conflict")
    deg = (core.rot_of(a["id"]) + (90 if b["direction"] == "right" else 270)) % 360
    if deg:
        core.db().execute("INSERT OR REPLACE INTO rotations VALUES(?,?)", (a["id"], deg))
    else:
        core.db().execute("DELETE FROM rotations WHERE id=?", (a["id"],))
    core.db().commit()
    for f in (core.data_dir() / "thumbs").glob(f"{a['id']}-*.webp"):
        f.unlink(missing_ok=True)
    return jsonify(rotation=deg)


@bp.get("/ui/metadata/<asset_id>")
def ui_metadata(asset_id):
    """Everything readable about one file: filesystem facts, then image EXIF/GPS/profile or video streams."""
    a = core._asset(asset_id)
    p = Path(core._file(a))
    st = p.stat()
    src = a["date_src"] if "date_src" in a.keys() else None
    rel = core._rel(p) if core.inside_root(p) else a["path"]
    sec = [("File", [("Name", a["name"]), ("Folder", str(Path(rel).parent)), ("Size", core.human_size(st.st_size)),
                     ("Type", mimetypes.guess_type(a["name"])[0] or "unknown"), ("Modified", core.nice_date(core.local_iso(st.st_mtime))),
                     ("Date shown", core.nice_date(a["taken"])), ("Date from", core.DATE_SOURCES.get(src, "unknown"))]
            + ([("Added", core.nice_date(core.local_iso(a["added"])))] if "added" in a.keys() and a["added"] else [])
            + ([("Shown turned", f"{core.rot_of(a['id'])} degrees (the file is unchanged)")] if core.rot_of(a["id"]) else []))]
    gp = core.db().execute("SELECT lat, lon, city, cc FROM geo WHERE asset_id=? AND lat IS NOT NULL", (a["id"],)).fetchone()
    if gp:
        sec.append(("Place", [("Location", f"{gp['lat']:.5f}, {gp['lon']:.5f}")] + ([("Near", f"{gp['city']}, {gp['cc']}")] if gp["city"] else [])
                    + [("Map", f"#/map/{gp['lat']:.5f},{gp['lon']:.5f}")]))
    try:
        sec += core.video_metadata(p) if a["kind"] == "VIDEO" else core.image_metadata(p)
        lv = core.db().execute("SELECT a.* FROM live l JOIN assets a ON a.id=l.video_id WHERE l.still_id=?", (a["id"],)).fetchone()
        if lv:
            sec.append(("Live Photo video", [("Name", lv["name"]), ("Size", f"{lv['size']:,} bytes")]))
            sec += [("Live Photo video: " + t, r) for t, r in core.video_metadata(Path(lv["path"]))[:1]]
    except Exception as e:
        sec.append(("Metadata", [("Could not read", str(e)[:200])]))
    return jsonify([dict(title=t, rows=[[k, "" if v is None else str(v)] for k, v in r]) for t, r in sec])
