# summary: HTTP routes — /sync/stream: what the Immich phone app uses to build its timeline. Shared state and helpers stay in server.py, reached as core.<name> (PH133).
import hashlib
import json
import time
from flask import Blueprint, Response, jsonify, request, stream_with_context

import server as core

bp = Blueprint("sync", __name__)


@bp.post("/api/sync/stream")
def sync_stream():
    b = request.get_json(silent=True) or {}
    if not isinstance(b.get("types", []), list):  # PH114
        return core.err("types must be a list", 400, "Bad Request")
    types, th = [t for t in b.get("types", []) if isinstance(t, str)], core._tok_hash()
    core.app.logger.warning("sync/stream types=%s reset=%s", types, bool(b.get("reset")))  # what the phone app asks for; warning so gunicorn's default level shows it
    c0 = core.connect()
    try:
        fp, part, derived = core._sync_fp_parts(c0, th)
        unchanged = not b.get("reset") and core._sync_acks.get(th, {}).get("SyncCompleteV1") == f"SyncCompleteV1|{fp}"
        if not unchanged:  # a full send: remember what the phone now has
            core._sync_last[th] = (part, derived, time.time())
            fp = hashlib.sha1((part + derived).encode()).hexdigest()[:20]
    finally:
        c0.close()
    done = f"SyncCompleteV1|{fp}"

    def gen():
        if not unchanged:
            yield json.dumps(dict(type="SyncResetV1", data={}, ack=f"SyncResetV1|{fp}")) + "\n"
            buf = []  # PH126: lines go out in chunks of 500, not one network write per line (30,000 for 10,000 photos)
            for typ, data in core._sync_lines(types, fp):
                buf.append(json.dumps(dict(type=typ, data=data, ack=f"{typ}|{fp}"), separators=(",", ":")))
                if len(buf) >= 500:
                    yield "\n".join(buf) + "\n"
                    buf = []
            if buf:
                yield "\n".join(buf) + "\n"
        yield json.dumps(dict(type="SyncCompleteV1", data={}, ack=done)) + "\n"

    return Response(stream_with_context(gen()), mimetype="application/jsonlines+json")


@bp.post("/api/sync/ack")
def sync_ack():
    acks = (request.get_json(silent=True) or {}).get("acks", [])
    if not isinstance(acks, list):  # PH114
        return core.err("acks must be a list", 400, "Bad Request")
    core.app.logger.warning("sync/ack %s", [a.split("|", 1)[0] for a in acks if isinstance(a, str)])  # which entity types the phone says it stored
    store = core._sync_acks.setdefault(core._tok_hash(), {})
    for a in acks:
        if isinstance(a, str) and "|" in a:
            store[a.split("|", 1)[0]] = a
    return "", 204


@bp.get("/api/sync/ack")
def sync_acks():
    return jsonify([dict(type=k, ack=v) for k, v in core._sync_acks.get(core._tok_hash(), {}).items()])


@bp.delete("/api/sync/ack")
def sync_ack_delete():
    core._sync_acks.pop(core._tok_hash(), None)
    return "", 204
