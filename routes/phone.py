# summary: HTTP routes — small endpoints the phone app asks for at start-up (answers shaped like the spec; nothing is stored). Shared state and helpers stay in server.py, reached as core.<name> (PH133).
import shutil
from flask import Blueprint, abort, jsonify, request

import server as core

bp = Blueprint("phone", __name__)


@bp.get("/api/users/me/preferences")
@bp.put("/api/users/me/preferences")
def user_preferences():
    out = core._example(core._ref("UserPreferencesResponseDto"))
    out["memories"].update(enabled=True, duration=5)
    return jsonify(out)


@bp.get("/api/users/me/onboarding")
@bp.put("/api/users/me/onboarding")
def user_onboarding():
    return jsonify(isOnboarded=True)


@bp.get("/api/server/storage")
def server_storage():
    u = shutil.disk_usage(core.data_dir())
    gb = lambda n: f"{n / 2**30:.1f} GiB"
    return jsonify(diskAvailable=gb(u.free), diskAvailableRaw=u.free, diskSize=gb(u.total), diskSizeRaw=u.total,
                   diskUsagePercentage=round(u.used * 100 / u.total, 2), diskUse=gb(u.used), diskUseRaw=u.used)


@bp.get("/api/server/statistics")
def server_statistics():
    r = core.db().execute(f"SELECT SUM(kind='IMAGE') p, SUM(kind='VIDEO') v, COALESCE(SUM(size),0) s FROM assets WHERE {core.NOT_LIVE_VIDEO}").fetchone()
    return jsonify(photos=r["p"] or 0, videos=r["v"] or 0, usage=r["s"], usagePhotos=0, usageVideos=0,
                   usageByUser=[dict(userId=core.user_id(), userName=core.user_name(), photos=r["p"] or 0, videos=r["v"] or 0, usage=r["s"],
                                     usagePhotos=0, usageVideos=0, quotaSizeInBytes=None)])


@bp.get("/api/memories/statistics")
def memories_statistics():
    return jsonify(total=len(core._memory_years()))


@bp.get("/api/partners")
@bp.get("/api/notifications")
@bp.get("/api/stacks")
@bp.get("/api/tags")
@bp.get("/api/shared-links")
@bp.get("/api/search/explore")
@bp.get("/api/search/suggestions")
@bp.get("/api/search/person")
@bp.post("/api/search/random")
def empty_list():
    return jsonify([])


@bp.get("/api/map/markers")
def map_markers():
    """PH126: the phone app's map (it was always empty): every shown photo with GPS, optionally a date range and favorites."""
    sql, par = (f"SELECT g.asset_id id, g.lat, g.lon, g.city, g.region, g.cc FROM geo g JOIN assets a ON a.id = g.asset_id "
                f"WHERE g.lat IS NOT NULL AND {core.NOT_LIVE_VIDEO}"), []
    for k, op in (("fileCreatedAfter", ">="), ("fileCreatedBefore", "<=")):
        if request.args.get(k):
            sql += f" AND a.taken {op} ?"
            par.append(request.args[k])
    if request.args.get("isFavorite") == "true":
        favs = sorted(core.fav_paths())
        sql += " AND a.path IN (%s)" % ",".join("?" * len(favs)) if favs else " AND 0"
        par += favs
    return jsonify([dict(id=r["id"], lat=r["lat"], lon=r["lon"], city=r["city"], state=r["region"] or None,
                         country=r["cc"]) for r in core.db().execute(sql, par)])


@bp.get("/api/search/cities")
def search_cities():
    """PH126: one photo per city (the newest), as the phone's Places row shows them."""
    ctx = core.dto_ctx()
    rows = core.db().execute(f"SELECT a.*, MAX(a.taken) mt FROM geo g JOIN assets a ON a.id = g.asset_id WHERE g.city IS NOT NULL "
                        f"AND {core.NOT_LIVE_VIDEO} GROUP BY g.city, g.cc ORDER BY g.city").fetchall()
    return jsonify([core.asset_dto(a, ctx=ctx) for a in rows])


@bp.get("/api/search/places")
def search_places():
    """PH126: cities of the library whose name contains ?name= (the phone's place search)."""
    q = (request.args.get("name") or "").strip()
    if not q:
        return jsonify([])
    rows = core.db().execute("SELECT city, MAX(region) region, AVG(lat) lat, AVG(lon) lon FROM geo WHERE city IS NOT NULL "
                        "AND lat IS NOT NULL AND city LIKE ? ESCAPE '\\' GROUP BY city, cc ORDER BY city LIMIT 50",
                        ("%" + core._like(q) + "%",)).fetchall()
    return jsonify([dict(name=r["city"], admin1name=r["region"] or "", admin2name="", latitude=r["lat"], longitude=r["lon"]) for r in rows])


@bp.get("/api/sessions")
def sessions():
    """Every login that is still valid (Immich's /sessions shape)."""
    rows = core.db().execute("SELECT s.* FROM sessions s JOIN tokens t ON t.hash=s.hash ORDER BY s.used DESC").fetchall()
    return jsonify([core._session_dto(r) for r in rows])


@bp.delete("/api/sessions/<sid>")
def session_revoke(sid):
    r = core.db().execute("SELECT hash FROM sessions WHERE id=?", (sid,)).fetchone() or abort(404)
    core.db().execute("DELETE FROM tokens WHERE hash=?", (r["hash"],))
    core.db().execute("DELETE FROM sessions WHERE hash=?", (r["hash"],))
    core.db().commit()
    core._unlocked.pop(r["hash"], None)
    return "", 204


@bp.delete("/api/sessions")
def sessions_revoke_others():
    """Sign out every other device; this one stays signed in."""
    me_ = core._tok_hash()
    for r in core.db().execute("SELECT hash FROM tokens WHERE hash != ?", (me_,)).fetchall():
        core._unlocked.pop(r["hash"], None)
    core.db().execute("DELETE FROM tokens WHERE hash != ?", (me_,))
    core.db().execute("DELETE FROM sessions WHERE hash != ?", (me_,))
    core.db().commit()
    return "", 204


@bp.get("/api/users/me/license")
@bp.get("/api/server/license")
def no_license():
    return core.err("Not found", 404, "Not Found")
