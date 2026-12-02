# summary: HTTP routes — server / handshake. Shared state and helpers stay in server.py, reached as core.<name> (PH133).
import clip as clipmod
import faces
from flask import Blueprint, jsonify

import server as core

bp = Blueprint("handshake", __name__)


@bp.get("/healthz")
def healthz():
    return "ok"


@bp.get("/.well-known/immich")
def well_known():
    return jsonify(api={"endpoint": "/api"})


@bp.get("/api/server/ping")
def ping():
    return jsonify(res="pong")


@bp.get("/api/server/version")
def version():
    a, b, c = core.IMMICH_VERSION
    return jsonify(major=a, minor=b, patch=c, prerelease=0)


@bp.get("/api/server/about")
def about():
    return jsonify(version="v%d.%d.%d" % core.IMMICH_VERSION, versionUrl="", licensed=False)


@bp.get("/api/server/features")
def features():
    # what the server really does: the phone hides People, context search and place names when these are false
    on = dict(map=True, trash=False, search=True, passwordLogin=True, reverseGeocoding=True,
              smartSearch=clipmod.available() and core.cfg("PHOTOS_CLIP", "1") != "0",
              facialRecognition=faces.available() and core.cfg("PHOTOS_FACES", "1") != "0")
    keys = "configFile duplicateDetection email importFaces oauth oauthAutoLaunch ocr realtimeTranscoding sidecar".split()
    return jsonify({**{k: False for k in keys}, **on})


@bp.get("/api/server/config")
def server_config():
    return jsonify(externalDomain="", isInitialized=core.account_email() is not None, isOnboarded=True, loginPageMessage="",
                   maintenanceMode=False, mapDarkStyleUrl="", mapLightStyleUrl="", minFaces=3,
                   oauthButtonText="", publicUsers=False, trashDays=30, userDeleteDelay=7)


@bp.get("/api/server/media-types")
def media_types():
    return jsonify(image=sorted(core.IMAGE_EXT), video=sorted(core.VIDEO_EXT), sidecar=[".xmp"])


@bp.get("/api/server/version-check")
def version_check():
    return jsonify(checkedAt=None, releaseVersion="v%d.%d.%d" % core.IMMICH_VERSION)


@bp.get("/api/public/config")
def public_config():
    return jsonify(oauth=dict(enabled=False, buttonText="", autoLaunch=False), passwordLogin=dict(enabled=True),
                   server=dict(loginPageMessage="", publicUsers=False, externalDomain=""), theme=dict(customCss=""))


@bp.get("/api/users/me")
def me():
    return jsonify(core._user())


@bp.get("/api/users")
def users():
    return jsonify([core._user()])
