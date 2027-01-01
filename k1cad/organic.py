"""Organic and smooth-surface mesh kernels in pure Python (stdlib only).

These operators close K1CAD's classic gap between engineering primitives and
sculptural / character / organic assets, without needing Blender, OpenCascade or
any third-party numerical package:

  * ellipsoid / capsule    - smooth base volumes
  * sweep                  - parallel-transport spline sweep with taper, twist,
                             elliptical or custom profile and closed loops
  * subdivide_loop         - Loop subdivision of triangle meshes (preserves
                             per-face materials and watertight topology)
  * smooth_fuse            - analytic SDF smooth union/subtraction evaluated on a
                             locally bounded voxel field and extracted with
                             Marching Tetrahedra using a shared edge cache so
                             the resulting mesh is manifold and watertight.
"""

from __future__ import annotations

import math

from . import geom
from .geom import Mesh, v_cross, v_dot, v_len, v_normalize, v_sub

SQRT2_INV = 0.7071067811865476
BIG_OUT = 1e30


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _mul(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def ellipsoid(radii, segments=32, rings=16):
    """Ellipsoid centered at origin with radii [rx, ry, rz]."""
    rx, ry, rz = (float(radii[0]), float(radii[1]), float(radii[2]))
    if rx <= 0 or ry <= 0 or rz <= 0:
        raise ValueError("ellipsoid radii must be positive")
    m = geom.sphere(1.0, int(segments), int(rings))
    m.verts = [(v[0] * rx, v[1] * ry, v[2] * rz) for v in m.verts]
    return m.fix_orientation()


def capsule(radius, length, segments=32, rings=8):
    """Capsule along local Z, centred on origin.

    Total tip-to-tip height is ``length + 2*radius`` (``length`` is the straight
    cylinder section). Uses K1's watertight revolve topology with pole rings.
    """
    r = float(radius)
    hl = max(0.0, float(length)) * 0.5
    if r <= 0:
        raise ValueError("capsule radius must be positive")
    seg_r = max(2, int(rings))
    seg_a = max(8, int(segments))
    prof = [(0.0, -hl - r)]
    for j in range(1, seg_r + 1):
        ang = -math.pi * 0.5 + (math.pi * 0.5) * (j / seg_r)
        prof.append((r * math.cos(ang), -hl + r * math.sin(ang)))
    if hl > 1e-6:
        prof.append((r, hl))
    for j in range(1, seg_r):
        ang = (math.pi * 0.5) * (j / seg_r)
        prof.append((r * math.cos(ang), hl + r * math.sin(ang)))
    prof.append((0.0, hl + r))
    return geom.revolve(prof, segments=seg_a, cap=False).fix_orientation()


# ---------------------------------------------------------------------------
# Spline sampling and parallel-transport sweep
# ---------------------------------------------------------------------------

def _catmull_point(p0, p1, p2, p3, t):
    t2 = t * t
    t3 = t2 * t
    out = []
    for i in range(3):
        v = 0.5 * ((2.0 * p1[i])
                   + (-p0[i] + p2[i]) * t
                   + (2.0 * p0[i] - 5.0 * p1[i] + 4.0 * p2[i] - p3[i]) * t2
                   + (-p0[i] + 3.0 * p1[i] - 3.0 * p2[i] + p3[i]) * t3)
        out.append(v)
    return tuple(out)


def sample_path(points, steps=10, closed=False, curve="catmull"):
    """Sample a 3D polyline or Catmull-Rom spline into dense centerline points."""
    clean = []
    for p in points:
        q = (float(p[0]), float(p[1]), float(p[2]))
        if not clean or v_len(_sub(q, clean[-1])) > 1e-6:
            clean.append(q)
    if closed and len(clean) > 1 and v_len(_sub(clean[0], clean[-1])) <= 1e-6:
        clean.pop()
    if len(clean) < 2:
        raise ValueError("sweep path needs at least 2 distinct points")

    st = max(1, int(steps))
    out = []
    n = len(clean)
    if closed:
        if curve == "catmull" and n >= 3:
            for i in range(n):
                p0, p1, p2, p3 = clean[(i - 1) % n], clean[i], clean[(i + 1) % n], clean[(i + 2) % n]
                for k in range(st):
                    out.append(_catmull_point(p0, p1, p2, p3, k / float(st)))
        else:
            for i in range(n):
                a, b = clean[i], clean[(i + 1) % n]
                for k in range(st):
                    t = k / float(st)
                    out.append((a[0] + (b[0] - a[0]) * t,
                                a[1] + (b[1] - a[1]) * t,
                                a[2] + (b[2] - a[2]) * t))
    else:
        if curve == "catmull" and n >= 3:
            ghost_first = _add(_mul(clean[0], 2.0), _mul(clean[1], -1.0))
            ghost_last = _add(_mul(clean[-1], 2.0), _mul(clean[-2], -1.0))
            padded = [ghost_first] + clean + [ghost_last]
            for i in range(1, n):
                p0, p1, p2, p3 = padded[i - 1], padded[i], padded[i + 1], padded[i + 2]
                for k in range(st):
                    out.append(_catmull_point(p0, p1, p2, p3, k / float(st)))
            out.append(clean[-1])
        else:
            for i in range(n - 1):
                a, b = clean[i], clean[i + 1]
                for k in range(st):
                    t = k / float(st)
                    out.append((a[0] + (b[0] - a[0]) * t,
                                a[1] + (b[1] - a[1]) * t,
                                a[2] + (b[2] - a[2]) * t))
            out.append(clean[-1])
    return out


def _cross_sec_profile(radius, sides, profile):
    if profile:
        pts = []
        for p in profile:
            q = (float(p[0]), float(p[1]))
            if not pts or math.hypot(q[0] - pts[-1][0], q[1] - pts[-1][1]) > 1e-7:
                pts.append(q)
        if len(pts) > 1 and math.hypot(pts[0][0] - pts[-1][0], pts[0][1] - pts[-1][1]) <= 1e-7:
            pts.pop()
        if len(pts) < 3:
            raise ValueError("sweep profile needs at least 3 non-collinear points")
        # Ensure CCW orientation in (u, v) so cross-section outward frame holds.
        area = 0.0
        for i in range(len(pts)):
            u1, v1 = pts[i]
            u2, v2 = pts[(i + 1) % len(pts)]
            area += u1 * v2 - u2 * v1
        if area < 0:
            pts.reverse()
        return pts
    n = max(3, int(sides))
    return [(math.cos(2.0 * math.pi * k / n), math.sin(2.0 * math.pi * k / n)) for k in range(n)]


def _interp_radius_keys(keys, s):
    """Smooth monotone-preserving Catmull/Hermite interpolation over [[s, scale], ...]."""
    pts = sorted((float(k[0]), max(0.0, float(k[1]))) for k in keys)
    if s <= pts[0][0]:
        return pts[0][1]
    if s >= pts[-1][0]:
        return pts[-1][1]
    j = 0
    while j < len(pts) - 2 and s > pts[j + 1][0]:
        j += 1
    s1, y1 = pts[j]
    s2, y2 = pts[j + 1]
    s0, y0 = pts[j - 1] if j > 0 else (s1 - (s2 - s1), 2.0 * y1 - y2)
    s3, y3 = pts[j + 2] if j + 2 < len(pts) else (s2 + (s2 - s1), 2.0 * y2 - y1)
    span = max(1e-6, s2 - s1)
    t = (s - s1) / span
    m1 = (y2 - y0) / max(1e-6, s2 - s0) * span
    m2 = (y3 - y1) / max(1e-6, s3 - s1) * span
    t2 = t * t
    t3 = t2 * t
    val = ((2.0 * t3 - 3.0 * t2 + 1.0) * y1 + (t3 - 2.0 * t2 + t) * m1
           + (-2.0 * t3 + 3.0 * t2) * y2 + (t3 - t2) * m2)
    return max(0.0, val)


def sweep(path, radius=10.0, sides=24, steps=10, taper=None, twist=0.0,
          ellipse=None, profile=None, closed=False, cap=True, curve="catmull",
          radius_keys=None, scales=None, ellipse_keys=None):
    """Sweep a circular/elliptical/custom cross-section along a 3D spline.

    Uses parallel-transport frames to avoid twist artifacts, supports taper
    ``[s0, s1]`` (including tip-to-zero taper via shared pole vertices), twist in
    degrees over total length, elliptical ratio ``[eu, ev]`` and closed paths.

    Extended native fields:
      * radius_keys: ``[[s_frac, scale], ...]`` non-uniform muscle profile curve.
      * scales: ``{"rows", "cols", "height", "belly_half_deg", "belly_depth"}``
        staggered 3D overlapping scale domes + ventral belly scutes displaced
        radially on the tube grid (topology unchanged -> stays watertight).
    """
    centers = sample_path(path, steps=steps, closed=closed, curve=curve)
    m = len(centers)
    if m < 2:
        raise ValueError("sweep path too short after sampling")

    prof = _cross_sec_profile(radius, sides, profile)
    s_len = len(prof)
    eu, ev = (float(ellipse[0]), float(ellipse[1])) if ellipse else (1.0, 1.0)
    t0, t1 = (float(taper[0]), float(taper[1])) if taper else (1.0, 1.0)

    sc_cfg = scales if isinstance(scales, dict) else None
    sc_rows = max(4.0, float(sc_cfg.get("rows", 64))) if sc_cfg else 0.0
    sc_cols = max(6.0, float(sc_cfg.get("cols", 24))) if sc_cfg else 0.0
    sc_height = float(sc_cfg.get("height", 1.5)) if sc_cfg else 0.0
    sc_belly_half = float(sc_cfg.get("belly_half_deg", 0.0)) if sc_cfg else 0.0
    sc_belly_depth = float(sc_cfg.get("belly_depth", sc_height * 0.75)) if sc_cfg else 0.0
    sc_engraved = bool(sc_cfg.get("engraved", False)) if sc_cfg else False
    sc_f0 = max(0.0, float(sc_cfg.get("start_frac", 0.0))) if sc_cfg else 0.0
    sc_f1 = min(1.0, float(sc_cfg.get("end_frac", 1.0))) if sc_cfg else 1.0
    sc_gw = max(0.02, min(0.6, float(sc_cfg.get("groove_width", 0.13)))) if sc_cfg else 0.13
    sc_rib = float(sc_cfg.get("belly_rings", 0.0)) if sc_cfg else 0.0
    ek_pts = [(float(k[0]), float(k[1]), float(k[2])) for k in ellipse_keys] if ellipse_keys else None

    # Tangents by central differences.
    tangents = []
    for i in range(m):
        if closed:
            prev_c, next_c = centers[(i - 1) % m], centers[(i + 1) % m]
        else:
            prev_c = centers[i - 1] if i > 0 else centers[i]
            next_c = centers[i + 1] if i < m - 1 else centers[i]
        tvec = _sub(next_c, prev_c)
        if v_len(tvec) < 1e-9:
            tvec = tangents[-1] if tangents else (0.0, 0.0, 1.0)
        tangents.append(v_normalize(tvec))

    # Initial normal orthogonal to first tangent.
    ref = (1.0, 0.0, 0.0) if abs(tangents[0][0]) < 0.85 else (0.0, 1.0, 0.0)
    nvec = v_normalize(_sub(ref, _mul(tangents[0], v_dot(ref, tangents[0]))))

    L_sweep = 0.0
    for _k in range(len(centers) - 1):
        L_sweep += v_len(_sub(centers[_k + 1], centers[_k]))
    row_pitch_mm = (L_sweep / sc_rows) if (sc_engraved and sc_rows > 0) else 4.2

    verts = []
    rings = []
    on_pole = []
    twist_rad_total = math.radians(float(twist))

    for i in range(m):
        tvec = tangents[i]
        # Parallel transport: project previous normal onto plane orthogonal to t.
        nvec = _sub(nvec, _mul(tvec, v_dot(nvec, tvec)))
        if v_len(nvec) < 1e-9:
            ref = (1.0, 0.0, 0.0) if abs(tvec[0]) < 0.85 else (0.0, 1.0, 0.0)
            nvec = _sub(ref, _mul(tvec, v_dot(ref, tvec)))
        nvec = v_normalize(nvec)
        bvec = v_normalize(v_cross(tvec, nvec))

        frac = (i / float(m)) if closed else (i / float(max(m - 1, 1)))
        sc = _interp_radius_keys(radius_keys, frac) if radius_keys else max(0.0, t0 + (t1 - t0) * frac)
        if ek_pts:
            euk = [[p[0], p[1]] for p in ek_pts]
            evk = [[p[0], p[2]] for p in ek_pts]
            eu_i, ev_i = _interp_radius_keys(euk, frac), _interp_radius_keys(evk, frac)
        else:
            eu_i, ev_i = eu, ev
        c = centers[i]
        # Determine ventral (belly) direction from gravity (-Z) in (nvec, bvec) plane
        # Continuous sagittal ventral vector in world XZ plane: rotate tangent -90 deg -> (t_z, 0, -t_x).
        # Horizontal trunk t=(1,0,0) -> (0,0,-1) belly down; vertical neck t=(0,0,1) -> (1,0,0) throat forward.
        vu = tvec[2] * nvec[0] - tvec[0] * nvec[2]
        vv = tvec[2] * bvec[0] - tvec[0] * bvec[2]
        if vu * vu + vv * vv > 1e-8:
            belly_c_deg = math.degrees(math.atan2(vv, vu))
        else:
            belly_c_deg = -90.0
        belly_is_n = False
        if sc < 1e-6:
            idx = len(verts)
            verts.append(c)
            rings.append([idx] * s_len)
            on_pole.append(True)
        else:
            idxs = []
            tw = twist_rad_total * frac
            ct, st = math.cos(tw), math.sin(tw)
            # Scale lattice phase along body (wrap around s so scales stay crisp)
            r_pos = frac * sc_rows
            row_idx = int(math.floor(r_pos))
            r_fr = r_pos - row_idx
            row_odd = 0.5 if (row_idx & 1) else 0.0
            belly_plate_phase = (frac * sc_rows * 1.1) % 1.0
            if belly_plate_phase < 0.16:
                plate_k = belly_plate_phase / 0.16
            elif belly_plate_phase > 0.84:
                plate_k = (1.0 - belly_plate_phase) / 0.16
            else:
                plate_k = 1.0
            belly_disp_base = sc_belly_depth * (0.35 + 0.65 * plate_k)

            for k_idx, (pu, pv) in enumerate(prof):
                # Rotate profile point by twist, then scale by ellipse & taper.
                ru0 = (pu * ct - pv * st) * sc * eu_i * radius
                rv0 = (pu * st + pv * ct) * sc * ev_i * radius
                px = c[0] + nvec[0] * ru0 + bvec[0] * rv0
                py = c[1] + nvec[1] * ru0 + bvec[1] * rv0
                pz = c[2] + nvec[2] * ru0 + bvec[2] * rv0

                if sc_cfg and sc_height != 0.0 and (sc_f0 <= frac <= sc_f1):
                    u_circ = k_idx / float(s_len)
                    c_fr = (u_circ * sc_cols + row_odd) % 1.0
                    dx_s = (c_fr - 0.5) * 2.0
                    dy_s = (r_fr - 0.40) / 0.60
                    rd2 = dx_s * dx_s + dy_s * dy_s
                    dome = math.sqrt(max(0.0, 1.0 - rd2)) if rd2 < 1.0 else 0.0
                    ridge = 0.22 * math.exp(-((math.sqrt(rd2) - 0.84) / 0.10) ** 2)
                    if sc_engraved:
                        # Exact grid-aligned crescent `(` (convex toward tail -axial, opening toward head +axial).
                        # With sides = 12*cols, dx_s lands on exact multiples of 1/6 on EVERY row (row_odd=0.5 shifts by 6 vertices).
                        # Active 9 vertices at |dx_s| <= 2/3 follow a parabola r_arc in [0.28, 0.62] (far from row boundary 0/1!).
                        edge_f = 1.0
                        if frac - sc_f0 < 0.02:
                            edge_f = max(0.0, (frac - sc_f0) / 0.02)
                        elif sc_f1 - frac < 0.02:
                            edge_f = max(0.0, (sc_f1 - frac) / 0.02)
                        ax_d = abs(dx_s)
                        if ax_d > 0.70:
                            g = 0.0
                        else:
                            r_arc = 0.28 + 0.765 * dx_s * dx_s
                            # physical groove sigma from sc_gw (mm) converted into r_fr fraction
                            sig_fr = max(0.015, sc_gw / max(row_pitch_mm, 0.5))
                            g = math.exp(-((r_fr - r_arc) / sig_fr) ** 2) * edge_f
                        disp_body = -sc_height * g
                    else:
                        fade_b = 1.0
                        if sc_f0 > 0.0 and frac - sc_f0 < 0.03:
                            fade_b = max(0.0, (frac - sc_f0) / 0.03)
                        if sc_f1 < 1.0 and sc_f1 - frac < 0.03:
                            fade_b = min(fade_b, max(0.0, (sc_f1 - frac) / 0.03))
                        disp_body = sc_height * (dome * 0.88 + ridge) * fade_b

                    ang_deg = math.degrees(math.atan2(rv0, ru0))
                    dang = abs((ang_deg - belly_c_deg + 180.0) % 360.0 - 180.0)
                    if sc_engraved and sc_belly_half > 0.0:
                        # Smooth ventral fade of engraving depth to ZERO over 22 deg band; NEVER add positive belly plates
                        # (previous bdisp positive plates with phase*1.1 caused rectangular brick/mahjong banding on neck).
                        fade_bw = 22.0
                        raw_b = max(0.0, min(1.0, (dang - sc_belly_half) / fade_bw))
                        fade_s = raw_b * raw_b * (3.0 - 2.0 * raw_b)
                        disp = disp_body * fade_s
                    elif sc_belly_half > 0.0 and dang < sc_belly_half + 5.0:
                        bw = 5.0
                        blend = max(0.0, min(1.0, (sc_belly_half + bw - dang) / bw))
                        disp = belly_disp_base * blend + disp_body * (1.0 - blend)
                    else:
                        disp = disp_body

                    rnorm = math.hypot(ru0, rv0)
                    if rnorm > 1e-9:
                        du_d = ru0 / rnorm
                        dv_d = rv0 / rnorm
                        px += (nvec[0] * du_d + bvec[0] * dv_d) * disp
                        py += (nvec[1] * du_d + bvec[1] * dv_d) * disp
                        pz += (nvec[2] * du_d + bvec[2] * dv_d) * disp

                idxs.append(len(verts))
                verts.append((px, py, pz))
            rings.append(idxs)
            on_pole.append(False)

    faces = []
    ring_pairs = m if closed else m - 1
    for i in range(ring_pairs):
        ra = rings[i]
        rb = rings[(i + 1) % m]
        for k in range(s_len):
            k2 = (k + 1) % s_len
            a0, a1 = ra[k], ra[k2]
            b0, b1 = rb[k], rb[k2]
            if a0 == a1 and b0 == b1:
                continue
            if a0 == a1:
                faces.append((a0, b1, b0))
            elif b0 == b1:
                faces.append((a0, a1, b1))
            else:
                faces.append((a0, b1, a1))
                faces.append((a0, b0, b1))

    if not closed and cap:
        if not on_pole[0]:
            c_idx = len(verts)
            verts.append(centers[0])
            for k in range(s_len):
                k2 = (k + 1) % s_len
                faces.append((c_idx, rings[0][k2], rings[0][k]))
        if not on_pole[-1]:
            c_idx = len(verts)
            verts.append(centers[-1])
            for k in range(s_len):
                k2 = (k + 1) % s_len
                faces.append((c_idx, rings[-1][k], rings[-1][k2]))

    return Mesh(verts, faces).compact().fix_orientation()




def _interp_curve_vals(keys, frac, default):
    """Piecewise linear interpolation of multi-value keys rows [s, v1, v2...]."""
    if not keys:
        return default
    rows = sorted((float(r[0]), [float(v) for v in r[1:]]) for r in keys)
    ncols = len(rows[0][1])
    if frac <= rows[0][0]:
        vals = rows[0][1]
    elif frac >= rows[-1][0]:
        vals = rows[-1][1]
    else:
        j = 0
        while j < len(rows) - 2 and frac > rows[j + 1][0]:
            j += 1
        s0, v0 = rows[j]
        s1, v1 = rows[j + 1]
        tt = (frac - s0) / max(1e-9, s1 - s0)
        vals = [a + (b - a) * tt for a, b in zip(v0, v1)]
    if len(vals) < len(default):
        vals = vals + list(default[len(vals):])
    return vals


def sculpt_loft(path, sections, sides=64, steps=10, curve="catmull",
                exp_keys=None, bumps=None, strokes=None, cap_start="round", cap_end="pole"):
    """Parametric sculptural cross-section loft with analytic local relief (bumps) and smooth normals.

    Pure standard-library analytic mesh (no voxel blur) for organic sculpting directly from AI agents.

    - ``sections``: ``[[s_frac, half_w, half_h, off_u?, off_v?], ...]`` cross-section half-width (along u lateral)
      and half-height (along v dorsal), plus optional section-center offsets in mm.
    - ``exp_keys``: ``[[s_frac, n] or [s_frac, n_top, n_bot], ...]`` superellipse exponent (2=ellipse, >2 squarer flat planes).
    - ``bumps``: list of sculptural relief items:
        * ``[s_c, theta_deg, amp_mm, sigma_s, sigma_theta_rad]`` localized Gaussian bump/pit on the (s, theta) surface.
        * ``[s0, theta_deg, amp_mm, ramp_s, sigma_theta_rad, s1]`` continuous longitudinal ridge/groove spanning
          ``s in [s0, s1]`` with smooth ramp of width ``ramp_s`` (fraction) at both ends.
      Angle ``theta_deg``: 0 = +u lateral side, 90 = +v dorsal top, -90 = ventral bottom, 180 = -u opposite flank.
    - ``cap_start`` / ``cap_end``: ``"pole"`` (sharp tip pole), ``"round"`` (smooth hemispherical dome), ``"flat"`` (flat fan cap).
    """
    hw_pts = []
    hh_pts = []
    ou_pts = []
    ov_pts = []
    sec_rows = []
    for row in sections:
        s_f = float(row[0])
        hw_v = float(row[1])
        hh_v = float(row[2])
        ou_v = float(row[3]) if len(row) > 3 else 0.0
        ov_v = float(row[4]) if len(row) > 4 else 0.0
        if hw_v <= 1e-4 or hh_v <= 1e-4:
            raise ValueError("sculpt_loft sections require positive half_w and half_h")
        sec_rows.append([s_f, hw_v, hh_v, ou_v, ov_v])

    ns = max(12, int(sides))
    ss = max(2, int(steps))

    # Sample centerline & build parallel-transport frames (nvec = u lateral, bvec = v dorsal)
    centers = sample_path(path, steps=ss, closed=False, curve=curve)
    m = len(centers)
    if m < 2:
        raise ValueError("sculpt_loft path too short")

    tangents = []
    for i in range(m):
        prev_c = centers[i - 1] if i > 0 else centers[i]
        next_c = centers[i + 1] if i < m - 1 else centers[i]
        tv = _sub(next_c, prev_c)
        if v_len(tv) < 1e-9:
            tv = tangents[-1] if tangents else (1.0, 0.0, 0.0)
        tangents.append(v_normalize(tv))

    # Initial nvec from lateral Y axis (0,1,0) projected orthogonal to tangent for XZ-planar paths
    ref_lat = (0.0, 1.0, 0.0) if abs(tangents[0][1]) < 0.9 else (1.0, 0.0, 0.0)
    nvec0 = _sub(ref_lat, _mul(tangents[0], v_dot(ref_lat, tangents[0])))
    if v_len(nvec0) < 1e-9:
        nvec0 = (1.0, 0.0, 0.0)
    nvec0 = v_normalize(nvec0)

    cum = [0.0]
    for i in range(1, m):
        cum.append(cum[-1] + v_len(_sub(centers[i], centers[i - 1])))
    L_total = max(1e-9, cum[-1])

    frames = []
    nv = nvec0
    for i in range(m):
        tv = tangents[i]
        nv = _sub(nv, _mul(tv, v_dot(nv, tv)))
        if v_len(nv) < 1e-9:
            nv = nvec0
        nv = v_normalize(nv)
        bv = v_normalize(v_cross(tv, nv))
        s_i = cum[i] / L_total
        hw_i, hh_i, ou_i, ov_i = _interp_curve_vals(sec_rows, s_i, [10.0, 10.0, 0.0, 0.0])
        frames.append((centers[i], nv, bv, tv, s_i, hw_i, hh_i, ou_i, ov_i))

    # Expand with smooth end caps into station list: (center, nv, bv, tv, s_eff, hw, hh, ou, ov, is_pole)
    stations = []
    # Start cap
    c0, nv0, bv0, tv0, _, hw0, hh0, ou0, ov0 = frames[0]
    cap_s = str(cap_start)
    if cap_s == "round":
        r_cap = min(hw0, hh0) * 0.9
        n_cap = 8
        # Single pole at hemisphere tip, then smooth rings back to base (no degenerate tiny ring!)
        stations.append((_sub(c0, _mul(tv0, r_cap)), nv0, bv0, tv0, 0.0, 1.0, 1.0, 0.0, 0.0, True))
        for k in range(n_cap - 1, 0, -1):
            phi = (k / float(n_cap)) * (math.pi * 0.5)
            sc_r = math.cos(phi)
            cp = _sub(c0, _mul(tv0, r_cap * math.sin(phi)))
            stations.append((cp, nv0, bv0, tv0, 0.0, hw0 * sc_r, hh0 * sc_r, ou0 * sc_r, ov0 * sc_r, False))
    elif cap_s == "pole":
        stations.append((_sub(c0, _mul(tv0, min(hw0, hh0) * 0.8)), nv0, bv0, tv0, 0.0, 1.0, 1.0, 0.0, 0.0, True))
    for fr in frames:
        c, nvv, bvv, tv, s_i, hw_i, hh_i, ou_i, ov_i = fr
        stations.append((c, nvv, bvv, tv, s_i, hw_i, hh_i, ou_i, ov_i, False))
    # End cap
    cL, nvL, bvL, tvL, sL, hwL, hhL, ouL, ovL = frames[-1]
    cap_e = str(cap_end)
    if cap_e == "round":
        r_cap = min(hwL, hhL) * 0.95
        n_cap = 8
        for k in range(1, n_cap + 1):
            phi = (k / float(n_cap)) * (math.pi * 0.5)
            sc_r = math.cos(phi)
            if k == n_cap:
                cp = _add(cL, _mul(tvL, r_cap))
                stations.append((cp, nvL, bvL, tvL, 1.0, 1.0, 1.0, 0.0, 0.0, True))
            else:
                cp = _add(cL, _mul(tvL, r_cap * math.sin(phi)))
                stations.append((cp, nvL, bvL, tvL, 1.0, max(1e-4, hwL * sc_r), max(1e-4, hhL * sc_r), ouL * sc_r, ovL * sc_r, False))
    elif cap_e == "pole":
        # extend pole slightly along tangent by 0.6*min(hw,hh) for clean beak point
        stations.append((_add(cL, _mul(tvL, min(hwL, hhL) * 0.6)), nvL, bvL, tvL, 1.0, 1.0, 1.0, 0.0, 0.0, True))

    n_st = len(stations)
    rings = []
    verts = []
    on_pole = []
    bump_list = [list(b) for b in (bumps or [])]
    # Precompile millimeter-coordinate relief strokes (polylines in XZ plane, symmetric on both flanks)
    stroke_list = []
    for st in (strokes or []):
        pts = [(float(p[0]), float(p[1])) for p in st["pts"]]
        if len(pts) < 2:
            continue
        cum = [0.0]
        for ii in range(1, len(pts)):
            cum.append(cum[-1] + math.hypot(pts[ii][0] - pts[ii-1][0], pts[ii][1] - pts[ii-1][1]))
        tot = max(1e-6, cum[-1])
        stroke_list.append((pts, cum, tot, float(st["amp"]), max(1e-4, float(st.get("width", 0.45))),
                            float(st.get("taper", 0.18)), float(st.get("side_max", 42.0)), float(st.get("side_fade", 10.0))))

    for st in stations:
        c, nvv, bvv, tv, s_i, hw_i, hh_i, ou_i, ov_i, is_pole = st
        if is_pole:
            idx = len(verts)
            verts.append(tuple(c))
            rings.append([idx] * ns)
            on_pole.append(True)
            continue
        idxs = []
        n_top, n_bot = (2.0, 2.0)
        if exp_keys:
            evs = _interp_curve_vals(exp_keys, s_i, [2.0, 2.0])
            n_top = max(0.8, min(8.0, evs[0]))
            n_bot = max(0.8, min(8.0, evs[1] if len(evs) > 1 else evs[0]))
        fade_amp = max(0.0, min(1.0, (min(hw_i, hh_i) - 0.35) / 0.5))
        for k in range(ns):
            th = 2.0 * math.pi * k / float(ns)
            ct, stt = math.cos(th), math.sin(th)
            n_exp = n_top if stt >= 0.0 else n_bot
            p_exp = 2.0 / n_exp
            uu = math.copysign(abs(ct) ** p_exp, ct)
            vv = math.copysign(abs(stt) ** p_exp, stt)
            u_mm = uu * hw_i + ou_i
            v_mm = vv * hh_i + ov_i
            # Outward normal in cross-section from superellipse gradient
            gu = math.copysign((abs(ct) ** max(0.05, p_exp - 1.0)) / max(hw_i, 0.05), ct) if abs(ct) > 1e-9 else 0.0
            gv = math.copysign((abs(stt) ** max(0.05, p_exp - 1.0)) / max(hh_i, 0.05), stt) if abs(stt) > 1e-9 else 0.0
            dvec = _add(_mul(nvv, gu), _mul(bvv, gv))
            if v_len(dvec) < 1e-9:
                dvec = _add(_mul(nvv, ct), _mul(bvv, stt))
            dvec = v_normalize(dvec)

            # Relief displacement from bumps
            disp = 0.0
            if bump_list and fade_amp > 0.0:
                th_deg = math.degrees(th)
                for b in bump_list:
                    b_th = float(b[1])
                    amp_b = float(b[2])
                    sig_s_b = float(b[3])
                    sig_th_b = max(1e-4, float(b[4]))
                    dang = abs((th_deg - b_th + 180.0) % 360.0 - 180.0)
                    dth_rad = math.radians(dang)
                    g_th = math.exp(-0.5 * (dth_rad / sig_th_b) ** 2)
                    if g_th < 1e-4:
                        continue
                    if len(b) >= 6:
                        # Longitudinal ridge from s0=b[0] to s1=b[5] with smooth ramp width sig_s_b
                        s_a = float(b[0])
                        s_b = float(b[5])
                        rw = max(1e-4, sig_s_b)
                        if s_i < s_a or s_i > s_b:
                            g_s = 0.0
                        else:
                            r_in = min(1.0, (s_i - s_a) / rw) if s_i < s_a + rw else 1.0
                            r_out = min(1.0, (s_b - s_i) / rw) if s_i > s_b - rw else 1.0
                            rr_a = r_in * r_in * (3.0 - 2.0 * r_in)
                            rr_b = r_out * r_out * (3.0 - 2.0 * r_out)
                            g_s = rr_a * rr_b
                    else:
                        g_s = math.exp(-0.5 * ((s_i - float(b[0])) / max(1e-4, sig_s_b)) ** 2)
                    disp += amp_b * g_s * g_th
            base_p = (c[0] + nvv[0] * u_mm + bvv[0] * v_mm,
                      c[1] + nvv[1] * u_mm + bvv[1] * v_mm,
                      c[2] + nvv[2] * u_mm + bvv[2] * v_mm)
            disp *= fade_amp
            if stroke_list and fade_amp > 0.0:
                th_d180 = math.degrees(th) % 180.0
                side_ang = min(th_d180, 180.0 - th_d180)
                if side_ang < 75.0:
                    px_s, pz_s = base_p[0], base_p[2]
                    for pts_s, cum_s, tot_s, amp_s, w_s, tap_s, smax_s, sfade_s in stroke_list:
                        best_d2 = 1e30
                        best_u = 0.0
                        for si in range(len(pts_s) - 1):
                            ax, az = pts_s[si]
                            bx, bz = pts_s[si + 1]
                            dx, dz = bx - ax, bz - az
                            l2 = dx * dx + dz * dz
                            if l2 < 1e-12:
                                proj = 0.0
                            else:
                                proj = ((px_s - ax) * dx + (pz_s - az) * dz) / l2
                                proj = 0.0 if proj < 0.0 else (1.0 if proj > 1.0 else proj)
                            qx = ax + dx * proj
                            qz = az + dz * proj
                            dd2 = (px_s - qx) ** 2 + (pz_s - qz) ** 2
                            if dd2 < best_d2:
                                best_d2 = dd2
                                best_u = (cum_s[si] + math.sqrt(l2) * proj) / tot_s
                        if best_d2 > (4.5 * w_s) ** 2:
                            continue
                        g_d = math.exp(-0.5 * (math.sqrt(best_d2) / w_s) ** 2)
                        t_lo = min(1.0, max(0.0, best_u / max(1e-4, tap_s)))
                        t_hi = min(1.0, max(0.0, (1.0 - best_u) / max(1e-4, tap_s)))
                        w_lo = t_lo * t_lo * (3.0 - 2.0 * t_lo)
                        w_hi = t_hi * t_hi * (3.0 - 2.0 * t_hi)
                        if side_ang <= smax_s:
                            g_side = 1.0
                        else:
                            us = min(1.0, (side_ang - smax_s) / max(1e-3, sfade_s))
                            us = 1.0 if us > 1.0 else us
                            g_side = 1.0 - (us * us * (3.0 - 2.0 * us))
                        disp += amp_s * g_d * w_lo * w_hi * g_side * fade_amp
            pp = _add(base_p, _mul(dvec, disp))
            idxs.append(len(verts))
            verts.append(tuple(pp))
        rings.append(idxs)
        on_pole.append(False)

    faces = []
    for i in range(n_st - 1):
        ra, rb = rings[i], rings[i + 1]
        for k in range(ns):
            k2 = (k + 1) % ns
            a0, a1 = ra[k], ra[k2]
            b0, b1 = rb[k], rb[k2]
            if a0 == a1 and b0 == b1:
                continue
            if a0 == a1:
                faces.append((a0, b1, b0))
            elif b0 == b1:
                faces.append((a0, a1, b1))
            else:
                faces.append((a0, b1, a1))
                faces.append((a0, b0, b1))

    # Cap flat ends if requested
    if str(cap_start) == "flat":
        ci = len(verts)
        verts.append(tuple(frames[0][0]))
        r0 = rings[0]
        for k in range(ns):
            k2 = (k + 1) % ns
            faces.append((ci, r0[k2], r0[k]))
    if str(cap_end) == "flat":
        ci = len(verts)
        verts.append(tuple(frames[-1][0]))
        rL = rings[-1]
        for k in range(ns):
            k2 = (k + 1) % ns
            faces.append((ci, rL[k], rL[k2]))

    return Mesh(verts, faces).compact().fix_orientation()


def _catmull_rom_val(p0, p1, p2, p3, t):
    t2 = t * t
    t3 = t2 * t
    return 0.5 * ((2.0 * p1) + (-p0 + p2) * t + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * t2 + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * t3)


def _sample_polyline_param(rows, t):
    """Uniform-parameter centripetal Catmull-Rom (alpha=0.5) interpolation of equally-indexed rows (no overshoot)."""
    k = len(rows)
    if k == 1:
        return tuple(rows[0])
    u = max(0.0, min(1.0, t)) * (k - 1)
    seg = min(k - 2, int(u))
    f = u - seg
    r0 = rows[max(0, seg - 1)]
    r1 = rows[seg]
    r2 = rows[seg + 1]
    r3 = rows[min(k - 1, seg + 2)]
    def tj(ti, pa, pb):
        d2 = sum((pb[d] - pa[d]) ** 2 for d in range(len(pa)))
        return ti + max(1e-6, d2 ** 0.25)
    t0 = 0.0
    t1 = tj(t0, r0, r1)
    t2 = tj(t1, r1, r2)
    t3 = tj(t2, r2, r3)
    tt = t1 + f * (t2 - t1)
    def lp(pa, pb, ta, tb):
        w = (tt - ta) / max(1e-9, tb - ta)
        return tuple(pa[d] * (1.0 - w) + pb[d] * w for d in range(len(pa)))
    a1 = lp(r0, r1, t0, t1)
    a2 = lp(r1, r2, t1, t2)
    a3 = lp(r2, r3, t2, t3)
    b1 = tuple(a1[d] * (t2 - tt) / max(1e-9, t2 - t0) + a2[d] * (tt - t0) / max(1e-9, t2 - t0) for d in range(len(a1)))
    b2 = tuple(a2[d] * (t3 - tt) / max(1e-9, t3 - t1) + a3[d] * (tt - t1) / max(1e-9, t3 - t1) for d in range(len(a2)))
    return tuple(b1[d] * (t2 - tt) / max(1e-9, t2 - t1) + b2[d] * (tt - t1) / max(1e-9, t2 - t1) for d in range(len(b1)))


def profile_loft(path, profiles, sides=96, steps=10, curve="catmull", bumps=None,
                 cap_start="round", cap_end="pole"):
    """Loft an arbitrary custom 2D non-convex profile contour (lips, mouth clefts, asymmetric cross-sections)
    along a 3D centerline as ONE continuous watertight C1 analytic skin (zero voxel artifacts, no stacked parts).

    - ``path``: K 3D centerline points (K >= 2).
    - ``profiles``: K closed-contour control lists ``[[u, v], ...]`` (one per path point, all with same count M >= 4
      and identical point ordering/winding). ``u`` is lateral (parallel-transported from +Y), ``v`` is dorsal normal.
      Non-convex concave contours are supported as long as each contour does not self-intersect.
    - ``bumps``: optional relief items ``[s_c, theta_deg, amp_mm, sigma_s, sigma_theta_rad]`` or
      ``[s0, theta_deg, amp_mm, ramp_s, sigma_theta_rad, s1]`` (theta: 0=+u, 90=+v, -90=-v, 180=-u) displaced along outward normal.
    - ``cap_start`` / ``cap_end``: ``"round" | "pole" | "flat"``.
    """
    if len(path) != len(profiles) or len(path) < 2:
        raise ValueError("profile_loft requires len(path) == len(profiles) >= 2")
    M = len(profiles[0])
    if M < 4:
        raise ValueError("profile_loft needs >=4 contour points per profile")
    def _seg_cross(a, b, c, d):
        def _cr(o, p, q):
            return (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])
        c1 = _cr(a, b, c)
        c2 = _cr(a, b, d)
        c3 = _cr(c, d, a)
        c4 = _cr(c, d, b)
        return (c1 * c2 < 0.0) and (c3 * c4 < 0.0)

    for r_i, row in enumerate(profiles):
        if len(row) != M:
            raise ValueError("profile_loft all profile rows must have identical point count")
        pts2 = [(float(pt[0]), float(pt[1])) for pt in row]
        for s1 in range(M):
            a1, b1 = pts2[s1], pts2[(s1 + 1) % M]
            for s2 in range(s1 + 2, M):
                if s1 == 0 and s2 == M - 1:
                    continue
                a2, b2 = pts2[s2], pts2[(s2 + 1) % M]
                if _seg_cross(a1, b1, a2, b2):
                    raise ValueError("profile_loft self-intersecting contour in profile row %d (segments %d and %d)" % (r_i, s1, s2))

    ss = max(2, int(steps))
    ns = max(16, int(sides))
    n_seg = len(path) - 1
    n_samp = n_seg * ss + 1
    ts = [i / float(n_samp - 1) for i in range(n_samp)]

    path_tuples = [tuple(float(c) for c in p) for p in path]
    prof_rows = [[(float(pt[0]), float(pt[1])) for pt in row] for row in profiles]

    centers = [_sample_polyline_param(path_tuples, t) for t in ts]
    profs_t = []
    for t in ts:
        # Interpolate each contour point index across sections using same parameter t
        row_pts = []
        for k_pt in range(M):
            col = [(prof_rows[s_i][k_pt][0], prof_rows[s_i][k_pt][1]) for s_i in range(len(prof_rows))]
            # Compute once outside inner loop would be faster; precompute below instead
            row_pts.append(col)
        profs_t.append(row_pts)

    # Precompute column series for speed
    col_series = [[(prof_rows[s_i][k_pt][0], prof_rows[s_i][k_pt][1]) for s_i in range(len(prof_rows))] for k_pt in range(M)]
    profs_ctrl_t = []
    for t in ts:
        profs_ctrl_t.append([_sample_polyline_param(col_series[k_pt], t) for k_pt in range(M)])

    # Parallel-transport frames along centers
    m = len(centers)
    tangents = []
    for i in range(m):
        prev_c = centers[i - 1] if i > 0 else centers[i]
        next_c = centers[i + 1] if i < m - 1 else centers[i]
        tv = _sub(next_c, prev_c)
        if v_len(tv) < 1e-9:
            tv = tangents[-1] if tangents else (1.0, 0.0, 0.0)
        tangents.append(v_normalize(tv))
    ref_lat = (0.0, 1.0, 0.0) if abs(tangents[0][1]) < 0.9 else (1.0, 0.0, 0.0)
    nv0 = _sub(ref_lat, _mul(tangents[0], v_dot(ref_lat, tangents[0])))
    if v_len(nv0) < 1e-9:
        nv0 = (1.0, 0.0, 0.0)
    nv0 = v_normalize(nv0)
    frames = []
    nv = nv0
    for i in range(m):
        tv = tangents[i]
        nv = _sub(nv, _mul(tv, v_dot(nv, tv)))
        if v_len(nv) < 1e-9:
            nv = nv0
        nv = v_normalize(nv)
        bv = v_normalize(v_cross(tv, nv))
        frames.append((centers[i], nv, bv, tv))

    def _cr_point_centripetal(p0, p1, p2, p3, u_param):
        # Barry-Goldman centripetal Catmull-Rom (alpha=0.5): guaranteed cusp-free, loop-free, non-overshooting
        alpha = 0.5
        def tj(ti, pa, pb):
            d = math.hypot(pb[0] - pa[0], pb[1] - pa[1])
            return ti + max(1e-6, d ** alpha)
        t0 = 0.0
        t1 = tj(t0, p0, p1)
        t2 = tj(t1, p1, p2)
        t3 = tj(t2, p2, p3)
        t = t1 + u_param * (t2 - t1)
        def lerp2(pa, pb, ta, tb):
            w = (t - ta) / max(1e-9, tb - ta)
            return (pa[0] * (1.0 - w) + pb[0] * w, pa[1] * (1.0 - w) + pb[1] * w)
        a1 = lerp2(p0, p1, t0, t1)
        a2 = lerp2(p1, p2, t1, t2)
        a3 = lerp2(p2, p3, t2, t3)
        b1 = lerp2(a1, a2, t0, t2)
        b2 = lerp2(a2, a3, t1, t3)
        return lerp2(b1, b2, t1, t2)

    def interp_closed_profile(ctrl, n_out):
        # 1) Dense centripetal Catmull-Rom sampling per segment -> cumulative arc-length table -> uniform arc-length resample!
        dense = []
        seg_counts = []
        for seg in range(M):
            p0 = ctrl[(seg - 1) % M]
            p1 = ctrl[seg % M]
            p2 = ctrl[(seg + 1) % M]
            p3 = ctrl[(seg + 2) % M]
            n_sub = 24
            pts_seg = []
            for si in range(n_sub):
                pts_seg.append(_cr_point_centripetal(p0, p1, p2, p3, si / float(n_sub)))
            seg_counts.append(pts_seg)
            dense.extend(pts_seg)
        dense.append(dense[0])
        cum_d = [0.0]
        for di in range(1, len(dense)):
            cum_d.append(cum_d[-1] + math.hypot(dense[di][0] - dense[di-1][0], dense[di][1] - dense[di-1][1]))
        tot_d = max(1e-9, cum_d[-1])
        out = []
        dj = 0
        for k in range(n_out):
            target_s = (k / float(n_out)) * tot_d
            while dj < len(cum_d) - 2 and cum_d[dj + 1] < target_s:
                dj += 1
            seg_len = max(1e-12, cum_d[dj + 1] - cum_d[dj])
            ft = (target_s - cum_d[dj]) / seg_len
            ft = 0.0 if ft < 0.0 else (1.0 if ft > 1.0 else ft)
            uu = dense[dj][0] + (dense[dj+1][0] - dense[dj][0]) * ft
            vv = dense[dj][1] + (dense[dj+1][1] - dense[dj][1]) * ft
            out.append((uu, vv))
        return out

    # Precompute 2D ring contours per frame
    rings_2d = [interp_closed_profile(pc, ns) for pc in profs_ctrl_t]

    def profile_centroid_2d(r2):
        return (sum(p[0] for p in r2) / ns, sum(p[1] for p in r2) / ns)

    # Build stations: (center3, nv, bv, tv, r2d_list, is_pole, s_i, fade_amp)
    stations = []
    c0, n0, b0, t0 = frames[0]
    r2_0 = rings_2d[0]
    uc0, vc0 = profile_centroid_2d(r2_0)
    dia0 = max(max(p[0] for p in r2_0) - min(p[0] for p in r2_0), max(p[1] for p in r2_0) - min(p[1] for p in r2_0), 1.0)
    if cap_start == "round":
        rc = dia0 * 0.32
        nc = 7
        stations.append((_sub(c0, _mul(t0, rc)), n0, b0, t0, [(uc0, vc0)] * ns, True, 0.0, 0.0))
        for k in range(nc - 1, 0, -1):
            phi = (k / float(nc)) * (math.pi * 0.5)
            sr = math.cos(phi)
            cp = _sub(c0, _mul(t0, rc * math.sin(phi)))
            rr = [(uc0 + (u - uc0) * sr, vc0 + (v - vc0) * sr) for u, v in r2_0]
            stations.append((cp, n0, b0, t0, rr, False, 0.0, 0.0))
    elif cap_start == "pole":
        stations.append((_sub(c0, _mul(t0, dia0 * 0.22)), n0, b0, t0, [(uc0, vc0)] * ns, True, 0.0, 0.0))
    for i, fr in enumerate(frames):
        stations.append((fr[0], fr[1], fr[2], fr[3], rings_2d[i], False, i / float(max(1, m - 1)), 1.0))
    cL, nL, bL, tL = frames[-1]
    r2_L = rings_2d[-1]
    ucL, vcL = profile_centroid_2d(r2_L)
    diaL = max(max(p[0] for p in r2_L) - min(p[0] for p in r2_L), max(p[1] for p in r2_L) - min(p[1] for p in r2_L), 0.5)
    if cap_end == "round":
        rc = diaL * 0.32
        nc = 7
        for k in range(1, nc + 1):
            phi = (k / float(nc)) * (math.pi * 0.5)
            sr = math.cos(phi)
            cp = _add(cL, _mul(tL, rc * math.sin(phi)))
            if k == nc:
                stations.append((cp, nL, bL, tL, [(ucL, vcL)] * ns, True, 1.0, 0.0))
            else:
                rr = [(ucL + (u - ucL) * sr, vcL + (v - vcL) * sr) for u, v in r2_L]
                stations.append((cp, nL, bL, tL, rr, False, 1.0, 0.0))
    elif cap_end == "pole":
        stations.append((_add(cL, _mul(tL, diaL * 0.20)), nL, bL, tL, [(ucL, vcL)] * ns, True, 1.0, 0.0))

    bump_list = [list(b) for b in (bumps or [])]
    rings_idx = []
    verts = []
    n_st = len(stations)
    for st in stations:
        c, nvv, bvv, tv, r2, is_pole, s_i, fade_amp = st
        if is_pole:
            idx = len(verts)
            verts.append(tuple(c))
            rings_idx.append([idx] * ns)
            continue
        # Smooth 2D normals via central differences along ring
        idxs = []
        for k in range(ns):
            u, v = r2[k]
            u_prev, v_prev = r2[(k - 1) % ns]
            u_next, v_next = r2[(k + 1) % ns]
            du = u_next - u_prev
            dv = v_next - v_prev
            # Profile points listed CCW in (u,v): outward normal = (dv, -du)
            n_u, n_v = dv, -du
            nl = math.hypot(n_u, n_v)
            if nl < 1e-9:
                n_u, n_v = u, v
                nl = max(1e-9, math.hypot(n_u, n_v))
            n_u /= nl
            n_v /= nl
            dvec = v_normalize(_add(_mul(nvv, n_u), _mul(bvv, n_v)))
            base_p = _add(c, _add(_mul(nvv, u), _mul(bvv, v)))
            disp = 0.0
            if bump_list and fade_amp > 0.0:
                # theta of point relative to ring centroid for smooth bump mapping
                uc_b = sum(pp[0] for pp in r2) / ns
                vc_b = sum(pp[1] for pp in r2) / ns
                th_deg = math.degrees(math.atan2(v - vc_b, u - uc_b))
                for b in bump_list:
                    b_th = float(b[1])
                    amp_b = float(b[2])
                    sig_s_b = float(b[3])
                    sig_th_b = max(1e-4, float(b[4]))
                    dang = abs((th_deg - b_th + 180.0) % 360.0 - 180.0)
                    g_th = math.exp(-0.5 * ((math.radians(dang)) / sig_th_b) ** 2)
                    if g_th < 1e-4:
                        continue
                    if len(b) >= 6:
                        s_a, s_b = float(b[0]), float(b[5])
                        rw = max(1e-4, sig_s_b)
                        if s_i < s_a or s_i > s_b:
                            g_s = 0.0
                        else:
                            r_in = min(1.0, (s_i - s_a) / rw) if s_i < s_a + rw else 1.0
                            r_out = min(1.0, (s_b - s_i) / rw) if s_i > s_b - rw else 1.0
                            g_s = (r_in * r_in * (3.0 - 2.0 * r_in)) * (r_out * r_out * (3.0 - 2.0 * r_out))
                    else:
                        g_s = math.exp(-0.5 * ((s_i - float(b[0])) / max(1e-4, sig_s_b)) ** 2)
                    disp += amp_b * g_s * g_th
            pp = _add(base_p, _mul(dvec, disp * fade_amp))
            idxs.append(len(verts))
            verts.append(tuple(pp))
        rings_idx.append(idxs)

    faces = []
    for i in range(n_st - 1):
        ra, rb = rings_idx[i], rings_idx[i + 1]
        for k in range(ns):
            k2 = (k + 1) % ns
            a0, a1 = ra[k], ra[k2]
            b0, b1 = rb[k], rb[k2]
            if a0 == a1 and b0 == b1:
                continue
            if a0 == a1:
                faces.append((a0, b1, b0))
            elif b0 == b1:
                faces.append((a0, a1, b1))
            else:
                faces.append((a0, b1, a1))
                faces.append((a0, b0, b1))
    if str(cap_start) == "flat":
        ci = len(verts)
        verts.append(tuple(frames[0][0]))
        r0 = rings_idx[0]
        for k in range(ns):
            k2 = (k + 1) % ns
            faces.append((ci, r0[k2], r0[k]))
    if str(cap_end) == "flat":
        ci = len(verts)
        verts.append(tuple(frames[-1][0]))
        rL = rings_idx[-1]
        for k in range(ns):
            k2 = (k + 1) % ns
            faces.append((ci, rL[k], rL[k2]))

    return Mesh(verts, faces).compact().fix_orientation()


# ---------------------------------------------------------------------------
# Loop subdivision (triangle meshes, material-preserving)
# ---------------------------------------------------------------------------

def subdivide_loop(mesh, iterations=1):
    """Apply Loop subdivision to a triangle mesh.

    Preserves orientation, topological manifoldness and ``face_materials``
    (child triangles inherit their parent triangle's material key).
    """
    verts = [tuple(v) for v in mesh.verts]
    tris = [tuple(t) for t in mesh.tris]
    fm = list(mesh.face_materials) if mesh.face_materials is not None else None

    iters = max(1, min(4, int(iterations)))
    for _ in range(iters):
        n_old = len(verts)
        edge_opposites = {}
        neighbors = [set() for _ in range(n_old)]
        boundary_neigh = [set() for _ in range(n_old)]
        edge_keys = []

        for (a, b, c) in tris:
            for (u, v, w) in ((a, b, c), (b, c, a), (c, a, b)):
                key = (u, v) if u < v else (v, u)
                if key not in edge_opposites:
                    edge_opposites[key] = [w]
                    neighbors[u].add(v)
                    neighbors[v].add(u)
                    edge_keys.append(key)
                else:
                    edge_opposites[key].append(w)

        for key, opp in edge_opposites.items():
            if len(opp) != 2:
                u, v = key
                boundary_neigh[u].add(v)
                boundary_neigh[v].add(u)

        new_verts = [None] * n_old
        for v in range(n_old):
            bn = boundary_neigh[v]
            if len(bn) >= 2:
                b1, b2 = sorted(bn)[:2]
                new_verts[v] = (
                    0.75 * verts[v][0] + 0.125 * (verts[b1][0] + verts[b2][0]),
                    0.75 * verts[v][1] + 0.125 * (verts[b1][1] + verts[b2][1]),
                    0.75 * verts[v][2] + 0.125 * (verts[b1][2] + verts[b2][2]),
                )
            else:
                nb = list(neighbors[v])
                k = len(nb)
                if k == 0:
                    new_verts[v] = verts[v]
                else:
                    beta = (3.0 / (2.0 * k)) if k == 3 else (3.0 / (8.0 * k))
                    sx = sum(verts[j][0] for j in nb) * beta + (1.0 - k * beta) * verts[v][0]
                    sy = sum(verts[j][1] for j in nb) * beta + (1.0 - k * beta) * verts[v][1]
                    sz = sum(verts[j][2] for j in nb) * beta + (1.0 - k * beta) * verts[v][2]
                    new_verts[v] = (sx, sy, sz)

        edge_index = {}

        def edge_pt(u, v):
            key = (u, v) if u < v else (v, u)
            idx = edge_index.get(key)
            if idx is not None:
                return idx
            opp = edge_opposites[key]
            if len(opp) == 2:
                c, d = opp
                pu, pv, pc, pd = verts[key[0]], verts[key[1]], verts[c], verts[d]
                pos = (0.375 * (pu[0] + pv[0]) + 0.125 * (pc[0] + pd[0]),
                       0.375 * (pu[1] + pv[1]) + 0.125 * (pc[1] + pd[1]),
                       0.375 * (pu[2] + pv[2]) + 0.125 * (pc[2] + pd[2]))
            else:
                pu, pv = verts[key[0]], verts[key[1]]
                pos = ((pu[0] + pv[0]) * 0.5, (pu[1] + pv[1]) * 0.5, (pu[2] + pv[2]) * 0.5)
            idx = len(new_verts)
            edge_index[key] = idx
            new_verts.append(pos)
            return idx

        new_tris = []
        new_fm = [] if fm is not None else None
        for ti, (a, b, c) in enumerate(tris):
            ab = edge_pt(a, b)
            bc = edge_pt(b, c)
            ca = edge_pt(c, a)
            new_tris.append((a, ab, ca))
            new_tris.append((ab, b, bc))
            new_tris.append((ca, bc, c))
            new_tris.append((ab, bc, ca))
            if new_fm is not None:
                m_val = fm[ti]
                new_fm.extend((m_val, m_val, m_val, m_val))
        verts, tris, fm = new_verts, new_tris, new_fm

    return Mesh(verts, tris, fm).compact()


# ---------------------------------------------------------------------------
# Signed distance fields + smooth boolean fusion + Marching Tetrahedra
# ---------------------------------------------------------------------------

def _smin(a, b, k):
    if k <= 1e-9:
        return a if a < b else b
    h = max(k - abs(a - b), 0.0) / k
    return (a if a < b else b) - h * h * k * 0.25


def _smax(a, b, k):
    return -_smin(-a, -b, k)


def blade(path, width=10.0, thickness=2.0, normal=(0.0, 1.0, 0.0), profile="lens",
          width_keys=None, thickness_keys=None, cup=0.0, sides=16, steps=8, twist=0.0):
    """Sculptural blade / fin / crest primitive with crisp knife edges (analytic mesh, no voxel blur).

    ``normal`` is the thin-direction normal of the blade face (projected orthogonal to path tangent).
    ``width_keys`` and ``thickness_keys`` are ``[[s_frac, absolute_mm], ...]`` curves.
    ``profile``: ``lens`` (biconvex blade), ``diamond`` (faceted edge), ``round`` (plump ridge), ``flat`` (ribbon).
    ``cup`` bows the width edges toward +normal by ``cup`` mm (concave spoon inner surface, e.g. ear concha).
    """
    centers = sample_path(path, steps=steps, closed=False, curve="catmull")
    m = len(centers)
    if m < 2:
        raise ValueError("blade path too short after sampling")
    n_ref = v_normalize(tuple(float(v) for v in normal))
    w_nom = float(width)
    t_nom = float(thickness)
    if w_nom <= 0 or t_nom <= 0:
        raise ValueError("blade width and thickness must be positive")

    def interp_abs(keys, frac, fallback):
        if not keys:
            return fallback
        # Linear-interp safe Hermite on nonnegative absolute mm values (allow sharp triangular taper)
        pts = sorted((float(k[0]), max(0.0, float(k[1]))) for k in keys)
        if frac <= pts[0][0]:
            return pts[0][1]
        if frac >= pts[-1][0]:
            return pts[-1][1]
        j = 0
        while j < len(pts) - 2 and frac > pts[j + 1][0]:
            j += 1
        s0, v0 = pts[j]
        s1, v1 = pts[j + 1]
        t = (frac - s0) / max(1e-6, s1 - s0)
        return max(0.0, v0 + (v1 - v0) * t)

    ns = max(4, int(sides))
    if ns % 2 != 0:
        ns += 1
    nh = ns // 2
    prof = []
    if profile == "round":
        prof = [(math.cos(2.0 * math.pi * k / ns), math.sin(2.0 * math.pi * k / ns)) for k in range(ns)]
    elif profile == "flat":
        for k in range(ns):
            a = 2.0 * math.pi * k / ns
            ca, sa = math.cos(a), math.sin(a)
            prof.append((math.copysign(abs(ca) ** 0.35, ca), math.copysign(abs(sa) ** 0.35, sa)))
    else:
        power = 1.0 if profile == "diamond" else 0.78
        prof.append((1.0, 0.0))
        for j in range(1, nh):
            t = j / float(nh)
            sx = 2.0 * t - 1.0
            prof.append((1.0 - 2.0 * t, max(0.0, 1.0 - sx * sx) ** power))
        prof.append((-1.0, 0.0))
        for j in range(nh - 1, 0, -1):
            t = j / float(nh)
            sx = 2.0 * t - 1.0
            prof.append((1.0 - 2.0 * t, -max(0.0, 1.0 - sx * sx) ** power))
    # Ensure CCW in (u=width, v=thickness)
    area = 0.0
    for i in range(len(prof)):
        u1, v1 = prof[i]
        u2, v2 = prof[(i + 1) % len(prof)]
        area += u1 * v2 - u2 * v1
    if area < 0:
        prof.reverse()
    s_len = len(prof)

    tangents = []
    for i in range(m):
        prev_c = centers[i - 1] if i > 0 else centers[i]
        next_c = centers[i + 1] if i < m - 1 else centers[i]
        tvec = _sub(next_c, prev_c)
        if v_len(tvec) < 1e-9:
            tvec = tangents[-1] if tangents else (0.0, 0.0, 1.0)
        tangents.append(v_normalize(tvec))

    # Parallel-transport initial normal anchored to n_ref so width direction never flips wildly
    t0 = tangents[0]
    nvec = _sub(n_ref, _mul(t0, v_dot(n_ref, t0)))
    if v_len(nvec) < 1e-6:
        alt = (0.0, 0.0, 1.0) if abs(t0[2]) < 0.85 else (1.0, 0.0, 0.0)
        nvec = _sub(alt, _mul(t0, v_dot(alt, t0)))
    nvec = v_normalize(nvec)

    verts = []
    rings = []
    on_pole = []
    tw_tot = math.radians(float(twist))
    for i in range(m):
        tvec = tangents[i]
        nvec = _sub(nvec, _mul(tvec, v_dot(nvec, tvec)))
        if v_len(nvec) < 1e-9:
            nvec = _sub(n_ref, _mul(tvec, v_dot(n_ref, tvec)))
        nvec = v_normalize(nvec)
        bvec = v_normalize(v_cross(tvec, nvec))  # width direction
        # Keep bvec aligned with cross(t, n_ref) to prevent mirror flip on curved paths
        ref_b = v_cross(tvec, n_ref)
        if v_len(ref_b) > 1e-6 and v_dot(bvec, v_normalize(ref_b)) < 0.0:
            nvec = _mul(nvec, -1.0)
            bvec = _mul(bvec, -1.0)

        frac = i / float(max(m - 1, 1))
        wm = interp_abs(width_keys, frac, w_nom)
        tm = interp_abs(thickness_keys, frac, t_nom)
        c = centers[i]
        tw = tw_tot * frac
        ct, st = math.cos(tw), math.sin(tw)
        if wm < 1e-4 or tm < 1e-4:
            rings.append([len(verts)] * s_len)
            verts.append(c)
            on_pole.append(True)
        else:
            idxs = []
            for (pu_n, pv_n) in prof:
                # pu_n in [-1,1], pv_n in [-1,1]
                u_mm = pu_n * wm * 0.5
                v_mm = pv_n * tm * 0.5 + float(cup) * (pu_n * pu_n)
                ru0 = u_mm * ct - v_mm * st
                rv0 = u_mm * st + v_mm * ct
                # bvec = width axis, nvec = thickness axis
                px = c[0] + bvec[0] * ru0 + nvec[0] * rv0
                py = c[1] + bvec[1] * ru0 + nvec[1] * rv0
                pz = c[2] + bvec[2] * ru0 + nvec[2] * rv0
                idxs.append(len(verts))
                verts.append((px, py, pz))
            rings.append(idxs)
            on_pole.append(False)

    faces = []
    for i in range(m - 1):
        ra, rb = rings[i], rings[i + 1]
        for k in range(s_len):
            k2 = (k + 1) % s_len
            a0, a1 = ra[k], ra[k2]
            b0, b1 = rb[k], rb[k2]
            if a0 == a1 and b0 == b1:
                continue
            if a0 == a1:
                faces.append((a0, b1, b0))
            elif b0 == b1:
                faces.append((a0, a1, b1))
            else:
                faces.append((a0, b1, a1))
                faces.append((a0, b0, b1))
    if not on_pole[0]:
        c_idx = len(verts)
        verts.append(centers[0])
        for k in range(s_len):
            k2 = (k + 1) % s_len
            faces.append((c_idx, rings[0][k2], rings[0][k]))
    if not on_pole[-1]:
        c_idx = len(verts)
        verts.append(centers[-1])
        for k in range(s_len):
            k2 = (k + 1) % s_len
            faces.append((c_idx, rings[-1][k], rings[-1][k2]))
    return Mesh(verts, faces).compact().fix_orientation()


def _compile_sdf(elem):
    """Compile one SDF element dict into (eval_world, bound_radius, pos)."""
    shape = elem.get("shape", "sphere")
    pos = tuple(float(v) for v in (elem.get("pos") or [0.0, 0.0, 0.0]))
    rot = elem.get("rotate") or [0.0, 0.0, 0.0]
    rmat = geom.mat_rotate(float(rot[0]), float(rot[1]), float(rot[2]))
    # p_local = R^T * (p_world - pos): rows of R^T are COLUMNS of row-major R (indices [0,4,8],[1,5,9],[2,6,10])
    r00, r01, r02 = rmat[0], rmat[4], rmat[8]
    r10, r11, r12 = rmat[1], rmat[5], rmat[9]
    r20, r21, r22 = rmat[2], rmat[6], rmat[10]
    px, py, pz = pos
    sqrt = math.sqrt

    if shape == "halfspace":
        # Standard SDF of removal half-space in LOCAL coordinates (local +Z side is removed: d = -z < 0 inside).
        # Optional size [sx, sy, sz] clips the cutter to a local box so it only shaves a bounded region.
        sz_e = elem.get("size")
        if sz_e and len(sz_e) == 3 and all(float(v) > 0 for v in sz_e):
            hx, hy, hz = float(sz_e[0]) * 0.5, float(sz_e[1]) * 0.5, float(sz_e[2]) * 0.5
            bound_h = sqrt(hx * hx + hy * hy + hz * hz)
            def sdf_local(x, y, z, X=hx, Y=hy, Z=hz):
                qx = abs(x) - X
                qy = abs(y) - Y
                qz = abs(z) - Z
                mx = qx if qx > 0.0 else 0.0
                my = qy if qy > 0.0 else 0.0
                mz = qz if qz > 0.0 else 0.0
                inner = max(qx, qy, qz)
                if inner > 0.0:
                    inner = 0.0
                d_box = sqrt(mx * mx + my * my + mz * mz) + inner
                d_pl = -z
                return d_pl if d_pl > d_box else d_box
            # fall through to common eval_world wrapper using rmat^T below (bound_h, pos returned directly)
            if abs(float(rot[0])) < 1e-9 and abs(float(rot[1])) < 1e-9 and abs(float(rot[2])) < 1e-9:
                def eval_world_h(wx, wy, wz, SL=sdf_local):
                    return SL(wx - px, wy - py, wz - pz)
            else:
                def eval_world_h(wx, wy, wz, SL=sdf_local):
                    dx, dy, dz = wx - px, wy - py, wz - pz
                    return SL(r00 * dx + r01 * dy + r02 * dz,
                              r10 * dx + r11 * dy + r12 * dz,
                              r20 * dx + r21 * dy + r22 * dz)
            return eval_world_h, bound_h, pos
        def sdf_local(x, y, z):
            return -z
        if abs(float(rot[0])) < 1e-9 and abs(float(rot[1])) < 1e-9 and abs(float(rot[2])) < 1e-9:
            def eval_world_hu(wx, wy, wz):
                return sdf_local(wx - px, wy - py, wz - pz)
        else:
            def eval_world_hu(wx, wy, wz):
                dx, dy, dz = wx - px, wy - py, wz - pz
                return sdf_local(r00 * dx + r01 * dy + r02 * dz,
                                 r10 * dx + r11 * dy + r12 * dz,
                                 r20 * dx + r21 * dy + r22 * dz)
        return eval_world_hu, 1e6, pos  # bound=1e6 is replaced by half_span in smooth_fuse

    if shape == "sphere":
        rad = float(elem.get("radius", 10.0))
        bound = rad

        def sdf_local(x, y, z, R=rad):
            return sqrt(x * x + y * y + z * z) - R
    elif shape == "ellipsoid":
        radii = elem.get("radii") or [10.0, 10.0, 10.0]
        rx, ry, rz = float(radii[0]), float(radii[1]), float(radii[2])
        minr = min(rx, ry, rz)
        bound = max(rx, ry, rz)

        def sdf_local(x, y, z, ax=rx, ay=ry, az=rz, mr=minr):
            k0 = sqrt((x / ax) ** 2 + (y / ay) ** 2 + (z / az) ** 2)
            if k0 < 1e-6:
                return -mr
            k1 = sqrt((x / (ax * ax)) ** 2 + (y / (ay * ay)) ** 2 + (z / (az * az)) ** 2)
            return k0 * (k0 - 1.0) / max(k1, 1e-12)
    elif shape == "capsule":
        rad = float(elem.get("radius", 10.0))
        hl = max(0.0, float(elem.get("length", 20.0))) * 0.5
        bound = hl + rad

        def sdf_local(x, y, z, R=rad, H=hl):
            zc = z if -H <= z <= H else (H if z > 0 else -H)
            dz = z - zc
            return sqrt(x * x + y * y + dz * dz) - R
    elif shape == "box":
        size = elem.get("size") or [20.0, 20.0, 20.0]
        rb = max(0.0, float(elem.get("round", 0.0)))
        sx, sy, sz = float(size[0]), float(size[1]), float(size[2])
        hx, hy, hz = sx * 0.5 - rb, sy * 0.5 - rb, sz * 0.5 - rb
        bound = sqrt((sx * 0.5) ** 2 + (sy * 0.5) ** 2 + (sz * 0.5) ** 2)

        def sdf_local(x, y, z, X=hx, Y=hy, Z=hz, R=rb):
            qx = abs(x) - X
            qy = abs(y) - Y
            qz = abs(z) - Z
            mx = qx if qx > 0.0 else 0.0
            my = qy if qy > 0.0 else 0.0
            mz = qz if qz > 0.0 else 0.0
            inner = max(qx, qy, qz)
            if inner > 0.0:
                inner = 0.0
            return sqrt(mx * mx + my * my + mz * mz) + inner - R
    elif shape == "torus":
        maj = float(elem.get("radius", 20.0))
        tube = float(elem.get("tube", 5.0))
        bound = maj + tube

        def sdf_local(x, y, z, R=maj, T=tube):
            q = sqrt(x * x + y * y) - R
            return sqrt(q * q + z * z) - T
    else:
        raise ValueError("unsupported SDF shape %r" % (shape,))

    if abs(float(rot[0])) < 1e-9 and abs(float(rot[1])) < 1e-9 and abs(float(rot[2])) < 1e-9:
        def eval_world(wx, wy, wz):
            return sdf_local(wx - px, wy - py, wz - pz)
    else:
        def eval_world(wx, wy, wz):
            dx, dy, dz = wx - px, wy - py, wz - pz
            lx = r00 * dx + r01 * dy + r02 * dz
            ly = r10 * dx + r11 * dy + r12 * dz
            lz = r20 * dx + r21 * dy + r22 * dz
            return sdf_local(lx, ly, lz)

    return eval_world, bound, pos


TETS = (
    (0, 1, 3, 7),
    (0, 1, 5, 7),
    (0, 2, 3, 7),
    (0, 2, 6, 7),
    (0, 4, 5, 7),
    (0, 4, 6, 7),
)


class _Noise3D:
    """Fast deterministic 3D value & ridged noise on a 64^3 periodic lattice."""

    def __init__(self, seed=11):
        size = 64
        self.size = size
        tab = [0.0] * (size * size * size)
        s = (int(seed) * 1103515245 + 12345) & 0x7FFFFFFF
        for i in range(len(tab)):
            s = (s * 1103515245 + 12345) & 0x7FFFFFFF
            tab[i] = ((s >> 16) & 0x7FFF) / 32767.0
        self.tab = tab

    def value(self, x, y, z):
        ix = int(math.floor(x))
        iy = int(math.floor(y))
        iz = int(math.floor(z))
        fx = x - ix
        fy = y - iy
        fz = z - iz
        ux = fx * fx * (3.0 - 2.0 * fx)
        uy = fy * fy * (3.0 - 2.0 * fy)
        uz = fz * fz * (3.0 - 2.0 * fz)
        ix0 = ix & 63
        iy0 = (iy & 63) << 6
        iz0 = (iz & 63) << 12
        ix1 = (ix + 1) & 63
        iy1 = ((iy + 1) & 63) << 6
        iz1 = ((iz + 1) & 63) << 12
        t = self.tab
        c000 = t[iz0 + iy0 + ix0]
        c100 = t[iz0 + iy0 + ix1]
        c010 = t[iz0 + iy1 + ix0]
        c110 = t[iz0 + iy1 + ix1]
        c001 = t[iz1 + iy0 + ix0]
        c101 = t[iz1 + iy0 + ix1]
        c011 = t[iz1 + iy1 + ix0]
        c111 = t[iz1 + iy1 + ix1]
        x00 = c000 + (c100 - c000) * ux
        x10 = c010 + (c110 - c010) * ux
        x01 = c001 + (c101 - c001) * ux
        x11 = c011 + (c111 - c011) * ux
        y0 = x00 + (x10 - x00) * uy
        y1 = x01 + (x11 - x01) * uy
        return y0 + (y1 - y0) * uz

    def field(self, x, y, z, freq, octaves, ridge):
        total = 0.0
        amp = 1.0
        norm = 0.0
        fx = x * freq
        fy = y * freq
        fz = z * freq
        for _ in range(octaves):
            v = self.value(fx, fy, fz)
            if ridge > 0.0:
                r = 1.0 - abs(2.0 * v - 1.0)
                r = r * r
                v = v * (1.0 - ridge) + r * ridge
            total += v * amp
            norm += amp
            fx *= 2.07
            fy *= 2.07
            fz *= 2.07
            amp *= 0.5
        return total / norm


def smooth_taubin(mesh, iterations=4, lam=0.45, mu=-0.47):
    """Volume-preserving Taubin mesh relaxation (pure stdlib, topology & material order unchanged).

    Alternating positive/negative Laplacian passes smooth Marching-Tetrahedra staircase
    artifacts on cave rims and fillets without shrinking closed volumes.
    """
    n = len(mesh.verts)
    if n == 0 or iterations <= 0:
        return mesh
    adj = [set() for _ in range(n)]
    for (a, b, c) in mesh.tris:
        if a < n and b < n and c < n:
            adj[a].update((b, c))
            adj[b].update((a, c))
            adj[c].update((a, b))
    nbrs = [tuple(sorted(s)) for s in adj]
    verts = [tuple(v) for v in mesh.verts]
    for _ in range(int(iterations)):
        for w in (lam, mu):
            nxt = list(verts)
            for i, nb in enumerate(nbrs):
                if not nb:
                    continue
                k = float(len(nb))
                ax = sum(verts[j][0] for j in nb) / k
                ay = sum(verts[j][1] for j in nb) / k
                az = sum(verts[j][2] for j in nb) / k
                vx, vy, vz = verts[i]
                nxt[i] = (vx + w * (ax - vx), vy + w * (ay - vy), vz + w * (az - vz))
            verts = nxt
    mesh.verts = verts
    return mesh


def smooth_fuse(elements, smooth=8.0, resolution=40, max_axis_cells=128, noise=None, relax=0):
    """Fuse analytic SDF primitives with smooth union/subtract into one mesh.

    Returns ``(mesh, info)`` where ``info`` carries grid resolution, cell size and
    triangle count so callers can report honest benchmark data to the agent.
    """
    if not elements:
        raise ValueError("smooth_fuse needs at least one element")
    if not any(e.get("op", "union") != "subtract" for e in elements):
        raise ValueError("smooth_fuse needs at least one non-subtract union element")

    k_global = max(0.0, float(smooth))
    res = max(12, min(120, int(resolution)))
    cap_cells = max(16, min(192, int(max_axis_cells)))

    compiled = []
    wx0 = wy0 = wz0 = float("inf")
    wx1 = wy1 = wz1 = float("-inf")
    for elem in elements:
        ev, bound, pos = _compile_sdf(elem)
        op = elem.get("op", "union")
        kb = float(elem.get("blend", k_global)) if elem.get("blend") is not None else k_global
        kb = max(0.0, kb)
        compiled.append((ev, bound, pos, op, kb))
        if op != "subtract" and bound < 1e5:
            wx0 = min(wx0, pos[0] - bound)
            wx1 = max(wx1, pos[0] + bound)
            wy0 = min(wy0, pos[1] - bound)
            wy1 = max(wy1, pos[1] + bound)
            wz0 = min(wz0, pos[2] - bound)
            wz1 = max(wz1, pos[2] + bound)

    # Give unbounded halfspace cutters a bound large enough to cover the whole union bbox
    half_span = math.sqrt((wx1 - wx0) ** 2 + (wy1 - wy0) ** 2 + (wz1 - wz0) ** 2) * 2.0 + 50.0
    if half_span < 100.0:
        half_span = 100.0
    compiled = [(ev, (half_span if b > 1e5 else b), pos, op, kb) for (ev, b, pos, op, kb) in compiled]

    n_cfg = noise if isinstance(noise, dict) else None
    n_amp = abs(float(n_cfg.get("amp", 2.0))) if n_cfg else 0.0
    n_freq = float(n_cfg.get("freq", 0.035)) if n_cfg else 0.035
    n_oct = max(1, min(5, int(n_cfg.get("octaves", 3)))) if n_cfg else 3
    n_ridge = max(0.0, min(1.0, float(n_cfg.get("ridge", 0.5)))) if n_cfg else 0.5
    n_seed = int(n_cfg.get("seed", 11)) if n_cfg else 11

    max_span = max(wx1 - wx0, wy1 - wy0, wz1 - wz0, 1.0)
    h = max_span / float(res)
    pad_cells = 3 + (int(math.ceil(n_amp / max(h, 1e-6))) + 1 if n_amp > 0.0 else 0)
    origin_x = wx0 - pad_cells * h
    origin_y = wy0 - pad_cells * h
    origin_z = wz0 - pad_cells * h
    nxg = int(math.ceil((wx1 - origin_x) / h)) + 2 * pad_cells + 1
    nyg = int(math.ceil((wy1 - origin_y) / h)) + 2 * pad_cells + 1
    nzg = int(math.ceil((wz1 - origin_z) / h)) + 2 * pad_cells + 1

    clamped = False
    while max(nxg - 1, nyg - 1, nzg - 1) > cap_cells:
        h *= 1.12
        nxg = int(math.ceil((wx1 - origin_x) / h)) + 2 * pad_cells + 1
        nyg = int(math.ceil((wy1 - origin_y) / h)) + 2 * pad_cells + 1
        nzg = int(math.ceil((wz1 - origin_z) / h)) + 2 * pad_cells + 1
        clamped = True

    field = [BIG_OUT] * (nxg * nyg * nzg)

    for (eval_world, bound, pos, op, kb) in compiled:
        margin = kb * 1.5 + (3.0 * h)
        px, py, pz = pos
        ix0 = max(0, int(math.ceil((px - bound - margin - origin_x) / h - 1e-9)))
        ix1 = min(nxg - 1, int(math.floor((px + bound + margin - origin_x) / h + 1e-9)))
        iy0 = max(0, int(math.ceil((py - bound - margin - origin_y) / h - 1e-9)))
        iy1 = min(nyg - 1, int(math.floor((py + bound + margin - origin_y) / h + 1e-9)))
        iz0 = max(0, int(math.ceil((pz - bound - margin - origin_z) / h - 1e-9)))
        iz1 = min(nzg - 1, int(math.floor((pz + bound + margin - origin_z) / h + 1e-9)))
        is_union = op != "subtract"
        for iz in range(iz0, iz1 + 1):
            wz = origin_z + iz * h
            row_base = iz * nyg * nxg
            for iy in range(iy0, iy1 + 1):
                wy = origin_y + iy * h
                idx = row_base + iy * nxg + ix0
                for ix in range(ix0, ix1 + 1):
                    d = eval_world(origin_x + ix * h, wy, wz)
                    if is_union:
                        fo = field[idx]
                        field[idx] = d if fo >= 1e29 else _smin(fo, d, kb)
                    else:
                        # Subtract must read THIS cell's field, never a stale loop variable;
                        # for untouched BIG_OUT air cells _smax(BIG_OUT, -d, kb) == BIG_OUT.
                        field[idx] = _smax(field[idx], -d, kb)
                    idx += 1

    # Optional fractal/ridged SDF noise carving (for rock karst, eroded bronze, etc.).
    # Applied in a narrow band |d| <= amp*1.4 + h so values outside the band can
    # never change sign: topology stays clean and computation is band-limited.
    if n_cfg and n_amp > 0.0 and n_freq > 0.0:
        nz = _Noise3D(n_seed)
        band = n_amp * 1.4 + h
        plane_sz = nxg * nyg
        for iz in range(nzg):
            wz = (origin_z + iz * h) * n_freq
            z_plane = iz * plane_sz
            for iy in range(nyg):
                wy = (origin_y + iy * h) * n_freq
                row_b = z_plane + iy * nxg
                for ix in range(nxg):
                    i = row_b + ix
                    fv = field[i]
                    if fv > 1e29 or fv < -band or fv > band:
                        continue
                    wx = (origin_x + ix * h) * n_freq
                    nval = 0.0
                    amp_c = 1.0
                    norm_c = 0.0
                    fx, fy, fz = wx, wy, wz
                    for _ in range(n_oct):
                        vv = nz.value(fx, fy, fz)
                        if n_ridge > 0.0:
                            rr = 1.0 - abs(2.0 * vv - 1.0)
                            rr *= rr
                            vv = vv * (1.0 - n_ridge) + rr * n_ridge
                        nval += (vv * 2.0 - 1.0) * amp_c
                        norm_c += amp_c
                        fx *= 2.07
                        fy *= 2.07
                        fz *= 2.07
                        amp_c *= 0.5
                    field[i] = fv + n_amp * (nval / norm_c)

    # Nudge near-zero field samples so edge interpolation parameters stay strictly
    # inside (0, 1): crossings never land on grid corners, which guarantees distinct
    # cut points on distinct tet edges and a crack-free 2-manifold surface.
    for i, v in enumerate(field):
        if -1e-9 <= v <= 1e-9:
            field[i] = 1e-9

    # Marching tetrahedra with shared edge-vertex cache on global grid edges.
    s1 = 1
    s2 = nxg
    s3 = nxg * nyg
    plane = nxg * nyg
    out_verts = []
    out_tris = []
    edge_cache = {}

    def emit_tri(u, v, w, in_ref):
        if u == v or v == w or w == u:
            return
        pu, pv, pw = out_verts[u], out_verts[v], out_verts[w]
        cx, cy, cz = (pu[0] + pv[0] + pw[0]), (pu[1] + pv[1] + pw[1]), (pu[2] + pv[2] + pw[2])
        tx, ty, tz = cx * 0.3333333333 - in_ref[0], cy * 0.3333333333 - in_ref[1], cz * 0.3333333333 - in_ref[2]
        ux, uy, uz = pv[0] - pu[0], pv[1] - pu[1], pv[2] - pu[2]
        vx, vy, vz = pw[0] - pu[0], pw[1] - pu[1], pw[2] - pu[2]
        nx = uy * vz - uz * vy
        ny = uz * vx - ux * vz
        nz = ux * vy - uy * vx
        dot = nx * tx + ny * ty + nz * tz
        if dot < 0:
            out_tris.append((u, w, v))
        else:
            out_tris.append((u, v, w))

    for iz in range(nzg - 1):
        wz0_c = origin_z + iz * h
        z_off = iz * plane
        for iy in range(nyg - 1):
            wy0_c = origin_y + iy * h
            y_off = z_off + iy * nxg
            for ix in range(nxg - 1):
                b = y_off + ix
                f0 = field[b]
                f1 = field[b + s1]
                f2 = field[b + s2]
                f3 = field[b + s1 + s2]
                f4 = field[b + s3]
                f5 = field[b + s1 + s3]
                f6 = field[b + s2 + s3]
                f7 = field[b + s1 + s2 + s3]
                # Fast reject fully inside or fully outside cells.
                if ((f0 < 0 and f1 < 0 and f2 < 0 and f3 < 0 and f4 < 0 and f5 < 0 and f6 < 0 and f7 < 0)
                        or (f0 >= 0 and f1 >= 0 and f2 >= 0 and f3 >= 0 and f4 >= 0 and f5 >= 0 and f6 >= 0 and f7 >= 0)):
                    continue

                wx0_c = origin_x + ix * h
                vals = (f0, f1, f2, f3, f4, f5, f6, f7)
                vids = (b, b + s1, b + s2, b + s1 + s2,
                        b + s3, b + s1 + s3, b + s2 + s3, b + s1 + s2 + s3)
                pos8 = (
                    (wx0_c, wy0_c, wz0_c),
                    (wx0_c + h, wy0_c, wz0_c),
                    (wx0_c, wy0_c + h, wz0_c),
                    (wx0_c + h, wy0_c + h, wz0_c),
                    (wx0_c, wy0_c, wz0_c + h),
                    (wx0_c + h, wy0_c, wz0_c + h),
                    (wx0_c, wy0_c + h, wz0_c + h),
                    (wx0_c + h, wy0_c + h, wz0_c + h),
                )

                def ept(local_a, local_b):
                    va, vb = vids[local_a], vids[local_b]
                    key = (va, vb) if va < vb else (vb, va)
                    idx = edge_cache.get(key)
                    if idx is not None:
                        return idx
                    fa, fb = vals[local_a], vals[local_b]
                    t = fa / (fa - fb)
                    if t < 0.0:
                        t = 0.0
                    elif t > 1.0:
                        t = 1.0
                    pa, pb = pos8[local_a], pos8[local_b]
                    out_idx = len(out_verts)
                    out_verts.append((pa[0] + (pb[0] - pa[0]) * t,
                                      pa[1] + (pb[1] - pa[1]) * t,
                                      pa[2] + (pb[2] - pa[2]) * t))
                    edge_cache[key] = out_idx
                    return out_idx

                for t0, t1_, t2, t3 in TETS:
                    ins = []
                    if vals[t0] < 0.0:
                        ins.append(t0)
                    if vals[t1_] < 0.0:
                        ins.append(t1_)
                    if vals[t2] < 0.0:
                        ins.append(t2)
                    if vals[t3] < 0.0:
                        ins.append(t3)
                    ni = len(ins)
                    if ni == 0 or ni == 4:
                        continue
                    if ni == 1:
                        p_in = pos8[ins[0]]
                        in_ref = p_in
                    elif ni == 2:
                        in_ref = ((pos8[ins[0]][0] + pos8[ins[1]][0]) * 0.5,
                                  (pos8[ins[0]][1] + pos8[ins[1]][1]) * 0.5,
                                  (pos8[ins[0]][2] + pos8[ins[1]][2]) * 0.5)
                    else:
                        p_in = pos8[ins[0]], pos8[ins[1]], pos8[ins[2]]
                        in_ref = ((p_in[0][0] + p_in[1][0] + p_in[2][0]) / 3.0,
                                  (p_in[0][1] + p_in[1][1] + p_in[2][1]) / 3.0,
                                  (p_in[0][2] + p_in[1][2] + p_in[2][2]) / 3.0)

                    if ni == 1 or ni == 3:
                        lone = ins[0] if ni == 1 else 0
                        if ni == 3:
                            for cand in (t0, t1_, t2, t3):
                                if cand not in ins:
                                    lone = cand
                                    break
                        t_corners = (t0, t1_, t2, t3)
                        o0 = o1 = o2 = None
                        others = [c for c in t_corners if c != lone]
                        u = ept(lone, others[0])
                        v = ept(lone, others[1])
                        w = ept(lone, others[2])
                        emit_tri(u, v, w, in_ref)
                    else:
                        a0, a1 = ins
                        outs = [c for c in (t0, t1_, t2, t3) if c not in ins]
                        b0, b1 = outs
                        e00 = ept(a0, b0)
                        e10 = ept(a1, b0)
                        e11 = ept(a1, b1)
                        e01 = ept(a0, b1)
                        emit_tri(e00, e10, e11, in_ref)
                        emit_tri(e00, e11, e01, in_ref)

    mesh = Mesh(out_verts, out_tris).compact()
    if relax and int(relax) > 0:
        smooth_taubin(mesh, iterations=max(0, min(12, int(relax))))
    info = {
        "cell_size": round(h, 6),
        "grid": [nxg, nyg, nzg],
        "grid_clamped": clamped,
        "triangles": len(mesh.tris),
        "watertight": mesh.is_watertight(),
        "boundary_edges": len(mesh.boundary_edges()),
    }
    return mesh, info
