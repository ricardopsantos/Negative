# summary: HTTP routes — sign in on another device by scanning a QR code: one-time, 5 minutes. Shared state and helpers stay in server.py, reached as core.<name> (PH133).
import hashlib
import secrets
import time
from flask import Blueprint, jsonify, request

import server as core

bp = Blueprint("qr", __name__)


@bp.post("/ui/qr")
def ui_qr():
    import segno
    b = request.get_json(silent=True) or {}
    origin = str(b.get("origin", "")).rstrip("/")
    if origin.split("://", 1)[-1] != request.host:  # the QR may only point back at this server
        return core.err("Bad origin", 400, "Bad Request")
    now = time.time()
    for k in [k for k, t in core._qr_codes.items() if t < now]:
        del core._qr_codes[k]
    code = secrets.token_urlsafe(24)
    core._qr_codes[hashlib.sha256(code.encode()).hexdigest()] = now + core.QR_SECS
    url = f"{origin}/#/qr/{code}"
    return jsonify(url=url, server=origin, expiresIn=core.QR_SECS, svg=segno.make(url, error="m").svg_inline(scale=6, border=2, dark="#000", light="#fff"))


@bp.post("/api/auth/qr-login")
def qr_login():
    ip, now = core.client_ip(), time.time()
    if not core._limited(core._fails, ip, now):
        return core.err("Too many failed logins", 429, "Too Many Requests")
    h = hashlib.sha256(str((request.get_json(silent=True) or {}).get("code", "")).encode()).hexdigest()
    if core._qr_codes.pop(h, 0) < now:  # unknown, used or expired: a code works once
        core.authlog("qr")
        return core.err("This QR code is no longer valid", 401, "Unauthorized")
    core._release(core._fails, ip, now)
    return core.login_response(core.new_token())
