"""K1 native parametric creature templates (pure Python stdlib, AI-agent callable).

Purpose: turn 41 rounds of hand-tuned anatomy into a one-shot semantic generator.
Agents pass a small dict of semantic parameters and receive a complete, strict-valid
``agentcad/1`` spec dict -- no hand-placed XYZ lists, no external template files.

Key design: rig-by-construction (skeleton anchors + rigid local frames)
  * Torso / neck / tail share one parametric centerline curve.
  * Head parts are authored in a local XZ frame anchored at the neck-top point and
    rigidly translated + pitched with the neck; eye-socket bumps and eyelid/eye
    surfaces are solved *after* the transform against the actual unbumped mesh.
  * Limb roots are anchored to sampled torso centerline points (never hardcoded world
    coordinates), so changing body height never detaches a leg from the ribcage.
  * Grounded claws are leveled by exact path minimum Z to ``ground_clearance_mm``
    (never penetrate the floor and never float); lifted claws use an explicit
    ground clearance offset.
"""
from __future__ import annotations

import math
from typing import Any

from .organic import sample_path, profile_loft as _ploft_op, sweep as _sweep_op

GILT = "gilt_bronze"


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def _r5(v: float) -> float:
    return round(float(v), 5)


# ---------------------------------------------------------------------------
# Skeleton reference curves (measured from verified v9 dragon, compact control pts)
# Order: tail curl tip -> tail base -> belly/chest -> neck -> neck top (32.0, 94.2)
# ---------------------------------------------------------------------------

_TORSO_TAIL_XZ = [
    (-111.43, 34.69), (-113.56, 35.77), (-110.68, 37.47), (-108.48, 34.74),
    (-109.19, 31.65), (-107.56, 28.27), (-105.25, 25.36), (-101.72, 24.25),
    (-98.00, 24.55), (-94.42, 25.67), (-91.07, 27.32), (-87.97, 29.42),
    (-85.21, 31.95), (-82.81, 34.82), (-80.47, 37.74), (-78.01, 40.56),
    (-75.21, 43.05), (-72.03, 45.01), (-68.64, 46.62), (-65.15, 47.96),
    (-61.58, 49.10), (-57.96, 50.04), (-54.25, 50.56), (-50.51, 50.69),
    (-46.76, 50.61), (-43.03, 50.34), (-39.40, 49.44), (-35.84, 48.34),
    (-32.10, 48.41), (-28.37, 48.74), (-24.64, 49.03), (-20.89, 49.15),
    (-17.15, 49.11), (-13.41, 49.00), (-9.66, 48.85), (-5.92, 48.66),
    (-2.19, 48.44), (1.55, 48.14), (5.28, 47.76), (9.00, 47.41),
    (12.73, 47.05), (16.46, 46.70), (20.19, 46.38), (23.93, 46.08),
    (27.66, 45.82), (31.41, 45.70), (35.15, 45.70), (38.88, 45.95),
    (42.38, 47.21), (44.69, 50.11), (46.30, 53.49), (46.20, 57.16),
    (44.47, 60.48), (42.62, 63.74), (41.08, 67.15), (39.63, 70.60),
    (38.52, 74.17), (38.14, 77.90), (37.31, 81.54), (35.85, 84.98),
    (34.40, 88.44), (32.96, 91.89), (32.00, 94.20),
]

# Compact torso+neck radius / ellipse keys (fraction along path 0=tail tip -> 1=neck top)
_RKEYS = [
    [0.0, 0.112], [0.0625, 0.136], [0.1342, 0.162], [0.1838, 0.195],
    [0.2606, 0.235], [0.3359, 0.285], [0.3925, 0.335], [0.4189, 0.46],
    [0.4415, 0.595], [0.5005, 0.59], [0.5763, 0.66], [0.6281, 0.82],
    [0.6802, 0.96], [0.7288, 1.005], [0.7693, 0.9], [0.793, 0.72],
    [0.8218, 0.5], [0.8607, 0.44], [0.9029, 0.385], [0.9336, 0.375],
    [0.9639, 0.375], [1.0, 0.42],
]
_EKEYS = [
    [0.0, 1.0, 1.0], [0.0986, 0.9857, 1.0], [0.1838, 0.9487, 1.0],
    [0.2606, 0.9362, 1.0], [0.3359, 0.9193, 1.0], [0.3925, 0.8806, 1.0],
    [0.4189, 0.7174, 1.0], [0.4415, 0.6303, 1.0], [0.5005, 0.6186, 1.0],
    [0.5763, 0.6212, 1.0], [0.6281, 0.5671, 1.0], [0.6802, 0.5208, 1.0],
    [0.7288, 0.5124, 1.0], [0.7693, 0.5, 1.0], [0.793, 0.5972, 1.0],
    [0.8218, 0.83, 1.0], [0.8607, 0.8977, 1.0], [0.9029, 0.974, 1.0],
    [0.9336, 0.9733, 1.0], [1.0, 0.8929, 1.0],
]

DEFAULT_PARAMS: dict[str, Any] = {
    # Skeleton & pose semantics
    "neck_height_mm": 94.2,      # neck top Z (82..106)
    "neck_lean_x_mm": 32.0,      # neck top X (24..40)
    "body_lift_mm": 0.0,         # torso vertical offset relative to reference (-4..+6)
    "head_pitch_deg": 0.0,       # positive = head down / bowing, negative = rearing up (-16..+18)
    "stride_scale": 1.0,         # horizontal stride stretch of legs (0.8..1.22)
    "lift_height_mm": 7.4,       # lifted hind-far claw bottom clearance above floor (5..16)
    "leg_thickness": 1.08,        # limb tube radius multiplier (0.85..1.2)
    # Head detail semantics
    "snout_scale": 1.0,          # snout elongation about mouth corner X=42 (0.9..1.12)
    "mouth_open_mm": 0.0,        # lower jaw drop opening mouth (0..4.5 mm)
    "jaw_drop_mm": 0.0,          # extra lower cheek/jowl fullness (0..2.5 mm)
    # Ornament & budget
    "dorsal_count": 27,          # dorsal fin count (14..36)
    "material": GILT,
    # Mesh budget knobs
    "head_sides": 160,
    "head_steps": 20,
    "body_sides": 168,
    "ground_clearance_mm": 0.42,
}


def _make_transform(params: dict[str, Any]):
    """Return functions transforming local dragon reference coords -> posed coords.

    Local reference frame has neck top at (32.0, 0, 94.2). Posed neck top moves to
    (neck_lean_x, 0, neck_height_mm); head local coords rotate by head_pitch_deg
    around the neck top (positive angle pitches snout down).
    """
    nh = _clamp(params["neck_height_mm"], 78.0, 110.0)
    lx = _clamp(params["neck_lean_x_mm"], 20.0, 42.0)
    bl = _clamp(params["body_lift_mm"], -4.5, 6.0)
    pitch = math.radians(_clamp(params["head_pitch_deg"], -18.0, 20.0))
    snout_s = _clamp(params["snout_scale"], 0.88, 1.15)
    mouth_mm = _clamp(params["mouth_open_mm"], 0.0, 4.5)
    jaw_mm = _clamp(params["jaw_drop_mm"], 0.0, 2.5)

    def body_pt(x: float, z: float) -> tuple[float, float]:
        """Map reference torso/neck centerline (x, z) to posed coordinates."""
        if z <= 46.0 or x < 31.4:
            # Torso and tail: vertical offset with smooth blend near shoulder rise
            w = _clamp((z - 42.0) / 8.0, 0.0, 1.0)
            nx = x + (lx - 32.0) * 0.25 * w
            nz = z + bl * (0.75 + 0.25 * w)
            return nx, nz
        # Neck segment (z > 46): stretch vertically from chest Z=45.7 to new neck top
        z0, h0 = 45.7, 48.5
        h1 = nh - (45.7 + bl)
        u = _clamp((z - z0) / h0, 0.0, 1.0)
        nx = x + (lx - 32.0) * (u ** 1.15)
        nz = (z0 + bl) + u * h1
        return nx, nz

    def head_pt(x: float, z: float) -> tuple[float, float]:
        """Pure rigid transform of head-local reference (x, z) around new neck top.

        Positive pitch = snout (+dx) moves down (-dz). All head-local features and
        attachments use this exact same isometric map so they never drift apart.
        """
        dx = x - 32.0
        dz = z - 94.2
        ca, sa = math.cos(pitch), math.sin(pitch)
        rx = dx * ca + dz * sa
        rz = -dx * sa + dz * ca
        return lx + rx, nh + rz

    return body_pt, head_pt


# ---------------------------------------------------------------------------
# Declarative object helpers
# ---------------------------------------------------------------------------

def _d_loft(oid, path, sections, mat=GILT, sides=64, steps=12, curve="catmull",
            exp_keys=None, bumps=None, cap_start="round", cap_end="round"):
    o = {"id": oid, "type": "sculpt_loft", "path": [[_r5(c) for c in p] for p in path],
         "sections": [[_r5(x) for x in row] for row in sections],
         "sides": int(sides), "steps": int(steps), "curve": curve,
         "cap_start": cap_start, "cap_end": cap_end, "material": mat}
    if exp_keys is not None:
        o["exp_keys"] = [[_r5(x) for x in r] for r in exp_keys]
    if bumps:
        o["bumps"] = [[round(float(x), 6) for x in b] for b in bumps]
    return o


def _d_ploft(oid, path, profiles, mat=GILT, sides=160, steps=20, bumps=None,
             cap_start="round", cap_end="pole"):
    o = {"id": oid, "type": "profile_loft", "path": [[_r5(c) for c in p] for p in path],
         "profiles": [[[round(float(x), 4) for x in pt] for pt in row] for row in profiles],
         "sides": int(sides), "steps": int(steps), "curve": "catmull",
         "cap_start": cap_start, "cap_end": cap_end, "material": mat}
    if bumps:
        o["bumps"] = [[round(float(x), 6) for x in b] for b in bumps]
    return o


def _d_sweep(oid, path, radius, rkeys, mat=GILT, sides=64, steps=12, ek=None,
             scales=None, curve="catmull", cap=True):
    o = {"id": oid, "type": "sweep", "path": [[round(float(c), 4) for c in p] for p in path],
         "radius": round(float(radius), 4), "sides": int(sides), "steps": int(steps),
         "material": mat, "curve": curve,
         "radius_keys": [[round(float(a), 5), round(float(b), 5)] for a, b in rkeys],
         "cap": bool(cap)}
    if ek is not None:
        o["ellipse_keys"] = [[round(float(a), 5), round(float(b), 5), round(float(c), 5)] for a, b, c in ek]
    if scales is not None:
        o["scales"] = scales
    return o


def _d_blade(oid, path, width, thick, wk, tk, mat=GILT, sides=18, steps=6):
    return {"id": oid, "type": "blade", "path": [[round(float(c), 4) for c in p] for p in path],
            "width": round(float(width), 4), "thickness": round(float(thick), 4),
            "normal": [0.0, 1.0, 0.0], "profile": "lens", "cup": 0.0,
            "sides": int(sides), "steps": int(steps), "material": mat,
            "width_keys": wk, "thickness_keys": tk}


# ---------------------------------------------------------------------------
# Head builder (all geometry derived from local reference + head_pt rigid map)
# ---------------------------------------------------------------------------

def _build_head(params, neck_top_xy):
    objs = []
    mat = params["material"]
    body_pt, head_pt = _make_transform(params)
    sides_h, steps_h = int(params["head_sides"]), int(params["head_steps"])

    raw_rows = [
        (30.8, 2.55, 97.4, 92.5, 91.5, 90.4, 90.3, None),
        (32.8, 3.55, 100.4, 92.4, 91.4, 90.2, 88.4, None),
        (36.6, 3.92, 101.85, 93.0, 91.8, 90.2, 87.3, 3.45),
        (40.8, 3.68, 99.5, 92.9, 91.7, 88.8, 85.6, 2.92),
        (44.8, 3.58, 97.8, 91.6, 90.1, 86.6, 83.5, 2.30),
        (48.6, 3.40, 96.2, 90.6, 89.5, 85.6, 82.3, 2.22),
        (52.0, 3.06, 95.1, 90.2, 89.2, 86.1, 82.7, 2.16),
        (55.2, 2.92, 94.4, 90.1, 89.3, 87.9, 85.2, 2.18),
        (58.0, 2.70, 94.2, 90.6, 89.8, 89.0, 86.9, 2.26),
        (61.5, 1.98, 94.0, 91.5, 91.1, 90.7, 89.4, 1.76),
        (64.0, 0.68, 93.8, 93.0, 92.75, 92.5, 91.7, 0.62),
    ]
    snout_s = _clamp(params["snout_scale"], 0.88, 1.15)
    mouth_mm = _clamp(params["mouth_open_mm"], 0.0, 4.5)
    jaw_mm = _clamp(params["jaw_drop_mm"], 0.0, 2.5)

    h_path = []
    h_profiles = []
    # Local anatomical deformations first (in rigid local frame), then exact rigid map
    for (x, w, zt, zul, znt, zll, zb, unt) in raw_rows:
        # Snout elongation about mouth corner X=42 in local frame
        xl = x
        if x > 40.8:
            xl = x + (x - 40.8) * (snout_s - 1.0)
        # Bell envelopes vanish smoothly at mouth corner (X=41) and snout tip (X=64.5)
        t = (x - 41.0) / 23.5
        bell = math.sin(math.pi * _clamp(t, 0.0, 1.0)) ** 1.6 if 0.0 < t < 1.0 else 0.0
        jt = (x - 38.0) / 22.0
        jbell = math.sin(math.pi * _clamp(jt, 0.0, 1.0)) ** 2.0 if 0.0 < jt < 1.0 else 0.0
        zll_e = zll - mouth_mm * bell * 0.85 - jaw_mm * jbell * 0.6
        zb_e = zb - mouth_mm * bell - jaw_mm * jbell
        zul_e = zul - jaw_mm * jbell * 0.15
        # znt stays the lip cleft reference line; local section offsets are relative to znt
        vt, vul, vnt, vll, vb = (zt - znt, zul_e - znt, 0.0, zll_e - znt, zb_e - znt)
        px, pz = head_pt(xl, znt)
        h_path.append((px, 0.0, pz))

        w_side = w * (1.0 - 0.06 * (snout_s - 1.0) * _clamp((x - 42.0) / 20.0, 0.0, 1.0))
        w_ul = w_side * 0.99
        w_top = w_side * 1.02
        w_ll = w_side * 0.95 if unt is not None else w_side * 0.97
        u_nt = (w_ul * 0.99) if unt is None else unt
        u_list = [0.0, 0.52 * w_top, 0.84 * w_top, 0.99 * w_ul, 1.00 * w_ul, 1.01 * w_ul,
                  w_ul + 0.45 * (u_nt - w_ul), u_nt + 0.28 * (w_ul - u_nt), u_nt,
                  u_nt + 0.28 * (w_ll - u_nt), w_ll + 0.35 * (u_nt - w_ll), 1.02 * w_ll,
                  0.96 * w_ll, 0.60 * w_ll, 0.30 * w_ll, 0.0]
        v_list = [vt, vul + 0.90 * (vt - vul), vul + 0.74 * (vt - vul), vul + 0.46 * (vt - vul), vul + 0.22 * (vt - vul), vul,
                  vul - 0.25 * (vul - vnt), vul - 0.62 * (vul - vnt), vnt,
                  vll + 0.65 * (vnt - vll), vll + 0.25 * (vnt - vll), vll,
                  vb + 0.62 * (vll - vb), vb + 0.20 * (vll - vb), vb + 0.05 * (vll - vb), vb]
        right_tb = list(zip(u_list, v_list))
        ccw = [[round(float(u), 4), round(float(v), 4)] for (u, v) in reversed(right_tb)] + \
              [[round(-u, 4), round(float(v), 4)] for (u, v) in right_tb[1:-1]]
        h_profiles.append(ccw)

    L_path = sum(math.dist(h_path[i], h_path[i + 1]) for i in range(len(h_path) - 1))

    m0 = _ploft_op(h_path, h_profiles, sides=sides_h, steps=steps_h, bumps=None,
                   cap_start="round", cap_end="pole")
    blocks = [m0.verts[bi * sides_h:(bi + 1) * sides_h] for bi in range(len(m0.verts) // sides_h)]
    M_body = len(sample_path(h_path, steps=steps_h, curve="catmull"))
    body_rings = [blocks[6 + i] for i in range(M_body)]

    def exact_bump(xt_local, zt_local, amp, sig_s, sig_th_rad):
        # Compute target point in posed world frame using same mapping as surface points
        xt, zt = head_pt(xt_local, zt_local)
        # Also map v offset direction of target point relative to local znt
        _, zt_ref = head_pt(xt_local, 90.5)
        best = None
        ns = sides_h
        for ii, blk in enumerate(body_rings):
            s_i = ii / float(M_body - 1)
            cx = sum(v[0] for v in blk) / ns
            cz = sum(v[2] for v in blk) / ns
            nxt = body_rings[min(M_body - 1, ii + 1)]
            prv = body_rings[max(0, ii - 1)]
            tx = sum(v[0] for v in nxt) / ns - sum(v[0] for v in prv) / ns
            tz = sum(v[2] for v in nxt) / ns - sum(v[2] for v in prv) / ns
            tl = math.hypot(tx, tz) or 1.0
            bvx, bvz = -tz / tl, tx / tl
            vl_all = [(v[0] - cx) * bvx + (v[2] - cz) * bvz for v in blk]
            vc_b = sum(vl_all) / ns
            uc_b = sum(v[1] for v in blk) / ns
            # project target into ring local (v along bvec) for distance metric
            dt_x = xt - cx
            dt_z = zt - cz
            dv_t = dt_x * bvx + dt_z * bvz
            for k in range(ns):
                u_loc = blk[k][1]
                if u_loc < 2.0:
                    continue
                th = math.degrees(math.atan2(vl_all[k] - vc_b, u_loc - uc_b))
                # compare in (x, z) directly (accurate since blk verts are on actual surface)
                d2 = (blk[k][0] - xt) ** 2 + (blk[k][2] - zt) ** 2
                if best is None or d2 < best[0]:
                    best = (d2, s_i, th)
        return [round(best[1], 6), round(best[2], 4), amp, round(sig_s, 6), sig_th_rad]

    base_b = [
        exact_bump(45.0, 93.65, -0.65, 2.3 / L_path, 0.20),
        exact_bump(60.8, 93.0, -0.38, 0.65 / L_path, 0.14),
    ]
    bumps_lr = list(base_b)
    for b in base_b:
        bb = list(b)
        bb[1] = round(180.0 - b[1], 4)
        bumps_lr.append(bb)

    objs.append(_d_ploft("head_profile_loft", h_path, h_profiles, mat=mat,
                         sides=sides_h, steps=steps_h, bumps=bumps_lr,
                         cap_start="round", cap_end="pole"))

    # Carved mesh in world coordinates to query surface |Y| and top Z exactly
    carved = _ploft_op(h_path, h_profiles, sides=sides_h, steps=steps_h, bumps=bumps_lr,
                       cap_start="round", cap_end="pole")

    def surf_y(xw, zw):
        ys = [abs(v[1]) for v in carved.verts if abs(v[0] - xw) < 0.55 and abs(v[2] - zw) < 0.45]
        if not ys:
            ys = [abs(v[1]) for v in carved.verts if abs(v[0] - xw) < 1.05 and abs(v[2] - zw) < 0.95]
        return max(ys) if ys else 3.2

    def top_surf_z(xw):
        zs = [v[2] for v in carved.verts if abs(v[0] - xw) < 1.15]
        if not zs:
            zs = [v[2] for v in carved.verts if abs(v[0] - xw) < 2.5]
        return max(zs) if zs else None

    # Eyelid hood & eyeball: author in head-local XZ, transform with head_pt, query surf_y at posed XZ
    xz_pts = [(41.6, 94.1), (43.6, 94.85), (45.8, 94.85), (48.2, 94.05)]
    hw_hh = [(0.50, 0.42), (1.38, 0.95), (1.40, 0.96), (0.50, 0.42)]
    epath_local = []
    for (x, z), (hw, hh) in zip(xz_pts, hw_hh):
        xw, zw = head_pt(x, z)
        sy = surf_y(xw, zw)
        protrude = 0.68 if hw > 1.0 else -0.32
        # bvec normal offset in posed Y vs Z: approximate outward normal mostly along Y and slightly up
        epath_local.append((xw, sy - hw + protrude, zw))
    esecs = [[i / (len(xz_pts) - 1), hw, hh] for i, (hw, hh) in enumerate(hw_hh)]

    eye_xz = [(42.0, 93.25), (43.8, 93.85), (45.8, 93.85), (47.6, 93.2)]
    eye_wh = [(0.42, 0.34), (1.05, 0.66), (1.08, 0.66), (0.42, 0.34)]
    eye_base = []
    for (ex, ez), (hw_e, hh_e) in zip(eye_xz, eye_wh):
        xw, zw = head_pt(ex, ez)
        sy_e = surf_y(xw, zw)
        eye_base.append((xw, sy_e - hw_e - 0.08, zw))
    eye_s = [[i / (len(eye_base) - 1), r[0], r[1]] for i, r in enumerate(eye_wh)]

    for side in (1.0, -1.0):
        sname = "L" if side > 0 else "R"
        pth = [(p[0], side * abs(p[1]), p[2]) for p in epath_local]
        objs.append(_d_loft("upper_eyelid_hood_" + sname, pth, esecs, mat=mat, sides=40, steps=12,
                            exp_keys=[[0.0, 2.0], [1.0, 2.0]], cap_start="round", cap_end="round"))
        pth_e = [(pt[0], side * abs(pt[1]), pt[2]) for pt in eye_base]
        objs.append(_d_loft("socket_eyeball_" + sname, pth_e, eye_s, mat=mat, sides=48, steps=12,
                            exp_keys=[[0.0, 2.0], [1.0, 2.0]]))

    # Whiskers
    for side in (1.0, -1.0):
        sname = "L" if side > 0 else "R"
        wloc = [(34.8, 96.2), (30.2, 96.0), (25.6, 96.3), (20.4, 97.4)]
        wys = [1.9, 2.7, 3.4, 4.0]
        wpath = []
        for (wx, wz), wy in zip(wloc, wys):
            px, pz = head_pt(wx, wz)
            wpath.append((px, side * wy, pz))
        wsec = [[0.0, 1.25, 1.05], [0.3, 1.45, 1.35], [0.68, 1.10, 0.95], [1.0, 0.05, 0.05]]
        objs.append(_d_loft("whisker_plume_" + sname, wpath, wsec, mat=mat, sides=36, steps=12,
                            cap_start="round", cap_end="round"))

    # Curled tongue (author in local XZ, map every point by head_pt)
    tcx, tcz, tR = 56.6, 82.3, 2.25
    tongue_local = [(48.2, 83.4), (51.2, 83.1), (52.8, 82.95)]
    for k in range(32):
        u = k / 31.0
        ang = math.radians(134.0 - 280.0 * u)
        tongue_local.append((tcx + tR * math.cos(ang), tcz + tR * math.sin(ang)))
    tongue_pts = []
    for (tx0, tz0) in tongue_local:
        px, pz = head_pt(tx0, tz0)
        tongue_pts.append((px, 0.0, pz))
    t_secs = [[_r5(ri / 27.0), _r5(1.30 - 0.74 * ((ri / 27.0) ** 0.85)), _r5(1.30 - 0.74 * ((ri / 27.0) ** 0.85)), 0.0, 0.0]
              for ri in range(28)]
    objs.append(_d_loft("curled_tongue", tongue_pts, t_secs, mat=mat, sides=48, steps=8,
                        exp_keys=[[0.0, 2.0], [1.0, 2.0]]))

    # Crown bars (local XZ mapped by head_pt so they stay glued to skull dome)
    crown_bars = [
        ([(43.6, 100.2), (40.0, 102.0), (34.0, 102.2), (29.8, 101.2), (28.4, 100.0)], 2.45, 1.36, 1.45, 0.95),
        ([(42.0, 101.9), (38.2, 104.7), (32.6, 105.0), (28.8, 103.9), (27.8, 102.6)], 2.35, 1.30, 1.4, 0.9),
        ([(39.2, 103.8), (35.6, 106.0), (31.2, 106.2), (28.4, 105.2), (27.6, 104.0)], 2.15, 1.20, 1.3, 0.85),
    ]
    for bi, (bp, hw0, hh0, hw1, hh1) in enumerate(crown_bars):
        bp_world = []
        for k_idx, (bx, bz) in enumerate(bp):
            px, pz = head_pt(bx, bz)
            u = k_idx / float(len(bp) - 1)
            sw_b = math.sin(u * math.pi)
            hh_u = (hh0 + (hh1 - hh0) * u) * (1.0 + 0.08 * sw_b)
            tsz = top_surf_z(px)
            if tsz is not None:
                if k_idx in (0, len(bp) - 1):
                    # Both ends buried deep inside skull skin (never hover!)
                    pz = min(pz, tsz - 0.45 * hh_u - 0.15)
                else:
                    # Bottom of ridge (pz - hh_u) stays embedded in skin while ridge follows skull dome
                    pz = min(pz, tsz + 0.30 * hh_u)
            bp_world.append((px, 0.0, pz))
        secs_b = []
        for k in range(6):
            u = k / 5.0
            sw_b = math.sin(u * math.pi)
            secs_b.append([u, (hw0 + (hw1 - hw0) * u) * (1.0 + 0.06 * sw_b),
                           (hh0 + (hh1 - hh0) * u) * (1.0 + 0.08 * sw_b)])
        objs.append(_d_loft("crown_bar_%d" % (bi + 1), bp_world, secs_b, mat=mat, sides=40, steps=10,
                            exp_keys=[[0.0, 2.2], [1.0, 2.2]]))
    horn_local = [(28.8, 102.8), (26.6, 105.9), (25.6, 108.1)]
    horn_p = []
    horn_hh = [1.35, 1.10, 0.50]
    for idx_h, (hx, hz) in enumerate(horn_local):
        px, pz = head_pt(hx, hz)
        tsz = top_surf_z(px)
        if tsz is not None:
            pz = min(pz, tsz - 0.6) if idx_h == 0 else min(pz, tsz + 0.6 * horn_hh[idx_h])
        horn_p.append((px, 0.0, pz))
    horn_s = [[0.0, 1.45, 1.35], [0.4, 1.15, 1.1], [0.8, 0.78, 0.72], [1.0, 0.55, 0.5]]
    objs.append(_d_loft("rear_crown_horn", horn_p, horn_s, mat=mat, sides=32, steps=10))
    return objs


# ---------------------------------------------------------------------------
# Limb builder (anchored to sampled body centerline + exact floor leveling)
# ---------------------------------------------------------------------------

# Reference limb curves relative to reference root anchor (shoulder / hip center)
_LIMB_TEMPLATES = [
    # (lid, local offsets relative to (rref_x, rref_z) anchor, lsc, l_eu, l_ev, ball_offset, grounded, fdir, root_ref_xz)
    ("limb_fore_far",
     [(0, 0, -1.1), (7.0, 0.3, -5.5), (14.0, 0.9, -12.5), (12.1, 1.5, -17.5),
      (21.0, 1.8, -24.7), (30.5, 1.9, -34.2), (36.5, 1.9, -39.9), (39.3, 1.9, -43.15), (41.9, 1.9, -43.62)],
     [0.58, 0.62, 0.56, 0.46, 0.40, 0.34, 0.28, 0.28, 0.27],
     [0.90, 0.90, 0.90, 0.92, 0.94, 0.96, 1.0, 1.08, 1.12],
     [1.05, 1.05, 1.03, 1.02, 1.00, 1.00, 1.04, 1.26, 1.48],
     (41.7, 1.9, -43.58), True, (1.0, -0.03), (32.5, 45.7)),
    ("limb_fore_near",
     [(0, 0, -1.0), (-5.0, -0.6, -4.6), (-13.5, -1.6, -9.4), (-18.0, -2.1, -16.3),
      (-20.5, -2.3, -24.8), (-22.7, -2.3, -34.3), (-23.5, -2.3, -40.4), (-23.3, -2.3, -43.12), (-21.5, -2.3, -43.64)],
     [0.58, 0.62, 0.56, 0.46, 0.40, 0.34, 0.28, 0.28, 0.27],
     [0.90, 0.90, 0.90, 0.92, 0.94, 0.96, 1.0, 1.08, 1.12],
     [1.05, 1.05, 1.03, 1.02, 1.00, 1.00, 1.04, 1.26, 1.48],
     (-21.7, -2.3, -43.6), True, (1.0, -0.03), (28.5, 45.8)),
    ("limb_hind_far",
     [(0, 0, -1.2), (2.5, 0.8, -6.7), (7.3, 2.4, -13.7), (10.7, 3.3, -19.0),
      (7.3, 3.6, -25.0), (4.5, 3.8, -30.0), (11.0, 3.8, -35.4), (16.7, 3.8, -37.9), (19.9, 3.8, -38.85)],
     [0.58, 0.64, 0.58, 0.47, 0.40, 0.33, 0.26, 0.23, 0.20],
     [0.90, 0.90, 0.90, 0.92, 0.94, 0.96, 1.0, 1.08, 1.12],
     [1.05, 1.05, 1.04, 1.03, 1.0, 1.0, 1.04, 1.30, 1.54],
     (20.3, 3.8, -38.8), False, (0.96, -0.26), (-34.5, 48.2)),
    ("limb_hind_near",
     [(0, 0, -1.0), (-8.5, -0.8, -5.0), (-17.5, -1.9, -9.4), (-29.0, -2.8, -15.0),
      (-34.5, -3.1, -20.7), (-37.8, -3.2, -29.7), (-39.5, -3.2, -41.8), (-39.2, -3.2, -45.62), (-37.4, -3.2, -46.13)],
     [0.60, 0.66, 0.60, 0.48, 0.41, 0.34, 0.29, 0.29, 0.28],
     [0.90, 0.90, 0.90, 0.92, 0.94, 0.96, 1.0, 1.08, 1.12],
     [1.05, 1.05, 1.04, 1.02, 1.00, 1.00, 1.04, 1.26, 1.48],
     (-37.6, -3.2, -46.1), True, (1.0, -0.03), (-31.0, 48.2)),
]


def _nearest_centerline_point(centers, xq, zq):
    best = None
    bi = 0
    for i, (cx, _, cz) in enumerate(centers):
        d2 = (cx - xq) ** 2 + (cz - zq) ** 2
        if best is None or d2 < best:
            best = d2
            bi = i
    return bi, centers[bi]


def _build_limbs(params, centers):
    objs = []
    mat = params["material"]
    stride_s = _clamp(params["stride_scale"], 0.78, 1.25)
    lift_mm = _clamp(params["lift_height_mm"], 4.5, 18.0)
    thick = _clamp(params["leg_thickness"], 0.85, 1.2)
    ground_c = _clamp(params["ground_clearance_mm"], 0.25, 1.2)

    # Reference root heights: roots buried 3mm below dorsal skin inside body centerline
    for (lid, loc_pts, lsc, l_eu, l_ev, ball_off, grounded, fdir, (rref_x, rref_z)) in _LIMB_TEMPLATES:
        bi, (cx, _, cz) = _nearest_centerline_point(centers, rref_x, rref_z)
        # Anchor lateral Y for root inside body (±2.4 mm Y relative to centerline)
        ry_sign = 1.0 if loc_pts[0][1] >= 0 else -1.0
        ry_root = ry_sign * 2.3
        root_x = cx
        root_z = cz - 0.6  # inside ribcage

        # loc_pts entries are ALREADY local offsets relative to limb anchor point loc_pts[0].
        # Reference origin of offsets is loc_pts[0] itself (never subtract rref_x here!).
        dx0, dy0 = loc_pts[0][0], loc_pts[0][1]
        # Foot target horizontal reach from root anchor = ball offset X minus offset-0 X
        foot_dx = (ball_off[0] - dx0) * stride_s
        foot_x = root_x + foot_dx

        if grounded:
            # Solve vertical scale so paw ball sits near floor (target ball z = ground_c + 1.85)
            target_ball_z = ground_c + 1.85
            span_z = (ball_off[2] - (loc_pts[0][2]))  # negative (~ -42.5)
            target_span = target_ball_z - root_z
            # scale z interpolation relative to root so all intermediate heights follow smoothly
            z_scale = target_span / span_z
            ball_z_target = target_ball_z
        else:
            target_ball_z = lift_mm + 2.6
            span_z = (ball_off[2] - loc_pts[0][2])
            z_scale = (target_ball_z - root_z) / span_z
            ball_z_target = target_ball_z

        by = ry_sign * abs(ball_off[1])
        ux, uz = fdir
        ul = math.hypot(ux, uz)
        ux, uz = ux / ul, uz / ul

        # Build 3 staggered curved claws from posed paw ball anchor
        toe_cfgs = [(-1.0, 0.92, -1.55), (0.0, 1.12, -0.65), (1.0, 1.02, -1.05)]
        claw_objs = []
        mid_axis_pt = None
        bx, bz = foot_x, ball_z_target
        rks = [[0.0, 1.28], [0.22, 1.24], [0.48, 1.06], [0.72, 0.82], [0.90, 0.50], [1.0, 0.18]]
        for ti, (fan, ls, back_off) in enumerate(toe_cfgs):
            y0 = by + fan * 1.30
            sx = bx + ux * (back_off - 1.5)
            sz = bz + uz * (back_off - 1.5) + (0.35 if grounded else 0.1)
            hook_depth = 3.4 if not grounded else 1.95
            toe_local = [
                (0.0, 0.0),
                (2.3 * ls, 0.32 * ls),
                (4.1 * ls, 0.05),
                (5.25 * ls, -0.78 * (hook_depth / 1.95)),
                (5.7 * ls, -1.52 * (hook_depth / 1.95)),
                (5.32 * ls, -1.95 * (hook_depth / 1.95)),
            ]
            tpath = []
            for (sf, hz) in toe_local:
                wx = sx + ux * sf
                wz = sz + uz * sf + hz * (0.92 if grounded else 1.0)
                wy = y0 + fan * 0.34 * sf
                tpath.append([wx, wy, wz])
            # Exact outer-surface clearance from circular cross-section radius & tangent slope
            n_tp = len(tpath)
            min_bottom = float("inf")
            for j in range(n_tp):
                fj = j / float(n_tp - 1)
                rj = rks[-1][1]
                for m_i in range(len(rks) - 1):
                    f0, r0 = rks[m_i]
                    f1, r1 = rks[m_i + 1]
                    if f0 <= fj <= f1:
                        rj = r0 + (r1 - r0) * (fj - f0) / max(1e-9, f1 - f0)
                        break
                p_prev = tpath[max(0, j - 1)]
                p_next = tpath[min(n_tp - 1, j + 1)]
                tx, ty, tz = (p_next[c] - p_prev[c] for c in range(3))
                tl = math.sqrt(tx * tx + ty * ty + tz * tz) or 1.0
                tz_u = abs(tz) / tl
                z_down = rj * math.sqrt(max(0.0, 1.0 - tz_u * tz_u))
                bottom_j = tpath[j][2] - z_down
                if bottom_j < min_bottom:
                    min_bottom = bottom_j
            desired_min = ground_c if grounded else lift_mm
            dz_lift = desired_min - min_bottom
            for p in tpath:
                p[0] = round(p[0], 3)
                p[1] = round(p[1], 3)
                p[2] = round(p[2] + dz_lift, 3)
            if ti == 1:
                pA, pB = tpath[1], tpath[2]
                mid_axis_pt = [0.5 * (pA[0] + pB[0]), 0.5 * (pA[1] + pB[1]), 0.5 * (pA[2] + pB[2])]
            claw_objs.append(_d_sweep(lid + "_claw_%d" % ti, tpath, 1.0, rks, mat=mat,
                                      sides=32, steps=10, curve="catmull", cap=True))

        # Leg sweep control points: root anchored at body centerline, intermediate points blend X stretch & Z scale
        lp = []
        for i, (dx_l, dy_l, dz_l) in enumerate(loc_pts):
            u = i / float(len(loc_pts) - 1)
            px = root_x + (dx_l - dx0) * stride_s
            py = ry_root + (dy_l - dy0)
            # start from root_z, interpolate toward foot_z along fraction u_z
            pz = root_z + dz_l * z_scale
            lp.append((px, py, pz))
        # Root fixed inside ribcage; terminal tip fixed on middle-claw knuckle
        lp[0] = (root_x, ry_root, root_z)
        lp_full = [[float(p[0]), float(p[1]), float(p[2])] for p in lp] + \
                  [[float(mid_axis_pt[0]), float(mid_axis_pt[1]), float(mid_axis_pt[2])]]
        K = len(lp_full)
        lsc_full = list(lsc) + [0.055]
        l_eu_full = list(l_eu) + [0.95]
        l_ev_full = list(l_ev) + [1.45]
        rk = [[k / float(K - 1), lsc_full[k]] for k in range(K)]
        ek = [[k / float(K - 1), l_eu_full[k], l_ev_full[k]] for k in range(K)]

        # Self-calibrating loop: measure REAL generated tube mesh min Z (not control-point approx)
        # and compensate interior control-point heights so Catmull sag / ellipse tilt never causes
        # floor penetration. Root (j=0) and terminal claw anchor (j=K-1) remain fixed.
        target_tube_min_z = ground_c if grounded else (lift_mm + 0.35)
        n_inner = K - 2  # last interior index is j = K-2
        for _it in range(6):
            m_probe = _sweep_op(lp_full, radius=10.0 * thick, sides=48, steps=10,
                                curve="catmull", cap=True, radius_keys=rk, ellipse_keys=ek)
            if not m_probe.verts:
                break
            zmin_probe = min(v[2] for v in m_probe.verts)
            err = target_tube_min_z - zmin_probe
            if abs(err) < 0.012:
                break
            for j in range(1, K - 1):
                u = j / float(n_inner)  # 0..1 across interior points
                # Smooth ramp localized to lower leg/ankle (u in 0.45..1.0) so thigh/hip shape is untouched
                t_w = max(0.0, min(1.0, (u - 0.45) / 0.55))
                w = t_w * t_w * (3.0 - 2.0 * t_w)
                lp_full[j][2] += err * w

        objs.append(_d_sweep(lid, lp_full, 10.0 * thick, rk, mat=mat, sides=64, steps=12, ek=ek))
        objs.extend(claw_objs)

        # Small hind/fore heel spur attached relative to knee segment of posed leg (never floats!)
        if lid in ("limb_fore_far", "limb_hind_near"):
            kp = lp_full[2]  # knee / elbow node on self-calibrated curve
            sgn = ry_sign
            # Compute local limb surface point at knee (local radius from lsc[2] & thick)
            kp_prev, kp_next = lp_full[1], lp_full[3]
            ttx, ttz = kp_next[0] - kp_prev[0], kp_next[2] - kp_prev[2]
            ttl = math.hypot(ttx, ttz) or 1.0
            ttx, ttz = ttx / ttl, ttz / ttl
            # Outward dorsal-back normal of the knee bend (left normal of upward leg direction)
            onx, onz = ttz, -ttx
            # Ensure normal points backwards (-X) or outward consistently with knee spur direction
            if onx > 0:
                onx, onz = -onx, -onz
            R_kp = 10.0 * thick * lsc[2] * 0.95  # local tube radius at knee
            r_embed = R_kp * 0.82  # start just inside skin surface
            sp0 = (kp[0] + onx * r_embed, kp[1] + sgn * 0.3, kp[2] + onz * r_embed)
            sp1 = (kp[0] + onx * (R_kp + 1.8), kp[1] + sgn * 0.5, kp[2] + onz * (R_kp + 1.8) + 0.8)
            sp2 = (kp[0] + onx * (R_kp + 4.2), kp[1] + sgn * 0.6, kp[2] + onz * (R_kp + 4.2) + 1.6)
            objs.append(_d_blade(lid + "_heel_spur", [sp0, sp1, sp2], 2.5, 1.12,
                                 [[0.0, 1.37], [0.28, 2.5], [0.68, 1.55], [1.0, 0.03]],
                                 [[0.0, 1.15], [0.5, 1.0], [1.0, 0.12]], mat=mat))
    return objs


# ---------------------------------------------------------------------------
# Torso, muscles & dorsal fins (sampled directly from posed body curve)
# ---------------------------------------------------------------------------

def _build_body_and_ornaments(params):
    objs = []
    mat = params["material"]
    body_pt, _ = _make_transform(params)

    # Map reference tail+torso+neck control points through body_pt
    ctrl_xz = [body_pt(x, z) for (x, z) in _TORSO_TAIL_XZ]
    bpath = [(x, 0.0, z) for (x, z) in ctrl_xz]
    body_sides = int(params["body_sides"])
    scales = {"rows": 72, "cols": 14, "height": 0.32, "engraved": True,
              "groove_width": 0.24, "belly_half_deg": 62.0, "belly_rings": 0.0,
              "start_frac": 0.33, "end_frac": 0.985}
    objs.append(_d_sweep("body_neck_tail", bpath, 10.0, _RKEYS, mat=mat,
                         sides=body_sides, steps=6, ek=_EKEYS, scales=scales, curve="catmull"))

    # Smooth sampled centerline for anchoring muscles, fins and legs
    centers = sample_path(bpath, steps=6, curve="catmull")

    # Muscles anchored relative to sampled shoulder/hip centerline points
    for side in (1.0, -1.0):
        sgn_tag = "pos" if side > 0 else "neg"
        _, (scx, _, scz) = _nearest_centerline_point(centers, 33.0, 46.0)
        _, (hcx, _, hcz) = _nearest_centerline_point(centers, -31.0, 48.2)
        el_sh = [
            {"shape": "ellipsoid", "pos": [_r5(scx + 3.2), _r5(side * 2.9), _r5(scz - 2.0)],
             "radii": [4.6, 1.65, 9.3], "op": "union", "rotate": [0.0, 102.8, round(side * 177.6, 2)], "blend": 1.6},
            {"shape": "ellipsoid", "pos": [_r5(scx - 9.2), _r5(side * 3.1), _r5(scz - 2.8)],
             "radii": [4.0, 1.5, 8.0], "op": "union", "rotate": [0.0, 95.5, round(side * -179.0, 2)], "blend": 1.6},
        ]
        objs.append({"id": "shoulder_muscle_" + sgn_tag, "type": "smooth_fuse", "elements": el_sh,
                     "smooth": 1.25, "resolution": 72, "material": mat, "relax": 1})
        el_hip = [
            {"shape": "ellipsoid", "pos": [_r5(hcx - 1.0), _r5(side * 2.75), _r5(hcz - 1.5)],
             "radii": [4.2, 1.6, 7.8], "op": "union", "rotate": [0.0, 105.8, round(side * 177.6, 2)], "blend": 1.5},
        ]
        objs.append({"id": "hip_muscle_" + sgn_tag, "type": "smooth_fuse", "elements": el_hip,
                     "smooth": 1.2, "resolution": 64, "material": mat, "relax": 1})

    # Dorsal fins: sample arc-length parameter along torso span from x≈-74 to upper neck
    _, p_lo = _nearest_centerline_point(centers, -74.9, 45.0)
    _, p_hi = _nearest_centerline_point(centers, 42.5, 56.0)
    # Find cumulative index of those nearest points in centers
    idx_lo = min(range(len(centers)), key=lambda i: (centers[i][0] - p_lo[0]) ** 2 + (centers[i][2] - p_lo[2]) ** 2)
    idx_hi = min(range(len(centers)), key=lambda i: (centers[i][0] - p_hi[0]) ** 2 + (centers[i][2] - p_hi[2]) ** 2)
    n_fins = int(_clamp(params["dorsal_count"], 14, 36))
    # Interpolate radius keys by path fraction
    def radius_at_frac(f):
        f = _clamp(f, 0.0, 1.0)
        for i in range(len(_RKEYS) - 1):
            f0, r0 = _RKEYS[i]
            f1, r1 = _RKEYS[i + 1]
            if f0 <= f <= f1:
                u = (f - f0) / max(1e-9, (f1 - f0))
                return 10.0 * (r0 + (r1 - r0) * u)
        return 10.0 * _RKEYS[-1][1]

    total_len = sum(math.dist(centers[i], centers[i + 1]) for i in range(len(centers) - 1))
    cum = [0.0]
    for i in range(1, len(centers)):
        cum.append(cum[-1] + math.dist(centers[i - 1], centers[i]))

    def frac_of_index(idx):
        return cum[idx] / max(1e-9, cum[-1])

    f_lo = frac_of_index(idx_lo)
    f_hi = frac_of_index(idx_hi)
    for k in range(n_fins):
        u = k / float(max(1, n_fins - 1))
        f_target = f_lo + (f_hi - f_lo) * u
        # find centers index with matching cumulative fraction
        ci = min(range(len(centers)), key=lambda i: abs(frac_of_index(i) - f_target))
        cx, _, cz = centers[ci]
        c_prev = centers[max(0, ci - 2)]
        c_next = centers[min(len(centers) - 1, ci + 2)]
        tx, tz = c_next[0] - c_prev[0], c_next[2] - c_prev[2]
        tl = math.hypot(tx, tz) or 1.0
        tx, tz = tx / tl, tz / tl  # path runs tail -> head (forward)
        # dorsal normal = left normal (-tz, tx) (on back +Z, on neck back -X)
        ndx, ndz = -tz, tx
        R = radius_at_frac(f_target) * 0.86  # cross-section vertical-ish half-height
        # bell envelope height profile along back (small tail, larger mid-back, tapering up neck)
        h = 2.6 + 3.4 * math.sin(math.pi * (0.15 + 0.7 * u)) ** 1.2
        if u > 0.82:
            h *= max(0.45, 1.0 - (u - 0.82) * 3.0)
        # Back-sweep direction along dorsal surface = (-tx, -tz) (away from head)
        p0 = (cx + ndx * (R * 0.72) - tx * 0.5, 0.0, cz + ndz * (R * 0.72) - tz * 0.5)
        p1 = (cx + ndx * (R + 0.45 * h) - tx * 0.9, 0.0, cz + ndz * (R + 0.45 * h) - tz * 0.9)
        p2 = (cx + ndx * (R + 0.85 * h) - tx * 1.9, 0.0, cz + ndz * (R + 0.85 * h) - tz * 1.9)
        w0 = round(2.9 if u < 0.2 or u > 0.85 else 3.9, 2)
        objs.append(_d_blade("dorsal_fin_%02d" % k, [p0, p1, p2], w0, 1.4,
                             [[0.0, w0], [0.45, round(w0 * 0.72, 2)], [0.8, round(w0 * 0.34, 2)], [1.0, 0.08]],
                             [[0.0, 1.3], [0.6, 1.05], [1.0, 0.24]], mat=mat, sides=16, steps=5))

    return objs, centers


def tang_dragon_spec(params: dict[str, Any] | None = None,
                     name: str = "tang_gilt_dragon") -> dict[str, Any]:
    """Generate a complete strict ``agentcad/1`` Tang walking dragon spec.

    Args:
        params: optional dict overriding keys of ``DEFAULT_PARAMS`` (unknown keys ignored,
            out-of-range numbers are clamped to safe anatomical envelopes).
        name: solid object name (also used as root union part id).

    Returns:
        ``agentcad/1`` spec dict ready for ``k1cad.model.Document(spec, strict=True)``.
    """
    p = dict(DEFAULT_PARAMS)
    if params:
        for k, v in params.items():
            if k in p and not isinstance(v, bool):
                p[k] = v

    mat_name = str(p["material"])
    body_objs, centers = _build_body_and_ornaments(p)
    head_objs = _build_head(p, (p["neck_lean_x_mm"], p["neck_height_mm"]))
    limb_objs = _build_limbs(p, centers)

    all_parts = body_objs + head_objs + limb_objs
    ids = [o["id"] for o in all_parts]
    root = {"id": name, "type": "union", "parts": ids, "material": mat_name}
    all_objs = all_parts + [root]

    mats = {
        GILT: {
            "color": "#F5F0E6", "metallic": 0.82, "roughness": 0.40,
            "texture": {"kind": "gilt_bronze", "size": 512, "mapping": "cyl_full",
                        "uv_scale": 2.0, "normal_strength": 0.45, "seed": 23,
                        "gold_hi": "#DEC07C", "gold_mid": "#BA9956", "gold_deep": "#7F5F35"},
        },
        "qinghua": {
            "color": "#F2EFE6", "metallic": 0.0, "roughness": 0.16,
            "texture": {"kind": "qinghua", "size": 512, "mapping": "cyl_full", "seed": 11},
        },
    }
    return {
        "schema": "agentcad/1", "kind": "solid", "name": name,
        "units": "mm",
        "materials": mats,
        "objects": all_objs,
    }


from .templates_vessels import build_vessel, list_vessel_templates, VESSEL_TEMPLATES  # noqa: E402
