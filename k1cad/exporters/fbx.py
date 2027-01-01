"""Native pure-stdlib Binary FBX (7.4) exporter for K1CAD.

Writes genuine binary FBX (Kaydara FBX Binary magic, little-endian node records with
absolute EndOffsets, zlib-compressed typed arrays, "\\x00\\x01" class separators,
13-byte NULL-record sentinels and official footer bytes). Zero third-party libraries,
zero Blender dependency.

Geometry: crease-angle normals (ByPolygonVertex/Direct), UVs (ByPolygonVertex/IndexToDirect
with OBJ->FBX v=1-v flip), multi-material sub-meshes grouped under a root Null node.
Materials: Phong properties + PBR textures (baseColor DiffuseColor, normal NormalMap/Bump,
ORM RoughnessFactor) referencing PNG files written beside the .fbx.

Coordinates: K1 (mm, Z-up) -> FBX (cm, Y-up): (x/10, z/10, -y/10), UnitScaleFactor=1.0 (cm).
"""
from __future__ import annotations

import os
import struct
import zlib

from ..materials import (
    build_shading_vertices, cylindrical_full_face_uvs, cylindrical_face_uvs,
    face_uvs, parse_hex_color, render_pbr_maps,
)

# Standard 21-byte magic ("Kaydara FBX Binary  \0"), then 0x1A 0x00, then uint32 version (total 27-byte header).
_MAGIC21 = b"Kaydara FBX Binary  \x00"
assert len(_MAGIC21) == 21

# Standard binary FBX footer (16-byte magic1 + 120 zero bytes + 16-byte magic2):
_FOOTER_1 = bytes.fromhex("fa bc ab 09 d4 4c 7c 2b af 4f e7 5c 62 af 3b 92")
_FOOTER_2 = bytes.fromhex("f8 5a 8c 6a de f5 d9 7b ec e9 0c e3 75 8f 29 0b")


class I32(int):
    """Marker for int32 ('I') properties (default ints encode as int64 'L')."""


class DArr(list):
    """Marker for double array ('d') properties."""


class IArr(list):
    """Marker for int32 array ('i') properties."""


def _mm_zup_to_cm_yup(v):
    return (v[0] * 0.1, v[2] * 0.1, -v[1] * 0.1)


def _enc_str(s):
    b = str(s).encode("utf-8")
    return b"S" + struct.pack("<I", len(b)) + b


def _obj_name(class_name, label):
    return "%s\x00\x01%s" % (label, class_name)


def _enc_prop(p):
    if isinstance(p, bytes):
        return b"R" + struct.pack("<I", len(p)) + p
    if isinstance(p, I32):
        return b"I" + struct.pack("<i", int(p))
    if isinstance(p, bool):
        return b"C" + (b"\x01" if p else b"\x00")
    if isinstance(p, int):
        return b"L" + struct.pack("<q", int(p))
    if isinstance(p, float):
        return b"D" + struct.pack("<d", float(p))
    if isinstance(p, str):
        return _enc_str(p)
    if isinstance(p, DArr):
        raw = struct.pack("<%dd" % len(p), *p) if p else b""
        if len(raw) > 256:
            comp = zlib.compress(raw)
            return b"d" + struct.pack("<III", len(p), 1, len(comp)) + comp
        return b"d" + struct.pack("<III", len(p), 0, len(raw)) + raw
    if isinstance(p, IArr):
        raw = struct.pack("<%di" % len(p), *p) if p else b""
        if len(raw) > 256:
            comp = zlib.compress(raw)
            return b"i" + struct.pack("<III", len(p), 1, len(comp)) + comp
        return b"i" + struct.pack("<III", len(p), 0, len(raw)) + raw
    raise TypeError("Unsupported FBX property type: %r" % type(p))


def _emit_node(buf, name, props, children):
    start = len(buf)
    nb = name.encode("ascii")
    pb = b"".join(_enc_prop(p) for p in props)
    buf += b"\x00" * 12 + bytes([len(nb)]) + nb + pb
    if children:
        for cname, cprops, cchildren in children:
            _emit_node(buf, cname, cprops, cchildren)
        buf += b"\x00" * 13
    end = len(buf)
    struct.pack_into("<III", buf, start, end, len(props), len(pb))


def write_fbx(path, items, material_defs=None, name="k1cad", smooth_angle=42.0, export_textures=True):
    """Write a Binary FBX 7.4 file for ``[(part_name, mesh), ...]``.

    Returns ``(mesh_node_count, triangle_count)``.
    """
    material_defs = material_defs or {}
    out_dir = os.path.dirname(os.path.abspath(path))
    stem = os.path.splitext(os.path.basename(path))[0]
    os.makedirs(out_dir, exist_ok=True)

    objects = []
    connections = []
    oid = 100000

    def next_id():
        nonlocal oid
        oid += 1
        return oid

    def P_node(prop_name, type_name, label, flags, *vals):
        return ("P", [prop_name, type_name, label, flags] + list(vals), [])

    mat_ids = {}
    mat_texture_links = []
    tex_node_count = 0

    def ensure_material(mk):
        nonlocal tex_node_count
        if mk in mat_ids:
            return mat_ids[mk]
        mdef = material_defs.get(mk) or material_defs.get("__default__") or {}
        r, g, b = parse_hex_color(mdef.get("color", "#B8B8B8"))
        rough = float(mdef.get("roughness", 0.65))
        metal = float(mdef.get("metallic", 0.05))
        opacity = float(mdef.get("opacity", 1.0))
        shininess = max(2.0, min(100.0, (1.0 - rough) * 100.0))
        mname = str(mk).replace("inline:", "m_")[:40]
        mid = next_id()
        mat_ids[mk] = mid

        t_alb, t_nrm, t_orm = None, None, None
        has_tex = bool(mdef.get("texture") or mdef.get("albedo_image") or mdef.get("normal_image") or mdef.get("orm_image"))
        if export_textures and has_tex:
            try:
                t_alb, t_nrm, t_orm = render_pbr_maps(mdef, mdef.get("color", "#B8B8B8"))
            except Exception:
                t_alb = t_nrm = t_orm = None

        diff_r, diff_g, diff_b = (1.0, 1.0, 1.0) if t_alb else (r, g, b)
        ks = 0.2 + 0.6 * metal
        props70 = [
            P_node("AmbientColor", "Color", "", "A", 0.2, 0.2, 0.2),
            P_node("DiffuseColor", "Color", "", "A", diff_r, diff_g, diff_b),
            P_node("SpecularColor", "Color", "", "A", ks, ks, ks),
            P_node("Shininess", "double", "Number", "", shininess),
            P_node("Opacity", "double", "Number", "", opacity),
            P_node("Roughness", "double", "Number", "", rough),
            P_node("Metalness", "double", "Number", "", metal),
        ]
        objects.append(("Material", [mid, _obj_name("Material", mname + "_mat"), ""], [
            ("Version", [I32(102)], []),
            ("ShadingModel", ["phong"], []),
            ("MultiLayer", [I32(0)], []),
            ("Properties70", [], props70),
        ]))

        for suffix, png_bytes, prop in [("baseColor", t_alb, "DiffuseColor"), ("normal", t_nrm, "NormalMap"), ("orm", t_orm, "RoughnessFactor")]:
            if png_bytes:
                fname = "%s_%s_%s.png" % (stem, mname, suffix)
                with open(os.path.join(out_dir, fname), "wb") as fh:
                    fh.write(png_bytes)
                tid = next_id()
                tex_node_count += 1
                full_fwd = os.path.join(out_dir, fname).replace("\\", "/")
                objects.append(("Texture", [tid, _obj_name("Texture", "%s_%s_tex" % (mname, suffix)), ""], [
                    ("Type", ["Texture"], []),
                    ("Version", [I32(202)], []),
                    ("TextureName", ["%s_%s_tex" % (mname, suffix)], []),
                    ("Properties70", [], [
                        P_node("CurrentTextureBlendMode", "enum", "", "", I32(0)),
                        P_node("UVSet", "KString", "", "", "default"),
                    ]),
                    ("FileName", [full_fwd], []),
                    ("RelativeFilename", [fname], []),
                ]))
                if prop in ("DiffuseColor", "NormalMap", "Bump"):
                    mat_texture_links.append((tid, mid, prop))
                if prop == "NormalMap":
                    mat_texture_links.append((tid, mid, "Bump"))
        return mid

    root_model_id = next_id()
    objects.append(("Model", [root_model_id, _obj_name("Model", name), "Null"], [
        ("Version", [I32(232)], []),
        ("Properties70", [], [
            P_node("Lcl Translation", "Lcl Translation", "", "A", 0.0, 0.0, 0.0),
            P_node("Lcl Rotation", "Lcl Rotation", "", "A", 0.0, 0.0, 0.0),
            P_node("Lcl Scaling", "Lcl Scaling", "", "A", 1.0, 1.0, 1.0),
        ]),
    ]))

    total_tris = 0
    mesh_count = 0
    sub_index = 0

    for part_name, mesh in items:
        if not mesh.tris:
            continue
        verts_fb = [_mm_zup_to_cm_yup(v) for v in mesh.verts]
        positions, normals, corner_map = build_shading_vertices(verts_fb, mesh.tris, angle_deg=smooth_angle)
        xs = [p[0] for p in verts_fb]
        ys = [p[1] for p in verts_fb]
        zs = [p[2] for p in verts_fb]
        bmin = (min(xs), min(ys), min(zs))
        bspan = (max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))

        def mat_key_of(raw_key):
            if raw_key is None or raw_key not in material_defs:
                return "__default__"
            return raw_key

        fms = mesh.face_materials
        groups = {}
        for fi in range(len(mesh.tris)):
            mk = mat_key_of(fms[fi]) if fms is not None else "__default__"
            groups.setdefault(mk, []).append(fi)

        for mk, fis in groups.items():
            mid = ensure_material(mk)
            mdef = material_defs.get(mk) or {}
            tex_def = mdef.get("texture") or {}
            uv_scale = float(tex_def.get("uv_scale", 1.0)) if tex_def else 1.0
            uv_mapping = tex_def.get("mapping") or "cylindrical"

            p_idx_map = {}
            out_verts = []
            out_norms = []
            out_uvs = []
            corner_normals = []
            poly_idx = []
            uv_idx = []

            for fi in fis:
                tri = mesh.tris[fi]
                pa, pb, pc = verts_fb[tri[0]], verts_fb[tri[1]], verts_fb[tri[2]]
                ux, uy, uz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
                vx, vy, vz = pc[0] - pa[0], pc[1] - pa[1], pc[2] - pa[2]
                nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
                nl = (nx * nx + ny * ny + nz * nz) ** 0.5 or 1.0
                fn = (nx / nl, ny / nl, nz / nl)
                if uv_mapping == "cyl_full":
                    uvs = cylindrical_full_face_uvs(verts_fb, tri, uv_scale, bmin, bspan)
                elif uv_mapping == "cylindrical":
                    uvs = cylindrical_face_uvs(verts_fb, tri, fn, uv_scale, bmin, bspan)
                else:
                    uvs = face_uvs(verts_fb, tri, fn, uv_scale, bmin, bspan)

                cmi = corner_map[fi]
                for ci in range(3):
                    sv = cmi[ci]
                    vpos = positions[sv] if sv < len(positions) else verts_fb[tri[ci]]
                    nvec = normals[sv] if sv < len(normals) else (0.0, 1.0, 0.0)
                    key = (round(vpos[0], 5), round(vpos[1], 5), round(vpos[2], 5),
                           round(nvec[0], 4), round(nvec[1], 4), round(nvec[2], 4))
                    vi = p_idx_map.get(key)
                    if vi is None:
                        vi = len(out_verts)
                        p_idx_map[key] = vi
                        out_verts.append(vpos)
                        out_norms.append(nvec)
                    u_v, v_v = uvs[ci]
                    out_uvs.append((round(u_v, 6), round(1.0 - v_v, 6)))
                    uv_idx.append(len(out_uvs) - 1)
                    corner_normals.extend((round(nvec[0], 6), round(nvec[1], 6), round(nvec[2], 6)))
                    poly_idx.append(vi if ci < 2 else -vi - 1)
                total_tris += 1

            gid = next_id()
            flat_v = DArr([c for p in out_verts for c in p])
            flat_n = DArr(corner_normals)
            flat_uv = DArr([c for p in out_uvs for c in p])
            safe_part = "".join(ch if ch.isalnum() or ch in "_-" else "_" for ch in str(part_name))[:32]
            gname = "%s_%s_%d" % (safe_part, str(mk)[:12], sub_index)[:56]

            objects.append(("Geometry", [gid, _obj_name("Geometry", gname), "Mesh"], [
                ("GeometryVersion", [I32(124)], []),
                ("Vertices", [flat_v], []),
                ("PolygonVertexIndex", [IArr(poly_idx)], []),
                ("LayerElementNormal", [I32(0)], [
                    ("Version", [I32(101)], []),
                    ("Name", [""], []),
                    ("MappingInformationType", ["ByPolygonVertex"], []),
                    ("ReferenceInformationType", ["Direct"], []),
                    ("Normals", [flat_n], []),
                ]),
                ("LayerElementUV", [I32(0)], [
                    ("Version", [I32(101)], []),
                    ("Name", [""], []),
                    ("MappingInformationType", ["ByPolygonVertex"], []),
                    ("ReferenceInformationType", ["IndexToDirect"], []),
                    ("UV", [flat_uv], []),
                    ("UVIndex", [IArr(uv_idx)], []),
                ]),
                ("LayerElementMaterial", [I32(0)], [
                    ("Version", [I32(101)], []),
                    ("Name", [""], []),
                    ("MappingInformationType", ["AllSame"], []),
                    ("ReferenceInformationType", ["IndexToDirect"], []),
                    ("Materials", [IArr([0])], []),
                ]),
                ("Layer", [I32(0)], [
                    ("Version", [I32(100)], []),
                    ("LayerElement", [], [("Type", ["LayerElementNormal"], []), ("TypedIndex", [I32(0)], [])]),
                    ("LayerElement", [], [("Type", ["LayerElementUV"], []), ("TypedIndex", [I32(0)], [])]),
                    ("LayerElement", [], [("Type", ["LayerElementMaterial"], []), ("TypedIndex", [I32(0)], [])]),
                ]),
            ]))

            model_id = next_id()
            objects.append(("Model", [model_id, _obj_name("Model", gname), "Mesh"], [
                ("Version", [I32(232)], []),
                ("Properties70", [], [
                    P_node("Lcl Translation", "Lcl Translation", "", "A", 0.0, 0.0, 0.0),
                    P_node("Lcl Rotation", "Lcl Rotation", "", "A", 0.0, 0.0, 0.0),
                    P_node("Lcl Scaling", "Lcl Scaling", "", "A", 1.0, 1.0, 1.0),
                ]),
            ]))
            connections.append((root_model_id, 0, None))
            connections.append((gid, model_id, None))
            connections.append((model_id, root_model_id, None))
            connections.append((mid, model_id, None))
            mesh_count += 1
            sub_index += 1

    for tid, mid, prop in mat_texture_links:
        connections.append((tid, mid, prop))

    top_nodes = []
    top_nodes.append(("FBXHeaderExtension", [], [
        ("FBXHeaderVersion", [I32(1003)], []),
        ("FBXVersion", [I32(7400)], []),
        ("Creator", ["K1CAD Native Binary FBX Exporter"], []),
        ("CreationTimeStamp", [], [
            ("Version", [I32(1000)], []), ("Year", [I32(2027)], []), ("Month", [I32(1)], []),
            ("Day", [I32(2)], []), ("Hour", [I32(4)], []), ("Minute", [I32(30)], []), ("Second", [I32(0)], []),
        ]),
    ]))
    top_nodes.append(("FileId", [b"K1CADNativeFBX00"], []))
    top_nodes.append(("CreationTime", ["2027-01-02 04:30:00:000"], []))
    top_nodes.append(("Creator", ["K1CAD Native Binary FBX Exporter"], []))
    top_nodes.append(("GlobalSettings", [], [
        ("Version", [I32(1000)], []),
        ("Properties70", [], [
            P_node("UpAxis", "int", "Integer", "", I32(1)),
            P_node("UpAxisSign", "int", "Integer", "", I32(1)),
            P_node("FrontAxis", "int", "Integer", "", I32(2)),
            P_node("FrontAxisSign", "int", "Integer", "", I32(1)),
            P_node("CoordAxis", "int", "Integer", "", I32(0)),
            P_node("CoordAxisSign", "int", "Integer", "", I32(1)),
            P_node("UnitScaleFactor", "double", "Number", "", 1.0),
            P_node("OriginalUnitScaleFactor", "double", "Number", "", 1.0),
        ]),
    ]))
    top_nodes.append(("Documents", [], [
        ("Count", [I32(1)], []),
        ("Document", [1, "", "Scene"], [("Properties70", [], [])]),
    ]))
    top_nodes.append(("References", [], []))
    top_nodes.append(("Definitions", [], [
        ("Version", [I32(100)], []),
        ("ObjectType", ["Geometry"], [("Count", [I32(mesh_count)], [])]),
        ("ObjectType", ["Model"], [("Count", [I32(mesh_count + 1)], [])]),
        ("ObjectType", ["Material"], [("Count", [I32(len(mat_ids))], [])]),
        ("ObjectType", ["Texture"], [("Count", [I32(tex_node_count)], [])]),
    ]))
    top_nodes.append(("Objects", [], objects))
    conn_nodes = []
    for src, dst, prop in connections:
        if prop:
            conn_nodes.append(("C", ["OP", src, dst, prop], []))
        else:
            conn_nodes.append(("C", ["OO", src, dst], []))
    top_nodes.append(("Connections", [], conn_nodes))
    top_nodes.append(("Takes", [], [("Current", [""], [])]))

    buf = bytearray()
    buf += _MAGIC21 + b"\x1a\x00" + struct.pack("<I", 7400)
    for tn in top_nodes:
        _emit_node(buf, *tn)
    buf += b"\x00" * 13  # root null-record terminator
    # Standard footer padding to align to 16 bytes + 4-byte version + footer magic
    align = (16 - (len(buf) % 16)) % 16
    buf += b"\x00" * (align + 20 + 120)
    # overwrite final 20 bytes: 4-byte zero (unknown field) + magic2 (standard readers ignore trailing footer)
    buf[-16:] = _FOOTER_2
    buf[-32:-16] = _FOOTER_1

    with open(path, "wb") as fh:
        fh.write(buf)

    return mesh_count, total_tris
