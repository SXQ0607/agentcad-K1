"""draft domain: 2D drawings.

Layers, lines, circles, arcs, text and linear dimensions, exported as DXF R12
plus an SVG preview. Bounds are computed instead of being typed in, so nothing
falls outside the drawing frame.
"""

from __future__ import annotations

import math
import os

from ..build_util import register_file, safe_name
from ..exporters.dxf import write_dxf
from ..exporters.svg import SvgCanvas
from ..exporters.tables import write_json

DEFAULT_LAYER = {"id": "0", "name": "0", "color": "white"}
LAYER_COLORS = {
    "white": "#1b1b1b", "black": "#1b1b1b", "red": "#d81b1b", "yellow": "#c9a300",
    "green": "#1c9b3a", "cyan": "#008b8b", "blue": "#0b4fd8", "magenta": "#b31fb0",
    "gray": "#777777", "lightgray": "#b0b0b0",
}


def _layer_map(doc):
    layers = {}
    for layer in doc.layers:
        lid = layer.get("id")
        layers[lid] = {
            "id": lid,
            "name": layer.get("name") or lid,
            "color": layer.get("color", "white"),
        }
    if not layers:
        layers["0"] = dict(DEFAULT_LAYER)
    return layers


def _pt(report, obj, key, oid, required=True):
    val = obj.get(key)
    if val is None:
        if required:
            report.error("OBJ.FIELD_MISSING", "%s needs %s" % (oid, key), obj=oid, field=key)
        return None
    if not isinstance(val, (list, tuple)) or len(val) != 2:
        report.error("OBJ.FIELD_TYPE", "%s.%s must be [x, y]" % (oid, key), obj=oid, field=key)
        return None
    return [float(val[0]), float(val[1])]


def _num(report, obj, key, oid, default=None, required=False):
    val = obj.get(key, default)
    if val is None:
        if required:
            report.error("OBJ.FIELD_MISSING", "%s needs %s" % (oid, key), obj=oid, field=key)
        return None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        report.error("OBJ.FIELD_TYPE", "%s.%s must be a number" % (oid, key), obj=oid, field=key)
        return None
    return float(val)


def validate(doc):
    rep = doc.report
    layers = _layer_map(doc)
    for obj in doc.objects:
        oid = obj.get("id")
        t = obj.get("type")
        layer = obj.get("layer")
        if layer and layer not in layers:
            rep.error("DRAFT.LAYER_UNKNOWN",
                      "%s references undeclared layer %r" % (oid, layer),
                      obj=oid, field="layer",
                      hint="declare layers in the document: {\"layers\": [{\"id\": \"outline\"}]}")
        if t == "line":
            a, b = _pt(rep, obj, "a", oid), _pt(rep, obj, "b", oid)
            if a and b and abs(a[0] - b[0]) < 1e-9 and abs(a[1] - b[1]) < 1e-9:
                rep.error("DRAFT.GEOM_DEGENERATE", "%s is a zero-length line" % oid, obj=oid)
        elif t == "polyline":
            pts = obj.get("points")
            if not isinstance(pts, list) or len(pts) < 2:
                rep.error("OBJ.FIELD_TYPE", "%s.points needs at least 2 points" % oid,
                          obj=oid, field="points")
        elif t == "circle":
            _pt(rep, obj, "c", oid)
            r = _num(rep, obj, "r", oid, required=True)
            if r is not None and r <= 0:
                rep.error("DRAFT.GEOM_DEGENERATE", "%s.r must be positive" % oid, obj=oid, field="r")
        elif t == "arc":
            _pt(rep, obj, "c", oid)
            r = _num(rep, obj, "r", oid, required=True)
            _num(rep, obj, "start", oid, default=0.0)
            _num(rep, obj, "end", oid, default=360.0)
            if r is not None and r <= 0:
                rep.error("DRAFT.GEOM_DEGENERATE", "%s.r must be positive" % oid, obj=oid, field="r")
        elif t == "text":
            _pt(rep, obj, "at", oid)
            if not str(obj.get("text", "")).strip():
                rep.error("DRAFT.TEXT_EMPTY", "%s.text must not be empty" % oid, obj=oid, field="text")
        elif t == "dim":
            _pt(rep, obj, "a", oid)
            _pt(rep, obj, "b", oid)
    return rep


def entities(doc):
    """Flatten objects into DXF entities plus extents."""
    ents = []
    xs, ys = [], []

    def note_point(pt):
        xs.append(pt[0])
        ys.append(pt[1])

    for obj in doc.objects:
        t = obj.get("type")
        layer = obj.get("layer") or "0"
        if t == "line":
            a, b = obj["a"], obj["b"]
            ents.append({"type": "LINE", "layer": layer, "a": a, "b": b})
            note_point(a); note_point(b)
        elif t == "polyline":
            pts = obj["points"]
            ents.append({"type": "POLYLINE", "layer": layer, "points": pts,
                         "closed": bool(obj.get("closed"))})
            for pt in pts:
                note_point(pt)
        elif t == "circle":
            c, r = obj["c"], float(obj["r"])
            ents.append({"type": "CIRCLE", "layer": layer, "c": c, "r": r})
            for dx, dy in ((-r, -r), (r, r)):
                note_point((c[0] + dx, c[1] + dy))
        elif t == "arc":
            c, r = obj["c"], float(obj["r"])
            s, e = float(obj.get("start", 0.0)), float(obj.get("end", 360.0))
            ents.append({"type": "ARC", "layer": layer, "c": c, "r": r, "start": s, "end": e})
            for ang in (s, e, (s + e) / 2.0):
                rad = math.radians(ang)
                note_point((c[0] + r * math.cos(rad), c[1] + r * math.sin(rad)))
        elif t == "text":
            at = obj["at"]
            h = float(obj.get("height", 2.5))
            ents.append({"type": "TEXT", "layer": layer, "at": at, "text": obj["text"],
                         "height": h, "rotation": obj.get("rotation", 0.0)})
            note_point(at)
            note_point((at[0] + max(1.0, len(str(obj["text"])) * h * 0.65), at[1] + h))
        elif t == "dim":
            a, b = obj["a"], obj["b"]
            off = float(obj.get("offset", 10.0))
            horizontal = abs(b[0] - a[0]) >= abs(b[1] - a[1])
            if horizontal:
                y = a[1] + off
                p1, p2 = (a[0], y), (b[0], y)
                ents.append({"type": "LINE", "layer": layer, "a": a, "b": p1})
                ents.append({"type": "LINE", "layer": layer, "a": b, "b": p2})
            else:
                x = a[0] + off
                p1, p2 = (x, a[1]), (x, b[1])
                ents.append({"type": "LINE", "layer": layer, "a": a, "b": p1})
                ents.append({"type": "LINE", "layer": layer, "a": b, "b": p2})
            ents.append({"type": "LINE", "layer": layer, "a": p1, "b": p2})
            for tick in (p1, p2):
                ents.append({"type": "LINE", "layer": layer,
                             "a": (tick[0] - 1.0, tick[1] - 1.0),
                             "b": (tick[0] + 1.0, tick[1] + 1.0)})
            span = math.hypot(b[0] - a[0], b[1] - a[1])
            label = obj.get("text") or ("%.1f" % span)
            mid = ((p1[0] + p2[0]) / 2.0, (p1[1] + p2[1]) / 2.0 + 1.5)
            ents.append({"type": "TEXT", "layer": layer, "at": mid, "text": label,
                         "height": 3.0, "rotation": 0.0})
            for pt in (p1, p2, mid):
                note_point(pt)

    if not xs:
        return ents, (0.0, 0.0, 100.0, 60.0)
    return ents, (min(xs), min(ys), max(xs), max(ys))


def build(doc, out_dir, formats=("dxf", "svg", "bounds")):
    rep = validate(doc)
    if not rep.ok:
        return rep
    os.makedirs(out_dir, exist_ok=True)
    ents, extents = entities(doc)
    layers = _layer_map(doc)
    xmin, ymin, xmax, ymax = extents
    pad = max(5.0, 0.05 * max(xmax - xmin, ymax - ymin))
    extents = (xmin - pad, ymin - pad, xmax + pad, ymax + pad)

    if "dxf" in formats:
        path = os.path.join(out_dir, safe_name(doc.name) + ".dxf")
        write_dxf(path, ents, list(layers.values()), extents)
        register_file(rep, path, out_dir, "dxf")

    if "svg" in formats:
        canvas = SvgCanvas(extents[0], extents[1], extents[2], extents[3],
                           margin=8.0, scale=4.0, background="#ffffff")
        for ent in ents:
            color = LAYER_COLORS.get(layers.get(ent["layer"], DEFAULT_LAYER)["color"], "#1b1b1b")
            kind = ent["type"]
            if kind == "LINE":
                canvas.line(ent["a"], ent["b"], color=color, width=0.4)
            elif kind == "POLYLINE":
                canvas.polyline(ent["points"], color=color, width=0.4, closed=ent.get("closed", False))
            elif kind == "CIRCLE":
                canvas.circle(ent["c"], ent["r"], color=color, width=0.4)
            elif kind == "ARC":
                canvas.arc(ent["c"], ent["r"], ent["start"], ent["end"], color=color, width=0.4)
            elif kind == "TEXT":
                canvas.text(ent["at"], ent["text"], height=ent.get("height", 2.5),
                            color=color, rotation=ent.get("rotation", 0.0))
        path = os.path.join(out_dir, safe_name(doc.name) + "_preview.svg")
        canvas.save(path)
        register_file(rep, path, out_dir, "svg")

    if "bounds" in formats:
        path = os.path.join(out_dir, "bounds.json")
        write_json(path, {
            "name": doc.name,
            "units": doc.units,
            "extents": {"min": [round(extents[0], 3), round(extents[1], 3)],
                        "max": [round(extents[2], 3), round(extents[3], 3)]},
            "size": [round(extents[2] - extents[0], 3), round(extents[3] - extents[1], 3)],
            "entities": len(ents),
            "layers": sorted(layers),
        })
        register_file(rep, path, out_dir, "json")

    rep.stats.update({
        "kind": "draft",
        "name": doc.name,
        "units": doc.units,
        "entities": len(ents),
        "layers": sorted(layers),
        "extents": [[round(extents[0], 3), round(extents[1], 3)],
                    [round(extents[2], 3), round(extents[3], 3)]],
    })
    return rep
