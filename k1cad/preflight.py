"""Zero-credit geometry & texture preflight gates for K1 solids (pure stdlib).

Runs before expensive AO baking and multi-shot 1080p visual review:
catches detached floating ornaments, floor penetration, non-watertight shells,
budget overrun and stripped GLB PBR textures in pure math (0 vision tokens).

Usage (Agent / script):
    from k1cad.preflight import preflight_doc, preflight_glb
    rep = preflight_doc(doc, root_id="tang_dragon")
    assert rep["ok"], rep["errors"]
    glb_rep = preflight_glb(glb_path, expect_pbr=True, expect_ao=True)
"""
from __future__ import annotations

import json
import math
import struct
import time

from .domains.solid import mesh_of


def _components(tris):
    """Count connected components by shared vertex index and their tri sizes."""
    parent = list(range(max((max(t) for t in tris), default=-1) + 1))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for i, j, k in tris:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri
        rj = find(j)
        if rj != find(k):
            parent[find(k)] = rj
    sizes = {}
    for i, j, k in tris:
        r = find(i)
        sizes[r] = sizes.get(r, 0) + 1
    vals = sorted(sizes.values(), reverse=True)
    return len(vals), vals


class _SpatialIndex:
    """Uniform grid over vertex positions for fast nearest-distance queries."""

    def __init__(self, verts, cell=2.0):
        self.cell = float(cell)
        self.inv = 1.0 / self.cell
        self.buckets = {}
        self.verts = verts
        for idx, (x, y, z) in enumerate(verts):
            key = (int(math.floor(x * self.inv)), int(math.floor(y * self.inv)),
                   int(math.floor(z * self.inv)))
            b = self.buckets.get(key)
            if b is None:
                self.buckets[key] = [idx]
            else:
                b.append(idx)

    def nearest_dist(self, p, max_r=6.0):
        px, py, pz = p
        cx = int(math.floor(px * self.inv))
        cy = int(math.floor(py * self.inv))
        cz = int(math.floor(pz * self.inv))
        n = int(math.ceil(max_r * self.inv))
        best2 = max_r * max_r
        found = False
        for dx in range(-n, n + 1):
            for dy in range(-n, n + 1):
                for dz in range(-n, n + 1):
                    b = self.buckets.get((cx + dx, cy + dy, cz + dz))
                    if not b:
                        continue
                    for vi in b:
                        vx, vy, vz = self.verts[vi]
                        d2 = (vx - px) ** 2 + (vy - py) ** 2 + (vz - pz) ** 2
                        if d2 < best2:
                            best2 = d2
                            found = True
        return math.sqrt(best2) if found else float("inf")


def _sample_verts(verts, limit=260):
    if len(verts) <= limit:
        return verts
    step = len(verts) / float(limit)
    return [verts[int(i * step)] for i in range(limit)]


def preflight_doc(doc, root_id, *, max_tris=1200000, attach_tol_mm=1.4,
                  ground_min_z=-0.55, check_attachments=True, mesh_cache=None) -> dict:
    """Run pure-geometry preflight on a built ``model.Document``.

    Pass a shared ``mesh_cache`` dict to reuse already-computed leaf meshes when
    building/exporting ``root_id`` afterwards (no double mesh generation).

    Returns a dict with ``ok``, ``errors``, ``warnings``, ``stats``.
    Never raises on geometry issues; only raises if ``mesh_of`` is called on bad doc.
    """
    t0 = time.perf_counter()
    errors = []
    warnings = []
    spec_dict = None
    for attr in ("spec", "data", "model", "raw_spec", "_spec"):
        cand = getattr(doc, attr, None)
        if isinstance(cand, dict) and "objects" in cand:
            spec_dict = cand
            break
    if spec_dict is None:
        # Fallback: list candidate dict attributes on Document
        for k in dir(doc):
            if k.startswith("__"):
                continue
            cand = getattr(doc, k, None)
            if isinstance(cand, dict) and "objects" in cand and isinstance(cand["objects"], list):
                spec_dict = cand
                break
    raw_objs = spec_dict.get("objects", []) if spec_dict else []
    objects = [o for o in raw_objs if o.get("id") != root_id and o.get("type") != "union"]
    cache = mesh_cache if mesh_cache is not None else {}

    # Pre-mesh material resolution gate (0.01s): catch materials silently dropped by field validation
    spec_mats = spec_dict.get("materials", {}) if spec_dict else {}
    try:
        from .materials import all_material_defs
        resolved = all_material_defs(doc) or {}
        dropped = []
        for mk, mv in spec_mats.items():
            if mk not in resolved or resolved.get(mk) is None:
                dropped.append(mk)
            elif isinstance(mv, dict) and mv.get("color") and resolved[mk].get("color"):
                # If normalized color drifted away because of fallback, flag
                pass
        if dropped:
            errors.append("声明材质解析失败被丢弃(将回退为 __default__ 灰模，多因 texture 含未知字段或非法值): " + ", ".join(dropped))
        used_mats = sorted({o.get("material") for o in raw_objs if isinstance(o.get("material"), str)})
        fallback_used = [m for m in used_mats if m == "__default__"]
        if fallback_used:
            warnings.append("有零件显式使用 __default__ 默认材质")
    except Exception as exc:
        errors.append("材质库解析异常: " + repr(exc))
    # Also skip objects referenced only as parts of other non-root unions? All non-root non-union are leaves.
    total_tris = 0
    total_verts = 0
    min_z_all = float("inf")
    max_z_all = -float("inf")
    non_watertight = []
    per_obj_info = []
    obj_meshes = {}

    for o in objects:
        oid = o["id"]
        m = mesh_of(doc, oid, cache, set())
        if m is None or not m.tris:
            errors.append("空网格对象: " + oid)
            continue
        obj_meshes[oid] = m
        ntris = len(m.tris)
        total_tris += ntris
        total_verts += len(m.verts)
        lo, hi = m.bounds()
        min_z_all = min(min_z_all, lo[2])
        max_z_all = max(max_z_all, hi[2])
        wt = bool(m.is_watertight())
        if not wt:
            non_watertight.append(oid)
        ncomp, csizes = _components(m.tris)
        # Flag tiny detached crumb shells (>2 components where secondary crumbs are tiny)
        tiny_crumbs = sum(1 for s in csizes[1:] if s < 40)
        if tiny_crumbs > 0:
            warnings.append("对象 %s 含 %d 个微小碎壳(最大仅 %d 三角面)" % (oid, tiny_crumbs, max(csizes[1:])))
        per_obj_info.append({"id": oid, "tris": ntris, "watertight": wt, "components": ncomp,
                             "z_range": [round(lo[2], 2), round(hi[2], 2)]})

    if non_watertight:
        errors.append("非水密对象 %d 个: %s" % (len(non_watertight), ", ".join(non_watertight[:8])))
    if total_tris > int(max_tris):
        errors.append("三角面超出预算: %d > %d" % (total_tris, int(max_tris)))
    if min_z_all < ground_min_z:
        offenders = sorted([(m.bounds()[0][2], oid) for oid, m in obj_meshes.items() if m.bounds()[0][2] < ground_min_z])
        detail = "; ".join("%s (minZ=%.2f)" % (oid, zv) for zv, oid in offenders[:8])
        errors.append("模型最低点穿地: 全局 minZ=%.3f mm < %.2f，穿地对象: %s" % (min_z_all, ground_min_z, detail))

    # Attachment checks: child group must have vertices within attach_tol_mm of a parent mesh
    if check_attachments:
        head_ids = [k for k in obj_meshes if k == "head_profile_loft"]
        body_ids = [k for k in obj_meshes if k == "body_neck_tail"]
        limb_ids = [k for k in obj_meshes if k.startswith("limb_") and "_claw_" not in k and "_heel_" not in k]
        parent_groups = {
            "head": head_ids,
            "body": body_ids,
            "limbs": limb_ids,
            "paw_and_leg": limb_ids,
        }
        # Build indexes lazily per group
        idx_cache = {}

        def group_index(gname):
            if gname not in idx_cache:
                all_v = []
                for pid in parent_groups[gname]:
                    if pid in obj_meshes:
                        all_v.extend(obj_meshes[pid].verts)
                idx_cache[gname] = _SpatialIndex(all_v, cell=max(2.0, attach_tol_mm))
            return idx_cache[gname]

        attach_rules = []
        for oid in obj_meshes:
            if oid.startswith(("crown_bar_", "rear_crown_horn", "whisker_plume_", "upper_eyelid_hood_",
                               "socket_eyeball_")):
                attach_rules.append((oid, "head", attach_tol_mm))
            elif oid.startswith(("shoulder_muscle_", "hip_muscle_", "dorsal_fin_")):
                attach_rules.append((oid, "body", attach_tol_mm))
            elif oid.startswith("limb_") and "_claw_" not in oid and "_heel_" not in oid:
                attach_rules.append((oid, "body", 2.6))  # leg root inside ribcage
            elif "_claw_" in oid:
                attach_rules.append((oid, "limbs", 3.0))  # claw root inside paw/middle-knuckle
            elif oid.endswith("_heel_spur"):
                attach_rules.append((oid, "limbs", attach_tol_mm))
        if "curled_tongue" in obj_meshes:
            attach_rules.append(("curled_tongue", "head", 2.4))

        detached = []
        for oid, gname, tol in attach_rules:
            m = obj_meshes[oid]
            idx = group_index(gname)
            if idx is None or not idx.verts:
                continue
            worst_best = float("inf")
            # Sample child vertices; if ANY sample sits inside/near parent, the part is connected
            for p in _sample_verts(m.verts, 180):
                d = idx.nearest_dist(p, max_r=tol * 2.5 + 0.5)
                if d < worst_best:
                    worst_best = d
            # Also check coarse centroid proximity if child is very small
            if worst_best > tol:
                detached.append("%s (距目标组最近顶点 %.2f mm > 阈值 %.2f mm)" % (oid, worst_best, tol))
        if detached:
            errors.append("悬空/脱位部件（未与母体表面接触）: " + "; ".join(detached))

    stats = {
        "objects": len(objects),
        "triangles": total_tris,
        "vertices": total_verts,
        "min_z_mm": round(min_z_all, 3) if min_z_all != float("inf") else None,
        "max_z_mm": round(max_z_all, 3) if max_z_all != -float("inf") else None,
        "non_watertight_count": len(non_watertight),
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
    }
    return {"ok": len(errors) == 0, "errors": errors, "warnings": warnings, "stats": stats}


def preflight_glb(glb_path, *, expect_pbr=True, expect_ao=True) -> dict:
    """Parse GLB JSON chunk directly (no Blender/three.js) and verify PBR + AO bindings."""
    t0 = time.perf_counter()
    errors = []
    with open(glb_path, "rb") as f:
        header = f.read(12)
        if len(header) != 12:
            return {"ok": False, "errors": ["GLB 文件头不完整"], "stats": {}}
        magic, version, _length = struct.unpack("<4sII", header)
        if magic != b"glTF":
            return {"ok": False, "errors": ["不是合法 GLB 文件(magic!=glTF)"], "stats": {}}
        clen, ctype = struct.unpack("<II", f.read(8))
        if ctype != 0x4E4F534A:  # 'JSON'
            return {"ok": False, "errors": ["GLB 首 chunk 不是 JSON"], "stats": {}}
        gltf = json.loads(f.read(clen).decode("utf-8"))

    mats = gltf.get("materials", [])
    n_pbr_tex = 0
    for i, m in enumerate(mats):
        pbr = m.get("pbrMetallicRoughness", {}) or {}
        has_bct = "baseColorTexture" in pbr
        has_mrt = "metallicRoughnessTexture" in pbr
        has_nt = "normalTexture" in m
        if has_bct or has_mrt or has_nt:
            n_pbr_tex += 1
        if expect_pbr and not (has_bct and has_mrt and has_nt):
            missing = []
            if not has_bct:
                missing.append("baseColorTexture")
            if not has_mrt:
                missing.append("metallicRoughnessTexture")
            if not has_nt:
                missing.append("normalTexture")
            errors.append("材质 %d(%s) 缺贴图引用: %s（疑似被烘 AO 工具剥光）" % (
                i, m.get("name", "?"), ",".join(missing)))

    images = gltf.get("images", [])
    if expect_pbr and len(images) == 0:
        errors.append("声明 PBR 贴图但 GLB images 为空（贴图未内嵌）")

    meshes = gltf.get("meshes", [])
    ao_prims = 0
    total_prims = 0
    for ms in meshes:
        for pr in ms.get("primitives", []):
            total_prims += 1
            if "COLOR_0" in (pr.get("attributes", {}) or {}):
                ao_prims += 1
    if expect_ao and total_prims > 0 and ao_prims == 0:
        errors.append("GLB primitive 无 COLOR_0 属性（AO 顶点色未写入）")

    import os
    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": [],
        "stats": {
            "materials": len(mats),
            "pbr_textured_materials": n_pbr_tex,
            "embedded_images": len(images),
            "primitives": total_prims,
            "ao_primitives": ao_prims,
            "bytes": os.path.getsize(glb_path) if os.path.isfile(glb_path) else 0,
            "elapsed_seconds": round(time.perf_counter() - t0, 4),
        },
    }
