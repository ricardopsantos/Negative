# summary: HTTP routes — smart search (PH57): CLIP vectors of every photo, found by words. Shared state and helpers stay in server.py, reached as core.<name> (PH133).
import clip as clipmod
from flask import Blueprint, jsonify, request

import server as core

bp = Blueprint("search", __name__)


@bp.get("/ui/search/status")
def ui_search_status():
    d = core.db()
    return jsonify(enabled=clipmod.available() and core.cfg("PHOTOS_CLIP", "1") != "0",
                   photos=d.execute(f"SELECT COUNT(*) FROM assets WHERE {core.LIVE_CLIP}").fetchone()[0],
                   scanned=d.execute("SELECT COUNT(*) FROM clip WHERE asset_id IN (SELECT id FROM assets)").fetchone()[0])


@bp.post("/api/search/smart")
def search_smart():
    b = request.get_json(silent=True) or {}
    try:
        size = min(max(int(b.get("size") or 100), 1), 250)
        page = min(max(int(b.get("page") or 1), 1), core.MAX_PAGE)
    except (TypeError, ValueError, OverflowError):  # PH114: JSON 1e999 is inf
        return core.err("size and page must be numbers", 400, "Bad Request")
    ids = core.smart_ids(str(b.get("query") or ""))
    part = ids[(page - 1) * size:page * size]
    rows = {r["id"]: r for r in core.db().execute(f"SELECT * FROM assets WHERE id IN ({','.join('?' * len(part))})", part)} if part else {}
    ctx = core.dto_ctx()
    out = core._search_page([core.asset_dto(rows[i], ctx=ctx) for i in part if i in rows], len(ids))
    out["assets"]["nextPage"] = str(page + 1) if page * size < len(ids) else None
    return jsonify(out)


@bp.post("/api/search/metadata")
def search_metadata():
    """File name, type, favorite, taken range, city and people filters; hidden photos never match."""
    b = request.get_json(silent=True) or {}
    sql, par = f"SELECT * FROM assets WHERE {core.NOT_LIVE_VIDEO}", []
    if b.get("originalFileName"):
        sql += " AND name LIKE ? ESCAPE '\\'"
        par.append("%" + core._like(b["originalFileName"]) + "%")  # PH126: "IMG_1" no longer matches "IMGX1"
    if b.get("type") in ("IMAGE", "VIDEO"):
        sql += " AND kind=?"
        par.append(b["type"])
    if b.get("takenAfter"):
        sql += " AND taken>=?"
        par.append(str(b["takenAfter"]))
    if b.get("takenBefore"):
        sql += " AND taken<=?"
        par.append(str(b["takenBefore"]))
    if b.get("city"):
        sql += " AND id IN (SELECT asset_id FROM geo WHERE city=?)"
        par.append(str(b["city"]))
    ids = b.get("personIds") or []
    ids = [p for p in ids if isinstance(p, str)] if isinstance(ids, list) else []  # PH109: a number was a 500
    if ids:
        ids = list(dict.fromkeys(ids))  # PH126: photos with ALL the chosen people, as Immich does (it was any of them)
        sql += (" AND id IN (SELECT asset_id FROM faces WHERE person_id IN (%s) GROUP BY asset_id HAVING COUNT(DISTINCT person_id) = %d)"
                % (",".join("?" * len(ids)), len(ids)))
        par += ids
    if b.get("isFavorite") is True:
        favs = sorted(core.fav_paths())
        sql += " AND path IN (%s)" % ",".join("?" * len(favs)) if favs else " AND 0"
        par += favs
    try:
        size = min(max(int(b.get("size") or 100), 1), 1000)
        page = min(max(int(b.get("page") or 1), 1), core.MAX_PAGE)
    except (TypeError, ValueError, OverflowError):  # PH114: JSON 1e999 is inf
        return core.err("size and page must be numbers", 400, "Bad Request")
    total = core.db().execute(sql.replace("SELECT *", "SELECT COUNT(*)", 1), par).fetchone()[0]
    rows = core.db().execute(sql + f" ORDER BY taken {'ASC' if b.get('order') == 'asc' else 'DESC'}, id LIMIT ? OFFSET ?", par + [size, (page - 1) * size]).fetchall()
    ctx = core.dto_ctx()
    out = core._search_page([core.asset_dto(a, ctx=ctx) for a in rows], total)
    out["assets"]["nextPage"] = str(page + 1) if page * size < total else None
    return jsonify(out)
