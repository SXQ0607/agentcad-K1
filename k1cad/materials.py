"""Materials, crease-angle smooth normals, UV projection and procedural PNGs.

Pure Python standard library only (no PIL, no numpy, no external DCC).
Colors in JSON are authored as sRGB hex strings (e.g. ``#3B7A6A``); glTF PBR
factors receive linear-light floats as required by the glTF 2.0 specification,
while embedded PNG texture pixels keep their original sRGB bytes.
"""

from __future__ import annotations

import json
import math
import struct
import zlib

DEFAULT_MATERIAL = {
    "color": "#B8B8B8",
    "roughness": 0.65,
    "metallic": 0.05,
    "emissive": None,
    "emissive_strength": 1.0,
    "opacity": 1.0,
    "double_sided": False,
    "texture": None,
    "albedo_image": None,
    "normal_image": None,
    "orm_image": None,
}

MATERIAL_DOC = {
    "color": "#RRGGBB (sRGB hex, default #B8B8B8)",
    "roughness": "0..1 PBR roughness (default 0.65)",
    "metallic": "0..1 PBR metallic (default 0.05)",
    "emissive": "optional #RRGGBB emission color",
    "emissive_strength": "0..50 emission multiplier (default 1.0)",
    "opacity": "0.01..1 alpha; <1 switches alphaMode to BLEND (default 1)",
    "double_sided": "bool (default false)",
    "texture": {
        "kind": "bands | stripes | checker | speckle | qinghua | gilt_bronze | taihu_stone | lacquer_wood | fine_gold | fine_silver | gem_crystal | celadon_glaze | ge_crackle | gilt_patina",
        "color2": "second #RRGGBB sRGB color (default derived from color)",
        "scale": "pattern density (bands: number of horizontal bands bottom-to-top; default 6)",
        "size": "int side in pixels 16..1024 or [w, h] (default 64)",
        "uv_scale": "UV tiling multiplier, >0 (default 1.0)",
        "mapping": "cylindrical | cyl_full (continuous seamless) | box (default cylindrical)",
        "normal_strength": "normal map strength 0..8 for full PBR texture presets (default 1.0)",
        "gold_hi / gold_mid / gold_deep": "optional #RRGGBB overrides for gilt_bronze highlight/mid/deep gold tones",
        "seed": "int deterministic noise seed for texture synthesis",
    },
    "albedo_image": "optional local PNG file path for baseColor (embedded into GLB)",
    "normal_image": "optional local PNG file path for tangent-space normal map",
    "orm_image": "optional local PNG file path for ORM (R=AO, G=roughness, B=metallic)",
}

_ALLOWED_KEYS = set(DEFAULT_MATERIAL)


def parse_hex_color(text):
    """Return linear-light (r, g, b) for #RRGGBB or sRGB 0..1 tuple.

    Here we return raw sRGB 0..1 tuple; call ``srgb_to_linear`` for glTF factors.
    Raises ValueError on malformed strings.
    """
    if not isinstance(text, str) or not text.startswith("#") or len(text) not in (7, 9):
        raise ValueError("color must be #RRGGBB hex string")
    hex_part = text[1:]
    try:
        r = int(hex_part[0:2], 16) / 255.0
        g = int(hex_part[2:4], 16) / 255.0
        b = int(hex_part[4:6], 16) / 255.0
    except ValueError as exc:
        raise ValueError("color must contain hexadecimal digits") from exc
    return (r, g, b)


def srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def validate_material(report, mdef, where="material"):
    """Validate a material dict, emit structured diagnostics, return normalized dict.

    Returns ``None`` if validation failed (report receives errors so build stops).
    """
    if not isinstance(mdef, dict):
        report.error("MAT.FIELD_TYPE", "%s must be an object" % where, field="material")
        return None
    norm = dict(DEFAULT_MATERIAL)
    ok = True
    for key in mdef:
        if key not in _ALLOWED_KEYS:
            report.error("MAT.FIELD_TYPE", "%s.%s is not a documented material field" % (where, key),
                         field=key)
            ok = False

    if "color" in mdef:
        try:
            parse_hex_color(mdef["color"])
            norm["color"] = mdef["color"]
        except ValueError as exc:
            report.error("MAT.COLOR_INVALID", "%s.color: %s" % (where, exc), field="color")
            ok = False

    if "emissive" in mdef and mdef["emissive"] is not None:
        try:
            parse_hex_color(mdef["emissive"])
            norm["emissive"] = mdef["emissive"]
        except ValueError as exc:
            report.error("MAT.COLOR_INVALID", "%s.emissive: %s" % (where, exc), field="emissive")
            ok = False

    for key, lo, hi in (("roughness", 0.0, 1.0), ("metallic", 0.0, 1.0),
                        ("emissive_strength", 0.0, 50.0), ("opacity", 0.01, 1.0)):
        if key in mdef:
            val = mdef[key]
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not (lo <= val <= hi):
                report.error("MAT.FIELD_RANGE", "%s.%s must be a number in [%s, %s]"
                             % (where, key, lo, hi), field=key)
                ok = False
            else:
                norm[key] = float(val)

    if "double_sided" in mdef:
        if not isinstance(mdef["double_sided"], bool):
            report.error("MAT.FIELD_TYPE", "%s.double_sided must be a bool" % where,
                         field="double_sided")
            ok = False
        else:
            norm["double_sided"] = mdef["double_sided"]

    for ikey in ("albedo_image", "normal_image", "orm_image"):
        if ikey in mdef and mdef[ikey] is not None:
            if not isinstance(mdef[ikey], str) or not mdef[ikey].strip():
                report.error("MAT.FIELD_TYPE", "%s.%s must be a PNG file path string" % (where, ikey),
                             field=ikey)
                ok = False
            else:
                norm[ikey] = mdef[ikey]

    if "texture" in mdef and mdef["texture"] is not None:
        tex = mdef["texture"]
        if not isinstance(tex, dict):
            report.error("MAT.FIELD_TYPE", "%s.texture must be an object" % where, field="texture")
            ok = False
        else:
            tnorm = {"kind": "bands", "color2": None, "scale": 6.0, "size": 64, "uv_scale": 1.0,
                     "mapping": "cylindrical", "normal_strength": 1.0, "seed": 7}
            kind = tex.get("kind", "bands")
            _VALID_TEX_KINDS = ("bands", "stripes", "checker", "speckle",
                                "qinghua", "gilt_bronze", "taihu_stone", "lacquer_wood",
                                "fine_gold", "fine_silver", "gem_crystal",
                                "celadon_glaze", "ge_crackle", "gilt_patina")
            if kind not in _VALID_TEX_KINDS:
                report.error("MAT.FIELD_RANGE", "%s.texture.kind must be one of %s" % (where, ", ".join(_VALID_TEX_KINDS)),
                             field="kind")
                ok = False
            else:
                tnorm["kind"] = kind
            ns = tex.get("normal_strength", 1.0)
            if isinstance(ns, bool) or not isinstance(ns, (int, float)) or not (0.0 <= ns <= 8.0):
                report.error("MAT.FIELD_RANGE", "%s.texture.normal_strength must be in [0, 8]" % where,
                             field="normal_strength")
                ok = False
            else:
                tnorm["normal_strength"] = float(ns)
            if "seed" in tex:
                sd = tex["seed"]
                if isinstance(sd, bool) or not isinstance(sd, int):
                    report.error("MAT.FIELD_TYPE", "%s.texture.seed must be an int" % where, field="seed")
                    ok = False
                else:
                    tnorm["seed"] = sd
            mapping = tex.get("mapping", "cylindrical")
            if mapping not in ("cylindrical", "cyl_full", "box"):
                report.error("MAT.FIELD_RANGE", "%s.texture.mapping must be cylindrical, cyl_full or box" % where,
                             field="mapping")
                ok = False
            else:
                tnorm["mapping"] = mapping
            if "color2" in tex and tex["color2"] is not None:
                try:
                    parse_hex_color(tex["color2"])
                    tnorm["color2"] = tex["color2"]
                except ValueError as exc:
                    report.error("MAT.COLOR_INVALID", "%s.texture.color2: %s" % (where, exc),
                                 field="color2")
                    ok = False
            for key, lo, hi in (("scale", 0.1, 200.0), ("uv_scale", 0.05, 100.0)):
                if key in tex:
                    val = tex[key]
                    if isinstance(val, bool) or not isinstance(val, (int, float)) or not (lo <= val <= hi):
                        report.error("MAT.FIELD_RANGE", "%s.texture.%s out of range" % (where, key),
                                     field=key)
                        ok = False
                    else:
                        tnorm[key] = float(val)
            if "size" in tex:
                sz = tex["size"]
                if isinstance(sz, list) and len(sz) == 2 and all(isinstance(x, int) and not isinstance(x, bool) and 16 <= x <= 1024 for x in sz):
                    tnorm["size"] = list(sz)
                elif isinstance(sz, int) and not isinstance(sz, bool) and (16 <= sz <= 1024):
                    tnorm["size"] = sz
                else:
                    report.error("MAT.FIELD_RANGE", "%s.texture.size must be int in [16, 1024] or [w, h] <=1024" % where,
                                 field="size")
                    ok = False
            for k in tex:
                if k not in ("kind", "color2", "scale", "size", "uv_scale", "mapping", "normal_strength", "seed",
                             "gold_hi", "gold_mid", "gold_deep"):
                    report.error("MAT.FIELD_TYPE", "%s.texture.%s unknown texture field" % (where, k),
                                 field=k)
                    ok = False
            for gk in ("gold_hi", "gold_mid", "gold_deep"):
                if gk in tex:
                    gv = tex[gk]
                    if isinstance(gv, str) and len(gv) == 7 and gv.startswith("#"):
                        tnorm[gk] = gv
                    else:
                        report.error("MAT.FIELD_TYPE", "%s.texture.%s must be #RRGGBB hex string" % (where, gk),
                                     field=gk)
                        ok = False
            norm["texture"] = tnorm

    return norm if ok else None


def material_library(doc):
    """Return (library_dict, normalized_defs_by_key) for a document.

    Inline ``material: {...}`` objects get deterministic canonical keys so equal
    definitions collapse into one glTF material slot inside ``union``.
    """
    cache = getattr(doc, "_k1_material_lib", None)
    if cache is not None:
        return cache
    lib = {}
    raw_mats = doc.raw.get("materials") if isinstance(doc.raw, dict) else None
    if isinstance(raw_mats, dict):
        for key, mdef in raw_mats.items():
            if not isinstance(key, str) or not key:
                continue
            norm = validate_material(doc.report, mdef, "materials.%s" % key)
            if norm is not None:
                lib[key] = norm
    cache = (lib, {})
    doc._k1_material_lib = cache
    return cache


def resolve_object_material(doc, obj):
    """Return the material key for an object (``None`` when unassigned)."""
    m = obj.get("material")
    if m is None:
        return None
    lib, inline = material_library(doc)
    if isinstance(m, str):
        return m if m in lib else None
    if isinstance(m, dict):
        # Inline material was already validated in solid.validate; validate again
        # defensively for direct mesh_of calls without build.
        norm = validate_material(doc.report, m, "%s.material" % obj.get("id", "?"))
        if norm is None:
            return None
        key = "inline:" + json.dumps(norm, sort_keys=True, separators=(",", ":"))
        inline[key] = norm
        return key
    return None


def all_material_defs(doc):
    lib, inline = material_library(doc)
    merged = dict(lib)
    merged.update(inline)
    merged["__default__"] = dict(DEFAULT_MATERIAL)
    return merged


# ---------------------------------------------------------------------------
# Crease-angle smooth normals + UV projection
# ---------------------------------------------------------------------------

def _norm3(v):
    l = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if l < 1e-15:
        return (0.0, 0.0, 1.0)
    return (v[0] / l, v[1] / l, v[2] / l)


def build_shading_vertices(verts, tris, angle_deg=42.0):
    """Group incident face normals per vertex by dihedral angle.

    Faces meeting at an angle <= ``angle_deg`` share a smooth vertex normal;
    sharper creases keep a crisp split normal (Blender-style auto-smooth).
    Returns ``(positions, normals, corner_map)`` where ``corner_map[fi]`` is the
    3 global shading-vertex indices for original triangle ``fi``.
    """
    cos_lim = math.cos(math.radians(max(1.0, min(180.0, float(angle_deg)))))
    nfaces = len(tris)
    raw_n = []
    unit_n = []
    adj = [[] for _ in range(len(verts))]
    for fi, (a, b, c) in enumerate(tris):
        pa, pb, pc = verts[a], verts[b], verts[c]
        ux, uy, uz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
        vx, vy, vz = pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2]
        cx = uy * vz - uz * vy
        cy = uz * vx - ux * vz
        cz = ux * vy - uy * vx
        raw_n.append((cx, cy, cz))
        un = _norm3((cx, cy, cz))
        unit_n.append(un)
        adj[a].append(fi)
        adj[b].append(fi)
        adj[c].append(fi)

    positions = []
    normals = []
    corner_map = [None] * nfaces
    for v_idx, faces in enumerate(adj):
        if not faces:
            continue
        clusters = []  # each entry: [sum_x, sum_y, sum_z, [fi...]]
        for fi in faces:
            ux, uy, uz = unit_n[fi]
            placed = False
            for cl in clusters:
                sl = math.sqrt(cl[0] * cl[0] + cl[1] * cl[1] + cl[2] * cl[2])
                if sl < 1e-15:
                    continue
                dot = (cl[0] * ux + cl[1] * uy + cl[2] * uz) / sl
                if dot >= cos_lim:
                    cl[0] += ux
                    cl[1] += uy
                    cl[2] += uz
                    cl[3].append(fi)
                    placed = True
                    break
            if not placed:
                clusters.append([ux, uy, uz, [fi]])

        vi = len(positions)
        first = True
        for cl in clusters:
            nn = _norm3((cl[0], cl[1], cl[2]))
            if first:
                idx = vi
                positions.append(verts[v_idx])
                first = False
            else:
                idx = len(positions)
                positions.append(verts[v_idx])
            normals.append(nn)
            for fi in cl[3]:
                if corner_map[fi] is None:
                    corner_map[fi] = [0, 0, 0]
                t = tris[fi]
                for ci in range(3):
                    if t[ci] == v_idx:
                        corner_map[fi][ci] = idx
    return positions, normals, corner_map


def face_uvs(verts, tri, normal, uv_scale, bbox_min, bbox_span):
    """Seamless box-projected UVs for one triangle (unwrapped across corners).

    Projects along the dominant face-normal axis so adjacent coplanar faces share
    exact UV coordinates and curved surfaces tile evenly without pole pinching.
    ``denom`` is real-world mm per full UV repeat before ``uv_scale`` is applied.
    """
    sx, sy, sz = (abs(normal[0]), abs(normal[1]), abs(normal[2]))
    mx, my, mz = bbox_min
    wx, wy, wz = bbox_span
    world_extent = max(wx, wy, wz, 1e-6)
    denom = (world_extent / max(uv_scale, 1e-6)) * 4.0  # ~4 texture repeats across part
    if sz >= sx and sz >= sy:
        u_ax, v_ax = 0, 1
        lo_u, lo_v = mx, my
    elif sx >= sy:
        u_ax, v_ax = 1, 2
        lo_u, lo_v = my, mz
    else:
        u_ax, v_ax = 0, 2
        lo_u, lo_v = mx, mz
    pts = [((verts[idx][u_ax] - lo_u) / denom, (verts[idx][v_ax] - lo_v) / denom)
           for idx in tri]
    # Unwrap u and v around first corner so seam-crossing triangles do not streak.
    out = [pts[0]]
    u0, v0 = pts[0]
    for (u, v) in pts[1:]:
        while u - u0 > 0.5:
            u -= 1.0
        while u - u0 < -0.5:
            u += 1.0
        while v - v0 > 0.5:
            v -= 1.0
        while v - v0 < -0.5:
            v += 1.0
        out.append((u, v))
    return out


# ---------------------------------------------------------------------------
# Pure standard-library PNG writer + procedural texture synthesis
# ---------------------------------------------------------------------------

def encode_png_rgb(width, height, rgb_bytes):
    """Encode raw 8-bit RGB pixel buffer into a valid PNG byte string."""
    stride = width * 3
    raw = bytearray()
    mv = memoryview(rgb_bytes)
    for y in range(height):
        raw.append(0)
        raw.extend(mv[y * stride:(y + 1) * stride])

    def chunk(tag, data):
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw), 6)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", idat) + chunk(b"IEND", b""))


def cylindrical_full_face_uvs(verts, tri, uv_scale, bbox_min, bbox_span):
    """Continuous per-vertex cylindrical UVs around Y with NO normal-based planar switch.

    Adjacent triangles sharing a spatial position always compute identical UVs
    (up to the 0.5 wrap handled per-triangle), eliminating the mosaic UV jump that
    occurs when per-face box projection switches dominant axes between neighbours.
    """
    mx, my, mz = bbox_min
    wx, wy, wz = bbox_span
    cx = mx + wx * 0.5
    cz = mz + wz * 0.5
    raw_u = []
    raw_v = []
    for idx in tri:
        p = verts[idx]
        u = (math.atan2(p[2] - cz, p[0] - cx) / (2.0 * math.pi)) + 0.5
        v = (p[1] - my) / max(wy, 1e-6)
        raw_u.append(u)
        raw_v.append(v)
    out = [(raw_u[0] * uv_scale, raw_v[0] * uv_scale)]
    u0 = raw_u[0]
    for u, v in zip(raw_u[1:], raw_v[1:]):
        while u - u0 > 0.5:
            u -= 1.0
        while u - u0 < -0.5:
            u += 1.0
        out.append((u * uv_scale, v * uv_scale))
    return out


def cylindrical_face_uvs(verts, tri, normal, uv_scale, bbox_min, bbox_span):
    """Cylindrical UVs around the Y (up) axis in glTF space; planar on top/bottom caps."""
    mx, my, mz = bbox_min
    wx, wy, wz = bbox_span
    cx = mx + wx * 0.5
    cz = mz + wz * 0.5
    if abs(normal[1]) >= 0.8:
        denom = max(wx, wz, 1e-6) / max(uv_scale, 1e-6)
        return [((verts[idx][0] - cx) / denom + 0.5, (verts[idx][2] - cz) / denom + 0.5)
                for idx in tri]
    raw_u = []
    raw_v = []
    for idx in tri:
        p = verts[idx]
        u = (math.atan2(p[2] - cz, p[0] - cx) / (2.0 * math.pi)) + 0.5
        v = (p[1] - my) / max(wy, 1e-6)
        raw_u.append(u)
        raw_v.append(v)
    out = [(raw_u[0] * uv_scale, raw_v[0] * uv_scale)]
    u0 = raw_u[0]
    for u, v in zip(raw_u[1:], raw_v[1:]):
        while u - u0 > 0.5:
            u -= 1.0
        while u - u0 < -0.5:
            u += 1.0
        out.append((u * uv_scale, v * uv_scale))
    return out


def _default_color2(color_hex):
    r, g, b = parse_hex_color(color_hex)
    # Shift lightness deterministically for readable two-tone patterns.
    avg = (r + g + b) / 3.0
    delta = 0.32 if avg < 0.45 else -0.32
    r2 = min(1.0, max(0.0, r + delta))
    g2 = min(1.0, max(0.0, g + delta))
    b2 = min(1.0, max(0.0, b + delta))
    return "#%02X%02X%02X" % (int(round(r2 * 255)), int(round(g2 * 255)), int(round(b2 * 255)))


def render_texture_png(tex_def, base_color_hex):
    """Synthesize a deterministic seamless procedural PNG texture."""
    tex_def = tex_def or {"kind": "bands", "scale": 6.0, "size": 64, "uv_scale": 1.0}
    size = int(tex_def.get("size", 64))
    scale = float(tex_def.get("scale", 6.0))
    kind = tex_def.get("kind", "bands")
    c1 = tuple(int(round(v * 255)) for v in parse_hex_color(base_color_hex))
    c2_hex = tex_def.get("color2") or _default_color2(base_color_hex)
    c2 = tuple(int(round(v * 255)) for v in parse_hex_color(c2_hex))

    pixels = bytearray(size * size * 3)
    idx = 0
    for y in range(size):
        v = y / float(size)
        for x in range(size):
            u = x / float(size)
            if kind == "bands":
                # Periodic classical raised string band + fine echo line (periodic in v).
                phase = (scale * v) % 1.0
                w1 = max(0.0, min(1.0, (0.24 - abs(phase - 0.16)) / 0.05))
                w2 = max(0.0, min(1.0, (0.055 - abs(phase - 0.42)) / 0.03))
                w = max(w1, w2)
            elif kind == "stripes":
                s = math.sin(2.0 * math.pi * scale * u)
                w = max(0.0, min(1.0, (s - 0.55) / 0.4))
            elif kind == "checker":
                sx = int(math.floor(u * scale)) & 1
                sy = int(math.floor(v * scale)) & 1
                w = 1.0 if sx != sy else 0.0
            else:  # speckle: deterministic periodic hash value noise
                # 4x4 grid lattice hash interpolated smoothly -> periodic & tileable.
                grid = max(4, int(round(scale)))
                gx = u * grid
                gy = v * grid
                ix, iy = int(math.floor(gx)), int(math.floor(gy))
                fx, fy = gx - ix, gy - iy
                fx = fx * fx * (3.0 - 2.0 * fx)
                fy = fy * fy * (3.0 - 2.0 * fy)

                def h(ax, ay):
                    n = ((ax % grid) * 374761393 + (ay % grid) * 668265263 + 12345) & 0xFFFFFFFF
                    n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
                    return ((n ^ (n >> 16)) & 0xFFFF) / 65535.0

                val = ((h(ix, iy) * (1 - fx) + h(ix + 1, iy) * fx) * (1 - fy)
                       + (h(ix, iy + 1) * (1 - fx) + h(ix + 1, iy + 1) * fx) * fy)
                w = max(0.0, min(1.0, (val - 0.52) / 0.22))
            for ch in range(3):
                pixels[idx + ch] = int(round(c1[ch] * (1.0 - w) + c2[ch] * w))
            idx += 3
    return encode_png_rgb(size, size, pixels)


def render_pbr_maps(mdef, base_color_hex):
    """Return ``(albedo_png, normal_png, orm_png)`` bytes for a material definition.

    Explicit ``*_image`` PNG file paths take highest priority; procedural texture
    presets from ``procedural_pbr`` fill the remaining slots; legacy two-tone
    texture kinds fill ``albedo_png`` only (backwards compatible).
    """
    from .procedural_pbr import PRESETS

    alb = None
    nrm = None
    orm = None

    tex_def = mdef.get("texture")
    if tex_def:
        kind = tex_def.get("kind")
        sz = tex_def.get("size", 64)
        if kind in PRESETS:
            if isinstance(sz, list) and len(sz) == 2:
                w_px, h_px = int(sz[0]), int(sz[1])
            else:
                w_px = h_px = int(sz)
            # qinghua preset benefits from higher default resolution unless specified
            if "size" not in tex_def and kind == "qinghua":
                w_px = h_px = 768
            tdef = dict(tex_def)
            tdef["size"] = [w_px, h_px]
            tdef["mapping"] = tex_def.get("mapping", "cylindrical")
            tdef["base_color"] = mdef.get("color") or base_color_hex or "#FFFFFF"
            tdef["color2"] = tex_def.get("color2")
            tdef["roughness_base"] = mdef.get("roughness")
            tdef["metallic_base"] = mdef.get("metallic")
            alb, nrm, orm = PRESETS[kind](w_px, h_px, tdef)
        else:
            alb = render_texture_png(tex_def, base_color_hex)

    if mdef.get("albedo_image"):
        with open(mdef["albedo_image"], "rb") as fh:
            alb = fh.read()
    if mdef.get("normal_image"):
        with open(mdef["normal_image"], "rb") as fh:
            nrm = fh.read()
    if mdef.get("orm_image"):
        with open(mdef["orm_image"], "rb") as fh:
            orm = fh.read()
    return alb, nrm, orm
