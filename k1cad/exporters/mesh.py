"""Mesh exporters: binary STL and Wavefront OBJ (with optional MTL materials).

Binary STL is the lingua franca of slicers, CNC tools and every CAD package
that accepts a mesh. It is 50 bytes per triangle and needs no external library.
OBJ now uses crease-angle smooth vertex normals so curved surfaces render smooth
while sharp mechanical edges stay crisp.
"""

from __future__ import annotations

import os
import struct

from ..geom import v_cross, v_normalize, v_sub


def _facet_normal(mesh, tri):
    a, b, c = mesh.verts[tri[0]], mesh.verts[tri[1]], mesh.verts[tri[2]]
    return v_normalize(v_cross(v_sub(b, a), v_sub(c, a)))


def _mtl_name(key):
    text = str(key).replace("inline:", "m_")
    return "".join(ch if (ch.isalnum() or ch in "._-") else "_" for ch in text)[:48] or "mat_default"


def _write_material_maps(out_dir, stem, material_defs, keys):
    """Synthesize PBR PNG maps for materials and return {key: {'baseColor': fn, 'normal': fn, 'orm': fn}}."""
    from ..materials import render_pbr_maps
    tex_map = {}
    for k in keys:
        mdef = material_defs.get(k) or material_defs.get("__default__") or {}
        has_tex = bool(mdef.get("texture") or mdef.get("albedo_image") or mdef.get("normal_image") or mdef.get("orm_image"))
        entry = {}
        if has_tex:
            try:
                alb, nrm, orm = render_pbr_maps(mdef, mdef.get("color", "#B8B8B8"))
            except Exception:
                alb, nrm, orm = None, None, None
            base_m = _mtl_name(k)
            if alb:
                fn = "%s_%s_baseColor.png" % (stem, base_m)
                with open(os.path.join(out_dir, fn), "wb") as fh:
                    fh.write(alb)
                entry["baseColor"] = fn
            if nrm:
                fn = "%s_%s_normal.png" % (stem, base_m)
                with open(os.path.join(out_dir, fn), "wb") as fh:
                    fh.write(nrm)
                entry["normal"] = fn
            if orm:
                fn = "%s_%s_orm.png" % (stem, base_m)
                with open(os.path.join(out_dir, fn), "wb") as fh:
                    fh.write(orm)
                entry["orm"] = fn
        tex_map[k] = entry
    return tex_map


def write_mtl(path, material_defs, keys, tex_map=None):
    """Write a Wavefront .mtl companion (supports baseColor, normal, roughness, metallic maps)."""
    from ..materials import parse_hex_color
    tex_map = tex_map or {}
    lines = ["# K1CAD material library"]
    for k in keys:
        mdef = material_defs.get(k) or material_defs.get("__default__") or {}
        r, g, b = parse_hex_color(mdef.get("color", "#B8B8B8"))
        rough = float(mdef.get("roughness", 0.65))
        metal = float(mdef.get("metallic", 0.05))
        opacity = float(mdef.get("opacity", 1.0))
        ns = max(2.0, (1.0 - rough) ** 2 * 1000.0)
        ks = 0.35 + 0.55 * metal
        lines.append("newmtl %s" % _mtl_name(k))
        t = tex_map.get(k) or {}
        # When a baseColor texture is present, keep diffuse white so texture is not tinted dark
        if t.get("baseColor"):
            lines.append("Kd 1.0000 1.0000 1.0000")
        else:
            lines.append("Kd %.4f %.4f %.4f" % (r, g, b))
        lines.append("Ka %.4f %.4f %.4f" % (r * 0.2, g * 0.2, b * 0.2))
        lines.append("Ks %.4f %.4f %.4f" % (ks, ks, ks))
        lines.append("Ns %.2f" % ns)
        lines.append("d %.4f" % opacity)
        lines.append("illum 2")
        if t.get("baseColor"):
            lines.append("map_Kd %s" % t["baseColor"])
        if t.get("normal"):
            lines.append("map_Bump -bm 1.0 %s" % t["normal"])
            lines.append("norm %s" % t["normal"])
        if t.get("orm"):
            # ORM packs roughness in G and metallic in B; standard MTL keys map_Pr (roughness) & map_Pm (metallic)
            lines.append("map_Pr %s" % t["orm"])
            lines.append("map_Pm %s" % t["orm"])
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


def write_stl_binary(path, mesh, name="k1cad"):
    """Write a binary STL. Returns the number of triangles written."""
    with open(path, "wb") as fh:
        header = (name.encode("ascii", "replace") + b"" + b" " * 80)[:80]
        fh.write(header)
        fh.write(struct.pack("<I", len(mesh.tris)))
        for tri in mesh.tris:
            n = _facet_normal(mesh, tri)
            fh.write(struct.pack("<3f", n[0], n[1], n[2]))
            for idx in tri:
                v = mesh.verts[idx]
                fh.write(struct.pack("<3f", v[0], v[1], v[2]))
            fh.write(struct.pack("<H", 0))
    return len(mesh.tris)


def write_obj(path, mesh, name="k1cad", material_defs=None, smooth_angle=42.0, export_textures=True):
    """Write a Wavefront OBJ with crease normals and (when materials given) UVs + PBR textures.

    Preserves original K1 coordinates (mm, Z-up). UVs are projected in Y-up space identically to
    the GLB exporter, with V flipped for standard OBJ image-space convention (v=1 at image row 0).
    Returns (vertex_count, face_count).
    """
    from ..materials import build_shading_vertices, cylindrical_full_face_uvs, cylindrical_face_uvs, face_uvs
    positions, normals, corner_map = build_shading_vertices(
        mesh.verts, mesh.tris, angle_deg=smooth_angle)
    lines = ["# K1CAD export", "o " + name]
    mtl_path = None
    out_dir = os.path.dirname(os.path.abspath(path))
    stem = os.path.splitext(os.path.basename(path))[0]
    fms = mesh.face_materials

    # Y-up metre coordinates used ONLY for UV computation so UVs match GLB orientation
    verts_yup = [(v[0] * 0.001, v[2] * 0.001, -v[1] * 0.001) for v in mesh.verts]
    xs = [p[0] for p in verts_yup]
    ys = [p[1] for p in verts_yup]
    zs = [p[2] for p in verts_yup]
    bmin = (min(xs), min(ys), min(zs)) if xs else (0.0, 0.0, 0.0)
    bspan = (max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)) if xs else (1.0, 1.0, 1.0)

    has_mat = bool(material_defs and fms is not None and any(k is not None for k in fms))
    face_uv_list = [None] * len(mesh.tris)
    all_uvs = []

    if has_mat:
        mtl_path = os.path.splitext(path)[0] + ".mtl"
        lines.append("mtllib " + os.path.basename(mtl_path))
        real_keys = []
        for rk in sorted({k for k in fms if k is not None}, key=str) + [None]:
            mk = rk if rk is not None and rk in material_defs else "__default__"
            if mk not in real_keys:
                real_keys.append(mk)
        tex_map = {}
        if export_textures:
            tex_map = _write_material_maps(out_dir, stem, material_defs, real_keys)
        write_mtl(mtl_path, material_defs, real_keys, tex_map=tex_map)

        for fi, tri in enumerate(mesh.tris):
            rk = fms[fi] if fms is not None else None
            mk = rk if rk is not None and rk in material_defs else "__default__"
            mdef = material_defs.get(mk) or {}
            tex_def = mdef.get("texture") or {}
            uv_scale = float(tex_def.get("uv_scale", 1.0)) if tex_def else 1.0
            uv_mapping = tex_def.get("mapping") or "cylindrical"
            pa, pb, pc = verts_yup[tri[0]], verts_yup[tri[1]], verts_yup[tri[2]]
            ux, uy, uz = pb[0]-pa[0], pb[1]-pa[1], pb[2]-pa[2]
            vx, vy, vz = pc[0]-pa[0], pc[1]-pa[1], pc[2]-pa[2]
            fn = v_normalize((uy*vz - uz*vy, uz*vx - ux*vz, ux*vy - uy*vx))
            if uv_mapping == "cyl_full":
                uvs = cylindrical_full_face_uvs(verts_yup, tri, uv_scale, bmin, bspan)
            elif uv_mapping == "cylindrical":
                uvs = cylindrical_face_uvs(verts_yup, tri, fn, uv_scale, bmin, bspan)
            else:
                uvs = face_uvs(verts_yup, tri, fn, uv_scale, bmin, bspan)
            # OBJ standard: v=1 samples image top row (row 0 of PNG); K1 PNG row 0 is v_gltf=0
            face_uv_list[fi] = [(round(u, 6), round(1.0 - v, 6)) for (u, v) in uvs]
            all_uvs.extend(face_uv_list[fi])

    for v in positions:
        lines.append("v %.6f %.6f %.6f" % (v[0], v[1], v[2]))
    uv_offset = 0
    if has_mat:
        for (u, vv) in all_uvs:
            lines.append("vt %.6f %.6f" % (u, vv))
    for n in normals:
        lines.append("vn %.6f %.6f %.6f" % (n[0], n[1], n[2]))

    last_mtl = object()
    for fi, cmi in enumerate(corner_map):
        if mtl_path is not None:
            rk = fms[fi] if fms is not None else None
            mk = rk if rk is not None and rk in material_defs else "__default__"
            mname = _mtl_name(mk)
            if mname != last_mtl:
                lines.append("usemtl " + mname)
                last_mtl = mname
        a, b, c = cmi[0] + 1, cmi[1] + 1, cmi[2] + 1
        if has_mat:
            base_vt = fi * 3 + 1  # 3 unique UVs emitted per triangle in order
            lines.append("f %d/%d/%d %d/%d/%d %d/%d/%d" % (
                a, base_vt, a, b, base_vt + 1, b, c, base_vt + 2, c))
        else:
            lines.append("f %d//%d %d//%d %d//%d" % (a, a, b, b, c, c))
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    return len(positions), len(mesh.tris)
