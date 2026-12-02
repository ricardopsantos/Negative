# summary: HTTP routes — timeline. Shared state and helpers stay in server.py, reached as core.<name> (PH133).
from flask import Blueprint, abort, jsonify, request

import server as core

bp = Blueprint("timeline", __name__)


@bp.get("/api/timeline/buckets")
def buckets():
    sql, par = core._bucket_rows(request.args)
    sort, d = core._sort_of(request.args), "ASC" if request.args.get("order") == "asc" else "DESC"
    if sort == "match":
        n = len([i for i in core.smart_ids(request.args["search"]) if i in core._ids_of(sql, par)])
        return jsonify([dict(timeBucket=f"match:{i}", count=min(core.PAGE, n - i * core.PAGE), label="Best matches") for i in range((n + core.PAGE - 1) // core.PAGE)])
    if sort in core.GROUP_EXPR:
        out = []
        for r in core.db().execute(sql.replace("SELECT *", f"SELECT {core.GROUP_EXPR[sort]} gk, COUNT(*) n", 1) + f" GROUP BY gk ORDER BY {core._group_order(sort, d)}", par):
            for i in range((r["n"] + core.PAGE - 1) // core.PAGE):  # a big group is cut into pages of PAGE
                out.append(dict(timeBucket=f"grp:{r['gk']}:{i}", count=min(core.PAGE, r["n"] - i * core.PAGE), label=core.group_label(sort, r["gk"])))
        return jsonify(out)
    m = core.MONTH_EXPR.get(sort, core.MONTH_EXPR["capture"])
    # PH118: "ratio" (an extra field; Immich clients ignore it) is the sum of the month's width/height, so the web app
    # can reserve a not-yet-loaded month's justified height
    rows = core.db().execute(sql.replace("SELECT *", f"SELECT {m} m, COUNT(*) n, SUM(CASE WHEN w > 0 AND h > 0 THEN MIN(3.0, MAX(0.4, CASE WHEN id IN (SELECT id FROM rotations WHERE deg IN (90, 270)) THEN h * 1.0 / w ELSE w * 1.0 / h END)) ELSE 1 END) rs", 1)
                        + f" GROUP BY m ORDER BY m {d}", par).fetchall()
    if request.args.get("split") != "1":
        return jsonify([dict(timeBucket=(r["m"] or "1970-01") + "-01T00:00:00.000Z", count=r["n"], ratio=round(r["rs"] or 0, 2)) for r in rows])
    # PH127: the web app asks for a month of more than PAGE photos in parts ("<month>#<k>"), so one big month (a first
    # scan puts the whole library in one "added" month) never renders as one block of thousands of tiles
    out = []
    for r in rows:
        tb, n = (r["m"] or "1970-01") + "-01T00:00:00.000Z", r["n"]
        for k in range((n + core.PAGE - 1) // core.PAGE):
            c = min(core.PAGE, n - k * core.PAGE)
            out.append(dict(timeBucket=tb + (f"#{k}" if n > core.PAGE else ""), count=c, ratio=round((r["rs"] or 0) * c / n, 2)))
    return jsonify(out)


@bp.get("/api/timeline/bucket")
def bucket():
    tb = request.args.get("timeBucket") or ""
    sql, par = core._bucket_rows(request.args)
    sort = core._sort_of(request.args)
    if tb.startswith(("page:", "match:", "grp:")):
        try:
            page = max(0, int(tb.rpartition(":")[2]))
        except ValueError:
            abort(400)
        if tb.startswith("match:"):
            rank = core.smart_ids(request.args.get("search", ""))
            shown = core._ids_of(sql, par)
            part = [i for i in rank if i in shown][page * core.PAGE:(page + 1) * core.PAGE]
            got = {r["id"]: r for r in core.db().execute(f"SELECT * FROM assets WHERE id IN ({','.join('?' * len(part))})", part)} if part else {}
            rows = [got[i] for i in part if i in got]
        elif tb.startswith("grp:") and sort in core.GROUP_EXPR:
            gk = tb[4:].rpartition(":")[0]
            rows = core.db().execute(sql + f" AND {core.GROUP_EXPR[sort]}=? ORDER BY {core._order(request.args)} LIMIT {core.PAGE} OFFSET {page * core.PAGE}", par + [gk]).fetchall()
        else:
            rows = core.db().execute(sql + f" ORDER BY {core._order(request.args)} LIMIT {core.PAGE} OFFSET {page * core.PAGE}", par).fetchall()
    else:
        m = core.MONTH_EXPR.get(sort, core.MONTH_EXPR["capture"])
        args = {**request.args, "sort": sort if sort in core.MONTH_EXPR else "capture"}
        part = tb.partition("#")[2]
        if part and not part.isdigit():
            abort(400)
        lim = f" LIMIT {core.PAGE} OFFSET {int(part) * core.PAGE}" if part else ""  # PH127: one part of a big month
        rows = core.db().execute(sql + f" AND {m}=? ORDER BY {core._order(args)}{lim}", par + [tb[:7]]).fetchall()
    col = lambda f: [f(a) for a in rows]
    favs = core.fav_paths()
    rots, lives = {}, {}
    ids = [a["id"] for a in rows]
    for k in range(0, len(ids), 500):  # PH66: only this month's rows, not the whole tables per month
        part, q = ids[k:k + 500], ",".join("?" * len(ids[k:k + 500]))
        rots.update({r["id"]: r["deg"] for r in core.db().execute(f"SELECT id, deg FROM rotations WHERE id IN ({q})", part)})
        lives.update({r["still_id"]: r["video_id"] for r in core.db().execute(f"SELECT still_id, video_id FROM live WHERE still_id IN ({q})", part)})
    hashes = core._thumbhashes(core.db(), [core._th_key(a, rots.get(a["id"], 0)) for a in rows])
    turned = {i for i, d in rots.items() if d in (90, 270)}
    ratio = lambda a: (a["h"] / a["w"] if a["id"] in turned else a["w"] / a["h"]) if a["h"] and a["w"] else 1
    return jsonify(
        id=col(lambda a: a["id"]), ownerId=[core._uid()] * len(rows), isImage=col(lambda a: a["kind"] == "IMAGE"),
        fileName=col(lambda a: a["name"]),  # PH86: the web app labels tiles for screen readers
        isFavorite=col(lambda a: a["path"] in favs), isTrashed=col(lambda a: False), fileCreatedAt=col(lambda a: a["taken"]),
        createdAt=col(lambda a: a["taken"]), localOffsetHours=col(lambda a: 0),
        duration=col(core._duration_ms),
        ratio=col(lambda a: round(ratio(a), 4)), rotation=col(lambda a: rots.get(a["id"], 0)), thumbhash=col(lambda a: hashes.get(f"{core.cache_key(a)}-{rots.get(a['id'], 0)}")),
        ver=col(core.thumb_ver),  # PH108: the web app puts it in thumbnail URLs, so an edited file gets a new tile at once
        livePhotoVideoId=col(lambda a: lives.get(a["id"])), projectionType=col(lambda a: None),
        visibility=col(lambda a: "locked" if request.args.get("hidden") == "true" or request.args.get("visibility") == "locked" else "timeline"), stack=col(lambda a: None), city=col(lambda a: None),
        country=col(lambda a: None), latitude=col(lambda a: None), longitude=col(lambda a: None))
