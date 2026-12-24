"""solid domain: parametric 3D parts.

Object graph, not a modifier stack. Primitives are declared with named
parameters, optional transforms wrap a referenced object, and unions fuse
parts. The result is a watertight triangle mesh exported as STL/OBJ.
"""

from __future__ import annotations

import math
import os

from .. import geom
from ..exporters.mesh import write_obj, write_stl_binary
from ..build_util import register_file, safe_name

_ARRAYABLE = {"box", "cylinder", "extrude", "revolve", "sphere", "torus", "prism", "cone",
              "transform", "union"}
_SHAPES = _ARRAYABLE | {"pattern", "boolean", "round"}

TARGET_TYPES = {
    "transform": _SHAPES,
    "union": _SHAPES,          # a pattern is a valid part to fuse
    "pattern": _ARRAYABLE,     # arrays of arrays is never intentional
    "boolean": _SHAPES,        # a boolean result can be cut again
    "round": _SHAPES,          # a chamfered part is still a part
}


def _num(report, obj, key, oid, required=True, positive=False, minimum=None):
    val = obj.get(key)
    if val is None:
        if required:
            report.error("OBJ.FIELD_MISSING", "%s needs a %s field" % (oid, key),
                         obj=oid, field=key)
        return None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        report.error("OBJ.FIELD_TYPE", "%s.%s must be a number" % (oid, key),
                     obj=oid, field=key)
        return None
    val = float(val)
    if val != val or val in (float("inf"), float("-inf")):
        report.error("OBJ.FIELD_RANGE", "%s.%s must be a finite number" % (oid, key),
                     obj=oid, field=key, data={"value": str(val)})
        return None
    if positive and val <= 0:
        report.error("OBJ.FIELD_RANGE", "%s.%s must be greater than 0" % (oid, key),
                     obj=oid, field=key, data={"value": val})
        return None
    if minimum is not None and val < minimum:
        report.error("OBJ.FIELD_RANGE", "%s.%s must be >= %s" % (oid, key, minimum),
                     obj=oid, field=key, data={"value": val})
        return None
    return val


def _vec(report, obj, key, oid, count=None, positive=False):
    val = obj.get(key)
    if val is None:
        report.error("OBJ.FIELD_MISSING", "%s needs a %s field" % (oid, key),
                     obj=oid, field=key)
        return None
    if not isinstance(val, (list, tuple)):
        report.error("OBJ.FIELD_TYPE", "%s.%s must be a list of numbers" % (oid, key),
                     obj=oid, field=key)
        return None
    if count is not None and len(val) != count:
        report.error("OBJ.FIELD_TYPE",
                     "%s.%s needs exactly %i numbers, got %i" % (oid, key, count, len(val)),
                     obj=oid, field=key)
        return None
    out = []
    for item in val:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            report.error("OBJ.FIELD_TYPE", "%s.%s must contain only numbers" % (oid, key),
                         obj=oid, field=key)
            return None
        value = float(item)
        if value != value or value in (float("inf"), float("-inf")):
            report.error("OBJ.FIELD_RANGE", "%s.%s must contain finite numbers" % (oid, key),
                         obj=oid, field=key)
            return None
        out.append(value)
    if positive and any(v <= 0 for v in out):
        report.error("OBJ.FIELD_RANGE", "%s.%s must contain positive numbers" % (oid, key),
                     obj=oid, field=key)
        return None
    return out


def _profile(report, obj, oid):
    prof = obj.get("profile")
    if not isinstance(prof, dict):
        report.error("OBJ.FIELD_TYPE", "%s.profile must be an object with outer and holes" % oid,
                     obj=oid, field="profile")
        return None
    outer = prof.get("outer")
    if not isinstance(outer, list) or len(outer) < 3:
        report.error("SOLID.PROFILE_TOO_SHORT",
                     "%s.profile.outer needs at least 3 points" % oid, obj=oid, field="outer")
        return None
    pts = []
    for i, pt in enumerate(outer):
        if not isinstance(pt, (list, tuple)) or len(pt) != 2:
            report.error("OBJ.FIELD_TYPE",
                         "%s.profile.outer[%i] must be [x, y]" % (oid, i),
                         obj=oid, field="outer")
            return None
        pts.append([float(pt[0]), float(pt[1])])
    holes = []
    for j, hole in enumerate(prof.get("holes") or []):
        if not isinstance(hole, list) or len(hole) < 3:
            report.error("SOLID.PROFILE_TOO_SHORT",
                         "%s.profile.holes[%i] needs at least 3 points" % (oid, j),
                         obj=oid, field="holes")
            return None
        holes.append([[float(p[0]), float(p[1])] for p in hole])
    if abs(geom.signed_area(pts)) <= geom.EPS:
        report.error("SOLID.PROFILE_DEGENERATE", "%s.profile.outer has zero area" % oid,
                     obj=oid, field="profile")
        return None
    return pts, holes


def validate(doc):
    rep = doc.report
    doc.check_refs(TARGET_TYPES)
    try:
        doc.topo_order()
    except ValueError as exc:
        rep.error("OBJ.CYCLE", str(exc), hint="references must form a DAG")
    for obj in doc.objects:
        oid = obj.get("id")
        t = obj.get("type")
        if t == "box":
            _vec(rep, obj, "size", oid, count=3, positive=True)
        elif t == "cylinder":
            r = _num(rep, obj, "radius", oid, positive=True)
            h = _num(rep, obj, "height", oid, positive=True)
            ir = _num(rep, obj, "inner_radius", oid, required=False, minimum=0.0)
            seg = _num(rep, obj, "segments", oid, required=False, minimum=3.0)
            if r is not None and ir is not None and ir >= r:
                rep.error("OBJ.FIELD_RANGE",
                          "%s.inner_radius must be smaller than radius" % oid,
                          obj=oid, field="inner_radius")
            if seg is not None and int(seg) != seg:
                rep.warn("OBJ.FIELD_RANGE", "%s.segments should be an integer" % oid,
                         obj=oid, field="segments")
        elif t == "extrude":
            prof = _profile(rep, obj, oid)
            h = _num(rep, obj, "height", oid)
            if h is not None and abs(h) <= geom.EPS:
                rep.error("OBJ.FIELD_RANGE", "%s.height must not be zero" % oid,
                          obj=oid, field="height")
            if prof is not None and h is not None:
                for k, hole in enumerate(prof[1]):
                    if geom.signed_area(hole) <= geom.EPS:
                        rep.warn("SOLID.PROFILE_DEGENERATE",
                                 "%s.profile.holes[%i] has zero area and will be skipped" % (oid, k),
                                 obj=oid, field="holes")
        elif t == "revolve":
            prof = obj.get("profile")
            if not isinstance(prof, list) or len(prof) < 2:
                rep.error("SOLID.PROFILE_TOO_SHORT",
                          "%s.profile needs at least 2 [r, z] points" % oid,
                          obj=oid, field="profile")
            else:
                for i, pt in enumerate(prof):
                    if not isinstance(pt, (list, tuple)) or len(pt) != 2:
                        rep.error("OBJ.FIELD_TYPE",
                                  "%s.profile[%i] must be [r, z]" % (oid, i),
                                  obj=oid, field="profile")
                        break
                    if float(pt[0]) < 0:
                        rep.error("OBJ.FIELD_RANGE",
                                  "%s.profile[%i] has negative radius" % (oid, i),
                                  obj=oid, field="profile")
                        break
        elif t == "transform":
            if "translate" in obj:
                _vec(rep, obj, "translate", oid, count=3)
            if "rotate" in obj:
                _vec(rep, obj, "rotate", oid, count=3)
            if "scale" in obj:
                _vec(rep, obj, "scale", oid, count=3)
            if "mirror" in obj and obj.get("mirror") not in ("x", "y", "z"):
                rep.error("OBJ.FIELD_RANGE", "%s.mirror must be x, y or z" % oid,
                          obj=oid, field="mirror")
        elif t == "union":
            parts = obj.get("parts")
            if not isinstance(parts, list) or not parts:
                rep.error("OBJ.FIELD_TYPE", "%s.parts must be a non-empty list" % oid,
                          obj=oid, field="parts")
        elif t == "pattern":
            mode = obj.get("mode")
            if mode not in ("linear", "circular"):
                rep.error("OBJ.PATTERN_INVALID",
                          "%s.mode must be linear or circular" % oid,
                          obj=oid, field="mode", hint="linear uses axis + step, circular uses center")
            count = _num(rep, obj, "count", oid, minimum=1.0)
            if count is not None and int(count) != count:
                rep.error("OBJ.PATTERN_INVALID", "%s.count must be an integer" % oid,
                          obj=oid, field="count")
            if mode == "linear":
                axis = obj.get("axis", "x")
                if axis not in ("x", "y", "z"):
                    rep.error("OBJ.PATTERN_INVALID", "%s.axis must be x, y or z" % oid,
                              obj=oid, field="axis")
                step = _num(rep, obj, "step", oid, required=False)
                if step == 0:
                    rep.warn("OBJ.PATTERN_INVALID",
                             "%s.step is 0, the copies sit on top of each other" % oid,
                             obj=oid, field="step")
            elif mode == "circular":
                center = _vec(rep, obj, "center", oid, count=None)
                if center is not None and len(center) not in (2, 3):
                    rep.error("OBJ.PATTERN_INVALID",
                              "%s.center must be [x, y] or [x, y, z]" % oid,
                              obj=oid, field="center")
        elif t == "sphere":
            _num(rep, obj, "radius", oid, positive=True)
            _num(rep, obj, "segments", oid, required=False, minimum=3.0)
            _num(rep, obj, "rings", oid, required=False, minimum=2.0)
        elif t == "torus":
            big = _num(rep, obj, "radius", oid, positive=True)
            small = _num(rep, obj, "tube", oid, positive=True)
            if big is not None and small is not None and small >= big:
                rep.error("OBJ.FIELD_RANGE",
                          "%s.tube must be smaller than radius" % oid,
                          obj=oid, field="tube")
        elif t == "prism":
            sides = _num(rep, obj, "sides", oid, minimum=3.0)
            if sides is not None and int(sides) != sides:
                rep.error("OBJ.FIELD_RANGE", "%s.sides must be an integer" % oid,
                          obj=oid, field="sides")
            _num(rep, obj, "radius", oid, positive=True)
            _num(rep, obj, "height", oid, positive=True)
        elif t == "cone":
            _num(rep, obj, "radius", oid, positive=True)
            _num(rep, obj, "radius_top", oid, required=False, minimum=0.0)
            _num(rep, obj, "height", oid, positive=True)
    return rep


def mesh_of(doc, oid, cache=None, stack=None):
    """Build the mesh for one object, resolving references depth first."""
    rep = doc.report
    cache = {} if cache is None else cache
    stack = set() if stack is None else stack
    if oid in cache:
        return cache[oid]
    if oid in stack:
        rep.error("OBJ.CYCLE", "reference cycle reached at %s" % oid, obj=oid)
        return None
    obj = doc.get(oid)
    if obj is None:
        return None

    stack = set(stack)
    stack.add(oid)
    s = doc.scale()
    t = obj.get("type")
    mesh = None
    try:
        if t == "box":
            size = _vec(rep, obj, "size", oid, count=3) or [1.0, 1.0, 1.0]
            mesh = geom.box(size[0] * s, size[1] * s, size[2] * s,
                            center=bool(obj.get("center", True)))
        elif t == "cylinder":
            mesh = geom.cylinder(
                float(obj.get("radius", 1.0)) * s,
                float(obj.get("height", 1.0)) * s,
                int(obj.get("segments", 64)),
                float(obj.get("inner_radius", 0.0) or 0.0) * s,
                float(obj.get("z0", 0.0) or 0.0) * s,
            )
        elif t == "extrude":
            prof = _profile(rep, obj, oid)
            if prof is None:
                return None
            outer = [[x * s, y * s] for (x, y) in prof[0]]
            holes = [[[x * s, y * s] for (x, y) in h] for h in prof[1]]
            mesh, complete = geom.extrude(outer, holes,
                                          float(obj.get("height", 1.0)) * s,
                                          float(obj.get("z0", 0.0) or 0.0) * s)
            if not complete:
                rep.warn("SOLID.TRIANGULATE_FAILED",
                         "%s: triangulation stopped early, part is not a clean solid" % oid,
                         obj=oid)
        elif t == "revolve":
            prof = [[float(p[0]) * s, float(p[1]) * s] for p in (obj.get("profile") or [])]
            try:
                mesh = geom.revolve(prof, int(obj.get("segments", 64)),
                                    bool(obj.get("cap", True)))
            except (ValueError, ZeroDivisionError, IndexError) as exc:
                rep.error("SOLID.GEOMETRY_FAILED",
                          "%s: revolve failed (%s)" % (oid, exc), obj=oid,
                          hint="profile needs two or more points, radii >= 0, and a sweep")
                return None
        elif t == "transform":
            base = mesh_of(doc, obj.get("target"), cache, stack)
            if base is None:
                return None
            mesh = geom.Mesh(list(base.verts), list(base.tris))
            m = geom.mat_compose(
                translate=[float(v) * s for v in obj.get("translate", [0.0, 0.0, 0.0])],
                rotate=obj.get("rotate"),
                mirror=obj.get("mirror"),
                scale=obj.get("scale"),
            )
            mesh.transform(m)
        elif t == "round":
            base = mesh_of(doc, obj.get("target"), cache, stack)
            if base is None:
                return None
            from ..rounding import chamfer
            try:
                mesh, info = chamfer(base, obj.get("distance"),
                                     obj.get("mode", "chamfer"))
            except ValueError as exc:
                rep.error("ROUND.INVALID", "%s: %s" % (oid, exc), obj=oid,
                          hint="mode is chamfer; distance must be positive")
                return None
            if info["concave"]:
                rep.warn("ROUND.EDGE_NOT_CONVEX",
                         "%s skipped %i concave edge(s)" % (oid, info["concave"]),
                         obj=oid)
            for item in info["skipped"]:
                code = ("ROUND.EDGE_TOO_SHORT"
                        if item.get("reason") == "EDGE_TOO_SHORT" else "ROUND.DEGENERATE")
                rep.warn(code, "%s edge %s skipped: %s"
                         % (oid, item.get("edge"), item.get("reason")), obj=oid)
        elif t == "boolean":
            from .. import csg
            operands = []
            for part in obj.get("parts") or []:
                sub = mesh_of(doc, part, cache, stack)
                if sub is None:
                    return None
                operands.append(sub)
            try:
                mesh = csg.boolean(operands, obj.get("op", "union"))
            except ValueError as exc:
                rep.error("SOLID.BOOLEAN_FAILED", "%s: %s" % (oid, exc), obj=oid,
                          hint="op is union, subtract or intersect; parts must be solids")
                return None
        elif t == "union":
            mesh = geom.Mesh()
            for part in obj.get("parts") or []:
                sub = mesh_of(doc, part, cache, stack)
                if sub is None:
                    return None
                mesh.add(sub)
        elif t == "pattern":
            base = mesh_of(doc, obj.get("target"), cache, stack)
            if base is None:
                return None
            mesh = geom.Mesh()
            count = max(1, int(obj.get("count", 1) or 1))
            mode = obj.get("mode", "linear")
            if mode == "linear":
                axis = obj.get("axis", "x")
                step = float(obj.get("step", 0.0) or 0.0) * s
                for i in range(count):
                    if axis == "y":
                        m = geom.mat_translate(0.0, step * i, 0.0)
                    elif axis == "z":
                        m = geom.mat_translate(0.0, 0.0, step * i)
                    else:
                        m = geom.mat_translate(step * i, 0.0, 0.0)
                    copy = geom.Mesh(list(base.verts), list(base.tris))
                    copy.transform(m)
                    mesh.add(copy)
            else:
                center = obj.get("center") or [0.0, 0.0]
                cx = float(center[0]) * s
                cy = float(center[1]) * s
                cz = (float(center[2]) if len(center) > 2 else 0.0) * s
                start = float(obj.get("start", 0.0) or 0.0)
                sweep = float(obj.get("sweep", 360.0) or 360.0)
                closed = bool(obj.get("closed", True))
                step_ang = (sweep / count) if closed else (sweep / max(count - 1, 1))
                for i in range(count):
                    m = geom.mat_mul(
                        geom.mat_translate(cx, cy, cz),
                        geom.mat_mul(geom.mat_rotate(0.0, 0.0, start + step_ang * i),
                                     geom.mat_translate(-cx, -cy, -cz)))
                    copy = geom.Mesh(list(base.verts), list(base.tris))
                    copy.transform(m)
                    mesh.add(copy)
        elif t == "sphere":
            mesh = geom.sphere(float(obj.get("radius", 1.0)) * s,
                               int(obj.get("segments", 32)),
                               int(obj.get("rings", 16)))
        elif t == "torus":
            mesh = geom.torus(float(obj.get("radius", 1.0)) * s,
                              float(obj.get("tube", 0.25)) * s,
                              int(obj.get("segments", 48)),
                              int(obj.get("tube_segments", 24)))
        elif t == "prism":
            mesh = geom.prism(int(obj.get("sides", 6)),
                              float(obj.get("radius", 1.0)) * s,
                              float(obj.get("height", 1.0)) * s,
                              float(obj.get("z0", 0.0) or 0.0) * s)
        elif t == "cone":
            mesh = geom.cone(float(obj.get("radius", 1.0)) * s,
                             float(obj.get("radius_top", 0.0) or 0.0) * s,
                             float(obj.get("height", 1.0)) * s,
                             int(obj.get("segments", 64)))
    except ValueError as exc:
        rep.error("SOLID.PROFILE_DEGENERATE", "%s: %s" % (oid, exc), obj=oid)
        return None

    if mesh is not None:
        cache[oid] = mesh
    return mesh


def build(doc, out_dir, formats=("stl", "obj")):
    """Validate and export every root object plus a combined model."""
    rep = validate(doc)
    if not rep.ok:
        return rep
    os.makedirs(out_dir, exist_ok=True)
    cache = {}
    roots = doc.roots()
    if not roots:
        rep.error("SOLID.EMPTY_MESH", "document has no root object to export")
        return rep

    parts = []
    total = geom.Mesh()
    for root in roots:
        oid = root.get("id")
        mesh = mesh_of(doc, oid, cache, set())
        if mesh is None:
            continue
        mesh.compact()
        if not mesh.tris:
            rep.error("SOLID.EMPTY_MESH", "%s produced no triangles" % oid, obj=oid)
            continue
        if not mesh.is_watertight():
            rep.warn("SOLID.NOT_WATERTIGHT",
                     "%s has %i boundary edges; boolean-free unions of touching parts"
                     " are not fused" % (oid, len(mesh.boundary_edges())),
                     obj=oid, data={"boundary_edges": len(mesh.boundary_edges())})
        base = safe_name(oid)
        if "stl" in formats:
            path = os.path.join(out_dir, base + ".stl")
            write_stl_binary(path, mesh, oid)
            register_file(rep, path, out_dir, "stl")
        if "obj" in formats:
            path = os.path.join(out_dir, base + ".obj")
            write_obj(path, mesh, oid)
            register_file(rep, path, out_dir, "obj")
        if "step" in formats:
            from ..brep import Brep
            from ..exporters.step import write_step
            brep = Brep.from_mesh(mesh)
            if brep.faces and not brep.closed:
                rep.warn("STEP.NOT_CLOSED",
                         "%s exports an open or non-manifold shell (%i open rings)"
                         % (oid, brep.open_rings), obj=oid)
            if brep.faces:
                path = os.path.join(out_dir, base + ".step")
                write_step(path, brep, name=oid, version="0.5.0")
                register_file(rep, path, out_dir, "step")
        total.add(mesh)
        parts.append({"id": oid, "type": root.get("type"), "mesh": mesh.stats()})

    if total.tris:
        path = os.path.join(out_dir, "model.stl")
        write_stl_binary(path, total, doc.name)
        register_file(rep, path, out_dir, "stl")

    rep.stats.update({
        "kind": "solid",
        "name": doc.name,
        "units": doc.units,
        "parts": parts,
        "combined": total.stats() if total.tris else None,
    })
    return rep
