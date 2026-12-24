
"""Real boolean operations on meshes: union, subtract, intersect.

The algorithm is the classic BSP-tree CSG (Naylor / Thibault, popularised by
Evan Wallace's csg.js) ported to plain Python with no dependencies.

    union(a, b)      the material of both
    subtract(a, b)   the material of a outside b - the first cut
    intersect(a, b)  the material both share

Honest boundaries
    * the result is a triangle mesh. Coplanar output polygons are kept as
      polygons and only triangulated at the end, so a box minus a box gives
      flat faces instead of slivers.
    * splits are resolved on a 1e-7 mm plane tolerance. Geometry thinner than
      that is treated as coincident and may be dropped.
    * where a split meets an existing edge a T-vertex can appear, so the result
      may look closed and still fail an edge-count watertight test. That is
      reported, not hidden; Brep can stitch the topology afterwards.
    * cost is about O(n log n) to build a tree and O(n * m) worst case for the
      clipping. A few thousand triangles per operand is the comfortable range
      in pure Python.
"""

from __future__ import annotations

from . import geom

EPS = 1e-7

COPLANAR = 0
FRONT = 1
BACK = 2
SPANNING = 3


class Plane:
    __slots__ = ("normal", "w")

    def __init__(self, normal, w):
        self.normal = normal
        self.w = w

    @classmethod
    def from_points(cls, a, b, c):
        n = geom.v_cross(geom.v_sub(b, a), geom.v_sub(c, a))
        length = geom.v_len(n)
        if length < 1e-12:
            return None
        n = geom.v_scale(n, 1.0 / length)
        return cls(n, geom.v_dot(n, a))

    def flipped(self):
        return Plane(geom.v_scale(self.normal, -1.0), -self.w)

    def split(self, poly, coplanar_front, coplanar_back, front, back):
        """Sort one polygon into the four buckets, splitting when it spans."""
        verts = poly[0]
        n = self.normal
        w = self.w
        kinds = []
        poly_kind = COPLANAR
        for v in verts:
            t = geom.v_dot(n, v) - w
            kind = BACK if t < -EPS else (FRONT if t > EPS else COPLANAR)
            kinds.append(kind)
            poly_kind |= kind
        if poly_kind == COPLANAR:
            if geom.v_dot(n, poly[1].normal) > 0:
                coplanar_front.append(poly)
            else:
                coplanar_back.append(poly)
            return
        if poly_kind == FRONT:
            front.append(poly)
            return
        if poly_kind == BACK:
            back.append(poly)
            return
        f = []
        b = []
        count = len(verts)
        for i in range(count):
            j = (i + 1) % count
            kind_i = kinds[i]
            kind_j = kinds[j]
            vi = verts[i]
            vj = verts[j]
            if kind_i != BACK:
                f.append(vi)
            if kind_i != FRONT:
                b.append(vi)
            if (kind_i | kind_j) == SPANNING:
                denom = geom.v_dot(n, geom.v_sub(vj, vi))
                if abs(denom) > 1e-15:
                    t = (w - geom.v_dot(n, vi)) / denom
                    point = geom.v_add(vi, geom.v_scale(geom.v_sub(vj, vi), t))
                    f.append(point)
                    b.append(point)
        if len(f) >= 3:
            front.append((f, poly[1]))
        if len(b) >= 3:
            back.append((b, poly[1]))


class Node:
    __slots__ = ("plane", "front", "back", "polygons")

    def __init__(self, polygons=None):
        self.plane = None
        self.front = None
        self.back = None
        self.polygons = []
        if polygons:
            self.build(polygons)

    def build(self, polygons):
        """Add polygons, splitting them down the tree. Iterative, no recursion."""
        stack = [(self, list(polygons))]
        while stack:
            node, polys = stack.pop()
            if not polys:
                continue
            if node.plane is None:
                node.plane = polys[0][1]
            front = []
            back = []
            for poly in polys:
                node.plane.split(poly, node.polygons, node.polygons, front, back)
            if front:
                if node.front is None:
                    node.front = Node()
                stack.append((node.front, front))
            if back:
                if node.back is None:
                    node.back = Node()
                stack.append((node.back, back))

    def invert(self):
        """Flip every polygon and swap front and back, so solid becomes void."""
        stack = [self]
        while stack:
            node = stack.pop()
            node.polygons = [(list(reversed(p[0])), p[1].flipped())
                             for p in node.polygons]
            if node.plane is not None:
                node.plane = node.plane.flipped()
            node.front, node.back = node.back, node.front
            if node.front is not None:
                stack.append(node.front)
            if node.back is not None:
                stack.append(node.back)

    def clip_polygons(self, polygons):
        """Remove every part of polygons that lies inside this solid."""
        if self.plane is None:
            return list(polygons)
        front = []
        back = []
        for poly in polygons:
            self.plane.split(poly, front, back, front, back)
        if self.front is not None:
            front = self.front.clip_polygons(front)
        if self.back is not None:
            back = self.back.clip_polygons(back)
        else:
            back = []
        return front + back

    def clip_to(self, other):
        stack = [self]
        while stack:
            node = stack.pop()
            node.polygons = other.clip_polygons(node.polygons)
            if node.front is not None:
                stack.append(node.front)
            if node.back is not None:
                stack.append(node.back)

    def all_polygons(self):
        out = []
        stack = [self]
        while stack:
            node = stack.pop()
            out.extend(node.polygons)
            if node.front is not None:
                stack.append(node.front)
            if node.back is not None:
                stack.append(node.back)
        return out


def polygons_of(mesh):
    """Triangle mesh -> polygon list. Degenerate triangles are dropped."""
    out = []
    verts = mesh.verts
    for (a, b, c) in mesh.tris:
        pa = tuple(verts[a])
        pb = tuple(verts[b])
        pc = tuple(verts[c])
        plane = Plane.from_points(pa, pb, pc)
        if plane is None:
            continue
        out.append(([pa, pb, pc], plane))
    return out


def _perpendicular(n):
    if abs(n[0]) < 0.9:
        ref = geom.v_cross(n, (1.0, 0.0, 0.0))
    else:
        ref = geom.v_cross(n, (0.0, 1.0, 0.0))
    return geom.v_normalize(ref)


def _convex(verts, normal):
    count = len(verts)
    sign = 0
    for i in range(count):
        a = verts[i]
        b = verts[(i + 1) % count]
        c = verts[(i + 2) % count]
        cr = geom.v_dot(geom.v_cross(geom.v_sub(b, a), geom.v_sub(c, b)), normal)
        if abs(cr) < 1e-12:
            continue
        current = 1 if cr > 0 else -1
        if sign == 0:
            sign = current
        elif current != sign:
            return False
    return True


def _earclip(pts):
    """Ear clipping that keeps the original index order."""
    idx = list(range(len(pts)))
    tris = []
    guard = 0
    limit = 8 * len(pts) + 200
    while len(idx) > 3 and guard < limit:
        guard += 1
        count = len(idx)
        cut = False
        for k in range(count):
            ia = idx[(k - 1) % count]
            ib = idx[k]
            ic = idx[(k + 1) % count]
            a = pts[ia]
            b = pts[ib]
            c = pts[ic]
            if geom.cross2(a, b, c) <= 1e-12:
                continue
            blocked = False
            for m in range(count):
                if m in ((k - 1) % count, k, (k + 1) % count):
                    continue
                if geom.point_in_tri(pts[idx[m]], a, b, c):
                    blocked = True
                    break
            if blocked:
                continue
            tris.append((ia, ib, ic))
            idx.pop(k)
            cut = True
            break
        if not cut:
            break
    if len(idx) == 3:
        tris.append((idx[0], idx[1], idx[2]))
        return tris, True
    return tris, False


def _triangles(verts, normal):
    count = len(verts)
    if count == 3:
        return [(0, 1, 2)]
    if _convex(verts, normal):
        return [(0, k, k + 1) for k in range(1, count - 1)]
    u = _perpendicular(normal)
    v = geom.v_cross(normal, u)
    pts = [(geom.v_dot(p, u), geom.v_dot(p, v)) for p in verts]
    tris, complete = _earclip(pts)
    if not complete:
        return [(0, k, k + 1) for k in range(1, count - 1)]
    return tris


def mesh_of(polygons, weld=1e-6):
    """Polygon list -> triangle mesh with welded vertices.

    Convex output polygons are fan triangulated; concave ones (what a cut
    leaves behind) go through ear clipping, otherwise the fan would bridge
    across the notch and fill the hole back in.
    """
    mesh = geom.Mesh()
    index = {}

    def vid(point):
        key = (round(point[0] / weld), round(point[1] / weld), round(point[2] / weld))
        got = index.get(key)
        if got is None:
            got = len(mesh.verts)
            mesh.verts.append((float(point[0]), float(point[1]), float(point[2])))
            index[key] = got
        return got

    for verts, plane in polygons:
        count = len(verts)
        if count < 3:
            continue
        ids = [vid(v) for v in verts]
        for (i0, i1, i2) in _triangles(verts, plane.normal):
            a = ids[i0]
            b = ids[i1]
            c = ids[i2]
            if a == b or b == c or a == c:
                continue
            mesh.tris.append((a, b, c))
    mesh.compact()
    return mesh


def polygons_of_merged(mesh):
    """Merge coplanar triangles of an operand into whole-face polygons.

    A tree built from one polygon per triangle carries two dozen coplanar
    planes for a cylinder cap; splitting against them loses geometry. Merging
    first gives one polygon per real face, which is both smaller and stable.
    Faces with inner loops fall back to triangle polygons, because the BSP
    works on simple polygons only.
    """
    from .brep import Brep
    brep = Brep.from_mesh(mesh)
    if not brep.faces or brep.open_rings or any(len(f.loops) > 1 for f in brep.faces):
        return None
    polys = []
    for face in brep.faces:
        loop = face.loops[0]
        verts = [tuple(brep.vertices[i]) for i in loop]
        if len(verts) < 3:
            continue
        polys.append((verts, Plane(face.normal, geom.v_dot(face.normal, face.point))))
    return polys or None


def _node(mesh):
    polys = polygons_of_merged(mesh)
    if polys is None:
        polys = polygons_of(mesh)
    if not polys:
        raise ValueError("boolean operand produced no polygons")
    return Node(polys)


def union(a, b):
    na = _node(a)
    nb = _node(b)
    na.clip_to(nb)
    nb.clip_to(na)
    nb.invert()
    nb.clip_to(na)
    nb.invert()
    na.build(nb.all_polygons())
    return mesh_of(na.all_polygons())


def subtract(a, b):
    na = _node(a)
    nb = _node(b)
    na.invert()
    na.clip_to(nb)
    nb.clip_to(na)
    nb.invert()
    nb.clip_to(na)
    nb.invert()
    na.build(nb.all_polygons())
    na.invert()
    return mesh_of(na.all_polygons())


def intersect(a, b):
    na = _node(a)
    nb = _node(b)
    na.invert()
    nb.clip_to(na)
    nb.invert()
    na.clip_to(nb)
    nb.clip_to(na)
    na.build(nb.all_polygons())
    na.invert()
    return mesh_of(na.all_polygons())


OPS = {"union": union, "subtract": subtract, "intersect": intersect}


def boolean(meshes, op="union"):
    """Fold a list of meshes through one boolean operation, left to right."""
    fn = OPS.get(op)
    if fn is None:
        raise ValueError("unknown boolean op %r" % (op,))
    items = [m for m in meshes if m is not None]
    if not items:
        raise ValueError("boolean needs at least one operand")
    if len(items) == 1:
        return geom.Mesh(list(items[0].verts), list(items[0].tris))
    result = items[0]
    for other in items[1:]:
        result = fn(result, other)
    return result
