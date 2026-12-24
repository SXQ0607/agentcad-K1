"""Import a DXF into an agentcad draft document.

Supports the R12 subset an agent actually meets in the wild: LINE, CIRCLE, ARC,
TEXT, POLYLINE/VERTEX and LWPOLYLINE. The point is not perfect fidelity - it is
being able to take a drawing someone else made and edit it as JSON instead of
redrawing it by hand.
"""

from __future__ import annotations

import os

from .diagnostics import Report
from .exporters.tables import write_json

SUPPORTED = {"LINE", "CIRCLE", "ARC", "TEXT", "POLYLINE", "LWPOLYLINE"}


def read_pairs(path):
    with open(path, "r", encoding="ascii", errors="replace") as fh:
        lines = [ln.strip() for ln in fh]
    pairs = []
    i = 0
    while i + 1 < len(lines):
        if lines[i] == "":
            i += 1
            continue
        try:
            code = int(lines[i])
        except ValueError:
            i += 1
            continue
        pairs.append((code, lines[i + 1]))
        i += 2
    return pairs


def split_entities(pairs):
    """Return [(type, {code: [values]})] for the ENTITIES section."""
    blocks = []
    in_entities = False
    cur = None
    for idx, (code, val) in enumerate(pairs):
        if code == 0:
            if cur is not None:
                blocks.append(cur)
                cur = None
            if val == "SECTION":
                nxt = pairs[idx + 1] if idx + 1 < len(pairs) else (0, "")
                in_entities = (nxt[0] == 2 and nxt[1].upper() == "ENTITIES")
                continue
            if val == "ENDSEC":
                in_entities = False
                continue
            if in_entities:
                cur = (val, {})
            continue
        if in_entities and cur is not None:
            cur[1].setdefault(code, []).append(val)
    if cur is not None:
        blocks.append(cur)
    return blocks


def _first(data, code, default=None):
    vals = data.get(code)
    if not vals:
        return default
    return vals[0]


def _f(data, code, default=0.0):
    raw = _first(data, code)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def to_document(blocks, name, report):
    objects = []
    layers = []
    seen = set()
    poly = None

    def layer_of(data):
        name_ = _first(data, 8) or "0"
        if name_ not in seen:
            seen.add(name_)
            layers.append({"id": name_, "name": name_})
        return name_

    for kind, data in blocks:
        if kind == "VERTEX":
            if poly is not None:
                poly["points"].append([_f(data, 10), _f(data, 20)])
            continue
        if poly is not None:
            objects.append(poly)
            poly = None
        if kind == "SEQEND":
            continue

        oid = "e%04d" % (len(objects) + 1)
        if kind == "LINE":
            objects.append({"id": oid, "type": "line", "layer": layer_of(data),
                            "a": [_f(data, 10), _f(data, 20)],
                            "b": [_f(data, 11), _f(data, 21)]})
        elif kind == "CIRCLE":
            objects.append({"id": oid, "type": "circle", "layer": layer_of(data),
                            "c": [_f(data, 10), _f(data, 20)], "r": _f(data, 40)})
        elif kind == "ARC":
            objects.append({"id": oid, "type": "arc", "layer": layer_of(data),
                            "c": [_f(data, 10), _f(data, 20)], "r": _f(data, 40),
                            "start": _f(data, 50), "end": _f(data, 51)})
        elif kind == "TEXT":
            objects.append({"id": oid, "type": "text", "layer": layer_of(data),
                            "at": [_f(data, 10), _f(data, 20)],
                            "text": _first(data, 1, ""), "height": _f(data, 40, 2.5),
                            "rotation": _f(data, 50)})
        elif kind == "POLYLINE":
            flags = int(float(_first(data, 70, "0") or 0))
            poly = {"id": oid, "type": "polyline", "layer": layer_of(data),
                    "points": [], "closed": bool(flags & 1)}
        elif kind == "LWPOLYLINE":
            xs = [float(v) for v in data.get(10, [])]
            ys = [float(v) for v in data.get(20, [])]
            pts = [[xs[i], ys[i]] for i in range(min(len(xs), len(ys)))]
            flags = int(float(_first(data, 70, "0") or 0))
            objects.append({"id": oid, "type": "polyline", "layer": layer_of(data),
                            "points": pts, "closed": bool(flags & 1)})
        else:
            report.warn("IMPORT.UNSUPPORTED", "skipped %s entity" % kind,
                        data={"entity": kind})

    if poly is not None:
        objects.append(poly)

    if not layers:
        layers = [{"id": "0", "name": "0"}]
    return {
        "schema": "agentcad/1",
        "kind": "draft",
        "name": name,
        "units": "mm",
        "meta": {"imported_from": name + ".dxf", "entities": len(objects)},
        "layers": layers,
        "objects": objects,
    }


def run(dxf_path, out_json):
    rep = Report()
    try:
        pairs = read_pairs(dxf_path)
    except OSError as exc:
        rep.error("IO.NOT_FOUND", "cannot read DXF: %s" % exc)
        return rep, None
    blocks = split_entities(pairs)
    if not blocks:
        rep.error("IMPORT.EMPTY", "no entities found in %s" % os.path.basename(dxf_path))
        return rep, None
    stem = os.path.splitext(os.path.basename(dxf_path))[0]
    doc = to_document(blocks, stem, rep)
    if not doc["objects"]:
        rep.error("IMPORT.EMPTY", "every entity in the file was unsupported")
        return rep, None
    write_json(out_json, doc)
    rep.add_file(os.path.basename(out_json), "json", os.path.getsize(out_json))
    rep.stats.update({"kind": "import-dxf", "name": stem,
                      "entities": len(doc["objects"]), "layers": len(doc["layers"])})
    return rep, doc
