"""High-aesthetic K1 native vessel templates (provenance-grade proportions).

Built to solve a specific failure mode seen in AI drafts: weaker models hand-
placing dozens of raw [r, z] coordinates produce stick-thin legs, wire-thin
ears, funnel mouths or camouflage-like blotches.

Design contract:
  * AI agents ONLY pick a template, a ``finish`` and 3-6 semantic proportions.
  * Every numeric parameter is clamped into proven classical proportions; leg,
    ear and rim positions are derived from the *clamped* body parameters so
    hostile/extreme inputs can never detach, float or invert geometry.
  * Every leaf object is independently watertight; root ``union`` merges closed
    shells (no shared-vertex non-manifold edges). Three-legged templates land
    their feet vertically on the exact plane z = 0.3 mm; footed (ring-foot)
    templates have their revolved foot sole exactly on z = 0.3 mm.
  * Pure standard-library, declarative ``agentcad/1`` JSON, strict-mode clean.
"""
from __future__ import annotations

import math
from typing import Any

from .templates_vessels import _clamp, _pchip


# ---------------------------------------------------------------------------
# Finish presets (all texture fields strictly inside materials.py whitelist)
# ---------------------------------------------------------------------------

FINISHES = ("gilt_patina", "celadon", "ge_ware", "qinghua")

_FINISH_CN = {
    "gilt_patina": "温润水银古鎏金包浆",
    "celadon": "龙泉粉青厚釉（乳浊玉润+极淡开片）",
    "ge_ware": "哥窑金丝铁线开片釉",
    "qinghua": "手绘感青花瓷（青花钴料五色+铁锈斑）",
}


def _finish_mat(finish: str, seed: int = 23) -> tuple[str, dict[str, Any]]:
    if finish not in FINISHES:
        finish = "gilt_patina"
    if finish == "celadon":
        return "celadon_glaze", {
            "color": "#F6F7F2", "metallic": 0.0, "roughness": 0.14,
            "texture": {
                "kind": "celadon_glaze", "size": 384, "mapping": "cyl_full",
                "uv_scale": 1.2, "normal_strength": 0.05, "scale": 1.15,
                "seed": seed, "color2": "#A4C7B2",
            },
        }
    if finish == "ge_ware":
        return "ge_crackle", {
            "color": "#F6F5EE", "metallic": 0.0, "roughness": 0.16,
            "texture": {
                "kind": "ge_crackle", "size": 384, "mapping": "cyl_full",
                "uv_scale": 1.25, "normal_strength": 0.06, "scale": 1.0,
                "seed": seed, "color2": "#E2DDCC",
            },
        }
    if finish == "qinghua":
        return "qinghua", {
            "color": "#F7F5EE", "metallic": 0.02, "roughness": 0.19,
            "texture": {
                "kind": "qinghua", "size": 512, "mapping": "cyl_full",
                "uv_scale": 1.3, "normal_strength": 0.15, "seed": seed,
                "color2": "#2B5C97", "scale": 7,
            },
        }
    return "gilt_patina", {
        "color": "#F7F4EC", "metallic": 0.88, "roughness": 0.32,
        "texture": {
            "kind": "gilt_patina", "size": 384, "mapping": "cyl_full",
            "uv_scale": 1.25, "normal_strength": 0.22, "seed": seed,
        },
    }


# ---------------------------------------------------------------------------
# Geometry helpers
# ---------------------------------------------------------------------------

def _dedup(prof: list[list[float]]) -> list[list[float]]:
    out: list[list[float]] = []
    for p in prof:
        r = max(0.0, round(float(p[0]), 3))
        z = round(float(p[1]), 3)
        if not out or abs(r - out[-1][0]) > 1e-4 or abs(z - out[-1][1]) > 1e-4:
            out.append([r, z])
    # Guarantee closure on rotation axis (r = 0 start and end)
    if out[0][0] != 0.0:
        out.insert(0, [0.0, out[0][1]])
    if out[-1][0] != 0.0:
        out.append([0.0, out[-1][1]])
    return out


def _densify_z(ctrl_rz: list[tuple[float, float]], step: float, z_start: float):
    """PCHIP outer wall from bottom (r, z_start) upward to top; returns (outer_points, curve_fn)."""
    pts = sorted([(z, r) for r, z in ctrl_rz], key=lambda x: x[0])
    zs = [p[0] for p in pts]
    rs = [p[1] for p in pts]
    # Deduplicate z values
    zu: list[float] = []
    ru: list[float] = []
    for z, r in zip(zs, rs):
        if zu and abs(z - zu[-1]) < 1e-4:
            continue
        zu.append(z)
        ru.append(r)
    f = _pchip(zu, ru)
    z_top = zu[-1]
    n = max(24, int((z_top - z_start) / step))
    outer = [[0.0, round(z_start, 3)]]
    for i in range(n + 1):
        z = min(z_top, z_start + (z_top - z_start) * i / float(n))
        outer.append([round(max(0.2, f(z)), 3), round(z, 3)])
    return outer, f, z_top


def _hollow_close(outer: list[list[float]], curve, z_top: float, z_bottom_outer: float,
                  rim_inner_r: float, wall: float) -> list[list[float]]:
    """Close a revolved vessel profile with rounded lip and inner wall (thick base)."""
    r_top_out = outer[-1][0]
    lip_out = round(r_top_out, 3)
    inner: list[list[float]] = []
    z_floor_in = z_bottom_outer + max(wall * 2.2, 6.0)
    zr = z_top - wall * 1.2
    while zr >= z_floor_in:
        r_in = max(2.0, curve(zr) - wall)
        inner.append([round(r_in, 3), round(zr, 3)])
        zr -= max(1.8, (z_top - z_floor_in) / 38.0)
    inner.append([round(max(2.0, curve(z_floor_in) - wall), 3), round(z_floor_in, 3)])
    inner.append([0.0, round(z_floor_in, 3)])
    prof = outer + [[lip_out, round(z_top, 3)], [round(rim_inner_r, 3), round(z_top, 3)]] + inner
    return _dedup(prof)


def _li_fold_rim_close(outer: list[list[float]], curve, z_fold0: float, z_rim: float,
                       r_fold: float, r_mouth_in: float, wall: float,
                       z_bottom_outer: float) -> list[list[float]]:
    """Song li-censer wide flat folded rim (平折沿方唇口, NOT a flared funnel)."""
    z_floor_in = z_bottom_outer + max(wall * 2.2, 7.0)
    inner: list[list[float]] = []
    zr = z_fold0 - 0.5
    while zr >= z_floor_in:
        r_in = max(2.0, curve(zr) - wall)
        inner.append([round(r_in, 3), round(zr, 3)])
        zr -= max(1.8, (z_fold0 - z_floor_in) / 34.0)
    inner.append([round(max(2.0, curve(z_floor_in) - wall), 3), round(z_floor_in, 3)])
    inner.append([0.0, round(z_floor_in, 3)])
    rim = [
        [round(r_fold, 3), round(z_fold0 + (z_rim - z_fold0) * 0.38, 3)],
        [round(r_fold * 1.035, 3), round(z_rim - (z_rim - z_fold0) * 0.22, 3)],
        [round(r_fold * 0.985, 3), round(z_rim, 3)],
        [round(r_mouth_in, 3), round(z_rim, 3)],
        [round(r_mouth_in * 0.99, 3), round(z_fold0 - 0.8, 3)],
    ]
    return _dedup(outer + rim + inner)


def _bulb_leg_path(R_belly: float, z_floor_out: float, leg_drop: float, theta_deg: float,
                   r_pos_frac: float = 0.68) -> tuple[list[list[float]], float]:
    """Plump bulbous milk-nipple leg (乳足) embedded deep in belly; lands vertically at z=0.3.

    Uses densely sampled PCHIP path + linear curve interpolation so the final segment is
    mathematically vertical -> end cap plane is strictly horizontal at z = 0.3 mm.
    """
    th = math.radians(theta_deg)
    ct, st = math.cos(th), math.sin(th)
    leg_r = R_belly * 0.148
    r_out = R_belly * r_pos_frac
    # Anchor points from inside belly down to foot sole (monotone decreasing z)
    z_pts = [
        z_floor_out + leg_drop * 1.30,
        z_floor_out + leg_drop * 0.72,
        0.3 + leg_drop * 0.42,
        0.3 + leg_drop * 0.17,
        0.3,
    ]
    r_pts = [
        R_belly * 0.46,
        R_belly * 0.60,
        r_out,
        r_out,
        r_out,
    ]
    f_r = _pchip(z_pts[::-1], r_pts[::-1])  # PCHIP on increasing z
    z_lo = 0.3 + leg_drop * 0.16
    path = []
    n_curve = 12
    for i in range(n_curve):
        z = z_floor_out + leg_drop * 1.30 - (z_floor_out + leg_drop * 1.30 - z_lo) * i / float(n_curve - 1)
        r = f_r(z)
        # tiny tangential offset to avoid exact alignment with revolve seam vertices
        path.append([round(r * ct - 0.31 * st, 3), round(r * st + 0.31 * ct, 3), round(z, 3)])
    # Strict vertical straight tail (identical x,y, strictly decreasing z) down to 0.3
    tail_x, tail_y = path[-1][0], path[-1][1]
    path.append([tail_x, tail_y, round(0.3 + leg_drop * 0.10, 3)])
    path.append([tail_x, tail_y, round(0.3 + leg_drop * 0.04, 3)])
    path.append([tail_x, tail_y, 0.3])
    return path, leg_r


def _standing_ear_path(r_start_abs: float, z_base: float, ear_h: float, r_rim: float,
                       theta_deg: float, ear_out: float = 1.12, r_second: float | None = None) -> tuple[list[list[float]], float]:
    """Upright ear (朝冠式厚立耳) with a rounded inward-hooking crown (NO slanted pipe-cut top).

    ``r_start_abs`` is exact embedded root radius (caller sets ~ wall*0.5 below outer skin)
    paired with small start radius_key so the root never pierces the inner cavity wall.
    """
    th = math.radians(theta_deg)
    ct, st = math.cos(th), math.sin(th)
    r2 = r_second if r_second is not None else max(r_start_abs + ear_h * 0.10, r_rim * 0.95)
    pts_rz = [
        (r_start_abs, z_base - ear_h * 0.06),       # shallow precise root under outer skin
        (r2, z_base + ear_h * 0.22),                # emerges cleanly from shoulder/neck
        (r_rim * ear_out, z_base + ear_h * 0.54),    # full outer blade
        (r_rim * (ear_out - 0.03), z_base + ear_h * 0.84),  # rising crown outer side
        (r_rim * (ear_out - 0.09), z_base + ear_h * 0.96),  # crown crest (near-horizontal tangent)
        (r_rim * (ear_out - 0.17), z_base + ear_h * 0.94),  # gentle inward hook back down
    ]
    path = [[round(r * ct, 3), round(r * st, 3), round(z, 3)] for r, z in pts_rz]
    ear_half_w = ear_h * 0.25
    return path, ear_half_w


def _spec(name: str, mats: dict, objects: list[dict]) -> dict[str, Any]:
    return {"schema": "agentcad/1", "kind": "solid", "name": name, "units": "mm",
            "materials": mats, "objects": objects}


def _params(in_defaults: dict[str, Any], params: dict[str, Any] | None) -> dict[str, Any]:
    p = dict(in_defaults)
    if params:
        for k, v in params.items():
            if k in p and not isinstance(v, bool):
                p[k] = v
    return p


# ---------------------------------------------------------------------------
# 1. Song li-censer: three bulb legs + upright ears + folded lip (宋式鬲式炉)
# ---------------------------------------------------------------------------

LI_CENSER_DEFAULTS: dict[str, Any] = {
    "height_mm": 195.0,        # overall scale reference (140..260)
    "belly_ratio": 0.56,       # max belly radius / H (0.48..0.64)
    "leg_ratio": 0.215,        # exposed milk-leg drop / H (0.17..0.28) - low plump legs only
    "ear_ratio": 0.20,         # ear height above shoulder / H (0.15..0.25)
    "fold_ratio": 0.84,        # folded rim outer radius / belly radius (0.78..0.90)
    "wall_mm": 4.6,            # body wall thickness (3.5..6.5)
    "finish": "gilt_patina",   # gilt_patina | celadon | ge_ware | qinghua
}

LI_CENSER_RANGES = {
    "height_mm": [140.0, 260.0], "belly_ratio": [0.48, 0.64], "leg_ratio": [0.17, 0.28],
    "ear_ratio": [0.15, 0.25], "fold_ratio": [0.78, 0.90], "wall_mm": [3.5, 6.5],
}


def li_censer_spec(params: dict[str, Any] | None = None, name: str = "li_censer") -> dict[str, Any]:
    p = _params(LI_CENSER_DEFAULTS, params)
    H = _clamp(p["height_mm"], *LI_CENSER_RANGES["height_mm"])
    rb_r = _clamp(p["belly_ratio"], *LI_CENSER_RANGES["belly_ratio"])
    Rb = rb_r * H
    leg_ratio = _clamp(p["leg_ratio"], *LI_CENSER_RANGES["leg_ratio"])
    # Proportion gate: legs never exceed 28% of scale height (no stick legs)
    leg_drop = leg_ratio * H
    ear_ratio = _clamp(p["ear_ratio"], *LI_CENSER_RANGES["ear_ratio"])
    fold_ratio = _clamp(p["fold_ratio"], *LI_CENSER_RANGES["fold_ratio"])
    wall = _clamp(p["wall_mm"], *LI_CENSER_RANGES["wall_mm"])

    z0 = 0.3
    z_floor = z0 + leg_drop
    z_rim = H * 0.78
    z_fold0 = z_rim - H * 0.052
    r_fold = Rb * fold_ratio
    r_mouth_in = max(Rb * 0.42, r_fold - wall * 2.4)
    # Make sure folded rim inner edge is outside neck curve radius at z_fold0 by >= wall
    step = max(1.6, H / 105.0)

    # Plump drooping belly peaking at lower third of body height, short neck under flat folded rim.
    # Two raised string-cord fillets (弦纹) embedded directly as PCHIP control points for smooth bulges.
    zb = z_floor
    zh = z_fold0 - zb
    ctrl = [
        (Rb * 0.48, zb), (Rb * 0.72, zb + zh * 0.07), (Rb * 0.90, zb + zh * 0.20),
        (Rb * 0.99, zb + zh * 0.35), (Rb, zb + zh * 0.44),             # fullest belly at ~44% body height
        (Rb * 0.975, zb + zh * 0.56), (Rb * 0.92, zb + zh * 0.66),
        (Rb * 0.82, zb + zh * 0.76),
        (Rb * 0.735, zb + zh * 0.83), (Rb * 0.765, zb + zh * 0.845), (Rb * 0.738, zb + zh * 0.86),  # 弦纹一
        (Rb * 0.705, zb + zh * 0.89), (Rb * 0.728, zb + zh * 0.902), (Rb * 0.708, zb + zh * 0.915), # 弦纹二
        (Rb * 0.698, zb + zh * 0.96), (Rb * 0.696, z_fold0 - 1.5),
    ]
    step = max(1.6, H / 110.0)
    outer, curve, _ = _densify_z(ctrl, step, zb)
    f_clean = curve
    prof = _li_fold_rim_close(outer, f_clean, z_fold0, z_rim, r_fold, r_mouth_in, wall, zb)

    mk, mdef = _finish_mat(str(p["finish"]), seed=29)
    mats = {mk: mdef}
    body_id = name + "_body"
    objs = [{"id": body_id, "type": "revolve", "profile": prof, "segments": 96, "cap": True, "material": mk}]

    # Three bulb milk legs at 90 deg (back) and 210/330 deg (front-left/right) -> symmetric about x=0
    part_ids = [body_id]
    for idx, th in enumerate((90.0, 210.0, 330.0)):
        lp, lr = _bulb_leg_path(Rb, z_floor, leg_drop, th)
        lid = "%s_leg_%d" % (name, idx)
        objs.append({
            "id": lid, "type": "sweep", "path": lp, "radius": round(lr, 3),
            "radius_keys": [[0.0, 1.30], [0.32, 1.24], [0.62, 1.00], [0.86, 0.74], [1.0, 0.55]],
            "ellipse": [1.0, 1.0], "sides": 28, "steps": 3, "curve": "linear", "cap": True,
            "material": mk,
        })
        part_ids.append(lid)

    # Two broad upright ears at 0 deg (+X) and 180 deg (-X)
    ear_h = ear_ratio * H
    z_ebase = z_fold0 - H * 0.075
    r_sh_base = f_clean(z_ebase) - wall * 0.45
    r_sh_second = f_clean(z_ebase + ear_h * 0.16) - 1.0
    for side_idx, th in enumerate((0.0, 180.0)):
        ep, ehw = _standing_ear_path(r_sh_base, z_ebase, ear_h, r_fold * 0.98, th, ear_out=1.13, r_second=r_sh_second)
        eid = "%s_ear_%d" % (name, side_idx)
        objs.append({
            "id": eid, "type": "sweep", "path": ep, "radius": round(ehw, 3),
            "radius_keys": [[0.0, 0.32], [0.14, 1.0], [0.50, 1.06], [0.85, 1.0], [1.0, 0.82]],
            "ellipse": [1.0, 0.52], "sides": 24, "steps": 10, "curve": "catmull", "cap": True,
            "material": mk,
        })
        part_ids.append(eid)

    objs.append({"id": name, "type": "union", "parts": part_ids})
    return _spec(name, mats, objs)


# ---------------------------------------------------------------------------
# 2. Archaic bronze tripod ding (商周圆腹青铜鼎 / 三足鼎式炉)
# ---------------------------------------------------------------------------

DING_DEFAULTS: dict[str, Any] = {
    "height_mm": 210.0,
    "belly_ratio": 0.54,       # max belly radius / H (0.48..0.60)
    "leg_ratio": 0.29,         # column leg exposed drop / H (0.23..0.34)
    "ear_ratio": 0.165,        # upright ear height / H (0.15..0.26)
    "leg_thick_ratio": 0.175,  # column leg radius / belly radius (0.15..0.21) -> thick legs
    "wall_mm": 5.0,
    "finish": "gilt_patina",
}

DING_RANGES = {
    "height_mm": [150.0, 280.0], "belly_ratio": [0.48, 0.60], "leg_ratio": [0.23, 0.34],
    "ear_ratio": [0.15, 0.26], "leg_thick_ratio": [0.15, 0.21], "wall_mm": [4.0, 6.5],
}


def tripod_ding_spec(params: dict[str, Any] | None = None, name: str = "tripod_ding") -> dict[str, Any]:
    p = _params(DING_DEFAULTS, params)
    H = _clamp(p["height_mm"], *DING_RANGES["height_mm"])
    Rb = _clamp(p["belly_ratio"], *DING_RANGES["belly_ratio"]) * H
    leg_drop = _clamp(p["leg_ratio"], *DING_RANGES["leg_ratio"]) * H
    ear_h = _clamp(p["ear_ratio"], *DING_RANGES["ear_ratio"]) * H
    leg_r = _clamp(p["leg_thick_ratio"], *DING_RANGES["leg_thick_ratio"]) * Rb
    wall = _clamp(p["wall_mm"], *DING_RANGES["wall_mm"])

    zb = 0.3 + leg_drop
    z_rim = zb + H * 0.60
    z_lip_in = z_rim - H * 0.03
    zh = z_lip_in - zb
    r_rim_out = Rb * 0.90
    r_mouth_in = r_rim_out - wall * 2.4

    # Raised band ridge (弦纹) placed as PCHIP control points for clean monotone profile
    ctrl = [
        (Rb * 0.35, zb), (Rb * 0.64, zb + zh * 0.08), (Rb * 0.84, zb + zh * 0.22),
        (Rb * 0.97, zb + zh * 0.42), (Rb, zb + zh * 0.55), (Rb * 0.975, zb + zh * 0.68),
        (Rb * 0.935, zb + zh * 0.77), (Rb * 0.955, zb + zh * 0.79), (Rb * 0.936, zb + zh * 0.81),
        (Rb * 0.90, zb + zh * 0.86), (r_rim_out * 0.96, zb + zh * 0.96),
        (r_rim_out, z_lip_in - 1.2),
    ]
    step = max(1.8, H / 110.0)
    outer, f_clean, _ = _densify_z(ctrl, step, zb)
    prof = _hollow_close(outer, f_clean, z_rim, zb, r_mouth_in, wall)

    mk, mdef = _finish_mat(str(p["finish"]), seed=31)
    mats = {mk: mdef}
    body_id = name + "_body"
    objs = [{"id": body_id, "type": "revolve", "profile": prof, "segments": 96, "cap": True, "material": mk}]
    part_ids = [body_id]

    # Three stout slightly-tapered column legs (柱足/蹄足)
    for idx, th_deg in enumerate((90.0, 210.0, 330.0)):
        th = math.radians(th_deg)
        ct, st = math.cos(th), math.sin(th)
        r_leg_axis = Rb * 0.70
        # Dense vertical/slightly-tapered path with strictly vertical tail landing at z=0.3
        z_start = zb + leg_drop * 0.85
        path = []
        for i in range(10):
            t = i / 9.0
            zz = z_start - (z_start - (0.3 + leg_drop * 0.18)) * t
            rr = r_leg_axis * (1.0 + 0.01 * t)
            path.append([round(rr * ct, 3), round(rr * st, 3), round(zz, 3)])
        tx, ty = path[-1][0], path[-1][1]
        path.append([tx, ty, round(0.3 + leg_drop * 0.09, 3)])
        path.append([tx, ty, 0.3])
        lid = "%s_leg_%d" % (name, idx)
        objs.append({
            "id": lid, "type": "sweep", "path": path, "radius": round(leg_r, 3),
            "radius_keys": [[0.0, 1.22], [0.35, 1.08], [0.80, 0.94], [1.0, 0.90]],
            "sides": 28, "steps": 3, "curve": "linear", "cap": True, "material": mk,
        })
        part_ids.append(lid)

    # Thick upright loop ears at 0 and 180 deg
    z_dear = z_lip_in - H * 0.04
    r_sh = f_clean(z_dear) - wall * 0.45
    r_sh2 = f_clean(z_dear + ear_h * 0.16) - 1.0
    for side_idx, th in enumerate((0.0, 180.0)):
        ep, ehw = _standing_ear_path(r_sh, z_dear, ear_h * 1.10, r_rim_out * 0.98, th, ear_out=1.11, r_second=r_sh2)
        eid = "%s_ear_%d" % (name, side_idx)
        objs.append({
            "id": eid, "type": "sweep", "path": ep, "radius": round(ehw, 3),
            "radius_keys": [[0.0, 0.32], [0.14, 1.0], [0.50, 1.06], [0.85, 1.0], [1.0, 0.82]],
            "ellipse": [1.0, 0.52], "sides": 24, "steps": 10, "curve": "catmull", "cap": True,
            "material": mk,
        })
        part_ids.append(eid)

    objs.append({"id": name, "type": "union", "parts": part_ids})
    return _spec(name, mats, objs)


# ---------------------------------------------------------------------------
# 3. Gui-style censer with ear pendants and high ring foot (簋式双耳圈足炉)
# ---------------------------------------------------------------------------

GUI_DEFAULTS: dict[str, Any] = {
    "height_mm": 200.0,
    "belly_ratio": 0.53,       # belly radius / H (0.47..0.59)
    "mouth_ratio": 0.86,       # mouth outer radius / belly radius (0.80..0.92)
    "foot_ratio": 0.54,        # ring foot radius / belly radius (0.48..0.60)
    "ear_ratio": 0.30,         # ear loop height above belly top / H (0.23..0.36)
    "wall_mm": 4.4,
    "finish": "celadon",
}

GUI_RANGES = {
    "height_mm": [160.0, 290.0], "belly_ratio": [0.47, 0.59], "mouth_ratio": [0.80, 0.92],
    "foot_ratio": [0.48, 0.60], "ear_ratio": [0.23, 0.36], "wall_mm": [3.5, 6.0],
}


def gui_censer_spec(params: dict[str, Any] | None = None, name: str = "gui_censer") -> dict[str, Any]:
    p = _params(GUI_DEFAULTS, params)
    H = _clamp(p["height_mm"], *GUI_RANGES["height_mm"])
    Rb = _clamp(p["belly_ratio"], *GUI_RANGES["belly_ratio"]) * H
    mouth_r = Rb * _clamp(p["mouth_ratio"], *GUI_RANGES["mouth_ratio"])
    foot_r = Rb * _clamp(p["foot_ratio"], *GUI_RANGES["foot_ratio"])
    ear_h = _clamp(p["ear_ratio"], *GUI_RANGES["ear_ratio"]) * H
    wall = _clamp(p["wall_mm"], *GUI_RANGES["wall_mm"])

    zb_foot = 0.3
    zb_bowl = H * 0.25           # bowl belly bottom above ground (sits on ring foot)
    z_rim = H * 0.86
    z_fold0 = z_rim - H * 0.045
    r_fold = mouth_r
    r_mouth_in = mouth_r - wall * 2.3

    # Solid-footed standard closed profile (grounded sole at z=0.3, outer wall up, inner wall down to inner floor on axis).
    ctrl = [
        (foot_r, 0.3), (foot_r * 1.05, H * 0.022), (foot_r * 1.03, H * 0.045), (foot_r * 0.92, H * 0.09),
        (foot_r * 0.88, H * 0.14), (Rb * 0.78, zb_bowl + H * 0.015),
        (Rb * 0.92, zb_bowl + (z_fold0 - zb_bowl) * 0.26),
        (Rb, zb_bowl + (z_fold0 - zb_bowl) * 0.44), (Rb * 0.97, zb_bowl + (z_fold0 - zb_bowl) * 0.62),
        (Rb * 0.90, zb_bowl + (z_fold0 - zb_bowl) * 0.80), (mouth_r * 0.97, z_fold0 - H * 0.03),
        (mouth_r, z_fold0 - 1.2),
    ]
    step = max(1.6, H / 115.0)
    outer, f_clean, _ = _densify_z(ctrl, step, 0.3)
    prof = _li_fold_rim_close(outer, f_clean, z_fold0, z_rim, r_fold, r_mouth_in, wall, 0.3)
    # _li_fold_rim_close starts at [0, 0.3]; inner floor z_floor_in = 0.3 + wall*2.2 keeps a solid heavy base

    mk, mdef = _finish_mat(str(p["finish"]), seed=37)
    mats = {mk: mdef}
    body_id = name + "_body"
    objs = [{"id": body_id, "type": "revolve", "profile": prof, "segments": 96, "cap": True, "material": mk}]
    part_ids = [body_id]

    # Two S-curved handles with pendant tabs (带珥双耳) at 0 and 180 deg
    r_attach = f_clean(zb_bowl + (z_fold0 - zb_bowl) * 0.40)
    for side_idx, th in enumerate((0.0, 180.0)):
        ct, st = math.cos(th), math.sin(th)
        r_top_handle = r_fold * 1.14
        z_mid = zb_bowl + H * 0.22
        pts = [
            (r_attach * 0.90, z_mid - H * 0.04),              # small root buried under belly wall
            (r_attach * 1.05, z_mid + H * 0.01),              # lower belly emergence
            (r_attach * 1.15, zb_bowl + H * 0.32),            # lower loop sweep outward
            (r_top_handle * 1.04, z_fold0 - H * 0.04),        # outer loop rising
            (r_top_handle * 0.98, z_fold0 + ear_h * 0.18),    # rounded ear crown arch
            (r_top_handle * 0.86, z_fold0 + ear_h * 0.14),    # inward hook top (no slanted cut)
        ]
        path = [[round(rr * ct, 3), round(rr * st, 3), round(zz, 3)] for rr, zz in pts]
        lid = "%s_ear_%d" % (name, side_idx)
        objs.append({
            "id": lid, "type": "sweep", "path": path, "radius": round(ear_h * 0.20, 3),
            "radius_keys": [[0.0, 0.42], [0.16, 0.95], [0.45, 0.92], [0.80, 1.05], [1.0, 0.78]],
            "ellipse": [1.0, 0.62], "sides": 24, "steps": 9, "curve": "catmull", "cap": True,
            "material": mk,
        })
        part_ids.append(lid)

    objs.append({"id": name, "type": "union", "parts": part_ids})
    return _spec(name, mats, objs)


def _dedup_open(prof: list[list[float]]) -> list[list[float]]:
    out: list[list[float]] = []
    for p in prof:
        r = max(0.0, round(float(p[0]), 3))
        z = round(float(p[1]), 3)
        if not out or abs(r - out[-1][0]) > 1e-4 or abs(z - out[-1][1]) > 1e-4:
            out.append([r, z])
    return out


# ---------------------------------------------------------------------------
# 4. Archaic gu / zun wine vessel: trumpet mouth, slim waist, high ring foot
#    (青铜花觚 / 出戟尊器型)
# ---------------------------------------------------------------------------

GU_DEFAULTS: dict[str, Any] = {
    "height_mm": 250.0,        # (190..320)
    "mouth_ratio": 0.25,       # mouth outer radius / H (0.22..0.29)
    "waist_ratio": 0.36,       # waist tube radius / mouth outer radius (0.30..0.42)
    "foot_ratio": 0.58,        # high ring foot radius / mouth outer radius (0.50..0.66)
    "wall_mm": 3.6,
    "finish": "gilt_patina",
}

GU_RANGES = {
    "height_mm": [190.0, 320.0], "mouth_ratio": [0.22, 0.29], "waist_ratio": [0.30, 0.42],
    "foot_ratio": [0.50, 0.66], "wall_mm": [3.0, 4.8],
}


def zun_gu_spec(params: dict[str, Any] | None = None, name: str = "zun_gu") -> dict[str, Any]:
    p = _params(GU_DEFAULTS, params)
    H = _clamp(p["height_mm"], *GU_RANGES["height_mm"])
    Rm = _clamp(p["mouth_ratio"], *GU_RANGES["mouth_ratio"]) * H
    rw = _clamp(p["waist_ratio"], *GU_RANGES["waist_ratio"])
    # Proportion gate: trumpet mouth must be at least 2.4x wider than slim waist
    rw = max(0.26, min(0.42, rw))
    rw = min(rw, 0.41)
    Rw = Rm * rw
    Rf = Rm * _clamp(p["foot_ratio"], *GU_RANGES["foot_ratio"])
    wall = _clamp(p["wall_mm"], *GU_RANGES["wall_mm"])

    # Crisp three-beat gu silhouette (三段利落分明，拒绝竹节波纹):
    # (1) high splayed ring foot (0.3..0.28H) tapering cleanly inward to narrow waist
    # (2) clean cylindrical waist with ONE subtle drum band (0.28H..0.72H)
    # (3) wide graceful trumpet mouth (0.72H..H)
    ctrl = [
        (Rf, 0.3), (Rf * 1.02, 2.5), (Rf * 0.90, H * 0.04),
        (Rf * 0.76, H * 0.13), (Rf * 0.62, H * 0.22),
        (Rw * 1.34, H * 0.28), (Rw * 1.26, H * 0.32), (Rw * 1.12, H * 0.37),  # single clean lower drum band
        (Rw * 1.04, H * 0.43), (Rw * 1.00, H * 0.51), (Rw * 1.01, H * 0.60),  # long straight clean waist
        (Rw * 1.08, H * 0.68), (Rw * 1.16, H * 0.73),
        (Rm * 0.32, H * 0.79), (Rm * 0.60, H * 0.87), (Rm * 0.86, H * 0.95), (Rm, H),
    ]
    # Pure clean monotone outer curve with smooth PCHIP
    step = max(1.5, H / 120.0)
    # Build via sorted ctrl on z
    pts = sorted([(z, r) for r, z in ctrl], key=lambda x: x[0])
    zs = [p[0] for p in pts]
    rs = [p[1] for p in pts]
    f_outer = _pchip(zs, rs)
    n = max(50, int(H / step))
    outer = [[0.0, 0.3]]
    for i in range(n + 1):
        z = 0.3 + (H - 0.3) * i / float(n)
        outer.append([round(max(0.5, f_outer(z)), 3), round(z, 3)])
    inner: list[list[float]] = []
    z_floor_in = H * 0.16 + wall * 3.0
    zr = H - wall * 0.8
    while zr >= z_floor_in:
        inner.append([round(max(1.8, f_outer(zr) - wall), 3), round(zr, 3)])
        zr -= max(1.5, H / 90.0)
    inner.append([round(max(1.8, f_outer(z_floor_in) - wall), 3), round(z_floor_in, 3)])
    inner.append([0.0, round(z_floor_in, 3)])
    prof = _dedup(outer + [[round(Rm * 1.015, 3), round(H, 3)], [round(Rm - wall, 3), round(H, 3)]] + inner)

    mk, mdef = _finish_mat(str(p["finish"]), seed=43)
    mats = {mk: mdef}
    body_id = name + "_body"
    objs = [
        {"id": body_id, "type": "revolve", "profile": prof, "segments": 96, "cap": True, "material": mk},
        {"id": name, "type": "union", "parts": [body_id]},
    ]
    return _spec(name, mats, objs)


# ---------------------------------------------------------------------------
# 5. Song gallbladder vase (宋式胆式瓶): full drooping belly into seamless cone neck
# ---------------------------------------------------------------------------

DAN_DEFAULTS: dict[str, Any] = {
    "height_mm": 275.0,
    "belly_ratio": 0.295,      # belly radius / H (0.26..0.33)
    "mouth_ratio": 0.098,      # mouth outer radius / H (0.085..0.115) -> mouth/belly ~0.33 (no funnel)
    "foot_ratio": 0.125,       # foot ring radius / H (0.11..0.145)
    "wall_mm": 4.2,
    "finish": "celadon",
}

DAN_RANGES = {
    "height_mm": [220.0, 340.0], "belly_ratio": [0.26, 0.33], "mouth_ratio": [0.085, 0.115],
    "foot_ratio": [0.11, 0.145], "wall_mm": [3.5, 5.5],
}


def dan_ping_spec(params: dict[str, Any] | None = None, name: str = "dan_ping") -> dict[str, Any]:
    p = _params(DAN_DEFAULTS, params)
    H = _clamp(p["height_mm"], *DAN_RANGES["height_mm"])
    Rb = _clamp(p["belly_ratio"], *DAN_RANGES["belly_ratio"]) * H
    Rm = _clamp(p["mouth_ratio"], *DAN_RANGES["mouth_ratio"]) * H
    Rf = _clamp(p["foot_ratio"], *DAN_RANGES["foot_ratio"]) * H
    wall = _clamp(p["wall_mm"], *DAN_RANGES["wall_mm"])
    # Proportion gate: gallbladder vase has small lip, never funnel (mouth/belly ratio in 0.30..0.42)
    Rm = max(Rb * 0.30, min(Rb * 0.42, Rm))

    # Long smooth ovoid belly peaking low at 0.27H, continuous gradual cone taper up to tiny lip at 0.985H
    ctrl = [
        (Rf, 0.0), (Rf * 1.07, 3.0), (Rf * 1.04, 8.0),
        (Rb * 0.62, H * 0.065), (Rb * 0.86, H * 0.145), (Rb * 0.97, H * 0.215),
        (Rb, H * 0.275), (Rb * 0.99, H * 0.35), (Rb * 0.94, H * 0.435),
        (Rb * 0.84, H * 0.53), (Rb * 0.70, H * 0.62), (Rb * 0.56, H * 0.70),
        (Rb * 0.45, H * 0.78), (Rb * 0.37, H * 0.85), (Rm * 1.18, H * 0.915),
        (Rm * 1.03, H * 0.955), (Rm, H * 0.99),
    ]
    step = max(1.7, H / 135.0)
    outer, curve, zmax = _densify_z(ctrl, step, 0.0)
    z_rim = round(0.3 + zmax, 3)
    # Shift outer z by +0.3 so bottom sits at 0.3 like other K1 vessels
    outer_s = [[pt[0], round(pt[1] + 0.3, 3)] for pt in outer]
    inner: list[list[float]] = []
    zr = zmax
    while zr >= wall + 4.5:
        inner.append([round(max(3.0, curve(zr) - wall), 3), round(0.3 + zr, 3)])
        zr -= max(1.8, zmax / 42.0)
    inner.append([round(max(3.0, curve(wall + 4.5) - wall), 3), round(0.3 + wall + 4.5, 3)])
    inner.append([0.0, round(0.3 + wall + 4.5, 3)])
    prof = _dedup(outer_s + [[round(Rm * 1.03, 3), z_rim], [round(Rm * 1.02 - wall, 3), z_rim]] + inner)

    finish = str(p["finish"])
    if finish == "gilt_patina":
        # Dan vase in gold is acceptable; default from template is celadon
        pass
    mk, mdef = _finish_mat(finish, seed=19)
    mats = {mk: mdef}
    body_id = name + "_body"
    objs = [
        {"id": body_id, "type": "revolve", "profile": prof, "segments": 96, "cap": True, "material": mk},
        {"id": name, "type": "union", "parts": [body_id]},
    ]
    return _spec(name, mats, objs)


# ---------------------------------------------------------------------------
# 6. Three-legged incense lian censer with domed pearl-knob lid (宋式三足香奁/盖炉)
# ---------------------------------------------------------------------------

XL_DEFAULTS: dict[str, Any] = {
    "height_mm": 129.0,
    "belly_ratio": 0.39,       # body max radius / H
    "leg_ratio": 0.17,         # short splayed hoof leg height / H (plump, never stick legs)
    "wall_mm": 4.8,
    "finish": "gilt_patina",
}

XL_RANGES = {
    "height_mm": [110.0, 160.0], "belly_ratio": [0.36, 0.42],
    "leg_ratio": [0.14, 0.20], "wall_mm": [4.0, 6.0],
}

# Normalized (fr of max belly Rb, z_frac within body height bh) body profile
_XL_BODY_N = [
    (0.36, 0.0), (0.55, 0.012), (0.73, 0.045), (0.87, 0.11),
    (0.96, 0.20), (1.00, 0.32), (0.99, 0.46), (0.94, 0.58),
    (0.89, 0.70), (0.875, 0.80), (0.89, 0.90), (0.92, 1.0),
]

_XL_LID_N = [
    (0.96, 0.0), (0.95, 0.08), (0.92, 0.16), (0.87, 0.26),
    (0.79, 0.38), (0.68, 0.50), (0.55, 0.62), (0.41, 0.73),
    (0.29, 0.82), (0.20, 0.87), (0.145, 0.90),
    # pearl knob (宝珠钮) smoothly rising from lid shoulder
    (0.14, 0.915), (0.17, 0.935), (0.21, 0.96), (0.23, 0.985),
    (0.22, 1.02), (0.18, 1.05), (0.11, 1.075), (0.045, 1.09),
]


def xiang_lian_spec(params: dict[str, Any] | None = None, name: str = "xiang_lian") -> dict[str, Any]:
    """Three-legged covered incense censer (三足香奁) — proven proportions absorbed from draft batch 3."""
    p = _params(XL_DEFAULTS, params)
    H = _clamp(p["height_mm"], *XL_RANGES["height_mm"])
    Rb = _clamp(p["belly_ratio"], *XL_RANGES["belly_ratio"]) * H
    leg_h = _clamp(p["leg_ratio"], *XL_RANGES["leg_ratio"]) * H
    wall = _clamp(p["wall_mm"], *XL_RANGES["wall_mm"])

    z_body = 0.3 + leg_h
    bh = H * 0.335                       # body height up to mouth rim
    z_rim = z_body + bh

    ctrl = [(fr * Rb, z_body + fz * bh) for fr, fz in _XL_BODY_N]
    outer, curve, z_top = _densify_z(ctrl, max(0.8, H / 230.0), z_body)
    prof = _hollow_close(outer, curve, z_rim, z_body, max(2.0, curve(z_rim) - wall), wall)

    mk, mdef = _finish_mat(str(p["finish"]), seed=53)
    mats = {mk: mdef}
    body_id = name + "_body"
    objs: list[dict] = [{"id": body_id, "type": "revolve", "profile": prof, "segments": 96, "cap": True, "material": mk}]
    parts = [body_id]

    # Domed lid with pearl finial: inner underside sits snugly over rim (lid skirt overlaps outer lip slightly)
    z_lid0 = z_rim - H * 0.010
    lid_h = H - z_lid0
    lctrl = [(fr * Rb, z_lid0 + fz * lid_h / 1.09 * 1.09) for fr, fz in _XL_LID_N]
    # Normalize lid highest point to exact H (keep relative pearl-knob shape)
    z_lid_max = max(z for _, z in lctrl)
    lctrl = [(r, round(z_lid0 + (z - z_lid0) * (H - z_lid0) / max(1e-3, z_lid_max - z_lid0), 4)) for r, z in lctrl]
    louter, _, ltop = _densify_z(lctrl, max(0.7, H / 250.0), z_lid0)
    lid_prof = _dedup([[0.0, round(z_lid0, 3)]] + louter + [[0.0, round(ltop, 3)]])
    lid_id = name + "_lid"
    objs.append({"id": lid_id, "type": "revolve", "profile": lid_prof, "segments": 96, "cap": True, "material": mk})
    parts.append(lid_id)

    # Three short splayed hoof legs landing vertically at exact z = 0.3
    leg_r = H * 0.058
    for idx, th_deg in enumerate((90.0, 210.0, 330.0)):
        th = math.radians(th_deg)
        ct, st = math.cos(th), math.sin(th)
        rz = [
            (Rb * 0.56, z_body + H * 0.045),   # deep root inside solid floor
            (Rb * 0.66, z_body - H * 0.025),
            (Rb * 0.71, z_body - leg_h * 0.55),
            (Rb * 0.72, 0.3 + leg_h * 0.28),
        ]
        path = [[round(r * ct, 3), round(r * st, 3), round(z, 3)] for r, z in rz]
        tx, ty = path[-1][0], path[-1][1]
        path.append([tx, ty, round(0.3 + leg_h * 0.10, 3)])
        path.append([tx, ty, 0.3])            # strict vertical tail -> horizontal sole at z=0.3
        lid_pid = "%s_leg_%d" % (name, idx)
        objs.append({
            "id": lid_pid, "type": "sweep", "path": path, "radius": round(leg_r, 3),
            "radius_keys": [[0.0, 0.92], [0.35, 1.0], [0.66, 0.98], [0.86, 1.06], [1.0, 1.18]],
            "sides": 26, "steps": 4, "curve": "linear", "cap": True, "material": mk,
        })
        parts.append(lid_pid)

    objs.append({"id": name, "type": "union", "parts": parts})
    return _spec(name, mats, objs)


# ---------------------------------------------------------------------------
# 7. Song guan-er vase (官窑贯耳瓶): plump rounded belly (NO fish-tail cone) + neck-hugging tube handles
# ---------------------------------------------------------------------------

GE_PING_DEFAULTS: dict[str, Any] = {
    "height_mm": 250.0,
    "belly_ratio": 0.225,      # belly max radius / H
    "mouth_ratio": 0.082,      # mouth outer radius / H
    "foot_ratio": 0.105,       # foot outer radius / H
    "ear_ratio": 0.135,        # upright tube ear height / H
    "wall_mm": 4.2,
    "finish": "ge_ware",
}

GE_PING_RANGES = {
    "height_mm": [210.0, 290.0], "belly_ratio": [0.21, 0.245], "mouth_ratio": [0.07, 0.095],
    "foot_ratio": [0.09, 0.12], "ear_ratio": [0.11, 0.16], "wall_mm": [3.5, 5.2],
}


def guaner_ping_spec(params: dict[str, Any] | None = None, name: str = "guaner_ping") -> dict[str, Any]:
    """Guan-er bottle: full rounded belly (curved lower belly, not straight cone) + tall neck tube handles."""
    p = _params(GE_PING_DEFAULTS, params)
    H = _clamp(p["height_mm"], *GE_PING_RANGES["height_mm"])
    Rb = _clamp(p["belly_ratio"], *GE_PING_RANGES["belly_ratio"]) * H
    Rm = _clamp(p["mouth_ratio"], *GE_PING_RANGES["mouth_ratio"]) * H
    Rf = _clamp(p["foot_ratio"], *GE_PING_RANGES["foot_ratio"]) * H
    Rm = max(Rb * 0.30, min(Rb * 0.42, Rm))
    Rf = max(Rb * 0.38, min(Rb * 0.52, Rf))
    Rn = Rm * 0.80
    eh = _clamp(p["ear_ratio"], *GE_PING_RANGES["ear_ratio"]) * H
    wall = _clamp(p["wall_mm"], *GE_PING_RANGES["wall_mm"])

    # Plump pear-round belly reaching max width around 0.35H, convex curved lower wall (no cone/fishtail)
    ctrl = [
        (Rf, 0.3), (Rf * 1.02, 3.0), (Rf * 0.90, H * 0.025),
        (Rb * 0.42, H * 0.065), (Rb * 0.57, H * 0.105), (Rb * 0.73, H * 0.165),
        (Rb * 0.88, H * 0.235), (Rb * 0.97, H * 0.295), (Rb * 1.00, H * 0.35),
        (Rb * 0.995, H * 0.405), (Rb * 0.96, H * 0.46), (Rb * 0.90, H * 0.505),
        # shoulder bowstring rib (弦纹) and smooth neck shoulder
        (Rb * 0.93, H * 0.516), (Rb * 0.87, H * 0.530),
        (Rb * 0.72, H * 0.562), (Rb * 0.52, H * 0.598), (Rn * 1.22, H * 0.635), (Rn, H * 0.675),
        # neck bowstring rib
        (Rn * 0.98, H * 0.725), (Rn * 1.11, H * 0.735), (Rn * 1.10, H * 0.744), (Rn * 0.96, H * 0.755),
        (Rn * 0.95, H * 0.85), (Rn * 1.00, H * 0.94), (Rm * 0.92, H * 0.975), (Rm, H * 1.0),
    ]
    outer, curve, z_top = _densify_z(ctrl, max(0.9, H / 260.0), 0.3)
    prof = _hollow_close(outer, curve, z_top, 0.3, max(2.0, curve(z_top) - wall), wall)

    mk, mdef = _finish_mat(str(p["finish"]), seed=67)
    mats = {mk: mdef}
    body_id = name + "_body"
    objs: list[dict] = [{"id": body_id, "type": "revolve", "profile": prof, "segments": 96, "cap": True, "material": mk}]
    parts = [body_id]

    # Tall vertical tube ears positioned high on neck (top ~0.045H below mouth rim) and embedded along full height
    ear_r = Rb * 0.125
    z_base = z_top - eh - H * 0.045
    # Minimum neck radius over ear span so the whole tube stays embedded into neck wall (zero gap, zero inner-cavity breach)
    min_nr = min(curve(z_base + eh * k / 8.0) for k in range(9))
    x_axis = min_nr + ear_r * 0.62
    # Tube profile: flat rim opening upward, hollow tube top section, solid base embedded in neck
    r_in = ear_r * 0.62
    eprof = [
        [0.0, 0.0], [ear_r * 0.95, 0.0], [ear_r * 0.97, eh * 0.08],
        [ear_r, eh * 0.55], [ear_r, eh * 0.94], [ear_r * 0.96, eh],
        [r_in, eh], [r_in, eh * 0.58], [0.0, eh * 0.55],
    ]
    for idx, sx in ((0, 1.0), (1, -1.0)):
        sid = "%s_ear_%d" % (name, idx)
        pid = sid + "_pos"
        objs.append({"id": sid, "type": "revolve", "profile": _dedup(eprof), "segments": 44, "cap": True, "material": mk})
        objs.append({"id": pid, "type": "transform", "target": sid,
                     "translate": [round(sx * x_axis, 3), 0.0, round(z_base, 3)]})
        parts.append(pid)

    objs.append({"id": name, "type": "union", "parts": parts})
    return _spec(name, mats, objs)


PRO_VESSEL_TEMPLATES = {
    "li_censer": {
        "cn_name": "宋式鬲式三乳足双耳炉（平折沿方唇·矮胖乳足·厚立耳）",
        "builder": li_censer_spec, "defaults": LI_CENSER_DEFAULTS, "ranges": LI_CENSER_RANGES,
        "finishes": list(FINISHES),
    },
    "tripod_ding": {
        "cn_name": "商周圆腹青铜鼎/三足鼎式炉（粗壮柱足·厚立耳·弦纹）",
        "builder": tripod_ding_spec, "defaults": DING_DEFAULTS, "ranges": DING_RANGES,
        "finishes": list(FINISHES),
    },
    "gui_censer": {
        "cn_name": "簋式双耳带珥圈足炉（高圈足·S形垂珥耳）",
        "builder": gui_censer_spec, "defaults": GUI_DEFAULTS, "ranges": GUI_RANGES,
        "finishes": list(FINISHES),
    },
    "zun_gu": {
        "cn_name": "青铜花觚（大喇叭口·光素细腰·高撇圈足）",
        "builder": zun_gu_spec, "defaults": GU_DEFAULTS, "ranges": GU_RANGES,
        "finishes": list(FINISHES),
    },
    "dan_ping": {
        "cn_name": "宋式胆式瓶（低垂胆腹一体修长锥颈·小唇口）",
        "builder": dan_ping_spec, "defaults": DAN_DEFAULTS, "ranges": DAN_RANGES,
        "finishes": list(FINISHES),
    },
    "xiang_lian": {
        "cn_name": "宋式三足香奁盖炉（圆鼓盒身·宝珠钮隆盖·外撇三蹄短足）",
        "builder": xiang_lian_spec, "defaults": XL_DEFAULTS, "ranges": XL_RANGES,
        "finishes": list(FINISHES),
    },
    "guaner_ping": {
        "cn_name": "南宋官窑贯耳瓶（饱满圆弧鼓腹·双弦纹·颈侧高挺竖管贯耳）",
        "builder": guaner_ping_spec, "defaults": GE_PING_DEFAULTS, "ranges": GE_PING_RANGES,
        "finishes": list(FINISHES),
    },
}
