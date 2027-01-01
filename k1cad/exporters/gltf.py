"""Pure standard-library glTF 2.0 binary (.glb) exporter for K1CAD.

Supports multiple PBR materials per mesh (driven by ``mesh.face_materials``),
crease-angle smooth normals, full PBR texture sets (baseColor PNG, tangent-space
normal PNG + exact per-vertex TANGENT frame, packed ORM metallic-roughness and
occlusion PNG) and embedded binary GLB chunks.

Coordinates: K1 geometry is in millimetres, Z-up. glTF expects metres, Y-up.
We apply the rigid rotation ``(x, y, z) -> (x/1000, z/1000, -y/1000)`` whose
3x3 determinant is +1, so triangle winding and outward normals stay intact.
"""

from __future__ import annotations

from array import array
import json
import math
import struct
import sys

from ..materials import (build_shading_vertices, cylindrical_face_uvs,
                         cylindrical_full_face_uvs, face_uvs,
                         parse_hex_color, render_pbr_maps, srgb_to_linear)


# Cross-call cache so building per-part GLBs and the combined model.glb inside
# one process synthesizes each expensive procedural texture set only once.
_PBR_SET_CACHE = {}


def _mm_zup_to_m_yup(v):
    return (v[0] * 0.001, v[2] * 0.001, -v[1] * 0.001)


def _v_norm(v):
    l = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if l < 1e-15:
        return (0.0, 1.0, 0.0)
    return (v[0] / l, v[1] / l, v[2] / l)


def _v_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _v_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _v_cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _compute_tangents(out_pos, out_nrm, out_uv, out_idx):
    """Per-triangle UV derivative tangent accumulation with Gram-Schmidt and handedness."""
    nverts = len(out_pos)
    tan_acc = [[0.0, 0.0, 0.0] for _ in range(nverts)]
    bit_acc = [[0.0, 0.0, 0.0] for _ in range(nverts)]

    for ti in range(0, len(out_idx) - 2, 3):
        i0, i1, i2 = out_idx[ti], out_idx[ti + 1], out_idx[ti + 2]
        p0, p1, p2 = out_pos[i0], out_pos[i1], out_pos[i2]
        uv0, uv1, uv2 = out_uv[i0], out_uv[i1], out_uv[i2]
        e1x, e1y, e1z = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        e2x, e2y, e2z = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
        du1, dv1 = uv1[0] - uv0[0], uv1[1] - uv0[1]
        du2, dv2 = uv2[0] - uv0[0], uv2[1] - uv0[1]
        det = du1 * dv2 - du2 * dv1
        if abs(det) < 1e-14:
            continue
        r = 1.0 / det
        tx, ty, tz = (e1x * dv2 - e2x * dv1) * r, (e1y * dv2 - e2y * dv1) * r, (e1z * dv2 - e2z * dv1) * r
        bx, by, bz = (e2x * du1 - e1x * du2) * r, (e2y * du1 - e1y * du2) * r, (e2z * du1 - e1z * du2) * r
        for iv in (i0, i1, i2):
            ta = tan_acc[iv]
            ba = bit_acc[iv]
            ta[0] += tx
            ta[1] += ty
            ta[2] += tz
            ba[0] += bx
            ba[1] += by
            ba[2] += bz

    out = []
    for k in range(nverts):
        n = out_nrm[k]
        t = tan_acc[k]
        ndt = _v_dot(n, t)
        to = (t[0] - n[0] * ndt, t[1] - n[1] * ndt, t[2] - n[2] * ndt)
        tl = math.sqrt(to[0] * to[0] + to[1] * to[1] + to[2] * to[2])
        if tl < 1e-12:
            ref = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
            to = _v_norm(_v_cross(ref, n))
        else:
            to = (to[0] / tl, to[1] / tl, to[2] / tl)
        cr = _v_cross(n, to)
        w = 1.0 if _v_dot(cr, bit_acc[k]) >= 0.0 else -1.0
        out.append((to[0], to[1], to[2], w))
    return out


class _BinWriter:
    def __init__(self):
        self.blob = bytearray()
        self.buffer_views = []

    def add_bytes(self, data):
        while len(self.blob) % 4:
            self.blob.append(0)
        offset = len(self.blob)
        self.blob.extend(data)
        bv_idx = len(self.buffer_views)
        self.buffer_views.append({
            "buffer": 0,
            "byteOffset": offset,
            "byteLength": len(data),
        })
        return bv_idx

    def add_floats(self, values):
        arr = array("f", values)
        if sys.byteorder != "little":
            arr.byteswap()
        return self.add_bytes(arr.tobytes())

    def add_indices(self, indices):
        max_idx = max(indices) if indices else 0
        if max_idx < 65535:
            arr = array("H", indices)
            ctype = 5123
        else:
            arr = array("I", indices)
            ctype = 5125
        if sys.byteorder != "little":
            arr.byteswap()
        return self.add_bytes(arr.tobytes()), ctype


def write_glb(path, items, material_defs, name="k1cad", smooth_angle=42.0,
              embed_textures=True):
    """Write a GLB file for ``[(part_name, mesh), ...]``. Returns summary stats."""
    bw = _BinWriter()
    accessors = []
    materials_used = set()
    for _, mesh in items:
        fms = mesh.face_materials
        if fms:
            materials_used.update(fms)
        else:
            materials_used.add(None)

    def mat_key_of(raw_key):
        if raw_key is None or raw_key not in material_defs:
            return "__default__"
        return raw_key

    ordered_keys = sorted({mat_key_of(k) for k in materials_used},
                          key=lambda k: (k != "__default__", str(k)))
    mat_slot = {k: i for i, k in enumerate(ordered_keys)}

    gltf_materials = []
    images = []
    textures = []
    samplers = [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}]
    image_cache = {}
    extensions_used = set()
    slot_has_normal = []

    def add_png_texture(png_bytes, label):
        if png_bytes not in image_cache:
            bv_idx = bw.add_bytes(png_bytes)
            img_idx = len(images)
            images.append({
                "name": "img_%d_%s" % (img_idx, label),
                "bufferView": bv_idx,
                "mimeType": "image/png",
            })
            tex_idx = len(textures)
            textures.append({"sampler": 0, "source": img_idx})
            image_cache[png_bytes] = tex_idx
        return image_cache[png_bytes]

    for key in ordered_keys:
        mdef = material_defs.get(key) or {}
        color_hex = mdef.get("color", "#B8B8B8")
        r, g, b = (srgb_to_linear(c) for c in parse_hex_color(color_hex))
        rough = float(mdef.get("roughness", 0.65))
        metal = float(mdef.get("metallic", 0.05))
        opacity = float(mdef.get("opacity", 1.0))
        pbr = {
            "baseColorFactor": [round(r, 6), round(g, 6), round(b, 6), round(opacity, 6)],
            "metallicFactor": round(metal, 4),
            "roughnessFactor": round(rough, 4),
        }
        mat = {
            "name": str(key)[:64],
            "pbrMetallicRoughness": pbr,
        }
        if mdef.get("emissive"):
            er, eg, eb = (srgb_to_linear(c) for c in parse_hex_color(mdef["emissive"]))
            strength = float(mdef.get("emissive_strength", 1.0))
            if strength <= 1.0:
                mat["emissiveFactor"] = [round(er * strength, 5), round(eg * strength, 5), round(eb * strength, 5)]
            else:
                mat["emissiveFactor"] = [round(er, 5), round(eg, 5), round(eb, 5)]
                mat["extensions"] = {"KHR_materials_emissive_strength": {"emissiveStrength": strength}}
                extensions_used.add("KHR_materials_emissive_strength")
        if opacity < 0.999:
            mat["alphaMode"] = "BLEND"
        if mdef.get("double_sided"):
            mat["doubleSided"] = True

        has_norm_tex = False
        if embed_textures:
            alb_def = mdef.get("texture") if mdef.get("texture") else None
            cache_key = json.dumps({
                "color": color_hex,
                "texture": alb_def,
                "albedo_image": mdef.get("albedo_image"),
                "normal_image": mdef.get("normal_image"),
                "orm_image": mdef.get("orm_image"),
            }, sort_keys=True)
            if cache_key not in _PBR_SET_CACHE:
                _PBR_SET_CACHE[cache_key] = render_pbr_maps(mdef, color_hex)
            alb_png, norm_png, orm_png = _PBR_SET_CACHE[cache_key]

            if alb_png is not None:
                tex_idx = add_png_texture(alb_png, "albedo")
                pbr["baseColorTexture"] = {"index": tex_idx}
                # Pure white tint when an albedo texture is present so texture
                # colours are not multiplied down by the base colour factor.
                pbr["baseColorFactor"] = [1.0, 1.0, 1.0, round(opacity, 6)]
            if orm_png is not None:
                orm_tex_idx = add_png_texture(orm_png, "orm")
                pbr["metallicRoughnessTexture"] = {"index": orm_tex_idx}
                # glTF multiplies factor * texture channel -> factor 1.0 lets ORM
                # channels drive metallic (B) and roughness (G) directly.
                pbr["metallicFactor"] = 1.0
                pbr["roughnessFactor"] = 1.0
                mat["occlusionTexture"] = {"index": orm_tex_idx, "strength": 1.0}
            if norm_png is not None:
                n_tex_idx = add_png_texture(norm_png, "normal")
                ns = float((alb_def or {}).get("normal_strength", 1.0))
                mat["normalTexture"] = {"index": n_tex_idx, "scale": round(ns, 4)}
                has_norm_tex = True

        slot_has_normal.append(has_norm_tex)
        gltf_materials.append(mat)

    gltf_meshes = []
    nodes = []
    total_prims = 0

    for part_name, mesh in items:
        if not mesh.tris:
            continue
        verts_gltf = [_mm_zup_to_m_yup(v) for v in mesh.verts]
        positions, normals, corner_map = build_shading_vertices(
            verts_gltf, mesh.tris, angle_deg=smooth_angle)
        xs = [p[0] for p in verts_gltf]
        ys = [p[1] for p in verts_gltf]
        zs = [p[2] for p in verts_gltf]
        bmin = (min(xs), min(ys), min(zs))
        bspan = (max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))

        groups = {}
        fms = mesh.face_materials
        for fi in range(len(mesh.tris)):
            mk = mat_key_of(fms[fi]) if fms is not None else "__default__"
            slot = mat_slot[mk]
            groups.setdefault(slot, []).append(fi)

        primitives = []
        for slot in sorted(groups):
            mdef = material_defs.get(ordered_keys[slot]) or {}
            tex_def = mdef.get("texture") if embed_textures else None
            need_tangents = bool(embed_textures and slot_has_normal[slot])
            has_uv = bool(tex_def or need_tangents or mdef.get("albedo_image"))
            uv_scale = float((tex_def or {}).get("uv_scale", 1.0))
            uv_mapping = (tex_def or {}).get("mapping") or "cylindrical"

            out_pos = []
            out_nrm = []
            out_uv = []
            out_idx = []
            vert_cache = {}

            for fi in groups[slot]:
                tri = mesh.tris[fi]
                pa, pb, pc = verts_gltf[tri[0]], verts_gltf[tri[1]], verts_gltf[tri[2]]
                ux, uy, uz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
                vx, vy, vz = pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2]
                fn = _v_norm((uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx))
                if has_uv:
                    if uv_mapping == "cyl_full":
                        uvs = cylindrical_full_face_uvs(verts_gltf, tri, uv_scale, bmin, bspan)
                    elif uv_mapping == "cylindrical":
                        uvs = cylindrical_face_uvs(verts_gltf, tri, fn, uv_scale, bmin, bspan)
                    else:
                        uvs = face_uvs(verts_gltf, tri, fn, uv_scale, bmin, bspan)
                else:
                    uvs = None
                cmi = corner_map[fi]
                tri_local = []
                for ci in range(3):
                    sv = cmi[ci]
                    uvv = uvs[ci] if has_uv else (0.0, 0.0)
                    key = (sv, int(round(uvv[0] * 100000)), int(round(uvv[1] * 100000)))
                    local_idx = vert_cache.get(key)
                    if local_idx is None:
                        local_idx = len(out_pos)
                        vert_cache[key] = local_idx
                        out_pos.append(positions[sv])
                        out_nrm.append(normals[sv])
                        if has_uv:
                            out_uv.append(uvv)
                    tri_local.append(local_idx)
                out_idx.extend(tri_local)

            flat_pos = [c for p in out_pos for c in p]
            pmin = [min(p[i] for p in out_pos) for i in range(3)]
            pmax = [max(p[i] for p in out_pos) for i in range(3)]
            bv_p = bw.add_floats(flat_pos)
            acc_p = {
                "bufferView": bv_p,
                "componentType": 5126,
                "count": len(out_pos),
                "type": "VEC3",
                "min": [round(v, 7) for v in pmin],
                "max": [round(v, 7) for v in pmax],
            }
            acc_p_idx = len(accessors)
            accessors.append(acc_p)
            attr_pos_index = acc_p_idx

            flat_nrm = [c for n in out_nrm for c in n]
            bv_n = bw.add_floats(flat_nrm)
            accessors.append({
                "bufferView": bv_n,
                "componentType": 5126,
                "count": len(out_nrm),
                "type": "VEC3",
            })
            attr_nrm_index = len(accessors) - 1

            attributes = {"POSITION": attr_pos_index, "NORMAL": attr_nrm_index}
            if has_uv:
                flat_uv = [c for uv_pair in out_uv for c in uv_pair]
                bv_t = bw.add_floats(flat_uv)
                accessors.append({
                    "bufferView": bv_t,
                    "componentType": 5126,
                    "count": len(out_uv),
                    "type": "VEC2",
                })
                attributes["TEXCOORD_0"] = len(accessors) - 1
            if need_tangents:
                tans = _compute_tangents(out_pos, out_nrm, out_uv, out_idx)
                flat_tan = [c for tv in tans for c in tv]
                bv_tan = bw.add_floats(flat_tan)
                accessors.append({
                    "bufferView": bv_tan,
                    "componentType": 5126,
                    "count": len(tans),
                    "type": "VEC4",
                })
                attributes["TANGENT"] = len(accessors) - 1

            bv_i, ctype = bw.add_indices(out_idx)
            accessors.append({
                "bufferView": bv_i,
                "componentType": ctype,
                "count": len(out_idx),
                "type": "SCALAR",
            })
            idx_acc = len(accessors) - 1
            primitives.append({
                "attributes": attributes,
                "indices": idx_acc,
                "material": slot,
                "mode": 4,
            })

        mesh_idx = len(gltf_meshes)
        gltf_meshes.append({"name": str(part_name), "primitives": primitives})
        nodes.append({"name": str(part_name), "mesh": mesh_idx})
        total_prims += len(primitives)

    gltf = {
        "asset": {"version": "2.0", "generator": "K1CAD native pure-Python GLB exporter"},
        "scene": 0,
        "scenes": [{"name": str(name), "nodes": list(range(len(nodes)))}],
        "nodes": nodes,
        "meshes": gltf_meshes,
        "materials": gltf_materials,
        "accessors": accessors,
        "bufferViews": bw.buffer_views,
        "buffers": [{"byteLength": len(bw.blob) + ((4 - len(bw.blob) % 4) % 4)}],
    }
    if images:
        gltf["images"] = images
        gltf["textures"] = textures
        gltf["samplers"] = samplers
    if extensions_used:
        gltf["extensionsUsed"] = sorted(extensions_used)

    json_bytes = json.dumps(gltf, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    while len(json_bytes) % 4:
        json_bytes += b" "
    bin_bytes = bytes(bw.blob)
    while len(bin_bytes) % 4:
        bin_bytes += b"\x00"

    total_length = 12 + 8 + len(json_bytes) + 8 + len(bin_bytes)
    with open(path, "wb") as fh:
        fh.write(struct.pack("<4sII", b"glTF", 2, total_length))
        fh.write(struct.pack("<I4s", len(json_bytes), b"JSON"))
        fh.write(json_bytes)
        fh.write(struct.pack("<I4s", len(bin_bytes), b"BIN\x00"))
        fh.write(bin_bytes)

    return {
        "materials": len(gltf_materials),
        "meshes": len(gltf_meshes),
        "primitives": total_prims,
        "textures": len(textures),
        "bytes": total_length,
    }
