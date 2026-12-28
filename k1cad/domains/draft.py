"""draft domain: 2D drawings.

Layers, lines, circles, arcs, text and linear dimensions, exported as DXF R12
plus an SVG preview. Bounds are computed instead of being typed in, so nothing
falls outside the drawing frame.
"""

from __future__ import annotations

import copy
import math
import os

from ..build_util import register_file, safe_name
from ..exporters.dxf import write_dxf
from ..exporters.svg import SvgCanvas
from ..exporters.tables import write_json
from .draft_extra import frame_entities, hatch_entities, insert_objects, spline_entities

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
            kind = obj.get("kind", "linear")
            if kind not in ("linear", "aligned", "diameter", "radius", "angular"):
                rep.error("OBJ.FIELD_RANGE",
                          "%s.kind must be linear, aligned, diameter, radius or angular" % oid,
                          obj=oid, field="kind")
            elif kind in ("linear", "aligned"):
                _pt(rep, obj, "a", oid)
                _pt(rep, obj, "b", oid)
            elif kind in ("diameter", "radius"):
                target = doc.get(obj.get("target"))
                if target is None:
                    rep.error("OBJ.REF_UNKNOWN",
                              "%s.target must reference a circle" % oid,
                              obj=oid, field="target")
                elif target.get("type") not in ("circle", "arc"):
                    rep.error("OBJ.REF_KIND",
                              "%s.target must be a circle or arc, not %s" % (oid, target.get("type")),
                              obj=oid, field="target")
            else:
                center = obj.get("center")
                if not isinstance(center, (list, tuple)) or len(center) != 2:
                    rep.error("OBJ.FIELD_TYPE", "%s.center must be [x, y]" % oid,
                              obj=oid, field="center")
        elif t == "leader":
            pts = obj.get("points")
            if not isinstance(pts, list) or len(pts) < 2:
                rep.error("OBJ.FIELD_TYPE", "%s.points needs at least 2 points" % oid,
                          obj=oid, field="points")
            if not str(obj.get("text", "")).strip():
                rep.error("DRAFT.TEXT_EMPTY", "%s.text must not be empty" % oid,
                          obj=oid, field="text")
        elif t == "spline":
            pts = obj.get("points")
            if not isinstance(pts, list) or len(pts) < 2:
                rep.error("OBJ.FIELD_TYPE", "%s.points needs at least 2 points" % oid,
                          obj=oid, field="points")
        elif t == "hatch":
            boundary = obj.get("boundary")
            if not isinstance(boundary, list) or len(boundary) < 3:
                rep.error("DRAFT.HATCH_INVALID",
                          "%s.boundary needs a polygon or a list of polygons" % oid,
                          obj=oid, field="boundary")
            spacing = obj.get("spacing", 5.0)
            if isinstance(spacing, bool) or not isinstance(spacing, (int, float)) or spacing <= 0:
                rep.error("DRAFT.HATCH_INVALID", "%s.spacing must be greater than 0" % oid,
                          obj=oid, field="spacing")
        elif t == "insert":
            bid = obj.get("block")
            if not bid or bid not in doc.blocks:
                rep.error("DRAFT.BLOCK_UNKNOWN",
                          "%s.block %r is not defined in document.blocks" % (oid, bid),
                          obj=oid, field="block",
                          hint="known blocks: %s" % ", ".join(sorted(doc.blocks)))
        elif t == "frame":
            if str(obj.get("size", "A4")).upper() not in ("A0", "A1", "A2", "A3", "A4"):
                rep.error("DRAFT.FRAME_INVALID", "%s.size must be A0..A4" % oid,
                          obj=oid, field="size")
        elif t == "pattern":
            mode = obj.get("mode")
            if mode not in ("linear", "circular"):
                rep.error("OBJ.PATTERN_INVALID", "%s.mode must be linear or circular" % oid,
                          obj=oid, field="mode")
            count = obj.get("count")
            if isinstance(count, bool) or not isinstance(count, int) or count < 1:
                rep.error("OBJ.PATTERN_INVALID", "%s.count must be an integer >= 1" % oid,
                          obj=oid, field="count")
            if mode == "linear":
                if obj.get("axis", "x") not in ("x", "y"):
                    rep.error("OBJ.PATTERN_INVALID",
                              "%s.axis must be x or y in a 2D drawing" % oid,
                              obj=oid, field="axis")
            elif mode == "circular":
                center = obj.get("center")
                if not isinstance(center, (list, tuple)) or len(center) != 2:
                    rep.error("OBJ.PATTERN_INVALID", "%s.center must be [x, y]" % oid,
                              obj=oid, field="center")
            target = doc.get(obj.get("target"))
            if target is None:
                rep.error("OBJ.REF_UNKNOWN", "%s.target does not exist" % oid,
                          obj=oid, field="target")
            elif target.get("type") == "pattern":
                rep.error("DRAFT.PATTERN_UNSUPPORTED",
                          "%s cannot array another pattern" % oid,
                          obj=oid, field="target")
    return rep


def _map_pt(pt, dx, dy, ang, cx, cy):
    x, y = float(pt[0]) + dx, float(pt[1]) + dy
    if ang:
        rad = math.radians(ang)
        ca, sa = math.cos(rad), math.sin(rad)
        x, y = x - cx, y - cy
        x, y = x * ca - y * sa, x * sa + y * ca
        x, y = x + cx, y + cy
    return [x, y]


def _copy_xform(obj, new_id, dx, dy, ang, cx, cy, layer=None):
    new = copy.deepcopy(obj)
    new["id"] = new_id
    if layer:
        new["layer"] = layer
    t = obj.get("type")

    def p(pt):
        return _map_pt(pt, dx, dy, ang, cx, cy)

    if t == "line":
        new["a"] = p(obj["a"])
        new["b"] = p(obj["b"])
    elif t == "polyline":
        new["points"] = [p(pt) for pt in obj["points"]]
    elif t == "circle":
        new["c"] = p(obj["c"])
    elif t == "arc":
        new["c"] = p(obj["c"])
        new["start"] = float(obj.get("start", 0.0)) + ang
        new["end"] = float(obj.get("end", 360.0)) + ang
    elif t == "text":
        new["at"] = p(obj["at"])
        new["rotation"] = float(obj.get("rotation", 0.0)) + ang
    elif t == "dim":
        new["a"] = p(obj["a"])
        new["b"] = p(obj["b"])
    return new


def _pattern_copies(doc, pat):
    """Expand one pattern object into concrete copies of its target."""
    target = doc.get(pat.get("target"))
    if target is None:
        return []
    oid = pat.get("id")
    mode = pat.get("mode", "linear")
    count = max(1, int(pat.get("count", 1) or 1))
    layer = pat.get("layer")
    out = []
    if mode == "linear":
        axis = pat.get("axis", "x")
        step = float(pat.get("step", 0.0) or 0.0)
        for i in range(count):
            dx = step * i if axis == "x" else 0.0
            dy = step * i if axis == "y" else 0.0
            out.append(_copy_xform(target, "%s_%d" % (oid, i + 1), dx, dy, 0.0, 0.0, 0.0, layer))
    else:
        center = pat.get("center") or [0.0, 0.0]
        cx, cy = float(center[0]), float(center[1])
        start = float(pat.get("start", 0.0) or 0.0)
        sweep = float(pat.get("sweep", 360.0) or 360.0)
        closed = bool(pat.get("closed", True))
        step_ang = (sweep / count) if closed else (sweep / max(count - 1, 1))
        for i in range(count):
            ang = start + step_ang * i
            out.append(_copy_xform(target, "%s_%d" % (oid, i + 1), 0.0, 0.0, ang, cx, cy, layer))
    return out


def _dim_text(obj, value):
    """Format a measurement, honouring an explicit text or tolerance."""
    text = obj.get("text")
    if not text:
        text = ("%.1f" % value) if abs(value - round(value)) > 1e-6 else ("%.0f" % value)
    tol = obj.get("tol")
    if tol:
        if isinstance(tol, (list, tuple)) and len(tol) == 2:
            text = "%s %+.2f/%+.2f" % (text, float(tol[0]), float(tol[1]))
        else:
            text = "%s %s" % (text, tol)
    return text


def _arrow(at, direction, layer, size=2.0):
    """Two short strokes forming an arrow head at *at*, pointing along direction."""
    ax, ay = float(at[0]), float(at[1])
    dx, dy = direction
    ln = math.hypot(dx, dy) or 1.0
    dx, dy = dx / ln, dy / ln
    nx, ny = -dy, dx
    out = []
    for side in (1.0, -1.0):
        out.append({"type": "LINE", "layer": layer,
                    "a": [ax, ay],
                    "b": [ax + dx * size + nx * size * 0.36 * side,
                          ay + dy * size + ny * size * 0.36 * side]})
    return out


def _dim_entities(doc, obj, layer):
    """Build the DXF entities for one dimension of any supported kind."""
    kind = obj.get("kind", "linear")
    out = []

    def line(a, b):
        out.append({"type": "LINE", "layer": layer,
                    "a": [float(a[0]), float(a[1])], "b": [float(b[0]), float(b[1])]})

    def label(at, s, height=3.0, rotation=0.0):
        out.append({"type": "TEXT", "layer": layer,
                    "at": [float(at[0]), float(at[1])], "text": s,
                    "height": height, "rotation": rotation})

    off = float(obj.get("offset", 10.0))

    if kind in ("linear", "aligned"):
        a = [float(obj["a"][0]), float(obj["a"][1])]
        b = [float(obj["b"][0]), float(obj["b"][1])]
        if kind == "linear":
            if abs(b[0] - a[0]) >= abs(b[1] - a[1]):
                y = a[1] + off
                p1, p2 = [a[0], y], [b[0], y]
                value = abs(b[0] - a[0])
            else:
                x = a[0] + off
                p1, p2 = [x, a[1]], [x, b[1]]
                value = abs(b[1] - a[1])
            rot = 0.0
        else:
            dx, dy = b[0] - a[0], b[1] - a[1]
            ln = math.hypot(dx, dy) or 1.0
            ux, uy = dx / ln, dy / ln
            nx, ny = -uy, ux
            p1 = [a[0] + nx * off, a[1] + ny * off]
            p2 = [b[0] + nx * off, b[1] + ny * off]
            value = ln
            rot = math.degrees(math.atan2(uy, ux))
        line(a, p1)
        line(b, p2)
        line(p1, p2)
        out.extend(_arrow(p1, (p2[0] - p1[0], p2[1] - p1[1]), layer))
        out.extend(_arrow(p2, (p1[0] - p2[0], p1[1] - p2[1]), layer))
        mid = [(p1[0] + p2[0]) / 2.0, (p1[1] + p2[1]) / 2.0]
        if kind == "linear":
            mid[1] += 1.5
        else:
            rad = math.radians(rot + 90.0)
            mid[0] += math.cos(rad) * 1.5
            mid[1] += math.sin(rad) * 1.5
        label(mid, _dim_text(obj, value), rotation=rot if kind == "aligned" else 0.0)

    elif kind in ("diameter", "radius"):
        target = doc.get(obj.get("target"))
        if target is None or "c" not in target:
            return out
        c = [float(target["c"][0]), float(target["c"][1])]
        r = float(target.get("r", 0.0))
        ang = math.radians(float(obj.get("angle", 45.0)))
        ux, uy = math.cos(ang), math.sin(ang)
        if kind == "diameter":
            p1 = [c[0] - ux * r, c[1] - uy * r]
            p2 = [c[0] + ux * r, c[1] + uy * r]
            line(p1, p2)
            out.extend(_arrow(p1, (ux, uy), layer))
            out.extend(_arrow(p2, (-ux, -uy), layer))
            label([p2[0] + ux * 2.0, p2[1] + uy * 2.0], "%%c" + _dim_text(obj, r * 2.0))
        else:
            p2 = [c[0] + ux * r, c[1] + uy * r]
            line(c, p2)
            out.extend(_arrow(p2, (-ux, -uy), layer))
            label([c[0] + ux * r * 0.55 + 1.2, c[1] + uy * r * 0.55 + 1.8],
                  "R" + _dim_text(obj, r))

    elif kind == "angular":
        center = obj.get("center") or [0.0, 0.0]
        c = [float(center[0]), float(center[1])]
        r = float(obj.get("radius", 20.0))
        s = float(obj.get("start", 0.0))
        e = float(obj.get("end", 90.0))
        out.append({"type": "ARC", "layer": layer, "c": c, "r": r, "start": s, "end": e})
        for edge in (s, e):
            rad = math.radians(edge)
            line(c, [c[0] + r * 1.18 * math.cos(rad), c[1] + r * 1.18 * math.sin(rad)])
        midang = math.radians((s + e) / 2.0)
        label([c[0] + r * 1.28 * math.cos(midang), c[1] + r * 1.28 * math.sin(midang)],
              _dim_text(obj, abs(e - s)) + "%%d")

    return out


def _leader_entities(obj, layer):
    """Polyline leader with a horizontal shoulder and text."""
    out = []
    pts = obj.get("points") or []
    if len(pts) < 2:
        return out
    pts = [[float(p[0]), float(p[1])] for p in pts]
    for i in range(len(pts) - 1):
        out.append({"type": "LINE", "layer": layer, "a": pts[i], "b": pts[i + 1]})
    side = 1.0 if float(obj.get("side", 1.0)) >= 0 else -1.0
    last = pts[-1]
    shoulder = [last[0] + side * float(obj.get("shoulder", 8.0)), last[1]]
    out.append({"type": "LINE", "layer": layer, "a": last, "b": shoulder})
    out.append({"type": "TEXT", "layer": layer,
                "at": [shoulder[0] + side * 0.8, shoulder[1] + 1.0],
                "text": str(obj.get("text", "")),
                "height": float(obj.get("height", 3.0)), "rotation": 0.0})
    return out

def entities(doc):
    """Flatten objects into DXF entities plus extents."""
    ents = []
    xs, ys = [], []

    def note_point(pt):
        xs.append(pt[0])
        ys.append(pt[1])

    # an object consumed by a pattern is drawn once per copy, not once more
    pattern_targets = {o.get("target") for o in doc.objects if o.get("type") == "pattern"}
    expanded = []
    for obj in doc.objects:
        if obj.get("type") == "pattern":
            expanded.extend(_pattern_copies(doc, obj))
        elif obj.get("id") in pattern_targets:
            continue
        elif obj.get("type") == "insert":
            expanded.extend(insert_objects(doc, obj))
        else:
            expanded.append(obj)

    for obj in expanded:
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
            for ent in _dim_entities(doc, obj, layer):
                ents.append(ent)
                if ent["type"] == "LINE":
                    note_point(ent["a"]); note_point(ent["b"])
                elif ent["type"] == "ARC":
                    note_point(ent["c"])
                elif ent["type"] == "TEXT":
                    note_point(ent["at"])
        elif t == "leader":
            for ent in _leader_entities(obj, layer):
                ents.append(ent)
                if ent["type"] == "LINE":
                    note_point(ent["a"]); note_point(ent["b"])
                elif ent["type"] == "TEXT":
                    note_point(ent["at"])
        elif t == "spline":
            for ent in spline_entities(obj, layer):
                ents.append(ent)
                for pt in ent["points"]:
                    note_point(pt)
        elif t == "hatch":
            for ent in hatch_entities(obj, layer):
                ents.append(ent)
                note_point(ent["a"]); note_point(ent["b"])
        elif t == "frame":
            for ent in frame_entities(obj, layer):
                ents.append(ent)
                if ent["type"] == "LINE":
                    note_point(ent["a"]); note_point(ent["b"])
                else:
                    note_point(ent["at"])

    if not xs:
        return ents, (0.0, 0.0, 100.0, 60.0)
    return ents, (min(xs), min(ys), max(xs), max(ys))


def build(doc, out_dir, formats=("dxf", "svg", "bounds")):
    rep = validate(doc)
    if not rep.ok:
        return rep
    os.makedirs(out_dir, exist_ok=True)
    ents, extents = entities(doc)
    if "dxf" in formats:
        for ent in ents:
            text = ent.get("text") if ent.get("type") == "TEXT" else None
            if isinstance(text, str) and not text.isascii():
                rep.warn("DRAFT.NON_ASCII_TEXT",
                         "DXF R12 ASCII output replaces non-ASCII text with '?'; use SVG or ASCII labels",
                         obj=doc.name)
                break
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
                glyph = str(ent["text"]).replace("%%c", "Ø").replace("%%d", "°")
                canvas.text(ent["at"], glyph, height=ent.get("height", 2.5),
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
