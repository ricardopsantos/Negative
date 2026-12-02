# summary: HTTP routes — explore: places and "on this day" memories. Shared state and helpers stay in server.py, reached as core.<name> (PH133).
import time
import uuid
from flask import Blueprint, jsonify, request

import server as core

bp = Blueprint("explore", __name__)


@bp.get("/ui/places")
def ui_places():
    rows = core.db().execute(
        "SELECT g.city, g.cc, MAX(g.region) region, COUNT(*) n, a.id cover, MAX(a.taken) latest FROM geo g JOIN assets a ON a.id=g.asset_id "
        "WHERE g.city IS NOT NULL AND a.id NOT IN (SELECT video_id FROM live) AND a.path NOT IN (SELECT path FROM hidden UNION SELECT v.path FROM live l JOIN assets v ON v.id=l.video_id JOIN assets s ON s.id=l.still_id JOIN hidden h ON h.path=s.path) AND NOT (a.path >= upl_lo() AND a.path < upl_hi()) GROUP BY g.city, g.cc ORDER BY n DESC, g.city").fetchall()
    return jsonify([dict(city=r["city"], cc=r["cc"], region=r["region"], count=r["n"], cover=r["cover"],
                         key=f"{r['city']}|{r['cc']}") for r in rows])


@bp.get("/ui/memories")
def ui_memories():
    w = core._window(request.args)
    out = []
    for ago, yr, n in core._memory_years(days=w):
        _, days = core._this_day(ago, window=w)
        cov = core.db().execute(f"SELECT id FROM assets WHERE {core._day_sql(days)} AND {core.NOT_LIVE_VIDEO} ORDER BY (kind='IMAGE') DESC, taken DESC LIMIT 1",
                           core._day_par(days)).fetchone()
        out.append(dict(yearsAgo=ago, year=int(yr), count=n, cover=cov["id"] if cov else None))
    return jsonify(out)


@bp.get("/ui/memories/month")
def ui_memories_month():
    """PH85: "this month in past years": one card per earlier year with photos in the current month."""
    mth = core._this_month(0)[1]
    out = []
    for r in core.db().execute(f"SELECT substr(taken,1,4) y, COUNT(*) n, MAX(id) cover FROM assets WHERE substr(taken,6,2)=? AND "
                          f"substr(taken,1,4) < ? AND {core.NOT_LIVE_VIDEO} GROUP BY y ORDER BY y DESC", (mth, core._this_month(0)[0])):
        cov = core.db().execute(f"SELECT id FROM assets WHERE (taken >= ? AND taken < ?) AND {core.NOT_LIVE_VIDEO} ORDER BY (kind='IMAGE') DESC, taken DESC LIMIT 1",
                           core._month_par(f"{r['y']}-{mth}")).fetchone()
        out.append(dict(yearsAgo=int(core._this_month(0)[0]) - int(r["y"]), year=int(r["y"]), month=int(mth), count=r["n"], cover=cov["id"] if cov else None))
    return jsonify(out)


@bp.get("/api/memories")
def api_memories():
    """Immich-shaped "on this day" memories, one per year, so the phone app can show them too."""
    ctx, out = core.dto_ctx(), []
    for ago, yr, n in core._memory_years():
        _, days = core._this_day(ago)
        rows = core.db().execute(f"SELECT * FROM assets WHERE {core._day_sql(days)} AND {core.NOT_LIVE_VIDEO} ORDER BY taken LIMIT 200", core._day_par(days)).fetchall()
        now = core.iso(time.time())
        out.append(dict(id=str(uuid.uuid5(core.NS, f"memory:{yr}:{core._this_day(0)[1][core.MEMORY_DAYS][5:]}")), ownerId=core._uid(), type="on_this_day",
                        data=dict(year=int(yr)), isSaved=False, memoryAt=rows[0]["taken"], createdAt=now, updatedAt=now,
                        assets=[core.asset_dto(a, ctx=ctx) for a in rows]))
    return jsonify(out)
