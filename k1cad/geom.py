"""Geometry kernel.

Pure standard library: no numpy, no OpenCascade, no Blender process. Meshes are
built from parameters instead of vertex indices, so an agent never has to guess
which index refers to which vertex - the single most common way generated bpy
scripts break.
"""

from __future__ import annotations

import bisect
import math

EPS = 1e-9
TAU = 2.0 * math.pi


# ---------------------------------------------------------------------------
# vectors
# ---------------------------------------------------------------------------

def v_add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def v_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def v_scale(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def v_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def v_cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def v_len(a):
    return math.sqrt(v_dot(a, a))


def v_normalize(a):
    n = v_len(a)
    if n < EPS:
        return (0.0, 0.0, 0.0)
    return (a[0] / n, a[1] / n, a[2] / n)


# ---------------------------------------------------------------------------
# 4x4 matrices, row major
# ---------------------------------------------------------------------------

def mat_identity():
    return (1.0, 0.0, 0.0, 0.0,
            0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0,
            0.0, 0.0, 0.0, 1.0)


def mat_mul(a, b):
    out = [0.0] * 16
    for i in range(4):
        for j in range(4):
            s = 0.0
            for k in range(4):
                s += a[i * 4 + k] * b[k * 4 + j]
            out[i * 4 + j] = s
    return tuple(out)


def mat_translate(x, y, z):
    return (1.0, 0.0, 0.0, float(x),
            0.0, 1.0, 0.0, float(y),
            0.0, 0.0, 1.0, float(z),
            0.0, 0.0, 0.0, 1.0)


def mat_scale(x, y, z):
    return (float(x), 0.0, 0.0, 0.0,
            0.0, float(y), 0.0, 0.0,
            0.0, 0.0, float(z), 0.0,
            0.0, 0.0, 0.0, 1.0)


def _rot_axis(axis, deg):
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    if axis == "x":
        return (1.0, 0.0, 0.0, 0.0,
                0.0, c, -s, 0.0,
                0.0, s, c, 0.0,
                0.0, 0.0, 0.0, 1.0)
    if axis == "y":
        return (c, 0.0, s, 0.0,
                0.0, 1.0, 0.0, 0.0,
                -s, 0.0, c, 0.0,
                0.0, 0.0, 0.0, 1.0)
    if axis == "z":
        return (c, -s, 0.0, 0.0,
                s, c, 0.0, 0.0,
                0.0, 0.0, 1.0, 0.0,
                0.0, 0.0, 0.0, 1.0)
    raise ValueError("axis must be x, y or z")


def mat_rotate(rx=0.0, ry=0.0, rz=0.0):
    """Extrinsic rotation, applied as Z * Y * X, in degrees."""
    return mat_mul(mat_mul(_rot_axis("z", rz), _rot_axis("y", ry)),
                   _rot_axis("x", rx))


def mat_mirror(axis):
    if axis == "x":
        return mat_scale(-1.0, 1.0, 1.0)
    if axis == "y":
        return mat_scale(1.0, -1.0, 1.0)
    if axis == "z":
        return mat_scale(1.0, 1.0, -1.0)
    raise ValueError("axis must be x, y or z")


def mat_compose(translate=None, rotate=None, mirror=None, scale=None):
    m = mat_identity()
    if scale:
        m = mat_mul(mat_scale(*scale), m)
    if mirror:
        m = mat_mul(mat_mirror(mirror), m)
    if rotate:
        m = mat_mul(mat_rotate(*rotate), m)
    if translate:
        m = mat_mul(mat_translate(*translate), m)
    return m


def mat_apply(m, v):
    x, y, z = v[0], v[1], v[2]
    return (m[0] * x + m[1] * y + m[2] * z + m[3],
            m[4] * x + m[5] * y + m[6] * z + m[7],
            m[8] * x + m[9] * y + m[10] * z + m[11])


def mat_det3(m):
    a, b, c = m[0], m[1], m[2]
    d, e, f = m[4], m[5], m[6]
    g, h, i = m[8], m[9], m[10]
    return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)


# ---------------------------------------------------------------------------
# triangle mesh
# ---------------------------------------------------------------------------

class Mesh:
    """A triangle soup: vertex list plus zero-indexed triangles.

    Optional ``face_materials`` holds one material key (or ``None``) per
    triangle, enabling multi-material parts without breaking the classic
    two-argument ``Mesh(verts, tris)`` contract.
    """

    __slots__ = ("verts", "tris", "face_materials")

    def __init__(self, verts=None, tris=None, face_materials=None):
        self.verts = list(verts or [])
        self.tris = [tuple(int(i) for i in t) for t in (tris or [])]
        self.face_materials = list(face_materials) if face_materials is not None else None

    # -- composition -------------------------------------------------------
    def add(self, other):
        off = len(self.verts)
        self.verts.extend(other.verts)
        self.tris.extend((a + off, b + off, c + off) for (a, b, c) in other.tris)
        fm_self = self.face_materials
        fm_other = getattr(other, "face_materials", None)
        if fm_self is None and fm_other is None:
            pass
        else:
            a_list = list(fm_self) if fm_self is not None else [None] * (len(self.tris) - len(other.tris))
            b_list = list(fm_other) if fm_other is not None else [None] * len(other.tris)
            self.face_materials = a_list + b_list
        return self

    def transform(self, m):
        self.verts = [mat_apply(m, v) for v in self.verts]
        if mat_det3(m) < 0:
            self.flip()
        return self

    def flip(self):
        self.tris = [(a, c, b) for (a, b, c) in self.tris]
        return self

    # -- queries -----------------------------------------------------------
    def bounds(self):
        if not self.verts:
            return ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        xs = [v[0] for v in self.verts]
        ys = [v[1] for v in self.verts]
        zs = [v[2] for v in self.verts]
        return ((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))

    def signed_volume(self):
        s = 0.0
        for (a, b, c) in self.tris:
            s += v_dot(self.verts[a], v_cross(self.verts[b], self.verts[c]))
        return s / 6.0

    def surface_area(self):
        s = 0.0
        for (a, b, c) in self.tris:
            s += 0.5 * v_len(v_cross(v_sub(self.verts[b], self.verts[a]),
                                     v_sub(self.verts[c], self.verts[a])))
        return s

    def edge_use(self):
        counts = {}
        for (a, b, c) in self.tris:
            for (u, v) in ((a, b), (b, c), (c, a)):
                if u == v:
                    continue
                key = (u, v) if u < v else (v, u)
                counts[key] = counts.get(key, 0) + 1
        return counts

    def boundary_edges(self):
        return [e for e, n in self.edge_use().items() if n == 1]

    def is_watertight(self):
        if not self.tris:
            return False
        return not self.boundary_edges()

    # -- repair ------------------------------------------------------------
    def fix_orientation(self):
        if self.tris and self.signed_volume() < 0:
            self.flip()
        return self

    def compact(self):
        """Drop vertices that no triangle references."""
        used = sorted({i for t in self.tris for i in t})
        remap = {old: new for new, old in enumerate(used)}
        self.verts = [self.verts[i] for i in used]
        self.tris = [tuple(remap[i] for i in t) for t in self.tris]
        return self

    def stats(self):
        lo, hi = self.bounds()
        return {
            "vertices": len(self.verts),
            "triangles": len(self.tris),
            "volume": round(self.signed_volume(), 6),
            "surface_area": round(self.surface_area(), 6),
            "watertight": self.is_watertight(),
            "boundary_edges": len(self.boundary_edges()),
            "bbox": {
                "min": [round(x, 6) for x in lo],
                "max": [round(x, 6) for x in hi],
            },
        }


def merge(meshes):
    out = Mesh()
    for m in meshes:
        out.add(m)
    return out


# ---------------------------------------------------------------------------
# 2D helpers
# ---------------------------------------------------------------------------

def signed_area(pts):
    s = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return s / 2.0


def clean_loop(poly):
    """Drop consecutive duplicates and the closing duplicate."""
    out = []
    for pt in poly:
        q = (float(pt[0]), float(pt[1]))
        if not out or abs(q[0] - out[-1][0]) > EPS or abs(q[1] - out[-1][1]) > EPS:
            out.append(q)
    while len(out) > 1 and abs(out[0][0] - out[-1][0]) <= EPS and abs(out[0][1] - out[-1][1]) <= EPS:
        out.pop()
    return out


def cross2(a, b, c):
    """Twice the signed area of triangle abc: positive means a left turn."""
    return (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])


def point_in_tri(p, a, b, c):
    return (cross2(a, b, p) > EPS and cross2(b, c, p) > EPS and cross2(c, a, p) > EPS)


def _bridge(ring, hole, pts):
    best = None
    for i, oi in enumerate(ring):
        ox, oy = pts[oi]
        for j, hj in enumerate(hole):
            hx, hy = pts[hj]
            d = (ox - hx) * (ox - hx) + (oy - hy) * (oy - hy)
            if best is None or d < best[0]:
                best = (d, i, j)
    if best is None:
        return ring
    _, i, j = best
    return ring[: i + 1] + hole[j:] + hole[: j + 1] + ring[i:]


def _ear_clip(ring, pts):
    idx = list(ring)
    # Candidates are walked in x order and only the slice that overlaps the
    # candidate triangle is visited: the containment test is the whole cost of
    # this loop, and most of the ring is nowhere near a given ear.
    order = sorted(idx, key=lambda pid: pts[pid][0])
    xs = [pts[pid][0] for pid in order]
    live = {}
    for pid in idx:
        live[pid] = live.get(pid, 0) + 1
    tris = []
    guard = 0
    limit = 8 * len(idx) + 200
    while len(idx) > 3 and guard < limit:
        guard += 1
        n = len(idx)
        cut = False
        for k in range(n):
            kprev = (k - 1) % n
            knext = (k + 1) % n
            ia = idx[kprev]
            ib = idx[k]
            ic = idx[knext]
            a, b, c = pts[ia], pts[ib], pts[ic]
            if cross2(a, b, c) <= EPS:
                continue
            x0 = x1 = a[0]
            y0 = y1 = a[1]
            for q in (b, c):
                if q[0] < x0:
                    x0 = q[0]
                elif q[0] > x1:
                    x1 = q[0]
                if q[1] < y0:
                    y0 = q[1]
                elif q[1] > y1:
                    y1 = q[1]
            blocked = False
            hi = bisect.bisect_right(xs, x1)
            for pos in range(bisect.bisect_left(xs, x0), hi):
                pid = order[pos]
                if pid == ia or pid == ib or pid == ic or live.get(pid, 0) == 0:
                    continue
                p = pts[pid]
                if p[1] < y0 or p[1] > y1:
                    continue
                if point_in_tri(p, a, b, c):
                    blocked = True
                    break
            if blocked:
                continue
            tris.append((ia, ib, ic))
            idx.pop(k)
            live[ib] -= 1
            cut = True
            break
        if not cut:
            break
    if len(idx) == 3:
        tris.append((idx[0], idx[1], idx[2]))
        return tris, True
    return tris, False


def triangulate(outer, holes=None):
    """Triangulate a polygon with holes.

    Returns (points, triangles, rings, complete). The rings keep the original
    boundary loops (outer plus every hole) as index lists, which is what the
    extruder needs to build side walls.
    """
    outer = clean_loop(outer)
    if len(outer) < 3:
        raise ValueError("profile needs at least 3 points")
    if abs(signed_area(outer)) <= EPS:
        raise ValueError("profile is degenerate")
    if signed_area(outer) < 0:
        outer.reverse()

    pts = list(outer)
    rings = [list(range(len(outer)))]

    hole_idx = []
    for raw in (holes or []):
        h = clean_loop(raw)
        if len(h) < 3 or abs(signed_area(h)) <= EPS:
            continue
        if signed_area(h) > 0:
            h.reverse()
        start = len(pts)
        pts.extend(h)
        idx = list(range(start, start + len(h)))
        rings.append(idx)
        hole_idx.append(idx)

    ring = list(range(len(outer)))
    for hidx in hole_idx:
        ring = _bridge(ring, hidx, pts)

    tris, complete = _ear_clip(ring, pts)
    return pts, tris, rings, complete


# ---------------------------------------------------------------------------
# solids
# ---------------------------------------------------------------------------

def box(sx, sy, sz, center=True):
    hx, hy, hz = sx / 2.0, sy / 2.0, sz / 2.0
    ox, oy, oz = (0.0, 0.0, 0.0) if center else (hx, hy, hz)
    verts = [
        (-hx + ox, -hy + oy, -hz + oz),
        (hx + ox, -hy + oy, -hz + oz),
        (hx + ox, hy + oy, -hz + oz),
        (-hx + ox, hy + oy, -hz + oz),
        (-hx + ox, -hy + oy, hz + oz),
        (hx + ox, -hy + oy, hz + oz),
        (hx + ox, hy + oy, hz + oz),
        (-hx + ox, hy + oy, hz + oz),
    ]
    tris = [
        (0, 2, 1), (0, 3, 2),
        (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4),
        (3, 7, 6), (3, 6, 2),
        (0, 4, 7), (0, 7, 3),
        (1, 2, 6), (1, 6, 5),
    ]
    return Mesh(verts, tris).fix_orientation()


def cylinder(radius, height, segments=64, inner_radius=0.0, z0=0.0):
    seg = max(3, int(segments))
    r = float(radius)
    h = float(height)
    ri = float(inner_radius or 0.0)
    if r <= 0 or h <= 0:
        raise ValueError("radius and height must be positive")
    if ri < 0 or ri >= r:
        raise ValueError("inner_radius must be >= 0 and smaller than radius")

    verts = []
    ob, ot, ib, it = [], [], [], []
    for k in range(seg):
        ang = TAU * k / seg
        cx, cy = math.cos(ang), math.sin(ang)
        ob.append(len(verts)); verts.append((r * cx, r * cy, z0))
        ot.append(len(verts)); verts.append((r * cx, r * cy, z0 + h))
        if ri > 0:
            ib.append(len(verts)); verts.append((ri * cx, ri * cy, z0))
            it.append(len(verts)); verts.append((ri * cx, ri * cy, z0 + h))

    faces = []
    for k in range(seg):
        k2 = (k + 1) % seg
        faces.append((ob[k], ob[k2], ot[k2]))
        faces.append((ob[k], ot[k2], ot[k]))
        if ri > 0:
            faces.append((ib[k2], ib[k], it[k]))
            faces.append((ib[k2], it[k], it[k2]))

    if ri > 0:
        for k in range(seg):
            k2 = (k + 1) % seg
            # bottom annulus, normal -Z
            faces.append((ob[k], ib[k2], ob[k2]))
            faces.append((ob[k], ib[k], ib[k2]))
            # top annulus, normal +Z
            faces.append((ot[k], ot[k2], it[k2]))
            faces.append((ot[k], it[k2], it[k]))
    else:
        cb = len(verts)
        verts.append((0.0, 0.0, z0))
        ct = len(verts)
        verts.append((0.0, 0.0, z0 + h))
        for k in range(seg):
            k2 = (k + 1) % seg
            faces.append((cb, ob[k2], ob[k]))
            faces.append((ct, ot[k], ot[k2]))

    return Mesh(verts, faces).fix_orientation()


def extrude(outer, holes=None, height=1.0, z0=0.0):
    """Extrude a 2D profile, with optional holes, along +Z."""
    pts, tris, rings, complete = triangulate(outer, holes)
    n = len(pts)
    ztop = z0 + float(height)
    verts = [(x, y, z0) for (x, y) in pts] + [(x, y, ztop) for (x, y) in pts]

    faces = []
    for (a, b, c) in tris:
        faces.append((a, c, b))
        faces.append((n + a, n + b, n + c))
    for ring in rings:
        m = len(ring)
        for i in range(m):
            a = ring[i]
            b = ring[(i + 1) % m]
            faces.append((a, b, n + b))
            faces.append((a, n + b, n + a))

    mesh = Mesh(verts, faces).fix_orientation()
    return mesh, complete


def revolve(profile, segments=64, cap=True):
    """Revolve an (r, z) polyline around the Z axis."""
    seg = max(3, int(segments))
    prof = []
    for pt in profile:
        r, z = float(pt[0]), float(pt[1])
        if not prof or abs(r - prof[-1][0]) > EPS or abs(z - prof[-1][1]) > EPS:
            prof.append((r, z))
    if len(prof) < 2:
        raise ValueError("revolve profile needs at least 2 points")

    verts = []
    rings = []
    on_axis = []
    for (r, z) in prof:
        if abs(r) < EPS:
            i = len(verts)
            verts.append((0.0, 0.0, z))
            rings.append([i] * seg)
            on_axis.append(True)
        else:
            idxs = []
            for k in range(seg):
                ang = TAU * k / seg
                idxs.append(len(verts))
                verts.append((r * math.cos(ang), r * math.sin(ang), z))
            rings.append(idxs)
            on_axis.append(False)

    faces = []
    for i in range(len(prof) - 1):
        ra, rb = rings[i], rings[i + 1]
        for k in range(seg):
            k2 = (k + 1) % seg
            a0, a1 = ra[k], ra[k2]
            b0, b1 = rb[k], rb[k2]
            if a0 == a1 and b0 == b1:
                continue
            if a0 == a1:
                faces.append((a0, b1, b0))
            elif b0 == b1:
                faces.append((a0, a1, b1))
            else:
                faces.append((a0, a1, b1))
                faces.append((a0, b1, b0))

    if cap:
        if not on_axis[0]:
            c = len(verts)
            verts.append((0.0, 0.0, prof[0][1]))
            for k in range(seg):
                k2 = (k + 1) % seg
                faces.append((c, rings[0][k2], rings[0][k]))
        if not on_axis[-1]:
            c = len(verts)
            verts.append((0.0, 0.0, prof[-1][1]))
            for k in range(seg):
                k2 = (k + 1) % seg
                faces.append((c, rings[-1][k], rings[-1][k2]))

    return Mesh(verts, faces).fix_orientation()


def sphere(radius, segments=32, rings=16):
    """UV sphere centred on the origin."""
    seg = max(3, int(segments))
    rng = max(2, int(rings))
    r = float(radius)
    if r <= 0:
        raise ValueError("radius must be positive")
    verts = []
    ring_idx = []
    for i in range(rng + 1):
        phi = math.pi * i / rng
        z = -r * math.cos(phi)
        rr = r * math.sin(phi)
        if rr < EPS:
            idx = len(verts)
            verts.append((0.0, 0.0, z))
            ring_idx.append([idx] * seg)
        else:
            idxs = []
            for k in range(seg):
                ang = TAU * k / seg
                idxs.append(len(verts))
                verts.append((rr * math.cos(ang), rr * math.sin(ang), z))
            ring_idx.append(idxs)

    faces = []
    for i in range(rng):
        ra, rb = ring_idx[i], ring_idx[i + 1]
        for k in range(seg):
            k2 = (k + 1) % seg
            a0, a1 = ra[k], ra[k2]
            b0, b1 = rb[k], rb[k2]
            if a0 == a1 and b0 == b1:
                continue
            if a0 == a1:
                faces.append((a0, b1, b0))
            elif b0 == b1:
                faces.append((a0, a1, b1))
            else:
                faces.append((a0, a1, b1))
                faces.append((a0, b1, b0))
    return Mesh(verts, faces).fix_orientation()


def torus(major_radius, tube_radius, segments=48, tube_segments=24):
    """Torus around the Z axis."""
    big = float(major_radius)
    small = float(tube_radius)
    if big <= 0 or small <= 0:
        raise ValueError("radii must be positive")
    if small >= big:
        raise ValueError("tube_radius must be smaller than major_radius")
    seg = max(3, int(segments))
    tseg = max(3, int(tube_segments))
    verts = []
    for i in range(seg):
        u = TAU * i / seg
        cu, su = math.cos(u), math.sin(u)
        for j in range(tseg):
            v = TAU * j / tseg
            rr = big + small * math.cos(v)
            verts.append((rr * cu, rr * su, small * math.sin(v)))
    faces = []
    for i in range(seg):
        i2 = (i + 1) % seg
        for j in range(tseg):
            j2 = (j + 1) % tseg
            a = i * tseg + j
            b = i2 * tseg + j
            c = i2 * tseg + j2
            d = i * tseg + j2
            faces.append((a, b, c))
            faces.append((a, c, d))
    return Mesh(verts, faces).fix_orientation()


def prism(sides, radius, height, z0=0.0):
    """Regular prism: a polygon with the given circumradius, extruded along Z."""
    n = max(3, int(sides))
    r = float(radius)
    if r <= 0:
        raise ValueError("radius must be positive")
    ring = [[r * math.cos(TAU * k / n), r * math.sin(TAU * k / n)] for k in range(n)]
    mesh, _complete = extrude(ring, None, height, z0)
    return mesh


def cone(radius_bottom, radius_top, height, segments=64):
    """Truncated cone (a cylinder when both radii match, a cone when top is 0)."""
    rb = float(radius_bottom)
    rt = float(radius_top)
    h = float(height)
    if rb <= 0 or h <= 0:
        raise ValueError("bottom radius and height must be positive")
    if rt < 0 or rt >= 1e9:
        raise ValueError("top radius must be >= 0")
    return revolve([[rb, 0.0], [rt, h]], segments, cap=True)
