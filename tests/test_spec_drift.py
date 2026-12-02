# summary: PH132: tools/spec_drift.py reports upstream spec changes in the endpoints we serve, and nothing else.
import copy
import json

from test_spec_pin import ROOT, _fetcher


def _drift():
    import sys
    sys.path.insert(0, str(ROOT / "tools"))
    import spec_drift
    return spec_drift


def test_ph132_reports_only_changes_to_served_operations():
    d = _drift()
    old = json.loads(_fetcher().DEST.read_text())
    routes = d.served([(ROOT / "server.py").read_text()] if (ROOT / "server.py").exists() else [])
    routes |= d.served(p.read_text() for p in ROOT.glob("*/*.py") if p.parent.name not in ("tests", "tools"))
    assert ("get", "/server/ping") in routes and ("get", "/assets/{}") in routes
    assert d.drift(old, old, routes) == []
    new = copy.deepcopy(old)
    del new["paths"]["/server/ping"]
    new["components"]["schemas"]["ServerFeaturesDto"]["properties"]["brandNew"] = {"type": "boolean"}
    new["components"]["schemas"]["ServerFeaturesDto"]["required"].append("brandNew")
    new["paths"]["/not/ours"] = {"get": {}}
    lines = d.drift(old, new, routes)
    assert "GET /server/ping: REMOVED upstream" in lines
    assert any("brandNew: absent -> boolean (required)" in x for x in lines)
    assert all("/not/ours" not in x for x in lines)
