"""K1 native parametric vessel templates (proportion-driven, AI-agent friendly).

Why proportion-driven:
  Weaker / cheaper models should NOT have to hand-place 20+ profile [r, z] coordinates.
  Each template exposes 3-6 semantic parameters with safe anatomical envelopes
  (height, belly/shoulder ratio, neck ratio, mouth ratio, foot ratio, glaze palette)
  and automatically clamps them so the silhouette never self-intersects or collapses.
"""
from __future__ import annotations

from typing import Any


def _clamp(v: float, lo: float, hi: float) -> float:
    try:
        fv = float(v)
    except Exception:
        fv = lo
    return max(lo, min(hi, fv))


def _pchip(xs: list[float], ys: list[float]):
    n = len(xs)
    h = [xs[i + 1] - xs[i] for i in range(n - 1)]
    d = [(ys[i + 1] - ys[i]) / h[i] for i in range(n - 1)]
    m = [0.0] * n
    m[0], m[-1] = d[0], d[-1]
    for i in range(1, n - 1):
        if d[i - 1] * d[i] <= 0:
            m[i] = 0.0
        else:
            w1, w2 = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i])

    def f(x: float) -> float:
        if x <= xs[0]:
            return ys[0]
        if x >= xs[-1]:
            return ys[-1]
        i = 0
        while i < n - 2 and x > xs[i + 1]:
            i += 1
        t = (x - xs[i]) / h[i]
        return ((2 * t ** 3 - 3 * t ** 2 + 1) * ys[i]
                + (t ** 3 - 2 * t ** 2 + t) * h[i] * m[i]
                + (-2 * t ** 3 + 3 * t ** 2) * ys[i + 1]
                + (t ** 3 - t ** 2) * h[i] * m[i + 1])
    return f


def _densify_curve(ctrl_rz: list[tuple[float, float]], step: float):
    xs = [c[1] for c in ctrl_rz]
    ys = [c[0] for c in ctrl_rz]
    curve = _pchip(xs, ys)
    z_max = xs[-1]
    n = max(20, int(z_max / step))
    out = [[0.0, round(0.3, 3)]]
    for i in range(n + 1):
        zr = min(z_max, i * step)
        out.append([round(curve(zr), 3), round(0.3 + zr, 3)])
    return out, curve, z_max


def _close_hollow_vessel(outer: list[list[float]], curve, z_max: float, rim_outer_r: float,
                         rim_z: float, wall: float) -> list[list[float]]:
    r_top = rim_outer_r
    outer_full = outer[:-1] + [
        [round(r_top * 1.015, 3), round(rim_z - 1.2, 3)],
        [round(r_top * 1.045, 3), round(rim_z - 0.35, 3)],
        [round(r_top * 1.05, 3), round(rim_z, 3)],
    ]
    inner = []
    zr = z_max
    while zr >= wall + 4.0:
        inner.append([round(max(3.5, curve(zr) - wall), 3), round(0.3 + zr, 3)])
        zr -= 2.4
    inner.append([round(max(3.0, curve(wall + 4.0) - wall), 3), round(0.3 + wall + 4.0, 3)])
    inner.append([0.0, round(0.3 + wall + 4.0, 3)])
    prof = outer_full + [[round(r_top * 1.05 - wall, 3), round(rim_z, 3)]] + inner
    ded = []
    for p in prof:
        if not ded or abs(p[0] - ded[-1][0]) > 1e-4 or abs(p[1] - ded[-1][1]) > 1e-4:
            ded.append(p)
    return ded


def _glaze_mat(glaze: str, uv_scale: float = 1.35, roughness: float = 0.20, seed: int = 19) -> tuple[str, dict]:
    if glaze == "celadon_jade":
        # True Longquan celadon thick glaze (龙泉粉青厚釉 + 乳浊玉润 + 极淡开片), replaces gem_crystal stand-in
        return "celadon", {"color": "#F6F7F2", "metallic": 0.0, "roughness": 0.14,
                           "texture": {"kind": "celadon_glaze", "size": 384, "mapping": "cyl_full",
                                       "uv_scale": uv_scale, "normal_strength": 0.05, "scale": 1.15,
                                       "seed": seed, "color2": "#A4C7B2"}}
    if glaze == "ge_ware":
        return "ge_ware", {"color": "#F6F5EE", "metallic": 0.0, "roughness": 0.16,
                           "texture": {"kind": "ge_crackle", "size": 384, "mapping": "cyl_full",
                                       "uv_scale": uv_scale, "normal_strength": 0.06, "scale": 1.0,
                                       "seed": seed, "color2": "#E2DDCC"}}
    return "qinghua", {"color": "#F7F5EE", "metallic": 0.02, "roughness": roughness,
                       "texture": {"kind": "qinghua", "size": 512, "mapping": "cyl_full", "uv_scale": uv_scale,
                                   "normal_strength": 0.16, "seed": seed, "color2": "#2B5C97", "scale": 7}}


# ---------------------------------------------------------------------------
# 1. 玉壶春瓶（标准垂腹细颈撇口）
# ---------------------------------------------------------------------------

YUHUCHUN_DEFAULTS: dict[str, Any] = {
    "height_mm": 280.0,          # 瓶高 (220..340)
    "belly_ratio": 0.271,        # 最大腹半径 / 高 (0.25..0.30)，腹峰位置固定于约 0.27H
    "neck_ratio": 0.068,         # 细颈最细半径 / 高 (0.060..0.080)，颈径/身高≈0.136
    "mouth_ratio": 0.114,        # 口沿外半径 / 高 (0.095..0.130)，口半径/颈半径≈1.67
    "foot_ratio": 0.153,         # 足半径 / 高 (0.135..0.175)
    "wall_mm": 4.5,              # 胎壁厚 (3.5..6.0)
    "glaze": "qinghua",          # "qinghua" 青花 | "celadon_jade" 青瓷
}

YUHUCHUN_RANGES = {
    "height_mm": [220.0, 340.0], "belly_ratio": [0.25, 0.30], "neck_ratio": [0.060, 0.080],
    "mouth_ratio": [0.095, 0.130], "foot_ratio": [0.135, 0.175], "wall_mm": [3.5, 6.0],
}


def qinghua_yuhuchun_spec(params: dict[str, Any] | None = None, name: str = "yuhuchun_hero") -> dict[str, Any]:
    p = dict(YUHUCHUN_DEFAULTS)
    if params:
        for k, v in params.items():
            if k in p and not isinstance(v, bool):
                p[k] = v
    H = _clamp(p["height_mm"], *YUHUCHUN_RANGES["height_mm"])
    rb = _clamp(p["belly_ratio"], *YUHUCHUN_RANGES["belly_ratio"]) * H
    rn = _clamp(p["neck_ratio"], *YUHUCHUN_RANGES["neck_ratio"]) * H
    rm = _clamp(p["mouth_ratio"], *YUHUCHUN_RANGES["mouth_ratio"]) * H
    rf = _clamp(p["foot_ratio"], *YUHUCHUN_RANGES["foot_ratio"]) * H
    # Guarantee mouth/neck aesthetic ratio (1.45..1.85) so it never looks like a funnel
    rm = max(rn * 1.45, min(rn * 1.85, rm))
    wall = _clamp(p["wall_mm"], *YUHUCHUN_RANGES["wall_mm"])

    # Standard three-segment silhouette:
    # (1) heavy pear-shaped drooping belly peaking at 0.26H (full round belly)
    # (2) long slender straight waist neck spanning 0.58H..0.85H (the soul of yuhuchun)
    # (3) compact flared trumpet lip over the top 15% of height
    ctrl = [
        (rf, 0.0), (rf * 1.07, 3.5), (rf * 1.05, 9.0),
        (rb * 0.66, H * 0.068), (rb * 0.88, H * 0.15), (rb * 0.98, H * 0.215),
        (rb, H * 0.265),                                              # 垂腹最鼓点
        (rb * 0.975, H * 0.335), (rb * 0.88, H * 0.42),
        (rb * 0.70, H * 0.49), (rb * 0.50, H * 0.545),
        (rn * 1.40, H * 0.59), (rn * 1.08, H * 0.635),                # 接入细颈
        (rn * 1.02, H * 0.70), (rn * 0.98, H * 0.77), (rn * 1.00, H * 0.845),  # 修长微束腰直颈段
        (rn * 1.16, H * 0.875), (rm * 0.80, H * 0.915),               # 小巧撇口外展
        (rm * 0.93, H * 0.958), (rm, H * 0.99),
    ]
    step = max(1.8, H / 135.0)
    outer, curve, zmax = _densify_curve(ctrl, step)
    prof = _close_hollow_vessel(outer, curve, zmax, rm, round(0.3 + H, 3), wall)
    mk, mdef = _glaze_mat(str(p["glaze"]), uv_scale=1.4, roughness=0.19, seed=23)
    mats = {mk: mdef}
    return {
        "schema": "agentcad/1", "kind": "solid", "name": name, "units": "mm", "materials": mats,
        "objects": [
            {"id": "yhs_body", "type": "revolve", "profile": prof, "segments": 80, "cap": True, "material": mk},
            {"id": name, "type": "union", "parts": ["yhs_body"]},
        ],
    }


# ---------------------------------------------------------------------------
# 2. 青花折枝莲纹梅瓶（已审美验证的精修器型）
# ---------------------------------------------------------------------------

MEIPING_DEFAULTS: dict[str, Any] = {
    "height_mm": 266.0,          # (220..310)
    "shoulder_ratio": 0.346,     # 肩腹最大半径/身高 (0.32..0.37) —— 266*0.346≈92
    "mouth_ratio": 0.068,        # 口沿半径/身高 (0.056..0.082)
    "foot_ratio": 0.113,         # 足半径/身高 (0.10..0.135) —— 266*0.113≈30
    "wall_mm": 4.2,              # (3.5..5.5)
}


def qinghua_meiping_spec(params: dict[str, Any] | None = None, name: str = "meiping_hero") -> dict[str, Any]:
    p = dict(MEIPING_DEFAULTS)
    if params:
        for k, v in params.items():
            if k in p and not isinstance(v, bool):
                p[k] = v
    H = _clamp(p["height_mm"], 220.0, 310.0)
    Rmax = _clamp(p["shoulder_ratio"], 0.32, 0.37) * H
    Rm = _clamp(p["mouth_ratio"], 0.056, 0.082) * H
    Rf = _clamp(p["foot_ratio"], 0.10, 0.135) * H
    T = _clamp(p["wall_mm"], 3.5, 5.5)

    # Meiping classic proportions: short neck + tiny rolled lip, broad rounded shoulder at ~0.80H,
    # long elegant tapering sides down to narrow high foot (收胫).
    ctrl = [
        (Rf, 0.0), (Rf * 1.06, 3.0), (Rf * 1.02, 9.0),
        (Rf * 1.30, H * 0.13), (Rf * 1.85, H * 0.28), (Rmax * 0.77, H * 0.45),
        (Rmax * 0.90, H * 0.60), (Rmax * 0.98, H * 0.72), (Rmax, H * 0.80),      # 丰肩
        (Rmax * 0.97, H * 0.855), (Rmax * 0.86, H * 0.90), (Rmax * 0.66, H * 0.935),
        (Rm * 1.30, H * 0.955), (Rm * 1.02, H * 0.972), (Rm, H * 0.988),         # 短颈小唇口
    ]
    step = max(1.8, H / 135.0)
    outer, curve, zmax = _densify_curve(ctrl, step)
    prof = _close_hollow_vessel(outer, curve, zmax, Rm, round(0.3 + H, 3), T)
    mk, mdef = _glaze_mat("qinghua", uv_scale=1.2, roughness=0.20, seed=19)
    return {
        "schema": "agentcad/1", "kind": "solid", "name": name, "units": "mm", "materials": {mk: mdef},
        "objects": [
            {"id": "mp_body", "type": "revolve", "profile": prof, "segments": 80, "cap": True, "material": mk},
            {"id": name, "type": "union", "parts": ["mp_body"]},
        ],
    }


# ---------------------------------------------------------------------------
# 3. 唐风撇口金盏
# ---------------------------------------------------------------------------

GOLD_CUP_DEFAULTS: dict[str, Any] = {
    "rim_radius_mm": 45.5,       # 口径半径 (36..56)
    "height_mm": 43.2,           # 盏高 (32..54)
    "foot_ratio": 0.45,          # 足径与口径之比 (0.36..0.52)
}


def tang_gold_cup_spec(params: dict[str, Any] | None = None, name: str = "tang_gold_cup") -> dict[str, Any]:
    p = dict(GOLD_CUP_DEFAULTS)
    if params:
        for k, v in params.items():
            if k in p and not isinstance(v, bool):
                p[k] = v
    R = _clamp(p["rim_radius_mm"], 36.0, 56.0)
    H = _clamp(p["height_mm"], 32.0, 54.0)
    fr = _clamp(p["foot_ratio"], 0.36, 0.52) * R
    # Verified proportions from 09_gold_cup_zhan (R=45.5, H=43.2, foot_r=18..21.5)
    kx, kz = R / 45.5, H / 43.2
    base_prof = [
        [0.0, 0.3], [18.0, 0.3], [21.5, 3.0], [20.0, 8.0], [26.0, 14.0],
        [34.5, 23.0], [40.5, 33.0], [44.5, 41.5], [45.5, 43.5],
        [41.5, 43.5], [39.5, 34.0], [33.0, 23.8], [24.5, 15.2], [16.0, 10.0], [0.0, 9.0],
    ]
    prof = []
    for r, z in base_prof:
        rr = (fr if r < 23.0 and z < 9.0 else r) * (R / 45.5 if r >= 23.0 else 1.0)
        # use pure scaling relative to R for consistency except foot override
        if r < 22.0 and z <= 8.01:
            fscale = fr / 20.5
            rr = r * fscale
        else:
            rr = r * kx
        prof.append([round(rr, 3), round(max(0.3, z * kz), 3)])
    # deduplicate adjacent points with same r,z
    ded = []
    for pt in prof:
        if not ded or abs(pt[0] - ded[-1][0]) > 1e-4 or abs(pt[1] - ded[-1][1]) > 1e-4:
            ded.append(pt)
    mats = {"gold": {"color": "#F3C24F", "metallic": 0.98, "roughness": 0.21,
                     "texture": {"kind": "fine_gold", "size": 256, "mapping": "cylindrical",
                                 "uv_scale": 1.0, "normal_strength": 0.14, "seed": 31,
                                 "gold_hi": "#F8D46C", "color2": "#E8B03A"}}}
    return {
        "schema": "agentcad/1", "kind": "solid", "name": name, "units": "mm", "materials": mats,
        "objects": [
            {"id": "cup_bowl", "type": "revolve", "profile": ded, "segments": 64, "cap": True, "material": "gold"},
            {"id": name, "type": "union", "parts": ["cup_bowl"]},
        ],
    }


VESSEL_TEMPLATES = {
    "qinghua_yuhuchun": {
        "cn_name": "青花玉壶春瓶（垂腹细颈撇口）",
        "builder": qinghua_yuhuchun_spec, "defaults": YUHUCHUN_DEFAULTS, "ranges": YUHUCHUN_RANGES,
    },
    "qinghua_meiping": {
        "cn_name": "青花折枝莲纹梅瓶（丰肩收胫）",
        "builder": qinghua_meiping_spec, "defaults": MEIPING_DEFAULTS,
        "ranges": {"height_mm": [220.0, 310.0], "shoulder_ratio": [0.32, 0.37],
                   "mouth_ratio": [0.056, 0.082], "foot_ratio": [0.10, 0.135], "wall_mm": [3.5, 5.5]},
    },
    "tang_gold_cup": {
        "cn_name": "唐风撇口金盏",
        "builder": tang_gold_cup_spec, "defaults": GOLD_CUP_DEFAULTS,
        "ranges": {"rim_radius_mm": [36.0, 56.0], "height_mm": [32.0, 54.0], "foot_ratio": [0.36, 0.52]},
    },
}


def build_vessel(name: str, params: dict[str, Any] | None = None, out_name: str | None = None) -> dict[str, Any]:
    """One-line AI-agent entry point to build a verified vessel spec.

    Example: ``build_vessel("qinghua_yuhuchun", {"height_mm": 300, "glaze": "celadon_jade"})``
    """
    if name not in VESSEL_TEMPLATES:
        raise KeyError("Unknown vessel template %r; available: %s" % (name, sorted(VESSEL_TEMPLATES)))
    obj_id = out_name or name
    return VESSEL_TEMPLATES[name]["builder"](params, name=obj_id)


# Register high-aesthetic ritual bronze & Song ceramic templates (proportion-gated)
from .vessel_pro import PRO_VESSEL_TEMPLATES, FINISHES  # noqa: E402

for _k, _v in PRO_VESSEL_TEMPLATES.items():
    VESSEL_TEMPLATES[_k] = _v


def list_vessel_templates() -> list[dict[str, Any]]:
    out = []
    for k, v in VESSEL_TEMPLATES.items():
        item = {"name": k, "cn_name": v["cn_name"], "defaults": dict(v["defaults"]), "ranges": v["ranges"]}
        if "finishes" in v:
            item["finishes"] = list(v["finishes"])
        out.append(item)
    return out
