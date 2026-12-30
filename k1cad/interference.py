"""Do two meshes actually intersect, or do their bounding boxes merely overlap?

A bounding-box test is cheap and wrong in both directions: a pin through a
clearance hole reports interference because the boxes overlap, and a thin finger
between two prongs can be missed when the parts are rotated. This module answers
the question with triangle-triangle tests, with the box as a prefilter and a
pair budget so a big assembly degrades to the box answer instead of hanging.

    meshes_intersect(a, b, budget=...) -> {intersect, triangle_pairs, checked, skipped}
"""

from __future__ import annotations

EPS = 1e-9
DEFAULT_BUDGET = 200_000


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _seg_triangle(p, q, a, b, c, eps=EPS):
    """Does segment pq cross triangle abc? Endpoints on the face count."""
    n = _cross(_sub(b, a), _sub(c, a))
    dn = _dot(n, _sub(q, p))
    da = _dot(n, _sub(p, a))
    if abs(dn) < eps:
        return False                      # parallel to the face: left to the coplanar test
    t = -da / dn
    if t < -eps or t > 1.0 + eps:
        return False
    hit = (p[0] + (q[0] - p[0]) * t,
           p[1] + (q[1] - p[1]) * t,
           p[2] + (q[2] - p[2]) * t)
    return _point_in_triangle(hit, a, b, c, n, eps)


def _point_in_triangle(p, a, b, c, n, eps=EPS):
    for u, v in ((a, b), (b, c), (c, a)):
        if _dot(_cross(_sub(v, u), _sub(p, u)), n) < -eps:
            return False
    return True


def _coplanar_overlap(t1, t2, normal, eps=EPS):
    """Two triangles in one plane: project along the dominant axis and run SAT."""
    ax = max(range(3), key=lambda i: abs(normal[i]))
    drop = {0: (1, 2), 1: (0, 2), 2: (0, 1)}[ax]
    p1 = [(v[drop[0]], v[drop[1]]) for v in t1]
    p2 = [(v[drop[0]], v[drop[1]]) for v in t2]

    def sat(poly, other):
        for i in range(len(poly)):
            a = poly[i]
            b = poly[(i + 1) % len(poly)]
            nx, ny = -(b[1] - a[1]), b[0] - a[0]
            proj_a = [nx * p[0] + ny * p[1] for p in poly]
            proj_b = [nx * p[0] + ny * p[1] for p in other]
            if max(proj_a) < min(proj_b) - eps or max(proj_b) < min(proj_a) - eps:
                return False
        return True

    return sat(p1, p2) and sat(p2, p1)


def triangles_intersect(ta, tb, eps=EPS):
    n1 = _cross(_sub(ta[1], ta[0]), _sub(ta[2], ta[0]))
    if _dot(n1, n1) < eps:
        return False
    dist_b = [_dot(n1, _sub(v, ta[0])) for v in tb]
    if all(d > eps for d in dist_b) or all(d < -eps for d in dist_b):
        return False
    n2 = _cross(_sub(tb[1], tb[0]), _sub(tb[2], tb[0]))
    if _dot(n2, n2) < eps:
        return False
    dist_a = [_dot(n2, _sub(v, tb[0])) for v in ta]
    if all(d > eps for d in dist_a) or all(d < -eps for d in dist_a):
        return False
    if all(abs(d) <= eps for d in dist_b):
        return _coplanar_overlap(ta, tb, n1)
    for i in range(3):
        if _seg_triangle(ta[i], ta[(i + 1) % 3], tb[0], tb[1], tb[2]):
            return True
        if _seg_triangle(tb[i], tb[(i + 1) % 3], ta[0], ta[1], ta[2]):
            return True
    return False


def _tri_box(mesh, tri):
    a, b, c = mesh.verts[tri[0]], mesh.verts[tri[1]], mesh.verts[tri[2]]
    lo = (min(a[0], b[0], c[0]), min(a[1], b[1], c[1]), min(a[2], b[2], c[2]))
    hi = (max(a[0], b[0], c[0]), max(a[1], b[1], c[1]), max(a[2], b[2], c[2]))
    return lo, hi


def meshes_intersect(ma, mb, budget=DEFAULT_BUDGET):
    """Triangle-level intersection between two meshes."""
    lo_a, hi_a = ma.bounds()
    lo_b, hi_b = mb.bounds()
    if any(lo_a[k] >= hi_b[k] - EPS or lo_b[k] >= hi_a[k] - EPS for k in range(3)):
        return {"intersect": False, "triangle_pairs": 0, "checked": 0, "skipped": False}

    boxes_b = [(_tri_box(mb, tri), tri) for tri in mb.tris]
    checked = 0
    for tri_a in ma.tris:
        lo1, hi1 = _tri_box(ma, tri_a)
        pa = [ma.verts[i] for i in tri_a]
        for (lo2, hi2), tri_b in boxes_b:
            checked += 1
            if checked > budget:
                return {"intersect": None, "triangle_pairs": 0, "checked": checked, "skipped": True}
            if (lo1[0] > hi2[0] or lo2[0] > hi1[0]
                    or lo1[1] > hi2[1] or lo2[1] > hi1[1]
                    or lo1[2] > hi2[2] or lo2[2] > hi1[2]):
                continue
            pb = [mb.verts[i] for i in tri_b]
            if triangles_intersect(pa, pb):
                return {"intersect": True, "triangle_pairs": 1, "checked": checked, "skipped": False}
    return {"intersect": False, "triangle_pairs": 0, "checked": checked, "skipped": False}
