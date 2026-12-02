#!/usr/bin/env python3
# summary: Run by hand before bumping the Immich version: lists what a newer upstream OpenAPI spec changes in the endpoints this server answers.
"""Compare a newer Immich spec with the pinned one, only for the (method, path) pairs this server has routes for.

Usage: python3 tools/spec_drift.py <version, e.g. v3.4.0 | URL | file.json>
Exit 0 = nothing we serve changed, 1 = changes listed, 2 = bad input. Downloads nothing else and writes nothing."""
import json
import re
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_immich_spec import DEST, URL  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
METHODS = ("get", "post", "put", "patch", "delete")


def shape(path):
    """/assets/{id} and /assets/<path:id> are the same route."""
    return re.sub(r"\{[^}]*\}|<[^>]*>", "{}", path)


def served(sources):
    """The (method, path) pairs under /api that the Flask decorators in these sources declare."""
    out = set()
    for text in sources:
        for m, path in re.findall(r"@\w+\.(get|post|put|patch|delete)\(\s*[\"']/api(/[^\"']*)", text):
            out.add((m, shape(path)))
        for path, methods in re.findall(r"@\w+\.route\(\s*[\"']/api(/[^\"']*)[\"'][^)]*?methods\s*=\s*[\[(]([^\])]*)", text):
            out.update((m.lower(), shape(path)) for m in re.findall(r"[A-Za-z]+", methods))
    return out


def operations(spec):
    out = {}
    for path, item in spec["paths"].items():
        for m in METHODS:
            if m in item:
                out[(m, shape(path))] = (path, item[m])
    return out


def flatten(spec, node, prefix="", seen=()):
    """A schema as {field path: (type, required)}, following $ref."""
    if "$ref" in node:
        name = node["$ref"].rsplit("/", 1)[-1]
        return {} if name in seen else flatten(spec, spec["components"]["schemas"][name], prefix, (*seen, name))
    out = {}
    for key in ("allOf", "anyOf", "oneOf"):
        for part in node.get(key, []):
            out.update(flatten(spec, part, prefix, seen))
    if node.get("type") == "array":
        out.update(flatten(spec, node.get("items", {}), prefix + "[]", seen))
    for name, sub in node.get("properties", {}).items():
        field = f"{prefix}.{name}" if prefix else name
        kind = sub.get("type") or sub.get("$ref", "").rsplit("/", 1)[-1] or "object"
        if sub.get("enum"):
            kind += " " + "|".join(map(str, sub["enum"]))
        out[field] = (kind, name in node.get("required", []))
        out.update(flatten(spec, sub, field, seen))
    return out


def contract(spec, op):
    """What a client sends and expects for one operation, as {label: (type, required)}."""
    out = {"deprecated": (str(bool(op.get("deprecated"))), False)}
    for p in op.get("parameters", []):
        out[f"param {p['in']} {p['name']}"] = (p.get("schema", {}).get("type", "?"), bool(p.get("required")))
    bodies = [("request", op.get("requestBody", {}))]
    bodies += [(f"response {code}", r) for code, r in op.get("responses", {}).items() if code.startswith("2")]
    for label, body in bodies:
        out[label] = ("present" if body else "absent", False)
        for media in body.get("content", {}).values():
            schema = media.get("schema", {})
            out[f"{label} body"] = (schema.get("type") or schema.get("$ref", "").rsplit("/", 1)[-1], False)
            out.update({f"{label} {k}": v for k, v in flatten(spec, schema).items()})
    return out


def drift(old, new, routes):
    """One line per change in an operation we serve."""
    a, b = operations(old), operations(new)
    lines = []
    for key in sorted(routes & set(a), key=lambda k: (k[1], k[0])):
        path, op = a[key]
        name = f"{key[0].upper()} {path}"
        if key not in b:
            lines.append(f"{name}: REMOVED upstream")
            continue
        before, after = contract(old, op), contract(new, b[key][1])
        for field in sorted(set(before) | set(after)):
            x, y = before.get(field), after.get(field)
            if x != y:
                show = lambda v: "absent" if v is None else v[0] + (" (required)" if v[1] else "")
                lines.append(f"{name}: {field}: {show(x)} -> {show(y)}")
    return lines


def load(arg):
    if re.fullmatch(r"v\d+\.\d+\.\d+\S*", arg):
        arg = re.sub(r"/v\d+\.\d+\.\d+/", f"/{arg}/", URL)
    if arg.startswith("https://"):
        return json.loads(urllib.request.urlopen(arg, timeout=60).read())
    return json.loads(Path(arg).read_text())


def main(argv):
    if len(argv) != 1:
        print(__doc__)
        return 2
    try:
        old, new = json.loads(DEST.read_text()), load(argv[0])
    except (OSError, ValueError) as e:
        print(f"cannot read a spec: {e} (the pinned one comes from tools/fetch_immich_spec.py)")
        return 2
    routes = served(p.read_text() for p in ROOT.glob("**/*.py") if not {"tests", "tools", ".venv", "vendor"} & set(p.relative_to(ROOT).parts))
    known = routes & set(operations(old))
    lines = drift(old, new, routes)
    print(f"{old['info']['version']} -> {new['info']['version']}: {len(known)} served operations checked, {len(lines)} changes")
    print("\n".join(lines))
    return 1 if lines else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
