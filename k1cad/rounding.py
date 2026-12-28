
"""Chamfers on convex edges - stage A of docs/ROUNDING.md.

A chamfer is a bevel at distance c from the edge. It is built the way the
document says to build it: one wedge tool per edge, all tools unioned first,
then a single subtract (section 6.7). Cutting edges one at a time would let the
second cut shave the face the first one made, and would cost 2N booleans.

What is decided geometrically rather than by convention:

    * convex vs concave - probe just outside the edge along n1 + n2 and test
      whether that point is inside the solid. Convex edges have outside there.
    * the direction of each cut point - move along the face from the edge and
      pick the sign that heads towards the face centroid, so the point lands in
      material regardless of how the exporter ordered the loop.

Honest limits
    * planar faces only. A chamfer on a curved face is stage B territory.
    * a radius (a true fillet) is not faked here: mode accepts chamfer only,
      and anything else is refused with a hint.
    * concave edges are skipped and counted, never silently dropped.
"""

from __future__ import annotations

from . import csg, geom
from .brep import Brep


def _point_inside(mesh, point):
    """Ray casting along +X. Good enough for a convexity probe."""
    hits = 0
    px, py, pz = point
    for (a, b, c) in mesh.tris:
        ax, ay, az = mesh.verts[a]
        bx, by, bz = mesh.verts[b]
        cx, cy, cz = mesh.verts[c]
        e1 = (bx - ax, by - ay, bz - az)
        e2 = (cx - ax, cy - ay, cz - az)
        h = (0.0, -e2[2], e2[1])
        det = e1[0] * h[0] + e1[1] * h[1] + e1[2] * h[2]
        if abs(det) < 1e-12:
            continue
        inv = 1.0 / det
        s = (px - ax, py - ay, pz - az)
        u = (s[0] * h[0] + s[1] * h[1] + s[2] * h[2]) * inv
        if u < 0.0 or u > 1.0:
            continue
        q = (s[1] * e1[2] - s[2] * e1[1], s[2] * e1[0] - s[0] * e1[2],
             s[0] * e1[1] - s[1] * e1[0])
        v = (q[0] * e2[0] + q[1] * e2[1] + q[2] * e2[2]) * inv
        if v < 0.0 or u + v > 1.0:
            continue
        t = (q[0] * h[0] + q[1] * h[1] + q[2] * h[2]) * inv
        if t > 1e-9:
            hits += 1
    return hits % 2 == 1


def _face_centroids(brep):
    out = []
    for face in brep.faces:
        loop = face.loops[0]
        centre = [0.0, 0.0, 0.0]
        for index in loop:
            point = brep.vertices[index]
            centre[0] += point[0]
            centre[1] += point[1]
            centre[2] += point[2]
        count = float(len(loop))
        out.append((centre[0] / count, centre[1] / count, centre[2] / count))
    return out


def _edge_uses(brep):
    uses = {}
    for face_index, face in enumerate(brep.faces):
        for loop in face.loops:
            count = len(loop)
            for i in range(count):
                a = loop[i]
                b = loop[(i + 1) % count]
                key = (a, b) if a < b else (b, a)
                uses.setdefault(key, []).append((face_index, a, b))
    return uses


def _wedge(brep, centres, a, b, f1, f2, distance):
    """A triangular prism sitting in the corner material between two faces."""
    pa = brep.vertices[a]
    pb = brep.vertices[b]
    d = geom.v_normalize(geom.v_sub(pb, pa))
    n1 = brep.faces[f1].normal
    n2 = brep.faces[f2].normal

    offsets = []
    for (face_index, normal) in ((f1, n1), (f2, n2)):
        candidate = geom.v_normalize(geom.v_cross(d, normal))
        towards = geom.v_sub(centres[face_index], pa)
        if geom.v_dot(towards, candidate) < 0:
            candidate = geom.v_scale(candidate, -1.0)
        offsets.append(geom.v_scale(candidate, distance))
    t1, t2 = offsets

    ext = distance
    back = geom.v_scale(d, -ext)
    forward = geom.v_scale(d, ext)
    a0 = geom.v_add(pa, back)
    a1 = geom.v_add(pb, forward)
    verts = [
        a0,
        geom.v_add(a0, t1),
        geom.v_add(a0, t2),
        a1,
        geom.v_add(a1, t1),
        geom.v_add(a1, t2),
    ]
    mesh = geom.Mesh(verts, [
        (0, 2, 1),
        (3, 4, 5),
        (0, 1, 4), (0, 4, 3),
        (1, 2, 5), (1, 5, 4),
        (2, 0, 3), (2, 3, 5),
    ])
    mesh.fix_orientation()
    return mesh


def chamfer(mesh, distance, mode="chamfer", limit=None):
    """Return a chamfered mesh plus a record of what was skipped."""
    if mode != "chamfer":
        raise ValueError("only mode=chamfer is implemented; a radius is stage B")
    distance = float(distance)
    if distance <= 0.0:
        raise ValueError("distance must be positive")
    brep = Brep.from_mesh(mesh)
    if not brep.faces:
        raise ValueError("chamfer needs a closed solid")
    centres = _face_centroids(brep)
    uses = _edge_uses(brep)

    tools = []
    skipped = []
    concave = 0
    for (a, b), faces in uses.items():
        if len(faces) != 2:
            continue
        (f1, _, _) = faces[0]
        (f2, _, _) = faces[1]
        if f1 == f2:
            continue
        pa = brep.vertices[a]
        pb = brep.vertices[b]
        length = geom.v_len(geom.v_sub(pb, pa))
        if length < 2.0 * distance:
            skipped.append({"edge": [a, b], "reason": "EDGE_TOO_SHORT",
                            "length": round(length, 6)})
            continue
        normal = geom.v_add(brep.faces[f1].normal, brep.faces[f2].normal)
        if geom.v_len(normal) < 1e-9:
            continue
        probe = geom.v_add(geom.v_scale(geom.v_add(pa, pb), 0.5),
                           geom.v_scale(geom.v_normalize(normal), 1e-3))
        if _point_inside(mesh, probe):
            concave += 1
            continue
        try:
            tools.append(_wedge(brep, centres, a, b, f1, f2, distance))
        except (ValueError, ZeroDivisionError):
            skipped.append({"edge": [a, b], "reason": "WEDGE_DEGENERATE"})

    if not tools:
        return mesh, {"edges": 0, "concave": concave, "skipped": skipped}
    if limit is not None and len(tools) > limit:
        tools = tools[:limit]

    combined = tools[0]
    for tool in tools[1:]:
        combined = csg.union(combined, tool)
    result = csg.subtract(mesh, combined)
    return result, {"edges": len(tools), "concave": concave, "skipped": skipped}
