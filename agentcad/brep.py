
"""Boundary representation built from a triangle mesh.

A b-rep is the same part described as faces and edges instead of triangles:
every coplanar triangle group becomes one planar face, and the face boundary is
a stitched loop of straight edges. That is the form STEP speaks
(ADVANCED_FACE / EDGE_LOOP / CLOSED_SHELL), and it is what a CAD kernel hands
to a drawing or a downstream CAM step.

    Brep.from_mesh(mesh)        merge coplanar triangles into planar faces
    Brep.from_solid(doc, oid)   build the mesh first, then merge

Honest boundaries
    * surfaces are planar. A cylinder becomes a ring of planar facets, so a
      STEP file from here carries the facet count, not a true cylinder.
      Analytic surfaces (CYLINDRICAL_SURFACE, CONICAL_SURFACE, CIRCLE edges)
      are the next step, described in docs/STEP.md.
    * holes are preserved as inner loops when the boundary edges close into a
      ring. A ring that cannot be closed is counted as open and reported in
      stats() instead of being silently dropped.
"""

from __future__ import annotations

from . import geom


class Face:
    __slots__ = ("normal", "point", "loops", "area")

    def __init__(self, normal, point, loops, area):
        self.normal = normal
        self.point = point
        self.loops = loops
        self.area = area


def _any_perpendicular(n):
    if abs(n[0]) < 0.9:
        ref = geom.v_cross(n, (1.0, 0.0, 0.0))
    else:
        ref = geom.v_cross(n, (0.0, 1.0, 0.0))
    return geom.v_normalize(ref)


def _loop_area(loop, verts, normal):
    u = _any_perpendicular(normal)
    v = geom.v_cross(normal, u)
    total = 0.0
    count = len(loop)
    for i in range(count):
        p = verts[loop[i]]
        q = verts[loop[(i + 1) % count]]
        total += (geom.v_dot(p, u) * geom.v_dot(q, v)
                  - geom.v_dot(q, u) * geom.v_dot(p, v))
    return total / 2.0


def _stitch(edges):
    """Chain directed boundary edges into closed rings."""
    outgoing = {}
    for (u, v) in edges:
        outgoing.setdefault(u, []).append(v)
    used = set()
    loops = []
    open_rings = 0
    for (u, v) in edges:
        if (u, v) in used:
            continue
        loop = [u]
        used.add((u, v))
        cur = v
        guard = 0
        limit = len(edges) + 2
        while cur != u and guard < limit:
            guard += 1
            loop.append(cur)
            nxt = None
            for cand in outgoing.get(cur, ()):
                if (cur, cand) not in used:
                    nxt = cand
                    break
            if nxt is None:
                break
            used.add((cur, nxt))
            cur = nxt
        if cur == u and len(loop) >= 3:
            loops.append(loop)
        elif len(loop) >= 3:
            open_rings += 1
    return loops, open_rings


def _subdivide_edges(edges, verts, candidates=None, tol=1e-6, budget=4000000):
    """Insert vertices that lie inside an edge, so T-junctions disappear.

    A boolean leaves a split point on one side of an edge but not the other.
    Walking each boundary edge and cutting it at any vertex lying on it turns
    those T-vertices into shared endpoints, which is what a closed shell needs.

    The candidate list is the face group's own vertices, not every vertex in the
    part: a split point is always inserted into the polygons on both sides, so it
    already belongs to the group whose boundary it cuts. That keeps the work at
    sum(edges_face x verts_face) instead of edges x verts_all. Passing None
    falls back to the whole vertex list, which is what a single-face part gets
    anyway. Above the budget the pass is skipped and the face stays open, which
    stats() reports.
    """
    if candidates is None:
        candidates = range(len(verts))
        pool = [(i, verts[i]) for i in candidates]
    else:
        pool = [(i, verts[i]) for i in candidates]
    if len(edges) * len(pool) > budget:
        return edges
    out = []
    tol2 = tol * tol
    for (u, v) in edges:
        pu = verts[u]
        pv = verts[v]
        dx = pv[0] - pu[0]
        dy = pv[1] - pu[1]
        dz = pv[2] - pu[2]
        l2 = dx * dx + dy * dy + dz * dz
        if l2 < 1e-18:
            continue
        cuts = []
        for (w, pw) in pool:
            if w == u or w == v:
                continue
            ax = pw[0] - pu[0]
            ay = pw[1] - pu[1]
            az = pw[2] - pu[2]
            t = (ax * dx + ay * dy + az * dz) / l2
            if t <= 1e-9 or t >= 1.0 - 1e-9:
                continue
            ex = ax - dx * t
            ey = ay - dy * t
            ez = az - dz * t
            if ex * ex + ey * ey + ez * ez <= tol2:
                cuts.append((t, w))
        if not cuts:
            out.append((u, v))
            continue
        cuts.sort()
        prev = u
        for (_t, w) in cuts:
            out.append((prev, w))
            prev = w
        out.append((prev, v))
    return out


class Brep:
    def __init__(self, vertices=None, faces=None, open_rings=0):
        self.vertices = list(vertices or [])
        self.faces = list(faces or [])
        self.open_rings = int(open_rings)

    @property
    def closed(self):
        return self.open_rings == 0 and bool(self.faces) and self.manifold()

    def manifold(self):
        """True when every edge is used by exactly two faces."""
        counts = {}
        for face in self.faces:
            for loop in face.loops:
                count = len(loop)
                for i in range(count):
                    a = loop[i]
                    b = loop[(i + 1) % count]
                    key = (a, b) if a < b else (b, a)
                    counts[key] = counts.get(key, 0) + 1
        return bool(counts) and all(n == 2 for n in counts.values())

    @classmethod
    def from_mesh(cls, mesh, angle_tol=1e-3, dist_tol=1e-3):
        verts = []
        index = {}

        def vid(point):
            key = (round(point[0], 6), round(point[1], 6), round(point[2], 6))
            got = index.get(key)
            if got is None:
                got = len(verts)
                verts.append((float(point[0]), float(point[1]), float(point[2])))
                index[key] = got
            return got

        groups = {}
        order = []
        for (a, b, c) in mesh.tris:
            pa = mesh.verts[a]
            pb = mesh.verts[b]
            pc = mesh.verts[c]
            n = geom.v_cross(geom.v_sub(pb, pa), geom.v_sub(pc, pa))
            length = geom.v_len(n)
            if length < 1e-12:
                continue
            n = geom.v_scale(n, 1.0 / length)
            d = geom.v_dot(n, pa)
            key = (round(n[0] / angle_tol), round(n[1] / angle_tol),
                   round(n[2] / angle_tol), round(d / dist_tol))
            ia = vid(pa)
            ib = vid(pb)
            ic = vid(pc)
            if ia == ib or ib == ic or ia == ic:
                continue
            bucket = groups.get(key)
            if bucket is None:
                bucket = []
                groups[key] = bucket
                order.append(key)
            bucket.append((n, (ia, ib), (ib, ic), (ic, ia)))

        faces = []
        open_rings = 0
        for key in order:
            tris = groups[key]
            normal = tris[0][0]
            directed = {}
            for (_n, e1, e2, e3) in tris:
                for edge in (e1, e2, e3):
                    directed[edge] = directed.get(edge, 0) + 1
            boundary = [edge for edge in directed if (edge[1], edge[0]) not in directed]
            if not boundary:
                continue
            local = sorted({i for tri in tris for edge in tri[1:] for i in edge})
            boundary = _subdivide_edges(boundary, verts, local)
            loops, bad = _stitch(boundary)
            open_rings += bad
            if not loops:
                continue
            sized = []
            for loop in loops:
                area = _loop_area(loop, verts, normal)
                sized.append((abs(area), loop, area))
            sized.sort(key=lambda item: -item[0])
            clean = []
            total_area = 0.0
            for position, (magnitude, loop, area) in enumerate(sized):
                if position == 0:
                    ordered = loop if area > 0 else list(reversed(loop))
                    total_area += magnitude
                else:
                    ordered = loop if area < 0 else list(reversed(loop))
                clean.append(ordered)
            point = verts[clean[0][0]]
            faces.append(Face(normal, point, clean, total_area))
        return cls(verts, faces, open_rings)

    @classmethod
    def from_solid(cls, doc, oid, cache=None):
        from .domains import solid
        mesh = solid.mesh_of(doc, oid, cache or {}, set())
        if mesh is None:
            return None
        return cls.from_mesh(mesh)

    def stats(self):
        edges = set()
        for face in self.faces:
            for loop in face.loops:
                count = len(loop)
                for i in range(count):
                    a = loop[i]
                    b = loop[(i + 1) % count]
                    edges.add((a, b) if a < b else (b, a))
        holes = sum(len(f.loops) - 1 for f in self.faces)
        return {
            "vertices": len(self.vertices),
            "faces": len(self.faces),
            "edges": len(edges),
            "holes": holes,
            "open_rings": self.open_rings,
            "manifold": self.manifold(),
        }
