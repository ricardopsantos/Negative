"""PH127: big months come in parts; the timeline rail jumps to the month under the pointer."""
from pathlib import Path

import pytest

APP = (Path(__file__).parent.parent / "app.js").read_text()


@pytest.fixture
def lib_on(client, auth, lib):
    client.post("/ui/folders", json={"path": str(lib)}, headers=auth).get_data()


def test_ph127_a_big_month_comes_in_parts(client, auth, lib_on, monkeypatch):
    import server
    monkeypatch.setattr(server, "PAGE", 2)
    q = "sort=added&order=desc"
    whole = client.get(f"/api/timeline/buckets?{q}", headers=auth).get_json()
    assert len(whole) == 1 and whole[0]["count"] == 3          # without split=1: unchanged (Immich clients)
    parts = client.get(f"/api/timeline/buckets?{q}&split=1", headers=auth).get_json()
    tb = whole[0]["timeBucket"]
    assert [p["timeBucket"] for p in parts] == [tb + "#0", tb + "#1"] and [p["count"] for p in parts] == [2, 1]
    ids = []
    for p in parts:
        r = client.get("/api/timeline/bucket", query_string={"timeBucket": p["timeBucket"], "sort": "added", "order": "desc"}, headers=auth)
        ids += r.get_json()["id"]
    assert len(ids) == len(set(ids)) == 3
    bad = client.get("/api/timeline/bucket", query_string={"timeBucket": tb + "#x", "sort": "added"}, headers=auth)
    assert bad.status_code == 400


def test_ph127_web_app_asks_for_parts_and_rail_picks_the_entry_under_the_pointer():
    assert "&split=1" in APP
    assert "Math.floor(f * as.length)" not in APP
    assert "if (pageNo) return; a.textContent" in APP


def test_ph128_an_open_photo_has_a_link():
    assert 'const splitHash = ()' in APP and '"?p=" + encodeURIComponent(id)' in APP
    assert "photoHash(p.id);" in APP                     # opening a photo puts it in the address
    assert 'addEventListener("close", () => { photoHash("");' in APP
    assert "async function openById(id)" in APP and "render().then(() => pid && openById(pid))" in APP
    assert '{l: "Copy link to this photo", run: copyLink' in APP


def test_ph128_a_link_resolves_to_its_asset(client, auth, lib_on):
    b = client.get("/api/timeline/buckets", headers=auth).get_json()
    pid = client.get(f"/api/timeline/bucket?timeBucket={b[0]['timeBucket']}", headers=auth).get_json()["id"][0]
    a = client.get(f"/api/assets/{pid}", headers=auth).get_json()
    assert a["fileCreatedAt"][:7] == b[0]["timeBucket"][:7]   # openById looks in that month first


def test_ph128_viewer_bar_has_a_link_button():
    html = (Path(__file__).parent.parent / "index.html").read_text()
    assert 'id="vlink"' in html and '$("vlink").onclick = copyLink' in APP


def test_ph129_timeline_cache_and_blur_in_chunks():
    assert "const tlCache = new Map()" in APP and "TL_TTL" in APP
    assert 'if (!tl && opt.method && opt.method !== "GET") tlClear();' in APP   # any write empties it
    assert "scanTimer = null; tlClear();" in APP                                # a finished scan too
    assert "function blurLater(box, m)" in APP and "requestIdleCallback" in APP
    assert "const u = thumbHashURL(m.th[k]); if (!u) return;" not in APP        # no 500 decodes in one go


def test_ph130_viewer_shows_the_whole_file_name_on_its_own_line():
    html = (Path(__file__).parent.parent / "index.html").read_text()
    assert "#viewer .vtop .name{order:99;flex:0 0 100%" in html and "overflow-wrap:anywhere" in html
    assert "text-overflow:ellipsis;white-space:nowrap}" not in html.split("#viewer .vtop .name{", 1)[1][:120]
    assert "inset:var(--vtop-h,52px)" in html and '"--vtop-h"' in APP
    assert "#viewer .vtop{flex-wrap:nowrap}" not in html
