# summary: HTTP routes — auth (HouseAuthPattern: last-hop client IP, fail closed). Shared state and helpers stay in server.py, reached as core.<name> (PH133).
import hashlib
import secrets
import time
from flask import Blueprint, jsonify, request

import server as core

bp = Blueprint("auth", __name__)


@bp.post("/api/auth/admin-sign-up")
def sign_up():
    """First run only: create the one user. Once an account exists (or PHOTOS_PASSWORD is set) this is refused."""
    if core.cfg("PHOTOS_PASSWORD"):
        return core.err("The user is configured by the server", 400, "Bad Request")
    b = request.get_json(silent=True) or {}
    mail, pw = str(b.get("email", "")).strip(), str(b.get("password", ""))
    if "@" not in mail or len(mail) > 200:
        return core.err("Enter a valid email", 400, "Bad Request")
    if len(pw) < 8:
        return core.err("Password must be at least 8 characters", 400, "Bad Request")
    pin = str(b.get("pinCode") or "")
    if pin and not core.valid_pin(pin):
        return core.err("The PIN must be 4 to 12 digits", 400, "Bad Request")
    salt = secrets.token_bytes(16)
    cur = core.db().execute("INSERT INTO account SELECT 1,?,?,? WHERE NOT EXISTS(SELECT 1 FROM account)",
                       (mail, salt, core._scrypt(pw, salt)))  # atomic: two racing sign-ups cannot both win
    core.db().commit()
    if cur.rowcount != 1:
        return core.err("A user already exists", 400, "Bad Request")
    if pin:
        core.set_pin(pin)
    return jsonify(id=core.user_id(), email=mail, name=core.user_name(), isAdmin=True), 201


@bp.post("/api/auth/login")
def login():
    if core.account_email() is None:
        return core.err("No user exists yet: create one first", 503, "Service Unavailable")  # fail closed
    ip, now = core.client_ip(), time.time()
    if not core._limited(core._fails, ip, now):
        return core.err("Too many failed logins", 429, "Too Many Requests")
    b = request.get_json(silent=True) or {}
    if not core.check_password(str(b.get("email", "")), str(b.get("password", ""))):
        core.authlog("login")
        return core.err("Incorrect email or password", 401, "Unauthorized")
    core._release(core._fails, ip, now)
    return core.login_response(core.new_token())


@bp.post("/api/auth/logout")
def logout():
    t = core._token_from_request()
    core._unlocked.pop(core._tok_hash(), None)
    core.db().execute("DELETE FROM tokens WHERE hash=?", (hashlib.sha256(t.encode()).hexdigest(),))
    core.db().execute("DELETE FROM sessions WHERE hash=?", (hashlib.sha256(t.encode()).hexdigest(),))
    core.db().commit()
    resp = jsonify(successful=True, redirectUri="/auth/login")
    resp.delete_cookie(core.COOKIE)
    resp.delete_cookie("immich_access_token")
    return resp


@bp.post("/api/auth/validateToken")
def validate():
    return jsonify(authStatus=True)
