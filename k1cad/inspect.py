"""Print-readiness inspection for solids.

Answers the questions an agent should ask before handing a part to a printer or
a machinist: is it closed, how thick is the wall really, is any feature smaller
than the process can hold, and how much of it hangs in the air.
"""

from __future__ import annotations

import math
import os

from . import interference
from .build_util import register_file, safe_name
from .domains import solid
from .exporters.tables import write_json

OVERHANG_ANGLE = 45.0
MIN_WALL_MM = 1.2
MIN_FEATURE_MM = 0.4
OVERHANG_RATIO = 0.35


def _normal_and_area(mesh, tri):
    a, b, c = mesh.verts[tri[0]], mesh.verts[tri[1]], mesh.verts[tri[2]]
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    nx = uy * vz - uz * vy
    ny = uz * vx - ux * vz
    nz = ux * vy - uy * vx
    ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
    return (nx / ln, ny / ln, nz / ln), ln / 2.0


def analyse(mesh):
    volume = mesh.signed_volume()
    area = mesh.surface_area()
    lo, hi = mesh.bounds()
    zmin = lo[2]
    cos_limit = math.cos(math.radians(90.0 - OVERHANG_ANGLE))

    overhang_area = 0.0
    min_edge = float("inf")
    min_height = float("inf")
    for tri in mesh.tris:
        n, tri_area = _normal_and_area(mesh, tri)
        if n[2] < -cos_limit:
            zs = (mesh.verts[tri[0]][2], mesh.verts[tri[1]][2], mesh.verts[tri[2]][2])
            if max(zs) - zmin > 1e-6:
                overhang_area += tri_area
        pts = [mesh.verts[i] for i in tri]
        edges = []
        for i in range(3):
            p, q = pts[i], pts[(i + 1) % 3]
            d = math.sqrt((p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2 + (p[2] - q[2]) ** 2)
            edges.append(d)
            if 1e-9 < d < min_edge:
                min_edge = d
        longest = max(edges) or 1.0
        height = 2.0 * tri_area / longest
        if 1e-9 < height < min_height:
            min_height = height

    thickness = (2.0 * volume / area) if area > 1e-9 else 0.0
    ratio = (overhang_area / area) if area > 1e-9 else 0.0
    return {
        "vertices": len(mesh.verts),
        "triangles": len(mesh.tris),
        "volume": round(volume, 3),
        "surface_area": round(area, 3),
        "watertight": mesh.is_watertight(),
        "boundary_edges": len(mesh.boundary_edges()),
        "bbox": {"min": [round(v, 3) for v in lo], "max": [round(v, 3) for v in hi]},
        "equivalent_thickness": round(thickness, 3),
        "min_edge": round(min_edge if min_edge != float("inf") else 0.0, 4),
        "min_triangle_height": round(min_height if min_height != float("inf") else 0.0, 4),
        "overhang": {
            "angle_deg": OVERHANG_ANGLE,
            "area": round(overhang_area, 3),
            "ratio": round(ratio, 4),
        },
    }


def build(doc, out_dir, part=None, formats=("json",)):
    rep = doc.report
    if doc.kind != "solid":
        rep.error("INSPECT.NOT_SOLID", "inspect works on solid documents only",
                  hint="kind is %r" % (doc.kind,))
        return rep
    solid.validate(doc)
    if not rep.ok:
        return rep

    roots = doc.roots()
    oid = part or (roots[0]["id"] if roots else None)
    if oid is None:
        rep.error("SOLID.EMPTY_MESH", "document has no root object")
        return rep
    mesh = solid.mesh_of(doc, oid, {}, set())
    if mesh is None or not mesh.tris:
        rep.error("SOLID.EMPTY_MESH", "%s produced no mesh" % oid, obj=oid)
        return rep
    mesh.compact()

    data = analyse(mesh)
    if part is None and len(roots) > 1:
        meshes = {}
        cache = {oid: mesh}
        for root in roots:
            rid = root["id"]
            other = mesh if rid == oid else solid.mesh_of(doc, rid, cache, set())
            if other is None or not other.tris:
                continue
            meshes[rid] = other
        ids = list(meshes)
        pairs = []
        box_only = []
        skipped = False
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                ida, idb = ids[i], ids[j]
                ma, mb = meshes[ida], meshes[idb]
                loa, hia = ma.bounds()
                lob, hib = mb.bounds()
                lo = [max(loa[k], lob[k]) for k in range(3)]
                hi = [min(hia[k], hib[k]) for k in range(3)]
                if not all(hi[k] - lo[k] > 1e-6 for k in range(3)):
                    continue
                hit = interference.meshes_intersect(ma, mb)
                entry = {"a": ida, "b": idb,
                         "bbox": {"min": [round(v, 3) for v in lo],
                                  "max": [round(v, 3) for v in hi]},
                         "bbox_overlap_volume": round(
                             (hi[0] - lo[0]) * (hi[1] - lo[1]) * (hi[2] - lo[2]), 3)}
                if hit["skipped"]:
                    skipped = True
                    entry["method"] = "bbox"
                    entry["note"] = "triangle budget exceeded, box answer only"
                    pairs.append(entry)
                elif hit["intersect"]:
                    entry["method"] = "mesh"
                    entry["triangles_checked"] = hit["checked"]
                    pairs.append(entry)
                else:
                    box_only.append({"a": ida, "b": idb,
                                     "bbox_overlap_volume": entry["bbox_overlap_volume"]})
        data["interference"] = {
            "method": "mixed" if skipped else "mesh",
            "pairs": pairs,
            "bbox_overlap_without_contact": box_only,
            "budget_exceeded": skipped,
        }
        if pairs:
            rep.warn("INSPECT.INTERFERENCE",
                     "%d part pair(s) intersect (%s)" % (
                         len(pairs), "triangle-level where the budget allowed"
                         if skipped else "triangle-level"),
                     data={"pairs": pairs})
    data["name"] = doc.name
    data["part"] = oid
    data["units"] = doc.units

    if data["equivalent_thickness"] and data["equivalent_thickness"] < MIN_WALL_MM:
        rep.warn("INSPECT.THIN_WALL",
                 "%s equivalent thickness is %.2f mm, below %.1f mm" % (
                     oid, data["equivalent_thickness"], MIN_WALL_MM),
                 obj=oid, data={"equivalent_thickness": data["equivalent_thickness"]})
    if 0 < data["min_edge"] < MIN_FEATURE_MM:
        rep.warn("INSPECT.SMALL_FEATURE",
                 "%s has an edge of %.3f mm, below %.1f mm" % (
                     oid, data["min_edge"], MIN_FEATURE_MM),
                 obj=oid, data={"min_edge": data["min_edge"]})
    if data["overhang"]["ratio"] > OVERHANG_RATIO:
        rep.warn("INSPECT.OVERHANG",
                 "%s has %.0f%% overhang area beyond %.0f deg" % (
                     oid, data["overhang"]["ratio"] * 100.0, OVERHANG_ANGLE),
                 obj=oid, data=data["overhang"])

    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, safe_name(doc.name) + "_inspect.json")
    write_json(path, data)
    register_file(rep, path, out_dir, "json")

    rep.stats.update({"kind": "inspect", "name": doc.name, "part": oid, "report": data})
    return rep
