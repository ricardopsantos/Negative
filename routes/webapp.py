# summary: HTTP routes — the web app. Shared state and helpers stay in server.py, reached as core.<name> (PH133).
import json
from pathlib import Path
from flask import Blueprint, Response, abort, send_file

import server as core

bp = Blueprint("webapp", __name__)


@bp.get("/")
@bp.get("/photos")
def index():
    return send_file(Path(core.__file__).with_name("index.html"), mimetype="text/html", max_age=0)


@bp.get("/app.js")
def app_js():
    return send_file(Path(core.__file__).with_name("app.js"), mimetype="text/javascript", max_age=0)


@bp.get("/manifest.webmanifest")
def manifest():
    """PH87: installable app; Android's share sheet lists Photos and posts the files to /ui/share."""
    m = dict(name="Negative", short_name="Negative", start_url="/#/all", scope="/", display="standalone",
             background_color="#edeef0", theme_color="#2c68a6",
             icons=[dict(src="/icon-192.png", sizes="192x192", type="image/png"), dict(src="/icon-512.png", sizes="512x512", type="image/png")],
             share_target=dict(action="/ui/share", method="POST", enctype="multipart/form-data",
                               params=dict(files=[dict(name="photos", accept=["image/*", "video/*", ".heic", ".heif"])])))
    return Response(json.dumps(m), mimetype="application/manifest+json")


@bp.get("/sw.js")
def service_worker():
    return send_file(Path(core.__file__).with_name("sw.js"), mimetype="text/javascript", max_age=0)


@bp.get("/icon-<int:n>.png")
def app_icon(n):
    if n not in (192, 512):
        abort(404)
    return send_file(Path(core.__file__).with_name(f"icon-{n}.png"), mimetype="image/png", max_age=86400)


@bp.get("/vendor/<name>")
def vendor(name):
    """PH77: the map's libraries and world outline, served from here (nothing is fetched from the internet)."""
    if name not in core.VENDOR:
        abort(404)
    return send_file(Path(core.__file__).with_name("vendor") / name, mimetype=core.VENDOR[name], max_age=86400)


@bp.get("/favicon.png")
@bp.get("/favicon.ico")
def favicon():
    return send_file(Path(core.__file__).with_name("favicon.png"), mimetype="image/png", max_age=86400)
