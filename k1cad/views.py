"""Orthographic views: turn a solid into a three-view drawing.

Projection is first-angle (GB convention): front view top-left, top view below
it, side view on its right. Only edges that belong to a face pointing at the
viewer are drawn - that is a silhouette-plus-crease approximation of hidden line
removal, which is exact for plates and prisms and honest for everything else.
"""

from __future__ import annotations

import math
import os

from .build_util import register_file, safe_name
from .domains import solid
from .exporters.dxf import write_dxf
from .exporters.svg import SvgCanvas
from .exporters.tables import write_json

GAP = 12.0

#: name, direction from the object towards the viewer, 2D mapper
VIEWS = (
    ("front", (0.0, -1.0, 0.0), lambda p: (p[0], p[2])),
    ("top", (0.0, 0.0, 1.0), lambda p: (p[0], -p[1])),
    ("side", (-1.0, 0.0, 0.0), lambda p: (-p[1], p[2])),
)


def _normal(mesh, tri):
    a, b, c = mesh.verts[tri[0]], mesh.verts[tri[1]], mesh.verts[tri[2]]
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    n = (uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx)
    ln = math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2) or 1.0
    return (n[0] / ln, n[1] / ln, n[2] / ln)


def project(mesh, view_dir, mapper):
    """Visible silhouette and crease edges projected to 2D."""
    normals = [_normal(mesh, t) for t in mesh.tris]
    visible = [n[0] * view_dir[0] + n[1] * view_dir[1] + n[2] * view_dir[2] > 0.0
               for n in normals]

    edges = {}
    for ti, tri in enumerate(mesh.tris):
        for (a, b) in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[2], tri[0])):
            edges.setdefault((a, b) if a < b else (b, a), []).append(ti)

    segs = []
    for (a, b), faces in edges.items():
        keep = False
        if len(faces) == 1:
            keep = visible[faces[0]]
        else:
            f0, f1 = faces[0], faces[1]
            if visible[f0] != visible[f1]:
                keep = True
            elif visible[f0]:
                n0, n1 = normals[f0], normals[f1]
                if n0[0] * n1[0] + n0[1] * n1[1] + n0[2] * n1[2] < 0.94:
                    keep = True
        if not keep:
            continue
        p1 = mapper(mesh.verts[a])
        p2 = mapper(mesh.verts[b])
        if abs(p1[0] - p2[0]) < 1e-9 and abs(p1[1] - p2[1]) < 1e-9:
            continue
        segs.append(((p1[0], p1[1]), (p2[0], p2[1])))
    return segs


def _bbox(segs):
    xs = [pt[0] for seg in segs for pt in seg]
    ys = [pt[1] for seg in segs for pt in seg]
    return min(xs), min(ys), max(xs), max(ys)


def layout(views):
    """Place the three views on one sheet. Returns (placed, extents)."""
    boxes = {name: _bbox(segs) for name, segs in views.items() if segs}
    if "front" not in boxes:
        return {}, None
    fx0, fy0, fx1, fy1 = boxes["front"]
    offsets = {"front": (0.0, 0.0)}
    if "top" in boxes:
        tx0, ty0, tx1, ty1 = boxes["top"]
        offsets["top"] = (fx0 - tx0, (fy0 - GAP) - ty1)
    if "side" in boxes:
        sx0, sy0, sx1, sy1 = boxes["side"]
        offsets["side"] = ((fx1 + GAP) - sx0, fy1 - sy1)

    placed = {}
    for name, segs in views.items():
        if not segs or name not in offsets:
            continue
        dx, dy = offsets[name]
        placed[name] = [((p1[0] + dx, p1[1] + dy), (p2[0] + dx, p2[1] + dy))
                        for (p1, p2) in segs]
    xs = [pt[0] for segs in placed.values() for seg in segs for pt in seg]
    ys = [pt[1] for segs in placed.values() for seg in segs for pt in seg]
    return placed, (min(xs), min(ys), max(xs), max(ys))


def build(doc, out_dir, formats=("dxf", "svg", "json"), part=None):
    rep = doc.report
    if doc.kind != "solid":
        rep.error("VIEWS.NO_SOLID", "views needs a document with kind= solid",
                  hint="draft documents are already 2D; build them directly")
        return rep
    solid.validate(doc)
    if not rep.ok:
        return rep

    roots = doc.roots()
    oid = part or (roots[0]["id"] if roots else None)
    if oid is None:
        rep.error("VIEWS.EMPTY", "document has no root object")
        return rep
    mesh = solid.mesh_of(doc, oid, {}, set())
    if mesh is None or not mesh.tris:
        rep.error("VIEWS.EMPTY", "%s produced no mesh" % oid, obj=oid)
        return rep
    mesh.compact()

    views = {}
    for name, view_dir, mapper in VIEWS:
        views[name] = project(mesh, view_dir, mapper)
    if not any(views.values()):
        rep.error("VIEWS.EMPTY", "projection produced no edges", obj=oid)
        return rep

    placed, extents = layout(views)
    if extents is None:
        rep.error("VIEWS.EMPTY", "front view is empty", obj=oid)
        return rep

    xmin, ymin, xmax, ymax = extents
    pad = max(6.0, 0.04 * max(xmax - xmin, ymax - ymin))
    extents = (xmin - pad, ymin - pad, xmax + pad, ymax + pad)
    os.makedirs(out_dir, exist_ok=True)
    base = safe_name("%s_views" % doc.name)

    if "dxf" in formats:
        ents = []
        for name, segs in placed.items():
            for (p1, p2) in segs:
                ents.append({"type": "LINE", "layer": name.upper(), "a": p1, "b": p2})
        layers = [
            {"id": "FRONT", "name": "FRONT", "color": "white"},
            {"id": "TOP", "name": "TOP", "color": "green"},
            {"id": "SIDE", "name": "SIDE", "color": "cyan"},
        ]
        path = os.path.join(out_dir, base + ".dxf")
        write_dxf(path, ents, layers, extents)
        register_file(rep, path, out_dir, "dxf")

    if "svg" in formats:
        w = max(extents[2] - extents[0], 1e-6)
        h = max(extents[3] - extents[1], 1e-6)
        scale = min(1400.0 / w, 1000.0 / h)
        canvas = SvgCanvas(extents[0], extents[1], extents[2], extents[3],
                           margin=8.0, scale=scale, background="#ffffff")
        colours = {"front": "#1b1b1b", "top": "#1c7f3a", "side": "#0b5ea8"}
        for name, segs in placed.items():
            for (p1, p2) in segs:
                canvas.line(p1, p2, color=colours.get(name, "#1b1b1b"), width=0.6)
        labels = {"front": "FRONT", "top": "TOP", "side": "SIDE"}
        for name, segs in placed.items():
            x0, y0, x1, y1 = _bbox(segs)
            canvas.text((x0, y1 + 4.0), labels.get(name, name.upper()), height=4.0,
                        color=colours.get(name, "#1b1b1b"))
        path = os.path.join(out_dir, base + "_preview.svg")
        canvas.save(path)
        register_file(rep, path, out_dir, "svg")

    if "json" in formats:
        path = os.path.join(out_dir, base + ".json")
        write_json(path, {
            "source": doc.name,
            "part": oid,
            "units": doc.units,
            "views": {name: {"segments": len(segs),
                             "bbox": [round(v, 3) for v in _bbox(segs)]}
                      for name, segs in placed.items()},
            "extents": [round(v, 3) for v in extents],
        })
        register_file(rep, path, out_dir, "json")

    rep.stats.update({
        "kind": "views",
        "name": doc.name,
        "part": oid,
        "views": {name: len(segs) for name, segs in placed.items()},
        "extents": [[round(extents[0], 3), round(extents[1], 3)],
                    [round(extents[2], 3), round(extents[3], 3)]],
        "mesh": mesh.stats(),
    })
    return rep
