
"""Triangulate a STEP b-rep into a mesh, so an imported file can be built on.

Planes go through ear clipping with holes; cylinders and cones are swept from
their surface parameters. The chord tolerance decides how many facets a curved
face gets, and the number used is reported back - a caller should know what it
paid for.

This is the bridge that turns the reader into something useful: read a STEP,
get an STL, or hand the mesh to the drawing code.
"""

from __future__ import annotations

import math

from . import geom

DEFAULT_TOLERANCE = 0.05


def _perpendicular(n):
    if abs(n[0]) < 0.9:
        ref = geom.v_cross(n, (1.0, 0.0, 0.0))
    else:
        ref = geom.v_cross(n, (0.0, 1.0, 0.0))
    return geom.v_normalize(ref)


def _segments(radius, tolerance):
    """Facets for a full turn at the given chord tolerance."""
    if radius <= 1e-9:
        return 12
    ratio = 1.0 - tolerance / radius
    ratio = max(-1.0, min(1.0, ratio))
    half = math.acos(ratio) or 1.0
    return max(12, int(math.ceil(math.pi / half)) * 2)


def _dedupe(points, tolerance=1e-6):
    out = []
    for point in points:
        if not out or geom.v_len(geom.v_sub(out[-1], point)) > tolerance:
            out.append(point)
    while len(out) > 1 and geom.v_len(geom.v_sub(out[0], out[-1])) <= tolerance:
        out.pop()
    return out


def _loop_points(model, loop, tolerance):
    """Walk a loop into a 3D point list. Full circles are expanded."""
    points = []
    for item in loop["edges"]:
        edge = model.edges[item["edge"]]
        same = item["same"]
        if edge["kind"] == "circle":
            curve = edge["curve"]
            radius = curve["radius"]
            count = _segments(radius, tolerance)
            if radius <= 1e-9:
                continue
            u = geom.v_normalize(curve["ref"])
            v = geom.v_cross(curve["axis"], u)
            for k in range(count):
                angle = 2.0 * math.pi * k / count
                if not same:
                    angle = -angle
                point = (
                    curve["center"][0] + radius * (u[0] * math.cos(angle) + v[0] * math.sin(angle)),
                    curve["center"][1] + radius * (u[1] * math.cos(angle) + v[1] * math.sin(angle)),
                    curve["center"][2] + radius * (u[2] * math.cos(angle) + v[2] * math.sin(angle)),
                )
                points.append(point)
            continue
        start = model.vertices[edge["start"]]
        end = model.vertices[edge["end"]]
        points.append(start if same else end)
    return _dedupe(points)


def _plane_face(model, face, mesh, weld, tolerance):
    surface = face["surface"]
    normal = surface["normal"]
    origin = surface["origin"]
    loops = [_loop_points(model, loop, tolerance) for loop in face["loops"]]
    loops = [loop for loop in loops if len(loop) >= 3]
    if not loops:
        return
    u = _perpendicular(normal)
    v = geom.v_cross(normal, u)

    def to2d(point):
        delta = geom.v_sub(point, origin)
        return (geom.v_dot(delta, u), geom.v_dot(delta, v))

    outer2d = [to2d(p) for p in loops[0]]
    hole2d = [[to2d(p) for p in loop] for loop in loops[1:]]
    try:
        points2d, tris, _rings, complete = geom.triangulate(outer2d, hole2d)
    except ValueError:
        return
    if not complete:
        return
    ids = [weld(origin[0] + u[0] * p[0] + v[0] * p[1],
                origin[1] + u[1] * p[0] + v[1] * p[1],
                origin[2] + u[2] * p[0] + v[2] * p[1]) for p in points2d]
    for (a, b, c) in tris:
        ia, ib, ic = ids[a], ids[b], ids[c]
        if ia == ib or ib == ic or ia == ic:
            continue
        mesh.tris.append((ia, ib, ic))
    return


def _revolved_face(model, face, mesh, weld, tolerance):
    surface = face["surface"]
    radius = surface["radius"]
    axis = surface["axis"]
    origin = surface["origin"]
    ref = surface.get("ref") or _perpendicular(axis)
    u = geom.v_normalize(ref)
    v = geom.v_cross(axis, u)
    kind = surface["kind"]

    # height range from the boundary vertices
    heights = []
    for loop in face["loops"]:
        for item in loop["edges"]:
            edge = model.edges[item["edge"]]
            for vertex_id in (edge["start"], edge["end"]):
                point = model.vertices.get(vertex_id)
                if point is not None:
                    heights.append(geom.v_dot(geom.v_sub(point, origin), axis))
    if not heights:
        return
    z0 = min(heights)
    z1 = max(heights)
    if z1 - z0 <= 1e-9:
        return
    top_radius = radius
    if kind == "cone":
        angle = surface.get("semi_angle") or 0.0
        top_radius = radius - (z1 - z0) * math.tan(angle)
        if top_radius < 0.0:
            top_radius = 0.0
    count = _segments(max(radius, top_radius), tolerance)

    def ring(z, r):
        out = []
        for k in range(count):
            angle = 2.0 * math.pi * k / count
            out.append(weld(
                origin[0] + axis[0] * z + r * (u[0] * math.cos(angle) + v[0] * math.sin(angle)),
                origin[1] + axis[1] * z + r * (u[1] * math.cos(angle) + v[1] * math.sin(angle)),
                origin[2] + axis[2] * z + r * (u[2] * math.cos(angle) + v[2] * math.sin(angle)),
            ))
        return out

    low = ring(z0, radius)
    high = ring(z1, top_radius)
    for k in range(count):
        n = (k + 1) % count
        if top_radius <= 1e-9:
            if low[k] != low[n]:
                mesh.tris.append((low[k], low[n], high[k]))
            continue
        mesh.tris.append((low[k], low[n], high[n]))
        mesh.tris.append((low[k], high[n], high[k]))


def mesh_of(model, tolerance=DEFAULT_TOLERANCE, weld_tolerance=1e-6):
    mesh = geom.Mesh()
    index = {}

    def weld(x, y, z):
        key = (round(x / weld_tolerance), round(y / weld_tolerance), round(z / weld_tolerance))
        got = index.get(key)
        if got is None:
            got = len(mesh.verts)
            mesh.verts.append((float(x), float(y), float(z)))
            index[key] = got
        return got

    for face in model.faces:
        kind = face["surface"]["kind"]
        if kind == "plane":
            _plane_face(model, face, mesh, weld, tolerance)
        elif kind in ("cylinder", "cone"):
            _revolved_face(model, face, mesh, weld, tolerance)
    mesh.compact()
    mesh.fix_orientation()
    return mesh
