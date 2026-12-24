
"""Analytic (exact-surface) b-rep for primitives.

brep.py approximates a cylinder with facets. This module builds the exact thing
instead: one CYLINDRICAL_SURFACE, two PLANE caps, two CIRCLE edges and one seam
line - the topology a real kernel would hand you.

Only primitives are covered, and only where the shape is unambiguous:
a cylinder without an inner bore, a cone, and either of those under a pure
translation. Boolean results stay polyhedral, because a triangle soup does not
remember which triangles used to lie on a cylinder.

Data model (plain dicts, so the STEP writer stays the only consumer):

    vertices : [(x, y, z)]
    edges    : [{"kind": "line", "a": i, "b": j}
                {"kind": "circle", "a": i, "b": i, "center": ..., "axis": ...,
                 "ref": ..., "radius": r}]
    faces    : [{"surface": {"kind": "plane"|"cylinder"|"cone", ...},
                 "loops": [[(edge_index, same_sense), ...], ...]}]

A loop is a closed walk: the last edge ends where the first began. A full
circle is one edge whose start and end vertex are the same point, which is how
STEP spells a seam-free cap boundary.
"""

from __future__ import annotations

import math


def _circle_edge(index, point, center, axis, ref, radius):
    return {"kind": "circle", "a": index, "b": index, "center": center,
            "axis": axis, "ref": ref, "radius": float(radius)}


def cylinder(radius, height, z0=0.0):
    """Solid cylinder along +Z with its bottom cap at z0."""
    radius = float(radius)
    height = float(height)
    z0 = float(z0)
    vertices = [(radius, 0.0, z0), (radius, 0.0, z0 + height)]
    edges = [
        _circle_edge(0, vertices[0], (0.0, 0.0, z0), (0.0, 0.0, 1.0),
                     (1.0, 0.0, 0.0), radius),
        _circle_edge(1, vertices[1], (0.0, 0.0, z0 + height), (0.0, 0.0, 1.0),
                     (1.0, 0.0, 0.0), radius),
        {"kind": "line", "a": 0, "b": 1},
    ]
    faces = [
        {"surface": {"kind": "cylinder", "origin": (0.0, 0.0, z0),
                     "axis": (0.0, 0.0, 1.0), "ref": (1.0, 0.0, 0.0),
                     "radius": radius},
         "loops": [[(0, True), (2, True), (1, False), (2, False)]]},
        {"surface": {"kind": "plane", "origin": (0.0, 0.0, z0),
                     "normal": (0.0, 0.0, -1.0)},
         "loops": [[(0, False)]]},
        {"surface": {"kind": "plane", "origin": (0.0, 0.0, z0 + height),
                     "normal": (0.0, 0.0, 1.0)},
         "loops": [[(1, True)]]},
    ]
    return {"vertices": vertices, "edges": edges, "faces": faces,
            "kind": "cylinder", "height": height, "radius": radius}


def cone(radius_bottom, height, radius_top=0.0, z0=0.0):
    """Truncated cone along +Z. radius_top = 0 gives a true apex."""
    rb = float(radius_bottom)
    rt = float(radius_top)
    height = float(height)
    z0 = float(z0)
    if height <= 0.0 or rb <= 0.0:
        raise ValueError("cone needs a positive radius and height")
    vertices = [(rb, 0.0, z0), (rt, 0.0, z0 + height)]
    edges = [
        _circle_edge(0, vertices[0], (0.0, 0.0, z0), (0.0, 0.0, 1.0),
                     (1.0, 0.0, 0.0), rb),
        {"kind": "line", "a": 0, "b": 1},
    ]
    if rt > 0.0:
        edges.append(_circle_edge(1, vertices[1], (0.0, 0.0, z0 + height),
                                  (0.0, 0.0, 1.0), (1.0, 0.0, 0.0), rt))
        side_loop = [(0, True), (1, True), (2, False), (1, False)]
        top = {"surface": {"kind": "plane", "origin": (0.0, 0.0, z0 + height),
                           "normal": (0.0, 0.0, 1.0)},
               "loops": [[(2, True)]]}
        faces = [
            {"surface": {"kind": "cone", "origin": (0.0, 0.0, z0),
                         "axis": (0.0, 0.0, 1.0), "ref": (1.0, 0.0, 0.0),
                         "radius": rb,
                         "semi_angle": math.atan((rb - rt) / height)},
             "loops": [side_loop]},
            {"surface": {"kind": "plane", "origin": (0.0, 0.0, z0),
                         "normal": (0.0, 0.0, -1.0)},
             "loops": [[(0, False)]]},
            top,
        ]
        return {"vertices": vertices, "edges": edges, "faces": faces,
                "kind": "cone", "height": height, "radius": rb}
    # apex: one seam traversed twice closes the side
    faces = [
        {"surface": {"kind": "cone", "origin": (0.0, 0.0, z0),
                     "axis": (0.0, 0.0, 1.0), "ref": (1.0, 0.0, 0.0),
                     "radius": rb, "semi_angle": math.atan(rb / height)},
         "loops": [[(0, True), (1, True), (1, False)]]},
        {"surface": {"kind": "plane", "origin": (0.0, 0.0, z0),
                     "normal": (0.0, 0.0, -1.0)},
         "loops": [[(0, False)]]},
    ]
    return {"vertices": vertices, "edges": edges, "faces": faces,
            "kind": "cone", "height": height, "radius": rb}


def translate(brep, offset):
    dx, dy, dz = (float(offset[0]), float(offset[1]), float(offset[2]))

    def shift(p):
        return (p[0] + dx, p[1] + dy, p[2] + dz)

    brep = {"vertices": [shift(v) for v in brep["vertices"]],
            "edges": [], "faces": [], "kind": brep.get("kind", "brep")}
    for edge in brep.get("_edges", ()):
        pass
    return brep


def translate_in_place(brep, offset):
    dx, dy, dz = (float(offset[0]), float(offset[1]), float(offset[2]))

    def shift(p):
        return (p[0] + dx, p[1] + dy, p[2] + dz)

    brep["vertices"] = [shift(v) for v in brep["vertices"]]
    for edge in brep["edges"]:
        if edge["kind"] == "circle":
            edge["center"] = shift(edge["center"])
    for face in brep["faces"]:
        surface = face["surface"]
        if "origin" in surface:
            surface["origin"] = shift(surface["origin"])
    return brep


def stats(brep):
    kinds = {}
    for face in brep["faces"]:
        kinds[face["surface"]["kind"]] = kinds.get(face["surface"]["kind"], 0) + 1
    edge_kinds = {}
    for edge in brep["edges"]:
        edge_kinds[edge["kind"]] = edge_kinds.get(edge["kind"], 0) + 1
    return {
        "vertices": len(brep["vertices"]),
        "edges": len(brep["edges"]),
        "faces": len(brep["faces"]),
        "surfaces": kinds,
        "edge_kinds": edge_kinds,
        "kind": brep.get("kind"),
    }
