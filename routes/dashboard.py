# summary: HTTP routes — PH77 map, PH80 library dashboard. Shared state and helpers stay in server.py, reached as core.<name> (PH133).
import shutil
from pathlib import Path
from flask import Blueprint, jsonify

import server as core

bp = Blueprint("dashboard", __name__)


@bp.get("/ui/map")
def ui_map():
    """Every photo with GPS as compact columns (id, lat, lon), the same set the timeline shows (never hidden or upload
    album photos). The page clusters them; nothing leaves the tailnet (no tile server: a bundled world outline)."""
    rows = core.db().execute(f"SELECT g.asset_id id, g.lat, g.lon, substr(a.taken, 1, 10) day FROM geo g JOIN assets a ON a.id = g.asset_id "
                        f"WHERE g.lat IS NOT NULL AND {core.NOT_LIVE_VIDEO}").fetchall()  # PH125: one scan, not a join plus an IN
    # PH120: each pin's day, so the page can show only a date range
    return jsonify(id=[r["id"] for r in rows], lat=[round(r["lat"], 5) for r in rows], lon=[round(r["lon"], 5) for r in rows],
                   day=[r["day"] or "" for r in rows])


@bp.get("/ui/stats")
def ui_stats():
    """One page of numbers: per album, formats, oldest/newest, background workers, last scan, disk free."""
    d, up = core.db(), core.upload_dir()
    albums_ = []
    for f in core.ordered_folders():
        cond, par = core.under(f["path"])
        r = d.execute(f"SELECT SUM(kind='IMAGE') i, SUM(kind='VIDEO') v, COALESCE(SUM(size),0) b, MIN(taken) a, MAX(taken) z "
                      f"FROM assets WHERE {cond} AND {core._shown(f, up)}", par).fetchone()
        albums_.append(dict(id=f["id"], name=f["name"], photos=r["i"] or 0, videos=r["v"] or 0, bytes=r["b"], first=r["a"], last=r["z"],
                            upload=up is not None and Path(f["path"]) == up))
    tot = d.execute(f"SELECT SUM(kind='IMAGE') i, SUM(kind='VIDEO') v, COALESCE(SUM(size),0) b, MIN(taken) a, MAX(taken) z FROM assets WHERE {core.NOT_LIVE_VIDEO}").fetchone()
    old = d.execute(f"SELECT id, name, taken FROM assets WHERE {core.NOT_LIVE_VIDEO} ORDER BY taken ASC LIMIT 1").fetchone()
    new = d.execute(f"SELECT id, name, taken FROM assets WHERE {core.NOT_LIVE_VIDEO} ORDER BY taken DESC LIMIT 1").fetchone()
    fmts = {}
    for r in d.execute(f"SELECT {core._EXT_SQL} e, COUNT(*) k, COALESCE(SUM(size),0) b FROM assets WHERE {core.NOT_LIVE_VIDEO} GROUP BY e"):
        k = core._EXT_FMT.get("." + (r["e"] or ""), r["e"] or "?")
        x = fmts.setdefault(k, [0, 0])
        x[0] += r["k"]
        x[1] += r["b"]
    imgs = d.execute("SELECT COUNT(*) FROM assets WHERE kind='IMAGE'").fetchone()[0]
    allv = d.execute("SELECT COUNT(*) FROM assets").fetchone()[0]
    src = {r[0] or "?": r[1] for r in d.execute(f"SELECT date_src, COUNT(*) FROM assets WHERE {core.NOT_LIVE_VIDEO} GROUP BY date_src")}
    try:
        du = shutil.disk_usage(str(core.browse_root()))
        disk = dict(free=du.free, total=du.total)
    except Exception:
        disk = None
    pick = lambda r: dict(id=r["id"], name=r["name"], taken=r["taken"]) if r else None
    return jsonify(
        total=dict(photos=tot["i"] or 0, videos=tot["v"] or 0, bytes=tot["b"]), albums=albums_, oldest=pick(old), newest=pick(new),
        formats=sorted([dict(format=k, count=v[0], bytes=v[1]) for k, v in fmts.items()], key=lambda x: -x["count"]),
        dates=src,
        workers=dict(
            thumbnails=dict(done=sum(1 for f in (core.data_dir() / "thumbs").glob("*-250.webp")), of=allv),
            faces=dict(done=d.execute("SELECT COUNT(*) FROM face_done WHERE asset_id IN (SELECT id FROM assets)").fetchone()[0], of=imgs),
            search=dict(done=d.execute("SELECT COUNT(*) FROM clip WHERE asset_id IN (SELECT id FROM assets)").fetchone()[0], of=allv),
            places=dict(done=d.execute("SELECT COUNT(*) FROM geo WHERE asset_id IN (SELECT id FROM assets)").fetchone()[0], of=allv,
                        withGps=d.execute("SELECT COUNT(*) FROM geo WHERE lat IS NOT NULL").fetchone()[0]),
            checksums=dict(done=d.execute("SELECT COUNT(*) FROM assets WHERE sha1 IS NOT NULL").fetchone()[0], of=allv)),
        people=d.execute("SELECT COUNT(*) FROM persons").fetchone()[0], named=d.execute("SELECT COUNT(*) FROM persons WHERE name!=''").fetchone()[0],
        lastScan=core.iso(core._last_scan["at"]) if core._last_scan["at"] else None, watching=core._watch_state(), disk=disk)
