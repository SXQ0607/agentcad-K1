"""High-detail procedural PBR texture synthesis (pure Python stdlib).

Generates full PBR texture sets -- baseColor (sRGB PNG), tangent-space normal map
(PNG, OpenGL convention), and packed ORM (R=AO, G=roughness, B=metallic) -- for
material presets that match real museum artefacts:

  * qinghua      - sweet-white glaze ground with cobalt-blue intertwined lotus,
                   banana-leaf neck frieze, fretwork & upright petal bands,
                   unglazed buff foot-ring (huo-shi-hong tint), underglaze
                   diffusion and iron-oxide specks.
  * gilt_bronze  - aged mercury-gilt bronze with brown-earth oxidation patina,
                   sparse verdigris and micro casting pitting.
  * taihu_stone  - warm limestone karst with layered strata, dissolution pits,
                   ridge wrinkles and earthy brown patina.
  * lacquer_wood - deep zitan / rosewood base with grain pores.

All textures are deterministic and seamlessly periodic in U (circumference).
In our GLB export GLTFLoader sets flipY=false and UV v=0 samples PNG row 0, so
`vh = py / (h - 1)` is 0 at object bottom and 1 at object top throughout.
"""

from __future__ import annotations

import math
import struct
import zlib

from .materials import encode_png_rgb, parse_hex_color


def _rgb255(hex_str):
    r, g, b = parse_hex_color(hex_str)
    return (r * 255.0, g * 255.0, b * 255.0)


def _mix(a, b, t):
    if t <= 0.0:
        return a
    if t >= 1.0:
        return b
    return (a[0] + (b[0] - a[0]) * t,
            a[1] + (b[1] - a[1]) * t,
            a[2] + (b[2] - a[2]) * t)


def _smooth(t):
    t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
    return t * t * (3.0 - 2.0 * t)


class _TileNoise2D:
    """Fast 2D value noise periodic in X (U circumference), non-periodic in Y."""

    def __init__(self, seed=7, table_size=256):
        self.N = table_size
        self.mask = table_size - 1
        table = [0.0] * (table_size * table_size)
        s = (int(seed) * 747796405 + 2891336453) & 0xFFFFFFFF
        for i in range(len(table)):
            s = (s * 1664525 + 1013904223) & 0xFFFFFFFF
            table[i] = (s >> 8) * (1.0 / 16777216.0)
        self.table = table

    def sample(self, x, y, period_x=None):
        N = self.N
        ix = int(math.floor(x))
        iy = int(math.floor(y))
        fx = x - ix
        fy = y - iy
        u = fx * fx * (3.0 - 2.0 * fx)
        v = fy * fy * (3.0 - 2.0 * fy)
        if period_x is not None and period_x > 0:
            p = int(period_x)
            ix0 = (ix % p) & (N - 1)
            ix1 = ((ix + 1) % p) & (N - 1)
        else:
            ix0 = ix & (N - 1)
            ix1 = (ix + 1) & (N - 1)
        iy0 = (iy & (N - 1)) * N
        iy1 = (((iy + 1) & (N - 1)) * N)
        t = self.table
        a = t[iy0 + ix0] + (t[iy0 + ix1] - t[iy0 + ix0]) * u
        b = t[iy1 + ix0] + (t[iy1 + ix1] - t[iy1 + ix0]) * u
        return a + (b - a) * v

    def fbm(self, x, y, period_x, octaves=4, gain=0.5):
        total = 0.0
        amp = 1.0
        norm = 0.0
        px = float(period_x)
        fx, fy = x, y
        for _ in range(octaves):
            total += self.sample(fx, fy, px) * amp
            norm += amp
            fx *= 2.0
            fy *= 2.0
            px *= 2.0
            amp *= gain
        return total / norm


def _pack_outputs(w, h, color_buf, height_arr, orm_buf, normal_strength):
    """Encode albedo PNG, normal PNG and ORM PNG from computed pixel arrays."""
    albedo_png = encode_png_rgb(w, h, bytes(color_buf))
    orm_png = encode_png_rgb(w, h, bytes(orm_buf))

    scale = normal_strength * 9.0 * (w / 512.0)
    normal_bytes = bytearray(w * h * 3)
    H = height_arr
    idx = 0
    for y in range(h):
        ym = y - 1 if y > 0 else 0
        yp = y + 1 if y < h - 1 else h - 1
        row = y * w
        row_m = ym * w
        row_p = yp * w
        for x in range(w):
            xm = x - 1 if x > 0 else w - 1
            xp = x + 1 if x < w - 1 else 0
            dx = (H[row + xp] - H[row + xm]) * scale
            dy = (H[row_p + x] - H[row_m + x]) * scale
            nz_inv = 1.0 / math.sqrt(dx * dx + dy * dy + 1.0)
            nx = -dx * nz_inv
            ny = -dy * nz_inv
            nz = nz_inv
            normal_bytes[idx] = int((nx + 1.0) * 127.5)
            normal_bytes[idx + 1] = int((ny + 1.0) * 127.5)
            normal_bytes[idx + 2] = int((nz + 1.0) * 127.5)
            idx += 3
    normal_png = encode_png_rgb(w, h, bytes(normal_bytes))
    return albedo_png, normal_png, orm_png


# ---------------------------------------------------------------------------
# 1. Blue-and-white (qinghua) lotus scroll texture
# ---------------------------------------------------------------------------

def _seg_petal(lx, ly, x0, y0, x1, y1, w_max, bow):
    """Curved lotus petal from base (x0,y0) to tip (x1,y1).

    Returns (dist_to_edge_ratio, t_along) where <1 means inside petal blade.
    """
    dx, dy = x1 - x0, y1 - y0
    l2 = dx * dx + dy * dy
    if l2 < 1e-9:
        return 2.0, 0.0
    ux, uy = dx, dy
    # Perpendicular unit normal for bow curvature
    nl = (l2 ** 0.5)
    nx, ny = -uy / nl, ux / nl
    # Parameter t along main chord axis, then evaluate bowed centreline C(t)
    vx, vy = lx - x0, ly - y0
    t = (vx * dx + vy * dy) / l2
    if t < -0.05 or t > 1.05:
        return 2.0, max(0.0, min(1.0, t))
    t = max(0.0, min(1.0, t))
    bow_t = bow * 4.0 * t * (1.0 - t)
    cx = x0 + t * dx + bow_t * nx
    cy = y0 + t * dy + bow_t * ny
    px, py = lx - cx, ly - cy
    d = (px * px + py * py) ** 0.5
    hw = w_max * (math.sin(math.pi * (t ** 0.55)) ** 0.58)
    if hw < 1e-6:
        return 2.0, t
    # Perp distance (narrower side view)
    ratio = d / hw
    return ratio, t


def _lotus_has_shape(du, dv):
    # Approximate bounding fan of a lotus blossom for background overwrite
    return (-0.66 < dv < 1.28 and abs(du) < 1.28 * max(0.0, min(1.0, (dv + 0.68) / 0.95)))

def _lotus_head(du, dv, _u, _v, _rx, _ry, spin, petals_n, blue_d, blue_m, blue_l, white):
    """Yongle-style lotus corolla: sweet-white petals with cobalt outlines and
    concentrated cobalt tip-washes (gou-xian dian-ran technique)."""
    if du < -1.65 or du > 1.65 or dv < -0.85 or dv > 1.45:
        return -1.0, 0.0
    du += 0.03 * math.sin(dv * 5.0 + spin)
    bx, by = 0.0, -0.52
    # Return negative sentinel when outside whole flower? Use -1 outside so caller knows to keep background
    col = -1.0

    outer_specs = [
        (-78, 1.00), (78, 1.00), (-54, 1.18), (54, 1.18), (-28, 1.30), (28, 1.30), (0, 1.34),
    ]
    for (adeg, plen) in outer_specs:
        a = math.radians(adeg) + spin * 0.008
        tx = math.sin(a) * plen
        ty = math.cos(a) * plen
        bow = -0.16 if adeg < 0 else (0.16 if adeg > 0 else 0.0)
        ratio, t = _seg_petal(du, dv, bx, by, tx, ty, 0.38, bow)
        if ratio <= 1.0:
            if ratio > 0.87:
                col = 0.96
            elif t > 0.78:
                # Tip-dipped cobalt gradient (deep at very tip, fading down petal)
                tip_t = (t - 0.78) / 0.22
                col = max(0.22, 0.88 * (tip_t ** 0.7))
            else:
                col = 0.08 + 0.10 * (t ** 2)

    inner_specs = [(-42, 1.00), (42, 1.00), (-14, 1.10), (14, 1.10)]
    for (adeg, plen) in inner_specs:
        a = math.radians(adeg) + spin * 0.006
        tx = math.sin(a) * plen
        ty = math.cos(a) * plen - 0.05
        ratio, t = _seg_petal(du, dv, bx, by - 0.02, tx, ty, 0.36, 0.0)
        if ratio <= 1.0:
            if ratio > 0.87:
                col = 0.98
            elif t > 0.80:
                tip_t = (t - 0.80) / 0.20
                col = max(0.20, 0.86 * (tip_t ** 0.7))
            else:
                col = 0.05 + 0.08 * (t ** 2)

    ratio, t = _seg_petal(du, dv, bx, by - 0.03, spin * 0.006, 0.98, 0.31, 0.0)
    if ratio <= 1.0:
        col = 0.98 if ratio > 0.84 else (0.84 * max(0.0, (t - 0.80) / 0.20) + 0.06 if t > 0.80 else 0.06)

    r_pod = ((du / 0.15) ** 2 + ((dv + 0.24) / 0.12) ** 2) ** 0.5
    if r_pod < 1.20:
        if r_pod > 0.86:
            col = 0.96
        else:
            col = 0.04
            for (sx, sy) in ((0.0, 0.0), (0.05, 0.0), (-0.05, 0.0), (0.025, 0.042), (-0.025, 0.042), (0.025, -0.042), (-0.025, -0.042)):
                if (du - sx) ** 2 + (dv + 0.24 - sy) ** 2 < 0.00035:
                    col = 0.96

    if -0.70 < dv <= -0.44:
        tt = (dv + 0.70) / 0.26
        hw_cal = 0.34 * tt + 0.07
        if abs(du) < hw_cal:
            col = 0.95 if (hw_cal - abs(du) < 0.05 or dv < -0.64) else 0.35
    return col, 0.0

def _leaf_shape(u, v, uc, vc, angle_deg, length, width, blue_dark):
    ang = math.radians(angle_deg)
    ca, sa = math.cos(ang), math.sin(ang)
    du, dv = u - uc, v - vc
    px = du * ca + dv * sa
    py = -du * sa + dv * ca
    if px < 0.0 or px > length or abs(py) > width * 1.5:
        return 0.0
    t = px / length
    hw = width * (math.sin(math.pi * (t ** 0.68)) ** 0.8)
    off = 0.22 * width * math.sin(t * 3.14)
    d = abs(py - off) / max(hw, 1e-6)
    if d > 1.0:
        return 0.0
    vein = 1.0 if abs(py - off) < width * 0.13 and 0.18 < t < 0.82 else 0.0
    wash = 0.50 + 0.38 * (1.0 - t)
    return max(blue_dark * wash, 0.96 * vein)

def _fret_band(u, vh, v_lo, v_hi, cells_u):
    """Continuous huiwen (meander fret) band inside [v_lo, v_hi]."""
    if vh < v_lo or vh > v_hi:
        return 0.0
    ty = (vh - v_lo) / (v_hi - v_lo)
    tu = (u * cells_u) % 1.0
    # Draw a clean squared-spiral fret glyph with thin cobalt strokes
    # Border rails top and bottom
    if ty < 0.12 or ty > 0.88:
        return 0.9
    # Inner meander path: vertical at tu=0.15 (0.12..0.78), horizontal at ty=0.78 (0.15..0.85),
    # vertical at tu=0.85 (0.40..0.78), horizontal at ty=0.40 (0.35..0.85), vertical at tu=0.35 (0.40..0.66),
    # horizontal at ty=0.66 (0.35..0.65), vertical at tu=0.65 (0.52..0.66)
    w = 0.085
    segs = (
        (0.15, 0.12, 0.15, 0.78),
        (0.15, 0.78, 0.85, 0.78),
        (0.85, 0.78, 0.85, 0.36),
        (0.85, 0.36, 0.35, 0.36),
        (0.35, 0.36, 0.35, 0.64),
        (0.35, 0.64, 0.64, 0.64),
        (0.64, 0.64, 0.64, 0.50),
    )
    for (x0, y0, x1, y1) in segs:
        if abs(x1 - x0) < 1e-6:
            if abs(tu - x0) < w and min(y0, y1) - 0.05 <= ty <= max(y0, y1) + 0.05:
                return 0.95
        else:
            if abs(ty - y0) < w and min(x0, x1) - 0.05 <= tu <= max(x0, x1) + 0.05:
                return 0.95
    return 0.0


def _spiral_curl(u_rel, v_rel, radius, turns=1.15):
    r = math.sqrt(u_rel * u_rel + v_rel * v_rel)
    if r > radius * 1.15 or r < 0.0004:
        return 0.0
    theta = math.atan2(v_rel, u_rel)
    if theta < 0.0:
        theta += 2.0 * math.pi
    best = 1e9
    for extra in (0.0, 2.0 * math.pi):
        th = theta + extra
        r_exp = radius * (0.18 + 0.82 * (th / (2.0 * math.pi * turns)))
        best = min(best, abs(r - r_exp))
    stroke = 0.0022
    if best < stroke:
        return max(0.0, 1.0 - best / stroke)
    return 0.0


def _c_leaf(px_mm, py_mm, cx_mm, cy_mm, r_in_mm, r_out_mm, a0_deg, span_deg):
    """Tapered annular C-shaped acanthus scroll leaf -> cobalt intensity 0..1.

    Outer radius tapers along the arc from full width at the base to a fine point
    at the curled tip; inner radius stays circular -> classic crescent scroll.
    """
    dx = px_mm - cx_mm
    dy = py_mm - cy_mm
    rmax = max(r_out_mm, r_in_mm + (r_out_mm - r_in_mm)) * 1.15
    if dx < -rmax or dx > rmax or dy < -rmax or dy > rmax:
        return 0.0
    r = (dx * dx + dy * dy) ** 0.5
    if r < r_in_mm - 0.5 or r > r_out_mm * 1.05:
        return 0.0
    ang = math.degrees(math.atan2(dy, dx))
    rel = (ang - a0_deg) % 360.0
    span = span_deg
    s = rel / span
    if s < 0.0 or s > 1.0:
        return 0.0
    # Blade outer boundary tapers toward tip (s -> 1)
    thick = (r_out_mm - r_in_mm) * (math.sin(math.pi * (0.12 + 0.88 * (1.0 - s)) ) ** 0.65)
    # Taper: thick at s~0.15, pointed at s=1 -> use (1 - s^1.6)^0.65 * sin
    frac_t = (1.0 - s ** 1.55) ** 0.62
    half_t = (r_out_mm - r_in_mm) * frac_t
    r_lo = r_in_mm + (r_out_mm - r_in_mm) * 0.5 * (1.0 - frac_t) * 0.4
    r_hi = r_lo + half_t
    if r < r_lo or r > r_hi:
        return 0.0
    w = r_hi - r_lo
    if w < 0.25:
        return 0.95
    # Inner/outer outline + central curved vein
    edge_min = min(r - r_lo, r_hi - r)
    if edge_min < w * 0.16:
        return 0.96
    mid = 0.5 * (r_lo + r_hi)
    if abs(r - mid) < w * 0.10 and 0.12 < s < 0.86:
        return 0.92
    return 0.44 + 0.20 * s


# Parameterised band boundaries matched 1:1 to Yuhuchun profile z / H with H=210mm.
QINGHUA_BANDS = {
    "foot_top": 0.031,          # unglazed foot clay z=0..6.5mm
    "petal_lo": 0.064, "petal_hi": 0.146,
    "belly_lo": 0.168, "belly_hi": 0.626,
    "shoulder_lo": 0.632, "shoulder_hi": 0.688,
    "neck_lo": 0.694, "neck_hi": 0.932,
    "stem_mid": 0.395, "stem_amp": 0.098, "cycles": 6,
    "low_vine": 0.205,
}


def _cos_stem_v(u):
    b = QINGHUA_BANDS
    return b["stem_mid"] - b["stem_amp"] * math.cos(2.0 * math.pi * b["cycles"] * u)


def _low_stem_v(u):
    b = QINGHUA_BANDS
    return b["low_vine"] + 0.012 * math.sin(2.0 * math.pi * b["cycles"] * u)


def render_qinghua(w, h, tex_def):
    B = QINGHUA_BANDS
    blue_d = _rgb255(tex_def.get("color2") or "#2A4678")
    blue_m = _rgb255("#4F709E")
    white = _rgb255("#F4F2EA")
    warm_white = _rgb255("#ECEBE3")
    foot_clay = _rgb255("#D8D0BE")
    fire_red = _rgb255("#BE9573")

    noise = _TileNoise2D(int(tex_def.get("seed", 19)))
    from array import array as _arr
    base_buf = _arr("f", [0.0]) * (w * h * 3)
    blue_buf = _arr("f", [0.0]) * (w * h)
    foot_flag = _arr("f", [0.0]) * (w * h)
    height_arr = [0.0] * (w * h)
    orm_buf = bytearray(w * h * 3)

    u_bin_n = 96
    flowers = []
    leaves = []
    amp, mid = B["stem_amp"], B["stem_mid"]

    n_nodes = B.get("cycles", 6) * 2
    for k in range(n_nodes):
        uk = k / float(n_nodes)
        vs_k = _cos_stem_v(uk)
        if k % 2 == 0:
            ry, rx = 0.048, 0.039
        else:
            ry, rx = 0.055, 0.043
        vc = vs_k - 0.003 + 0.70 * ry
        flowers.append((uk, vc, rx, ry, (k % 3 - 1) * 2.5))

        for side in (-1, 1):
            ul = (uk + side * (0.36 / n_nodes)) % 1.0
            vl = _cos_stem_v(ul)
            ph = 2.0 * math.pi * B.get("cycles", 6) * ul
            dv_mm = amp * 206.0 * 2.0 * math.pi * B.get("cycles", 6) * math.sin(ph)
            tang = math.degrees(math.atan2(dv_mm, 236.0))
            if side > 0:
                ang = tang - 52.0 if tang > 60 else tang + 48.0
            else:
                ang = tang + 128.0 if tang < 60 else tang - 52.0
            ang = ((ang + 180.0) % 360.0) - 180.0
            leaves.append((ul, vl, ang, 7.2, 3.2))

    for k in range(n_nodes):
        ul = (k + 0.5) / float(n_nodes)
        vl = _cos_stem_v(ul)
        ph = 2.0 * math.pi * B.get("cycles", 6) * ul
        dv_mm = amp * 206.0 * 2.0 * math.pi * B.get("cycles", 6) * math.sin(ph)
        tang = math.degrees(math.atan2(dv_mm, 236.0))
        ang = tang + 55.0 if tang < 0 else tang - 55.0
        ang = ((ang + 180.0) % 360.0) - 180.0
        leaves.append((ul, vl, ang, 7.6, 3.4))
        ul_low = (k / float(n_nodes))
        vl_low = _low_stem_v(ul_low)
        leaves.append((ul_low, vl_low, 70.0, 5.5, 2.4))
        leaves.append((ul_low, vl_low, 110.0, 5.5, 2.4))

    curls = []
    for k in range(n_nodes):
        uc = (k + 0.75) / float(n_nodes)
        vc = _cos_stem_v(uc) + 0.013
        curls.append((uc, vc))

    flower_bins = [[] for _ in range(u_bin_n)]
    for item in flowers:
        (uc, vc, rx, ry, sp) = item
        b0 = int(math.floor((uc - rx * 1.75) * u_bin_n)) % u_bin_n
        b1 = int(math.floor((uc + rx * 1.75) * u_bin_n)) % u_bin_n
        b = b0
        while True:
            if item not in flower_bins[b]:
                flower_bins[b].append(item)
            if b == b1:
                break
            b = (b + 1) % u_bin_n

    sl_bins = [[] for _ in range(u_bin_n)]
    for sl in leaves:
        (ulp, vlp, ang, Lmm, Wmm) = sl
        r_u = (Lmm * 1.3) / 220.0
        b0 = int(math.floor((ulp - r_u) * u_bin_n)) % u_bin_n
        b1 = int(math.floor((ulp + r_u) * u_bin_n)) % u_bin_n
        b = b0
        while True:
            if sl not in sl_bins[b]:
                sl_bins[b].append(sl)
            if b == b1:
                break
            b = (b + 1) % u_bin_n

    cobalt_r, cobalt_g, cobalt_b = blue_d
    wash_r, wash_g, wash_b = blue_m
    aspect_u_v = 220.0 / 210.0

    rings = (0.035, 0.058, 0.061, 0.150, 0.155, 0.166, 0.634, 0.682, 0.687, 0.938, 0.994)
    foot_top = B["foot_top"]
    p_lo, p_hi = B["petal_lo"], B["petal_hi"]
    b_lo, b_hi = B["belly_lo"], B["belly_hi"]
    s_lo, s_hi = B["shoulder_lo"], B["shoulder_hi"]
    n_lo, n_hi = B["neck_lo"], B["neck_hi"]

    out_i = 0
    for y in range(h):
        vh = y / float(h - 1)
        for x in range(w):
            u = x / float(w)
            glaze_n = noise.fbm(u * 12.0, vh * 12.0, 12.0, 3)
            base_col = _mix(white, warm_white, glaze_n * 0.35)
            out_c = base_col
            h_val = 0.5 + (glaze_n - 0.5) * 0.04
            rough = 0.135 + glaze_n * 0.03
            cobalt_w = 0.0
            line_w = 0.0

            eff_blue = 0.0
            if vh < foot_top:
                g = noise.fbm(u * 80.0, vh * 80.0, 80.0, 2)
                hr = 0.35 + 0.65 * max(0.0, 1.0 - abs(vh - 0.006) / 0.008)
                c = _mix(foot_clay, fire_red, hr * 0.42)
                c = _mix(c, (c[0] * 0.93, c[1] * 0.92, c[2] * 0.90), (1.0 - g) * 0.28)
                base_col = c
                out_c = c
                h_val = 0.48 + g * 0.07
                rough = 0.86
            else:
                # Ring lines take priority everywhere (crisp fine double rings)
                is_ring = False
                for vv in rings:
                    if abs(vh - vv) < 0.0021:
                        is_ring = True
                        break
                if is_ring:
                    line_w = 1.0
                elif p_lo <= vh <= p_hi:
                    tu = (u * 20.0) % 1.0
                    ty = (vh - p_lo) / (p_hi - p_lo)
                    pw = 0.47 * (math.sin(math.pi * (ty ** 0.62)) ** 0.75)
                    du = abs(tu - 0.5)
                    if pw > 0.01 and du <= pw:
                        if pw - du < 0.065:
                            line_w = 1.0
                            cobalt_w = 0.95
                        elif du < 0.028 and ty < 0.86:
                            line_w = 0.95
                            cobalt_w = 0.92
                        else:
                            cobalt_w = 0.20 + 0.12 * math.sin(ty * 12.0)
                elif b_lo < vh < b_hi:
                    b_cur = int(u * u_bin_n) % u_bin_n
                    col_acc = 0.0

                    if vh < B["low_vine"] + 0.06:
                        v_low = _low_stem_v(u)
                        perp_low = abs(vh - v_low) / math.sqrt(1.0 + (0.014 * 8.0 * math.pi * math.cos(12.0 * math.pi * u)) ** 2)
                        if perp_low < 0.0032:
                            col_acc = 0.94

                    v_s = _cos_stem_v(u)
                    ph_s = 12.0 * math.pi * u
                    slope = amp * 12.0 * math.pi * math.sin(ph_s) * (210.0 / 236.0)
                    perp_v = abs(vh - v_s) / math.sqrt(1.0 + slope * slope)
                    if perp_v < 0.0046:
                        col_acc = 0.97

                    for (ulp, vlp, ang, Lmm, Wmm) in sl_bins[b_cur]:
                        u_rel = u - ulp
                        if u_rel > 0.5:
                            u_rel -= 1.0
                        elif u_rel < -0.5:
                            u_rel += 1.0
                        dx_mm = u_rel * 220.0
                        dy_mm = (vh - vlp) * 210.0
                        if abs(dx_mm) > Lmm * 1.2 or abs(dy_mm) > Lmm * 1.2:
                            continue
                        a_rad = math.radians(ang)
                        px_mm = dx_mm * math.cos(a_rad) + dy_mm * math.sin(a_rad)
                        py_mm = -dx_mm * math.sin(a_rad) + dy_mm * math.cos(a_rad)
                        if px_mm < 0.0 or px_mm > Lmm or abs(py_mm) > Wmm * 1.8:
                            continue
                        tt = px_mm / Lmm
                        hw_mm = Wmm * (math.sin(math.pi * (tt ** 0.68)) ** 0.8)
                        off_mm = 0.20 * Wmm * math.sin(tt * 3.14)
                        dd_mm = abs(py_mm - off_mm)
                        if dd_mm <= hw_mm:
                            if hw_mm - dd_mm < Wmm * 0.18 or abs(py_mm - off_mm) < Wmm * 0.11:
                                col_acc = 0.95
                            else:
                                col_acc = 0.56 + 0.24 * (1.0 - tt)

                    for (cuc, cvc) in curls:
                        du_c = u - cuc
                        if du_c > 0.5:
                            du_c -= 1.0
                        elif du_c < -0.5:
                            du_c += 1.0
                        du_c *= aspect_u_v
                        dv_c = vh - cvc
                        if abs(du_c) < 0.02 and abs(dv_c) < 0.02:
                            sc_v = _spiral_curl(du_c, dv_c, 0.010, 1.1)
                            if sc_v > 0.1:
                                col_acc = max(col_acc, 0.92 * sc_v)

                    for (uc, vc, rx, ry, sp) in flower_bins[b_cur]:
                        u_rel = u - uc
                        if u_rel > 0.5:
                            u_rel -= 1.0
                        elif u_rel < -0.5:
                            u_rel += 1.0
                        if abs(u_rel) > rx * 1.65 or abs(vh - vc) > ry * 1.45:
                            continue
                        bw_f, _ = _lotus_head(u_rel / rx, (vh - vc) / ry, 0.0, 0.0,
                                              1.0, 1.0, sp, 6, blue_d, blue_m, blue_m, white)
                        if bw_f >= 0.0:
                            col_acc = bw_f

                    cobalt_w = col_acc
                elif s_lo <= vh <= s_hi:
                    fw = _fret_band(u, vh, s_lo + 0.008, s_hi - 0.010, 36)
                    if fw > 0.0:
                        cobalt_w = fw
                elif n_lo <= vh <= n_hi:
                    tu = (u * 12.0) % 1.0
                    ty = (vh - n_lo) / (n_hi - n_lo)
                    pw = 0.45 * ((1.0 - ty ** 2.1) ** 0.55)
                    du = abs(tu - 0.5)
                    if du < pw:
                        if pw - du < 0.045 or du < 0.025:
                            cobalt_w = 0.95
                            line_w = 1.0
                        else:
                            stri = math.sin((ty * 36.0 - (du / max(pw, 1e-4)) * 7.0) * math.pi)
                            cobalt_w = 0.64 if stri > -0.2 else 0.42

                eff_blue = max(line_w * 0.97, cobalt_w) if (line_w > 0.0 or cobalt_w > 0.0) else 0.0

            base_buf[out_i * 3] = base_col[0]
            base_buf[out_i * 3 + 1] = base_col[1]
            base_buf[out_i * 3 + 2] = base_col[2]
            blue_buf[out_i] = eff_blue
            foot_flag[out_i] = 1.0 if vh < foot_top else 0.0
            height_arr[y * w + x] = h_val
            rough_i = int(max(0.0, min(1.0, rough)) * 255)
            orm_buf[out_i * 3] = 255
            orm_buf[out_i * 3 + 1] = rough_i
            orm_buf[out_i * 3 + 2] = 0
            out_i += 1

    # Underglaze cobalt diffusion: two separable [0.24, 0.52, 0.24] passes blur cobalt concentration
    # (simulates cobalt pigment dispersing slightly into the wet glaze before firing; removes pixel edges)
    for _pass in range(2):
        tmp = [0.0] * (w * h)
        for yy in range(h):
            r0 = yy * w
            for xx in range(w):
                xm = (xx - 1) % w
                xp = (xx + 1) % w
                tmp[r0 + xx] = 0.24 * blue_buf[r0 + xm] + 0.52 * blue_buf[r0 + xx] + 0.24 * blue_buf[r0 + xp]
        for xx in range(w):
            for yy in range(h):
                ym = yy - 1 if yy > 0 else 0
                yp = yy + 1 if yy < h - 1 else h - 1
                blue_buf[yy * w + xx] = 0.24 * tmp[ym * w + xx] + 0.52 * tmp[yy * w + xx] + 0.24 * tmp[yp * w + xx]

    color_buf = bytearray(w * h * 3)
    diff_noise = _TileNoise2D(int(tex_def.get("seed", 19)) + 101)
    idx_b = 0
    for yy in range(h):
        vh_b = yy / float(h - 1)
        for xx in range(w):
            u_b = xx / float(w)
            b_val = blue_buf[idx_b]
            is_foot = foot_flag[idx_b] > 0.5
            bc_r = base_buf[idx_b * 3]
            bc_g = base_buf[idx_b * 3 + 1]
            bc_b = base_buf[idx_b * 3 + 2]
            if b_val > 0.004 and not is_foot:
                diff = diff_noise.fbm(u_b * 95.0, vh_b * 95.0, 95.0, 3)
                fine_n = diff_noise.fbm(u_b * 210.0, vh_b * 210.0, 210.0, 2)
                speck = diff_noise.sample(u_b * 175.0, vh_b * 175.0, 175.0)
                # Brush wash bloom: low-freq & mid-freq noise perturbs concentration -> organic brush-edge water bleed
                b_raw = min(1.0, max(0.0, b_val))
                b_clamp = min(1.0, max(0.0, b_raw + (diff - 0.5) * 0.22 + (fine_n - 0.5) * 0.10))

                # Five-stage authentic cobalt palette: water-rinse pale -> wash blue-grey -> mid cobalt -> deep cobalt -> concentrated ink blue
                # Prevent pure electric blue: use grey-blue undertones in pale stages
                c_water = (178.0, 196.0, 218.0)
                c_pale = (110.0, 138.0, 178.0)
                c_mid = (58.0, 92.0, 148.0)
                c_deep = (34.0, 58.0, 106.0)
                c_ink = (24.0, 36.0, 68.0)
                t_b = b_clamp
                if t_b < 0.24:
                    col_blue = _mix(c_water, c_pale, t_b / 0.24)
                elif t_b < 0.52:
                    col_blue = _mix(c_pale, c_mid, (t_b - 0.24) / 0.28)
                elif t_b < 0.80:
                    col_blue = _mix(c_mid, c_deep, (t_b - 0.52) / 0.28)
                else:
                    col_blue = _mix(c_deep, c_ink, min(1.0, (t_b - 0.80) / 0.20))

                # Slight modulation by diffuse noise for non-uniform brush loading
                col_blue = _mix(col_blue, (col_blue[0]*0.88, col_blue[1]*0.90, col_blue[2]*0.92), max(0.0, (0.55 - diff)) * 0.5)

                # Natural hematite "iron rust" specks (铁锈斑): small soft dark-brown clusters inside heavy cobalt areas
                rust_cell = diff_noise.sample(u_b * 320.0 + 17.0, vh_b * 320.0 + 9.0, 320.0)
                rust_soft = diff_noise.fbm(u_b * 60.0, vh_b * 60.0, 60.0, 2)
                if b_clamp > 0.62 and rust_cell > 0.80 and rust_soft > 0.46:
                    rust_amt = min(1.0, (rust_cell - 0.80) / 0.12) * min(1.0, (b_clamp - 0.62) / 0.20)
                    col_blue = _mix(col_blue, (50.0, 46.0, 44.0), 0.46 * rust_amt)

                # Alpha blend onto warm glaze ground with soft feathered water rim (晕散水线)
                mix_t = min(1.0, max(0.0, b_clamp * 1.16 - 0.025))
                mix_t = mix_t * mix_t * (3.0 - 2.0 * mix_t)
                bc_r = bc_r * (1.0 - mix_t) + col_blue[0] * mix_t
                bc_g = bc_g * (1.0 - mix_t) + col_blue[1] * mix_t
                bc_b = bc_b * (1.0 - mix_t) + col_blue[2] * mix_t
                # Cobalt penetrates under glaze (height barely moves, tiny orange-peel glaze ripple instead of embossing)
                height_arr[idx_b] += (fine_n - 0.5) * 0.006 - b_clamp * 0.0015
                # Glaze roughness micro-variation (orange-peel micro undulation makes highlights flow like silk)
                orm_ri = int(max(0, min(255, (0.155 + (fine_n - 0.5) * 0.035 - b_clamp * 0.012) * 255)))
                orm_buf[idx_b * 3 + 1] = orm_ri
            if not is_foot:
                # Subtle crazing after diffusion so cracks stay delicate
                cn = diff_noise.sample(u_b * 46.0 + diff_noise.sample(u_b * 12.0, vh_b * 12.0, 12.0) * 3.0, vh_b * 46.0, 46.0)
                if abs(cn - 0.5) < 0.0035:
                    bc_r = bc_r * 0.88 + 168.0 * 0.12
                    bc_g = bc_g * 0.88 + 158.0 * 0.12
                    bc_b = bc_b * 0.88 + 142.0 * 0.12
            color_buf[idx_b * 3] = int(max(0, min(255, bc_r)))
            color_buf[idx_b * 3 + 1] = int(max(0, min(255, bc_g)))
            color_buf[idx_b * 3 + 2] = int(max(0, min(255, bc_b)))
            idx_b += 1

    return _pack_outputs(w, h, color_buf, height_arr, orm_buf, float(tex_def.get("normal_strength", 1.0)))


# ---------------------------------------------------------------------------
# 2. Mercury-gilt bronze with patina (for Tang gilt dragon)
# ---------------------------------------------------------------------------

def render_gilt_bronze(w, h, tex_def):
    gold_hi = _rgb255(tex_def.get("gold_hi", "#E7BE66"))
    gold_mid = _rgb255(tex_def.get("gold_mid", "#CF9F42"))
    gold_deep = _rgb255(tex_def.get("gold_deep", "#9C7230"))
    rust_brown = _rgb255("#5A4128")
    rust_dark = _rgb255("#3C2C1C")
    verdigris = _rgb255("#66745D")

    noise = _TileNoise2D(int(tex_def.get("seed", 23)))
    color_buf = bytearray(w * h * 3)
    height_arr = [0.0] * (w * h)
    orm_buf = bytearray(w * h * 3)
    idx = 0
    for y in range(h):
        v = y / float(h)
        for x in range(w):
            u = x / float(w)
            n1 = noise.fbm(u * 9.0, v * 9.0, 9.0, 4)
            n2 = noise.fbm(u * 30.0, v * 30.0, 30.0, 3)
            fine = noise.fbm(u * 128.0, v * 128.0, 128.0, 2)
            # Smooth mercury gilding ground (warm antique gold, gentle variation)
            ground = 0.55 * n1 + 0.45 * n2
            c = _mix(gold_deep, gold_mid, _smooth((ground - 0.20) * 1.9))
            c = _mix(c, gold_hi, max(0.0, (ground - 0.48) * 1.5))

            # Restrained oxidation in small recessed pockets (warm brown, never black blotches)
            rust_raw = n1 * 0.65 + n2 * 0.35
            rust_mask = _smooth((rust_raw - 0.60) / 0.14)
            if rust_mask > 0.01:
                rust_col = _mix(rust_brown, rust_dark, _smooth((n2 - 0.45) * 2.0))
                c = _mix(c, rust_col, min(0.72, rust_mask * 0.62))
            verd = _smooth((fine - 0.80) / 0.16) * max(0.0, (rust_raw - 0.56) * 3.0)
            if verd > 0.03:
                c = _mix(c, verdigris, min(0.32, verd))

            # Smooth cast surface with fine mercury-gilding micro-grain (NO crumpled-foil waves)
            h_val = 0.5 + (fine - 0.5) * 0.05 + (n2 - 0.5) * 0.018 - rust_mask * 0.018

            rough = 0.25 + max(0.0, (n2 - 0.4)) * 0.14
            metal = 0.93
            if rust_mask > 0.05:
                rough = 0.26 + rust_mask * 0.34
                metal = 0.93 - rust_mask * 0.52

            color_buf[idx * 3] = int(max(0, min(255, c[0])))
            color_buf[idx * 3 + 1] = int(max(0, min(255, c[1])))
            color_buf[idx * 3 + 2] = int(max(0, min(255, c[2])))
            height_arr[idx] = h_val
            orm_buf[idx * 3] = 255
            orm_buf[idx * 3 + 1] = int(max(0.0, min(1.0, rough)) * 255)
            orm_buf[idx * 3 + 2] = int(max(0.0, min(1.0, metal)) * 255)
            idx += 1
    return _pack_outputs(w, h, color_buf, height_arr, orm_buf, float(tex_def.get("normal_strength", 0.65)))


# ---------------------------------------------------------------------------
# 3. Taihu limestone weathering
# ---------------------------------------------------------------------------

def render_taihu_stone(w, h, tex_def):
    stone_light = _rgb255("#ADA596")
    stone_mid = _rgb255("#90877A")
    stone_dark = _rgb255("#6E665B")
    crevice = _rgb255("#5B544B")
    ochre_patina = _rgb255("#7F6D58")

    noise = _TileNoise2D(int(tex_def.get("seed", 31)))
    color_buf = bytearray(w * h * 3)
    height_arr = [0.0] * (w * h)
    orm_buf = bytearray(w * h * 3)
    idx = 0
    for y in range(h):
        v = y / float(h)
        for x in range(w):
            u = x / float(w)
            wx = noise.fbm(u * 6.0, v * 6.0, 6.0, 3) * 3.0
            wy = noise.fbm(u * 6.0 + 17.0, v * 6.0 + 9.0, 6.0, 3) * 3.0
            n_big = noise.fbm(u * 8.0 + wx, v * 8.0 + wy, 8.0, 4)
            n_mid = noise.fbm(u * 34.0, v * 34.0, 34.0, 4)
            # Fine karst lamination & sharp micro-ridge wrinkles
            r1 = 1.0 - abs(2.0 * noise.sample(u * 52.0, v * 34.0, 52.0) - 1.0)
            pit_n = noise.fbm(u * 90.0, v * 90.0, 90.0, 2)
            strata = math.sin((v * 38.0 + wx * 0.5) * math.pi * 2.0) * 0.5 + 0.5

            # Unified warm grey limestone with gentle earthy patina (low contrast albedo)
            base = _mix(stone_mid, stone_light, _smooth((n_big - 0.28) * 1.7))
            base = _mix(base, ochre_patina, max(0.0, (n_big - 0.52) * 1.6) * 0.32)
            dark_tone = _smooth((0.44 - n_mid) * 3.5)
            base = _mix(base, stone_dark, min(0.42, dark_tone * 0.28))
            pale_ridge = _smooth((r1 - 0.72) / 0.28)
            base = _mix(base, stone_light, pale_ridge * 0.18)
            base = _mix(base, stone_dark, (1.0 - strata) * 0.07)

            # Rich stone micro-topography in normal map (sharp micro ridges + dissolution pores)
            micro_pit = max(0.0, (0.34 - pit_n) * 4.0)
            h_val = (0.5 + (n_mid - 0.5) * 0.30 + (r1 - 0.5) * 0.34
                     + (strata - 0.5) * 0.09 - micro_pit * 0.30)
            rough = 0.60 + (0.5 - n_mid) * 0.18 - pale_ridge * 0.12 + micro_pit * 0.12
            ao = 1.0 - micro_pit * 0.22

            color_buf[idx * 3] = int(max(0, min(255, base[0])))
            color_buf[idx * 3 + 1] = int(max(0, min(255, base[1])))
            color_buf[idx * 3 + 2] = int(max(0, min(255, base[2])))
            height_arr[idx] = h_val
            orm_buf[idx * 3] = int(max(0.0, min(1.0, ao)) * 255)
            orm_buf[idx * 3 + 1] = int(max(0.0, min(1.0, rough)) * 255)
            orm_buf[idx * 3 + 2] = 0
            idx += 1
    return _pack_outputs(w, h, color_buf, height_arr, orm_buf, float(tex_def.get("normal_strength", 1.6)))


# ---------------------------------------------------------------------------
# 4. Zitan / rosewood lacquer base
# ---------------------------------------------------------------------------

def render_lacquer_wood(w, h, tex_def):
    wood_dark = _rgb255("#24100C")
    wood_mid = _rgb255("#3B1B13")
    wood_warm = _rgb255("#52291D")
    noise = _TileNoise2D(int(tex_def.get("seed", 43)))
    color_buf = bytearray(w * h * 3)
    height_arr = [0.0] * (w * h)
    orm_buf = bytearray(w * h * 3)
    idx = 0
    for y in range(h):
        v = y / float(h)
        for x in range(w):
            u = x / float(w)
            # Stretched wood grain along vertical axis + fine pore lines
            grain = noise.fbm(u * 48.0, v * 4.0, 48.0, 3)
            pores = noise.sample(u * 180.0, v * 20.0, 180.0)
            swirl = math.sin((grain * 14.0 + u * 6.0) * math.pi)
            c = _mix(wood_dark, wood_mid, min(1.0, max(0.0, grain * 1.3)))
            c = _mix(c, wood_warm, max(0.0, swirl) * 0.25)
            if pores > 0.86:
                c = _mix(c, wood_dark, 0.22)
            h_val = 0.5 + (grain - 0.5) * 0.06 - max(0.0, (pores - 0.84)) * 0.38
            rough = 0.38 + (grain - 0.5) * 0.12
            color_buf[idx * 3] = int(max(0, min(255, c[0])))
            color_buf[idx * 3 + 1] = int(max(0, min(255, c[1])))
            color_buf[idx * 3 + 2] = int(max(0, min(255, c[2])))
            height_arr[idx] = h_val
            orm_buf[idx * 3] = 255
            orm_buf[idx * 3 + 1] = int(max(0.0, min(1.0, rough)) * 255)
            orm_buf[idx * 3 + 2] = 0
            idx += 1
    return _pack_outputs(w, h, color_buf, height_arr, orm_buf, float(tex_def.get("normal_strength", 1.0)))


PRESETS = {
    "qinghua": render_qinghua,
    "gilt_bronze": render_gilt_bronze,
    "taihu_stone": render_taihu_stone,
    "lacquer_wood": render_lacquer_wood,
}


def _lerp_rgb(c1, c2, t):
    t = max(0.0, min(1.0, t))
    return [c1[i] + (c2[i] - c1[i]) * t for i in range(3)]


def render_fine_gold(w, h, tex_def):
    """Polished fine gold (足金抛光) with subtle warm micro-variation and full 3-map PBR."""
    hi = _rgb255(tex_def.get("gold_hi") or "#F8D36A")
    lo = _rgb255(tex_def.get("color2") or "#E5AC37")
    noise = _TileNoise2D(int(tex_def.get("seed", 31)))
    color_buf = bytearray(w * h * 3)
    height_arr = [0.0] * (w * h)
    orm_buf = bytearray(w * h * 3)
    r_base = tex_def.get("roughness_base")
    r0 = float(r_base) if r_base is not None else 0.21
    m0 = tex_def.get("metallic_base")
    m_base = float(m0) if m0 is not None else 0.98
    idx = 0
    for y in range(h):
        v = y / float(h)
        for x in range(w):
            u = x / float(w)
            n1 = noise.fbm(u * 7.0, v * 7.0, 7.0, 3)
            n2 = noise.fbm(u * 42.0, v * 42.0, 42.0, 2)
            mix_t = 0.42 + 0.28 * (n1 - 0.5) + 0.18 * (n2 - 0.5)
            c = _lerp_rgb(lo, hi, mix_t)
            for k in range(3):
                color_buf[idx * 3 + k] = int(max(0, min(255, round(c[k]))))
            height_arr[idx] = 0.02 * n2 + 0.01 * n1
            orm_buf[idx * 3] = 255
            orm_buf[idx * 3 + 1] = int(max(0.0, min(1.0, r0 + (n2 - 0.5) * 0.05)) * 255)
            orm_buf[idx * 3 + 2] = int(max(0.0, min(1.0, m_base)) * 255)
            idx += 1
    return _pack_outputs(w, h, color_buf, height_arr, orm_buf, float(tex_def.get("normal_strength", 0.14)))


def render_fine_silver(w, h, tex_def):
    """Polished sterling silver (足银) with fine snow-silver satin grain and full 3-map PBR."""
    hi = _rgb255(tex_def.get("gold_hi") or "#F3F5F9")
    lo = _rgb255(tex_def.get("color2") or "#D9DFE9")
    noise = _TileNoise2D(int(tex_def.get("seed", 47)))
    color_buf = bytearray(w * h * 3)
    height_arr = [0.0] * (w * h)
    orm_buf = bytearray(w * h * 3)
    r_base = tex_def.get("roughness_base")
    r0 = float(r_base) if r_base is not None else 0.23
    m0 = tex_def.get("metallic_base")
    m_base = float(m0) if m0 is not None else 0.97
    idx = 0
    for y in range(h):
        v = y / float(h)
        for x in range(w):
            u = x / float(w)
            n1 = noise.fbm(u * 9.0, v * 9.0, 9.0, 3)
            n2 = noise.fbm(u * 64.0, v * 64.0, 64.0, 2)
            mix_t = 0.5 + 0.35 * (n1 - 0.5) + 0.25 * (n2 - 0.5)
            c = _lerp_rgb(lo, hi, mix_t)
            for k in range(3):
                color_buf[idx * 3 + k] = int(max(0, min(255, round(c[k]))))
            height_arr[idx] = 0.025 * n2
            orm_buf[idx * 3] = 255
            orm_buf[idx * 3 + 1] = int(max(0.0, min(1.0, r0 + (n2 - 0.5) * 0.06)) * 255)
            orm_buf[idx * 3 + 2] = int(max(0.0, min(1.0, m_base)) * 255)
            idx += 1
    return _pack_outputs(w, h, color_buf, height_arr, orm_buf, float(tex_def.get("normal_strength", 0.12)))


def render_gem_crystal(w, h, tex_def):
    """Gemstone / jade internal colour depth (宝石色根与莹光) - crystal-flat facets, rich inner hue."""
    bc = _rgb255(tex_def.get("base_color") or "#2DA36C")
    hi = _rgb255(tex_def.get("color2")) if tex_def.get("color2") else [min(255.0, c * 1.24 + 12.0) for c in bc]
    lo = [max(0.0, c * 0.72) for c in bc]
    noise = _TileNoise2D(int(tex_def.get("seed", 59)))
    color_buf = bytearray(w * h * 3)
    height_arr = [0.0] * (w * h)
    orm_buf = bytearray(w * h * 3)
    r_base = tex_def.get("roughness_base")
    r0 = float(r_base) if r_base is not None else 0.08
    m0 = tex_def.get("metallic_base")
    m_base = float(m0) if m0 is not None else 0.05
    idx = 0
    for y in range(h):
        v = y / float(h)
        for x in range(w):
            u = x / float(w)
            band = noise.fbm(u * 3.5, v * 5.5, 3.5, 4)
            veil = noise.fbm(u * 11.0, v * 11.0, 11.0, 3)
            # Internal hue banding (gentle), surface stays glassy smooth
            c = _lerp_rgb(lo, bc, 0.35 + 0.9 * band)
            t_hi = max(0.0, (veil - 0.58)) * 0.35
            c = _lerp_rgb(c, hi, t_hi)
            for k in range(3):
                color_buf[idx * 3 + k] = int(max(0, min(255, round(c[k]))))
            height_arr[idx] = 0.002 * veil  # near-zero surface height so facets reflect cleanly
            orm_buf[idx * 3] = 255
            orm_buf[idx * 3 + 1] = int(max(0.0, min(1.0, r0 + (veil - 0.5) * 0.02)) * 255)
            orm_buf[idx * 3 + 2] = int(max(0.0, min(1.0, m_base)) * 255)
            idx += 1
    return _pack_outputs(w, h, color_buf, height_arr, orm_buf, float(tex_def.get("normal_strength", 0.03)))


PRESETS["fine_gold"] = render_fine_gold
PRESETS["fine_silver"] = render_fine_silver
PRESETS["gem_crystal"] = render_gem_crystal


# ---------------------------------------------------------------------------
# 4. High-aesthetic celadon glaze / Ge crackle / refined gilt patina
# ---------------------------------------------------------------------------
# Seamless periodic Voronoi crack helper (period N integer lattice wrapping).
# Used for glaze crazing under a glassy, smooth porcelain surface.

def _voronoi_sites(n_cells, seed):
    import random
    rng = random.Random(seed)
    sites = []
    for gy in range(n_cells):
        row = []
        for gx in range(n_cells):
            row.append((gx + 0.15 + 0.70 * rng.random(), gy + 0.15 + 0.70 * rng.random()))
        sites.append(row)
    return sites


def _voronoi_f1_f2(sites, u_w, v_w):
    n = len(sites)
    gx = int(math.floor(u_w))
    gy = int(math.floor(v_w))
    f1 = 1e9
    f2 = 1e9
    for dy in (-1, 0, 1):
        iy = gy + dy
        row = sites[iy % n]
        y_off = (iy // n) * n
        for dx in (-1, 0, 1):
            ix = gx + dx
            sx, sy = row[ix % n]
            px = sx + (ix // n) * n
            py = sy + y_off
            d2 = (u_w - px) ** 2 + (v_w - py) ** 2
            if d2 < f1:
                f2 = f1
                f1 = d2
            elif d2 < f2:
                f2 = d2
    return math.sqrt(f1), math.sqrt(f2)


def render_celadon_glaze(w, h, tex_def):
    """Longquan powder-green / plum-green thick glaze (龙泉粉青厚釉).

    Glaze main hue comes from ``color2`` (default #A6C9B4) so material ``color``
    can stay near-white (#F6F7F2) and avoid double tinting baseColorFactor.
    Has milky jade-like glaze body variation, subtle pooling, whisper-light
    underglaze crazing and glassy low roughness.
    """
    c_mid = _rgb255(tex_def.get("color2") or "#A6C9B4")
    c_hi = _mix(c_mid, [246.0, 248.0, 242.0], 0.44)   # thin-glaze rim brightness (body showing through)
    c_lo = [c * 0.80 for c in c_mid]                   # pooled thick glaze depth
    crack_col = _rgb255("#78664E")
    noise = _TileNoise2D(int(tex_def.get("seed", 41)))
    dens = max(0.4, min(2.5, float(tex_def.get("scale") or 1.0)))
    n_cells = max(5, min(40, int(round(10.0 * dens))))
    sites = _voronoi_sites(n_cells, int(tex_def.get("seed", 41)) + 17)
    color_buf = bytearray(w * h * 3)
    height_arr = [0.0] * (w * h)
    orm_buf = bytearray(w * h * 3)
    r0 = float(tex_def.get("roughness_base") or 0.14)
    m0 = float(tex_def.get("metallic_base") or 0.0)
    idx = 0
    for y in range(h):
        v = y / float(h)
        for x in range(w):
            u = x / float(w)
            # Periodic in U (period integer * frequency in u domain)
            band = noise.fbm(u * 6.0, v * 5.0, 6.0, 3)
            pool = noise.fbm(u * 18.0, v * 14.0, 18.0, 2)
            fine = noise.fbm(u * 96.0, v * 96.0, 96.0, 2)
            t_pool = _smooth((band - 0.24) * 1.65)
            c = _mix(c_hi, c_mid, 0.45 + 0.55 * t_pool)
            if pool > 0.56:
                c = _mix(c, c_lo, min(0.35, (pool - 0.56) * 0.85))

            # Domain-warped periodic crazing (gentle, under-glaze, low contrast)
            uw = u * n_cells + 0.22 * (noise.fbm(u * 10.0, v * 10.0, 10.0, 2) - 0.5)
            vw = v * n_cells + 0.22 * (noise.fbm(u * 10.0 + 5.0, v * 10.0, 10.0, 2) - 0.5)
            d1, d2 = _voronoi_f1_f2(sites, uw, vw)
            edge = d2 - d1
            crack = _smooth((0.036 - edge) / 0.020)
            if crack > 0.01:
                c = _mix(c, crack_col, crack * 0.24)   # whisper-light tea-brown line, never black net

            for k in range(3):
                color_buf[idx * 3 + k] = int(max(0, min(255, round(c[k]))))
            height_arr[idx] = 0.010 * (fine - 0.5) + 0.014 * (band - 0.5) - crack * 0.004
            orm_buf[idx * 3] = 255
            orm_buf[idx * 3 + 1] = int(max(0.0, min(1.0, r0 + (0.55 - band) * 0.07)) * 255)
            orm_buf[idx * 3 + 2] = int(max(0.0, min(1.0, m0)) * 255)
            idx += 1
    return _pack_outputs(w, h, color_buf, height_arr, orm_buf, float(tex_def.get("normal_strength", 0.05)))


def render_ge_crackle(w, h, tex_def):
    """Ge-ware gold-thread and iron-wire crazing glaze (哥窑金丝铁线).

    Anti-aliased Gaussian crack cross-sections with under-glaze tea stain halo:
    continuous smooth falloff (no hard pixel-clipped thresholds -> no dashed/zigzag
    artifacts when camera moves in close) and natural ink-bleed into glaze body.
    """
    body = _rgb255(tex_def.get("color2") or "#DDD6C2")
    body_lo = [c * 0.92 for c in body]
    iron_col = _rgb255("#33251B")
    gold_col = _rgb255("#9C682E")
    halo_col = _rgb255("#B29C7C")
    seed = int(tex_def.get("seed", 53))
    noise = _TileNoise2D(seed)
    dens = max(0.5, min(2.2, float(tex_def.get("scale") or 1.0)))
    n_major = max(6, min(40, int(round(11.0 * dens))))
    n_minor = max(12, min(80, int(round(24.0 * dens))))
    s_major = _voronoi_sites(n_major, seed + 11)
    s_minor = _voronoi_sites(n_minor, seed + 29)
    color_buf = bytearray(w * h * 3)
    height_arr = [0.0] * (w * h)
    orm_buf = bytearray(w * h * 3)
    r0 = float(tex_def.get("roughness_base") or 0.16)
    m0 = float(tex_def.get("metallic_base") or 0.0)
    exp = math.exp
    idx = 0
    for y in range(h):
        v = y / float(h)
        for x in range(w):
            u = x / float(w)
            band = noise.fbm(u * 6.0, v * 6.0, 6.0, 3)
            fine = noise.fbm(u * 110.0, v * 110.0, 110.0, 2)
            c = _mix(body, body_lo, _smooth((band - 0.3) * 1.2))

            # Organic iron-wire cracks: wide soft stain halo + Gaussian ink core
            uw1 = u * n_major + 0.52 * (noise.fbm(u * 14.0, v * 14.0, 14.0, 3) - 0.5)
            vw1 = v * n_major + 0.52 * (noise.fbm(u * 14.0 + 4.0, v * 14.0, 14.0, 3) - 0.5)
            a1, b1 = _voronoi_f1_f2(s_major, uw1, vw1)
            d1 = b1 - a1
            iron_halo = _smooth((0.062 - d1) / 0.040)
            iron = exp(-((d1 / 0.0135) ** 2))
            if iron_halo > 0.01:
                c = _mix(c, halo_col, iron_halo * 0.22)
            if iron > 0.01:
                c = _mix(c, iron_col, iron * 0.84)

            # Gold-thread hairlines: LOW-frequency domain warp keeps network topology connected
            uw2 = u * n_minor + 0.55 * (noise.fbm(u * 6.0, v * 6.0, 6.0, 2) - 0.5) + 0.18 * (noise.fbm(u * 12.0 + 3.0, v * 12.0, 12.0, 2) - 0.5)
            vw2 = v * n_minor + 0.55 * (noise.fbm(u * 6.0 + 7.0, v * 6.0, 6.0, 2) - 0.5) + 0.18 * (noise.fbm(u * 12.0 + 11.0, v * 12.0, 12.0, 2) - 0.5)
            a2, b2 = _voronoi_f1_f2(s_minor, uw2, vw2)
            d2 = b2 - a2
            gold_halo = _smooth((0.048 - d2) / 0.030)
            gold_line = exp(-((d2 / 0.0125) ** 2))
            if gold_halo > 0.01 and iron < 0.3:
                c = _mix(c, gold_col, gold_halo * 0.15 * (1.0 - iron * 3.0))
            if gold_line > 0.01:
                c = _mix(c, gold_col, gold_line * 0.78 * (1.0 - iron * 0.95))

            for k in range(3):
                color_buf[idx * 3 + k] = int(max(0, min(255, round(c[k]))))
            height_arr[idx] = 0.006 * (fine - 0.5) - iron * 0.010 - gold_line * 0.004
            orm_buf[idx * 3] = 255
            orm_buf[idx * 3 + 1] = int(max(0.0, min(1.0, r0 + (band - 0.5) * 0.03)) * 255)
            orm_buf[idx * 3 + 2] = int(max(0.0, min(1.0, m0)) * 255)
            idx += 1
    return _pack_outputs(w, h, color_buf, height_arr, orm_buf, float(tex_def.get("normal_strength", 0.06)))


def render_gilt_patina(w, h, tex_def):
    """Refined low-contrast mercury-gilt patina (温润水银古鎏金包浆).

    Fixes the 'camouflage blotch' look: wide soft gradients instead of hard
    dark-blotch thresholds, warm copper-brown oxidation instead of near-black
    patches, subdued museum gold hue, and silky cast-gold micro-surface.
    """
    gold_hi = _rgb255(tex_def.get("gold_hi", "#E4CA8C"))
    gold_mid = _rgb255(tex_def.get("gold_mid", "#C7A563"))
    gold_deep = _rgb255(tex_def.get("gold_deep", "#A78550"))
    copper_brown = _rgb255("#7B5F3E")
    warm_umber = _rgb255("#604B32")
    verdigris = _rgb255("#7A826A")

    noise = _TileNoise2D(int(tex_def.get("seed", 23)))
    color_buf = bytearray(w * h * 3)
    height_arr = [0.0] * (w * h)
    orm_buf = bytearray(w * h * 3)
    idx = 0
    for y in range(h):
        v = y / float(h)
        for x in range(w):
            u = x / float(w)
            n1 = noise.fbm(u * 5.0, v * 5.0, 5.0, 4)     # soft broad gilt clouds (U periodic)
            n2 = noise.fbm(u * 20.0, v * 20.0, 20.0, 3)   # medium mottling
            fine = noise.fbm(u * 120.0, v * 120.0, 120.0, 2)
            ground = 0.62 * n1 + 0.38 * n2
            c = _mix(gold_deep, gold_mid, _smooth((ground - 0.22) * 1.85))
            c = _mix(c, gold_hi, _smooth((ground - 0.48) * 1.7) * 0.75)

            # Wide-band, low-contrast oxidation (no sharp black or dark camouflage patches)
            patina_raw = 0.68 * n1 + 0.32 * n2
            patina_t = _smooth((patina_raw - 0.40) / 0.34)
            if patina_t > 0.01:
                ox_col = _mix(copper_brown, warm_umber, _smooth((n2 - 0.35) * 1.8))
                c = _mix(c, ox_col, patina_t * 0.58)

            # Pinpoint micro-oxidation only (sub-0.5% area, reads as grain not green blotches)
            verd = _smooth((fine - 0.88) / 0.08) * max(0.0, (patina_raw - 0.60) * 3.0)
            if verd > 0.02:
                c = _mix(c, verdigris, min(0.20, verd))

            color_buf[idx * 3] = int(max(0, min(255, c[0])))
            color_buf[idx * 3 + 1] = int(max(0, min(255, c[1])))
            color_buf[idx * 3 + 2] = int(max(0, min(255, c[2])))
            height_arr[idx] = 0.014 * (n2 - 0.5) + 0.010 * (fine - 0.5)
            rough = 0.24 + patina_t * 0.24 + (fine - 0.5) * 0.04
            metal = 0.90 - patina_t * 0.36
            orm_buf[idx * 3] = 255
            orm_buf[idx * 3 + 1] = int(max(0.0, min(1.0, rough)) * 255)
            orm_buf[idx * 3 + 2] = int(max(0.0, min(1.0, metal)) * 255)
            idx += 1
    return _pack_outputs(w, h, color_buf, height_arr, orm_buf, float(tex_def.get("normal_strength", 0.22)))


PRESETS["celadon_glaze"] = render_celadon_glaze
PRESETS["ge_crackle"] = render_ge_crackle
PRESETS["gilt_patina"] = render_gilt_patina
