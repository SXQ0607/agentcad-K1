"""Extra 2D objects: spline, hatch, block insert and drawing frame.

Kept apart from draft.py so the core stay readable: each function turns one
object into plain DXF entities, nothing here touches the document.
"""

from __future__ import annotations

import copy
import math

#: sheet sizes in millimetres, portrait
SHEETS = {
    "A4": (210.0, 297.0),
    "A3": (297.0, 420.0),
    "A2": (420.0, 594.0),
    "A1": (594.0, 841.0),
    "A0": (841.0, 1189.0),
}

FRAME_LEFT = 25.0
FRAME_OTHER = 10.0
TITLE_W = 180.0
TITLE_H = 40.0


def _catmull(p0, p1, p2, p3, t):
    t2 = t * t
    t3 = t2 * t
    x = 0.5 * ((2.0 * p1[0]) + (-p0[0] + p2[0]) * t
               + (2.0 * p0[0] - 5.0 * p1[0] + 4.0 * p2[0] - p3[0]) * t2
               + (-p0[0] + 3.0 * p1[0] - 3.0 * p2[0] + p3[0]) * t3)
    y = 0.5 * ((2.0 * p1[1]) + (-p0[1] + p2[1]) * t
               + (2.0 * p0[1] - 5.0 * p1[1] + 4.0 * p2[1] - p3[1]) * t2
               + (-p0[1] + 3.0 * p1[1] - 3.0 * p2[1] + p3[1]) * t3)
    return [x, y]


def spline_points(points, resolution=12, closed=False):
    """Catmull-Rom interpolation through the given points."""
    pts = [[float(p[0]), float(p[1])] for p in points]
    n = len(pts)
    if n < 2:
        return pts
    res = max(2, int(resolution))
    if closed:
        seq = [pts[-1]] + pts + [pts[0], pts[1]]
    else:
        seq = [pts[0]] + pts + [pts[-1]]
    out = []
    for i in range(len(seq) - 3):
        p0, p1, p2, p3 = seq[i], seq[i + 1], seq[i + 2], seq[i + 3]
        for k in range(res):
            out.append(_catmull(p0, p1, p2, p3, k / float(res)))
    out.append(seq[-2][:])
    return out


def spline_entities(obj, layer):
    pts = spline_points(obj.get("points") or [], obj.get("resolution", 12),
                        bool(obj.get("closed")))
    if len(pts) < 2:
        return []
    return [{"type": "POLYLINE", "layer": layer, "points": pts, "closed": False}]


def _rings_of(boundary):
    """Accept [[x,y]...] or [[[x,y]...], ...] and normalise to a list of rings."""
    if not boundary:
        return []
    first = boundary[0]
    if first and isinstance(first[0], (list, tuple)):
        return [[[float(p[0]), float(p[1])] for p in ring] for ring in boundary if len(ring) >= 3]
    if len(boundary) >= 3:
        return [[[float(p[0]), float(p[1])] for p in boundary]]
    return []


def hatch_segments(boundary, spacing=5.0, angle=45.0):
    """Scanline fill. Returns 2D segments in drawing coordinates."""
    rings = _rings_of(boundary)
    if not rings or spacing <= 0:
        return []
    rad = math.radians(-float(angle))
    ca, sa = math.cos(rad), math.sin(rad)

    def rot(p):
        return [p[0] * ca - p[1] * sa, p[0] * sa + p[1] * ca]

    def unrot(p):
        return [p[0] * ca + p[1] * sa, -p[0] * sa + p[1] * ca]

    rrings = [[rot(p) for p in ring] for ring in rings]
    ys = [p[1] for ring in rrings for p in ring]
    if not ys:
        return []
    ymin, ymax = min(ys), max(ys)
    step = float(spacing)
    y = math.ceil(ymin / step) * step
    segs = []
    guard = 0
    while y <= ymax and guard < 20000:
        guard += 1
        xs = []
        for ring in rrings:
            n = len(ring)
            for i in range(n):
                a, b = ring[i], ring[(i + 1) % n]
                if (a[1] <= y < b[1]) or (b[1] <= y < a[1]):
                    t = (y - a[1]) / (b[1] - a[1])
                    xs.append(a[0] + t * (b[0] - a[0]))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            segs.append((unrot([xs[i], y]), unrot([xs[i + 1], y])))
        y += step
    return segs


def hatch_entities(obj, layer):
    out = []
    for (p1, p2) in hatch_segments(obj.get("boundary"), float(obj.get("spacing", 5.0)),
                                   float(obj.get("angle", 45.0))):
        out.append({"type": "LINE", "layer": layer, "a": p1, "b": p2})
    return out


def _xform_pt(pt, translate, ang, scale, origin):
    x = (float(pt[0]) - origin[0]) * scale
    y = (float(pt[1]) - origin[1]) * scale
    if ang:
        rad = math.radians(ang)
        ca, sa = math.cos(rad), math.sin(rad)
        x, y = x * ca - y * sa, x * sa + y * ca
    return [x + origin[0] + translate[0], y + origin[1] + translate[1]]


def _xform_obj(obj, translate, ang, scale, origin, new_id):
    new = copy.deepcopy(obj)
    new["id"] = new_id
    t = obj.get("type")

    def p(pt):
        return _xform_pt(pt, translate, ang, scale, origin)

    if t == "line":
        new["a"] = p(obj["a"]); new["b"] = p(obj["b"])
    elif t == "polyline":
        new["points"] = [p(pt) for pt in obj["points"]]
    elif t == "circle":
        new["c"] = p(obj["c"]); new["r"] = float(obj["r"]) * scale
    elif t == "arc":
        new["c"] = p(obj["c"]); new["r"] = float(obj["r"]) * scale
        new["start"] = float(obj.get("start", 0.0)) + ang
        new["end"] = float(obj.get("end", 360.0)) + ang
    elif t == "text":
        new["at"] = p(obj["at"])
        new["height"] = float(obj.get("height", 2.5)) * scale
        new["rotation"] = float(obj.get("rotation", 0.0)) + ang
    elif t == "spline":
        new["points"] = [p(pt) for pt in obj["points"]]
    elif t == "hatch":
        new["boundary"] = [p(pt) for pt in (obj.get("boundary") or [])] if (obj.get("boundary") and not isinstance(obj["boundary"][0][0], (list, tuple))) else obj.get("boundary")
    elif t == "dim":
        new["a"] = p(obj["a"]); new["b"] = p(obj["b"])
    elif t == "leader":
        new["points"] = [p(pt) for pt in obj["points"]]
    return new


def insert_objects(doc, obj):
    """Expand an insert object into transformed copies of its block members."""
    block_id = obj.get("block")
    members = doc.blocks.get(block_id) if block_id else None
    if not members:
        return []
    translate = [float(v) for v in (obj.get("translate") or [0.0, 0.0])][:2]
    if len(translate) < 2:
        translate = [translate[0], 0.0] if translate else [0.0, 0.0]
    ang = float(obj.get("rotate", 0.0))
    scale = float(obj.get("scale", 1.0))
    origin = [float(v) for v in (obj.get("origin") or [0.0, 0.0])][:2]
    if len(origin) < 2:
        origin = [origin[0], 0.0] if origin else [0.0, 0.0]
    layer = obj.get("layer")
    out = []
    for i, member in enumerate(members):
        if member.get("type") == "insert":
            continue  # no nested blocks, by design
        new = _xform_obj(member, translate, ang, scale, origin,
                         "%s_%d" % (obj.get("id"), i + 1))
        if layer:
            new["layer"] = layer
        out.append(new)
    return out


def frame_entities(obj, layer):
    """Sheet frame plus a title block in the lower right corner."""
    size = str(obj.get("size", "A4")).upper()
    if size not in SHEETS:
        size = "A4"
    w, h = SHEETS[size]
    if obj.get("landscape"):
        w, h = h, w
    ox, oy = (obj.get("origin") or [0.0, 0.0])[:2]
    ox, oy = float(ox), float(oy)

    def L(a, b):
        return {"type": "LINE", "layer": layer,
                "a": [ox + a[0], oy + a[1]], "b": [ox + b[0], oy + b[1]]}

    def T(at, text, height=3.5):
        return {"type": "TEXT", "layer": layer, "at": [ox + at[0], oy + at[1]],
                "text": str(text), "height": height, "rotation": 0.0}

    out = [
        L((0, 0), (w, 0)), L((w, 0), (w, h)), L((w, h), (0, h)), L((0, h), (0, 0)),
        L((FRAME_LEFT, FRAME_OTHER), (w - FRAME_OTHER, FRAME_OTHER)),
        L((w - FRAME_OTHER, FRAME_OTHER), (w - FRAME_OTHER, h - FRAME_OTHER)),
        L((w - FRAME_OTHER, h - FRAME_OTHER), (FRAME_LEFT, h - FRAME_OTHER)),
        L((FRAME_LEFT, h - FRAME_OTHER), (FRAME_LEFT, FRAME_OTHER)),
    ]

    tw = min(TITLE_W, w - FRAME_LEFT - FRAME_OTHER)
    x1 = w - FRAME_OTHER
    x0 = x1 - tw
    y1 = FRAME_OTHER
    y0 = y1 + TITLE_H
    # outer box and two horizontal dividers
    out += [L((x0, y1), (x1, y1)), L((x1, y1), (x1, y0)), L((x1, y0), (x0, y0)), L((x0, y0), (x0, y1))]
    for frac in (0.35, 0.7):
        yy = y1 + TITLE_H * frac
        out.append(L((x0, yy), (x1, yy)))
    out.append(L((x0 + tw * 0.55, y1), (x0 + tw * 0.55, y0)))

    fields = obj.get("fields") or {}
    rows = [
        ("title", 0.70, 4.5),
        ("number", 0.38, 3.5),
        ("material", 0.14, 3.0),
    ]
    for key, frac, size_px in rows:
        value = fields.get(key) or obj.get(key) or ""
        if value:
            out.append(T((x0 + 3.0, y1 + TITLE_H * frac), value, size_px))
    for key, frac in (("scale", 0.14), ("date", 0.14), ("author", 0.38)):
        value = fields.get(key) or ""
        if value:
            out.append(T((x0 + tw * 0.55 + 3.0, y1 + TITLE_H * frac), value, 3.0))
    out.append(T((x0 + 3.0, y0 - 6.0), "%s %s" % (size, "LANDSCAPE" if obj.get("landscape") else ""), 3.0))
    return out
