# summary: HTTP routes — PIN for the Hidden album (Immich's /auth/pin-code + /auth/session/lock|unlock shapes). Shared state and helpers stay in server.py, reached as core.<name> (PH133).
import time
from flask import Blueprint, jsonify, request

import server as core

bp = Blueprint("pin", __name__)


@bp.post("/api/auth/session/unlock")
def session_unlock():
    b = request.get_json(silent=True) or {}
    if "password" not in b and not core.has_pin():  # nothing to guess: say what to do, and spend no attempt
        return core.err("No PIN is set yet: set one first", 400, "Bad Request")
    if not core._proven(b):
        return core.err("Wrong PIN code", 400, "Bad Request")
    core._unlocked[core._tok_hash()] = time.time() + core.UNLOCK_SECS
    return "", 204


@bp.post("/api/auth/session/lock")
def session_lock():
    core._unlocked.pop(core._tok_hash(), None)
    return "", 204


@bp.post("/api/auth/pin-code")
def pin_setup():
    pin = (request.get_json(silent=True) or {}).get("pinCode")
    if core.has_pin():
        return core.err("A PIN is already set", 400, "Bad Request")
    if not core.valid_pin(pin):
        return core.err("The PIN must be 4 to 12 digits", 400, "Bad Request")
    core.set_pin(pin)
    return "", 204


@bp.put("/api/auth/pin-code")
def pin_change():
    b = request.get_json(silent=True) or {}
    if not core.valid_pin(b.get("newPinCode")):
        return core.err("The new PIN must be 4 to 12 digits", 400, "Bad Request")
    if not core._proven(b):
        return core.err("Wrong PIN or password", 400, "Bad Request")
    core.set_pin(b["newPinCode"])
    return "", 204


@bp.delete("/api/auth/pin-code")
def pin_reset():
    """Removes the PIN: the private albums stay shut until a new one is set."""
    if not core._proven(request.get_json(silent=True) or {}):
        return core.err("Wrong PIN or password", 400, "Bad Request")
    core.db().execute("DELETE FROM settings WHERE k='pin'")
    core.db().commit()
    core._lock_others()
    return "", 204


@bp.get("/api/auth/status")
def auth_status():
    el = core.unlocked(slide=False)
    left = max(0, int(core._unlocked.get(core._tok_hash(), 0) - time.time())) if el else 0
    return jsonify(password=True, pinCode=core.has_pin(), isElevated=el,
                   secondsLeft=left)  # PH78: the header's lock indicator shows the minutes left


@bp.post("/ui/hide")
def ui_hide():
    b = request.get_json(silent=True) or {}
    if not isinstance(b.get("hidden", False), bool):  # PH126: "false" as text hid the photo
        return core.err("hidden must be true or false", 400, "Bad Request")
    core.set_hidden(core._asset(b.get("id", "")), bool(b.get("hidden")))  # un-hiding needs the album unlocked (see _asset)
    return jsonify(ok=True)
