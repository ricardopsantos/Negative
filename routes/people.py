# summary: HTTP routes — people (faces). Shared state and helpers stay in server.py, reached as core.<name> (PH133).
import faces
import numpy as np
import uuid
from flask import Blueprint, abort, jsonify, request

import server as core

bp = Blueprint("people", __name__)


@bp.get("/ui/people")
def ui_people():
    rows = core.people_rows(request.args.get("hidden") == "1")
    if request.args.get("fav") == "1":  # PH121: the Favorites filter
        rows = [r for r in rows if r["fav"]]
    lim = request.args.get("limit", "")
    if lim.isdigit():  # PH126: Explore shows 14, it does not need all 1,400
        rows = rows[:int(lim)]
    return jsonify([dict(id=r["id"], name=r["name"], count=r["cnt"], birth=r["birth"], fav=bool(r["fav"])) for r in rows])


@bp.get("/ui/faces/status")
def ui_faces_status():
    d = core.db()
    total = d.execute("SELECT COUNT(*) FROM assets WHERE kind='IMAGE'").fetchone()[0]
    done = d.execute("SELECT COUNT(*) FROM face_done WHERE asset_id IN (SELECT id FROM assets)").fetchone()[0]
    return jsonify(enabled=faces.available() and core.cfg("PHOTOS_FACES", "1") != "0", photos=total, scanned=done,
                   faces=d.execute("SELECT COUNT(*) FROM faces").fetchone()[0],
                   people=len(core.people_rows()))


@bp.post("/ui/people/hide-unnamed")
def ui_people_hide_unnamed():
    """PH83: hide (Don't show more) every unnamed person seen in fewer than `below` photos (2..50); returns their ids for Undo."""
    b = request.get_json(silent=True) or {}
    try:
        below = min(50, max(2, int(b.get("below", 5))))
    except (TypeError, ValueError, OverflowError):  # PH114: JSON 1e999 is inf
        return core.err("below must be a number", 400, "Bad Request")
    if b.get("confirm") is not True:
        return core.err("Needs confirm: true", 400, "Bad Request")
    ids = [r["id"] for r in core.people_rows(everyone=True) if not r["name"] and r["cnt"] < below]
    core.db().executemany("UPDATE persons SET hidden=1 WHERE id=?", [(i,) for i in ids])
    core.db().commit()
    return jsonify(hidden=len(ids), ids=ids)


@bp.post("/ui/people/show")
def ui_people_show():
    """Undo of hide-unnamed: show these people again."""
    ids = (request.get_json(silent=True) or {}).get("ids")
    if not isinstance(ids, list) or len(ids) > 20000 or not all(isinstance(i, str) for i in ids):
        return core.err("ids must be a list", 400, "Bad Request")
    core.db().executemany("UPDATE persons SET hidden=0 WHERE id=?", [(i,) for i in ids])
    core.db().commit()
    return jsonify(shown=len(ids))


@bp.post("/ui/people/<pid>/merge")
def ui_person_merge(pid):
    """Fold this person into another one (same person, found as two groups)."""
    src, dst = core._person(pid), core._person((request.get_json(silent=True) or {}).get("into", ""))
    if src["id"] == dst["id"]:
        return core.err("Pick a different person", 400, "Bad Request")
    c = core.db()
    cen = faces.merge_centroid(np.frombuffer(dst["centroid"], np.float32), dst["n"], np.frombuffer(src["centroid"], np.float32), src["n"])
    c.execute("UPDATE faces SET person_id=? WHERE person_id=?", (dst["id"], src["id"]))
    best = src if (src["cover_q"] or 0) > (dst["cover_q"] or 0) else dst
    c.execute("UPDATE persons SET centroid=?, n=?, name=?, cover=?, cover_q=?, birth=?, fav=? WHERE id=?",
              (cen.tobytes(), dst["n"] + src["n"], dst["name"] or src["name"], best["cover"], best["cover_q"],
               dst["birth"] or src["birth"], int(bool(dst["fav"] or src["fav"])), dst["id"]))  # PH124: neither is lost
    c.execute("DELETE FROM persons WHERE id=?", (src["id"],))
    c.commit()
    return jsonify(id=dst["id"])


@bp.get("/ui/people/suggestions")
def ui_people_suggestions():
    """PH55: unnamed groups that look like a named person: one question each, best match first."""
    c = core.db()
    rows = core.people_rows(everyone=True)  # one pass: the unnamed groups people_rows() lists are those seen MIN_SHOW times
    named = [r for r in rows if r["name"]]
    unnamed = [r for r in rows if not r["name"] and r["cnt"] >= faces.MIN_SHOW]
    if not named or not unnamed:
        return jsonify([])
    # PH106: every centroid in one read and every pair in one matrix product, not a query and a Python dot product
    # per group (1,400 groups and 40 names: 1,400 queries and 54,000 dot products per call)
    blob = dict(c.execute("SELECT id, centroid FROM persons WHERE centroid IS NOT NULL"))
    named = [n for n in named if n["id"] in blob]
    unnamed = [r for r in unnamed if r["id"] in blob]
    if not named or not unnamed:
        return jsonify([])
    sims = (np.stack([np.frombuffer(blob[r["id"]], np.float32) for r in unnamed])
            @ np.stack([np.frombuffer(blob[n["id"]], np.float32) for n in named]).T)
    col = {n["id"]: j for j, n in enumerate(named)}
    row = {r["id"]: i for i, r in enumerate(unnamed)}
    for src, dst in c.execute("SELECT src, dst FROM merge_no"):
        if src in row and dst in col:
            sims[row[src], col[dst]] = -np.inf  # "not the same person" was answered
    out = []
    for i, r in enumerate(unnamed):
        j = int(np.argmax(sims[i]))
        if sims[i, j] >= core.SUGGEST_MIN:
            out.append(dict(id=r["id"], count=r["cnt"], intoId=named[j]["id"], intoName=named[j]["name"], score=round(float(sims[i, j]), 2)))
    return jsonify(sorted(out, key=lambda x: -x["score"])[:12])


@bp.post("/ui/people/<pid>/not-same")
def ui_people_not_same(pid):
    core._person(pid)
    other = (request.get_json(silent=True) or {}).get("as", "")
    core._person(other)
    core.db().execute("INSERT OR IGNORE INTO merge_no VALUES(?,?)", (pid, other))
    core.db().commit()
    return jsonify(ok=True)


@bp.get("/ui/people/<pid>/faces")
def ui_person_faces(pid):
    """PH56: this person's faces, the least like their average first, so a wrong one is easy to find."""
    p = core._person(pid)
    cen = np.frombuffer(p["centroid"], np.float32)
    rows = core.db().execute("SELECT f.id, f.asset_id, f.emb FROM faces f JOIN assets a ON a.id=f.asset_id "
                        "WHERE f.person_id=? AND a.path NOT IN (SELECT path FROM hidden UNION SELECT v.path FROM live l JOIN assets v ON v.id=l.video_id JOIN assets s ON s.id=l.still_id JOIN hidden h ON h.path=s.path) AND NOT (a.path >= upl_lo() AND a.path < upl_hi())", (pid,)).fetchall()
    sims = sorted(((float(np.frombuffer(r["emb"], np.float32) @ cen), r) for r in rows), key=lambda t: t[0])[:48]
    return jsonify([dict(faceId=r["id"], assetId=r["asset_id"], score=round(sc, 2)) for sc, r in sims])


@bp.get("/ui/assets/<asset_id>/faces")
def ui_asset_faces(asset_id):
    core._asset(asset_id)
    rows = core.db().execute("SELECT f.id fid, f.person_id, p.name, p.birth FROM faces f LEFT JOIN persons p ON p.id=f.person_id "
                        "WHERE f.asset_id=? AND COALESCE(p.hidden, 0)=0 ORDER BY f.x", (asset_id,)).fetchall()
    return jsonify([dict(faceId=r["fid"], personId=r["person_id"], name=r["name"] or "", birth=r["birth"]) for r in rows])


@bp.post("/ui/assets/<asset_id>/faces")
def ui_tag_person(asset_id):
    """PH49: tag a person who already has a name at a point (x, y = fractions of the picture as the viewer shows it, rotation
    included). A detected face under the point is given to that person; otherwise a small box is added there."""
    a = core._asset(asset_id)
    j = request.get_json(silent=True) or {}
    c = core.db()
    pid = j.get("personId")
    p = c.execute("SELECT * FROM persons WHERE id=?", (pid,)).fetchone() if isinstance(pid, str) else None
    if p is None or not p["name"] or not p["centroid"]:
        return core.err("Pick a person who already has a name", 400, "Bad Request")
    if a["kind"] != "IMAGE":
        return core.err("Only photos can be tagged", 400, "Bad Request")
    try:
        u, v = float(j["x"]), float(j["y"])
    except (KeyError, TypeError, ValueError):
        return core.err("x and y must be numbers between 0 and 1", 400, "Bad Request")
    if not (0 <= u <= 1 and 0 <= v <= 1):
        return core.err("x and y must be numbers between 0 and 1", 400, "Bad Request")
    x, y = {90: (v, 1 - u), 180: (1 - u, 1 - v), 270: (1 - v, u)}.get(core.rot_of(asset_id), (u, v))  # back to the file's own orientation
    hit = [r for r in c.execute("SELECT * FROM faces WHERE asset_id=?", (asset_id,))
           if r["x"] <= x <= r["x"] + r["w"] and r["y"] <= y <= r["y"] + r["h"]]
    if hit:
        f = min(hit, key=lambda r: r["w"] * r["h"])
        fid, old = f["id"], f["person_id"]
        if old != pid:
            if old:
                op = c.execute("SELECT name, n FROM persons WHERE id=?", (old,)).fetchone()
                if op and op["name"] and c.execute("SELECT COUNT(*) FROM faces WHERE person_id=?", (old,)).fetchone()[0] <= 1:
                    return core.err(f"That is the only face of {op['name']}", 409, "Conflict")
            c.execute("UPDATE faces SET person_id=? WHERE id=?", (pid, fid))
            if old:
                c.execute("INSERT OR IGNORE INTO face_not VALUES(?,?)", (fid, old))  # re-clustering must not put it back
                core.refresh_person(c, old)
            core.refresh_person(c, pid)
    else:
        s = core.TAG_BOX
        cur = c.execute("INSERT INTO faces(asset_id,x,y,w,h,score,emb,person_id) VALUES(?,?,?,?,?,?,?,?)",
                        (asset_id, min(max(x - s / 2, 0), 1 - s), min(max(y - s / 2, 0), 1 - s), s, s, 0.05, p["centroid"], pid))
        fid = cur.lastrowid
        c.execute("INSERT INTO face_manual VALUES(?)", (fid,))
        core.refresh_person(c, pid)
    c.commit()
    return jsonify(faceId=fid, personId=pid, name=p["name"], moved=bool(hit))


@bp.put("/ui/faces/<int:fid>/person")
def ui_face_person(fid):
    """PH51: this face on this photo is someone else (another person who already has a name)."""
    c = core.db()
    f = c.execute("SELECT * FROM faces WHERE id=?", (fid,)).fetchone() or abort(404)
    core._asset(f["asset_id"])  # a hidden photo needs the PIN
    pid = (request.get_json(silent=True) or {}).get("personId")
    p = c.execute("SELECT * FROM persons WHERE id=?", (pid,)).fetchone() if isinstance(pid, str) else None
    if p is None or not p["name"]:
        return core.err("Pick a person who already has a name", 400, "Bad Request")
    old = f["person_id"]
    if old != pid:
        op = c.execute("SELECT name FROM persons WHERE id=?", (old,)).fetchone() if old else None
        if op and op["name"] and c.execute("SELECT COUNT(*) FROM faces WHERE person_id=?", (old,)).fetchone()[0] <= 1:
            return core.err(f"That is the only face of {op['name']}", 409, "Conflict")
        c.execute("UPDATE faces SET person_id=? WHERE id=?", (pid, fid))
        if old:
            c.execute("INSERT OR IGNORE INTO face_not VALUES(?,?)", (fid, old))
            core.refresh_person(c, old)
        core.refresh_person(c, pid)
        c.commit()
    return jsonify(faceId=fid, personId=pid, name=p["name"])


@bp.post("/ui/faces/<int:fid>/not-this-person")
def ui_face_remove(fid):
    """The face was put with the wrong person: give it a group of its own (it can then be merged or named properly)."""
    f = core.db().execute("SELECT * FROM faces WHERE id=?", (fid,)).fetchone() or abort(404)
    core._asset(f["asset_id"])  # PH100: a face on a hidden or upload-album photo needs the PIN, like every other face edit
    old = f["person_id"]
    c = core.db()
    op = c.execute("SELECT name FROM persons WHERE id=?", (old,)).fetchone() if old else None
    if op and op["name"] and c.execute("SELECT COUNT(*) FROM faces WHERE person_id=?", (old,)).fetchone()[0] <= 1:
        return core.err(f"That is the only face of {op['name']}: it stays, or the name would be lost", 409, "Conflict")
    if c.execute("SELECT 1 FROM face_manual WHERE face_id=?", (fid,)).fetchone():  # placed by hand: just take the tag away
        c.execute("DELETE FROM face_manual WHERE face_id=?", (fid,))
        c.execute("DELETE FROM faces WHERE id=?", (fid,))
        if old:
            core.refresh_person(c, old)
        c.commit()
        return jsonify(personId=None)
    pid = str(uuid.uuid4())
    c.execute("INSERT INTO persons(id, centroid, n, cover, cover_q) VALUES(?,?,?,?,?)", (pid, f["emb"], 1, fid, f["score"] * f["w"] * f["h"]))
    c.execute("UPDATE faces SET person_id=? WHERE id=?", (pid, fid))
    if old:
        c.execute("INSERT OR IGNORE INTO face_not VALUES(?,?)", (fid, old))  # re-clustering must never put it back
        core.refresh_person(c, old)
    c.commit()
    return jsonify(personId=pid)


@bp.get("/ui/faces/<int:fid>/crop")
def ui_face_crop(fid):
    return core._face_crop(fid)


@bp.get("/api/people/<pid>/thumbnail")
@bp.get("/ui/people/<pid>/thumbnail")
def person_thumbnail(pid):
    cover = core._person(pid)["cover"] or abort(404)
    if not core.unlocked() and core.db().execute("SELECT 1 FROM faces f JOIN assets a ON a.id=f.asset_id WHERE f.id=? AND (a.path IN (SELECT path FROM hidden) OR (a.path >= upl_lo() AND a.path < upl_hi()))", (cover,)).fetchone():
        cover = (core.db().execute("SELECT f.id FROM faces f JOIN assets a ON a.id=f.asset_id WHERE f.person_id=? AND a.path NOT IN (SELECT path FROM hidden UNION SELECT v.path FROM live l JOIN assets v ON v.id=l.video_id JOIN assets s ON s.id=l.still_id JOIN hidden h ON h.path=s.path) AND NOT (a.path >= upl_lo() AND a.path < upl_hi()) "
                              "ORDER BY f.w*f.h DESC LIMIT 1", (pid,)).fetchone() or abort(404))["id"]
    return core._face_crop(cover)


@bp.get("/api/people")
def api_people():
    hidden = request.args.get("withHidden") == "true"
    hid = core.people_rows(hidden=True)  # PH126: once, not twice
    rows = core.people_rows() + (hid if hidden else [])
    nh = len(hid)
    return jsonify(hasNextPage=False, hidden=nh, total=len(rows), people=[core._person_dto(r) for r in rows])


@bp.get("/api/people/<pid>")
def api_person(pid):
    return jsonify(core._person_dto(core._person(pid)))


@bp.put("/api/people/<pid>")
def api_person_update(pid):
    r = core.ui_person_update(pid)
    if isinstance(r, tuple):  # a refusal (bad birthDate) reaches the app as it is
        return r
    return jsonify(core._person_dto(core._person(pid)))


@bp.get("/api/people/<pid>/statistics")
def api_person_stats(pid):
    core._person(pid)
    n = core.db().execute("SELECT COUNT(DISTINCT f.asset_id) FROM faces f JOIN assets a ON a.id=f.asset_id WHERE f.person_id=? AND a.path NOT IN (SELECT path FROM hidden UNION SELECT v.path FROM live l JOIN assets v ON v.id=l.video_id JOIN assets s ON s.id=l.still_id JOIN hidden h ON h.path=s.path) AND NOT (a.path >= upl_lo() AND a.path < upl_hi())", (pid,)).fetchone()[0]
    return jsonify(assets=n)
