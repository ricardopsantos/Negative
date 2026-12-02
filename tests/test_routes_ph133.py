# summary: PH133 - the routes live in routes/ (one blueprint per area), all registered, and the image ships them.
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_ph133_every_blueprint_is_registered_and_shipped(client):
    import server
    from routes import BLUEPRINTS
    names = {f.stem for f in (ROOT / "routes").glob("*.py")} - {"__init__"}
    assert {b.name for b in BLUEPRINTS} == names
    assert names <= set(server.app.blueprints)
    assert "COPY routes/ routes/" in (ROOT / "Dockerfile").read_text()


def test_ph133_server_py_keeps_only_the_few_routes_others_call():
    left = [line for line in (ROOT / "server.py").read_text().splitlines()
            if line.startswith(("@app.route(", "@app.get(", "@app.post(", "@app.put(", "@app.delete(", "@app.patch("))]
    assert len(left) <= 6, left
