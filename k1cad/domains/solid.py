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
from ..materials import all_material_defs, resolve_object_material
from ..build_util import register_file, safe_name

_ARRAYABLE = {"box", "cylinder", "extrude", "revolve", "sphere", "torus", "prism", "cone",
              "transform", "union", "ellipsoid", "capsule", "sweep", "blade", "sculpt_loft", "profile_loft"}
_SHAPES = _ARRAYABLE | {"pattern", "boolean", "round", "subdivide", "smooth_fuse"}

TARGET_TYPES = {
    "transform": _SHAPES,
    "union": _SHAPES,          # a pattern is a valid part to fuse
    "pattern": _ARRAYABLE,     # arrays of arrays is never intentional
    "boolean": _SHAPES,        # a boolean result can be cut again
    "round": _SHAPES,          # a chamfered part is still a part
    "subdivide": _SHAPES,      # subdivide can smooth any referenced shape
}


def _clone_mesh(m):
    return geom.Mesh(list(m.verts), list(m.tris),
                     list(m.face_materials) if getattr(m, "face_materials", None) is not None else None)


def _validate_sweep_fields(report, obj, oid):
    path = obj.get("path")
    if not isinstance(path, list) or len(path) < 2:
        report.error("SOLID.PROFILE_TOO_SHORT", "%s.path needs at least 2 [x, y, z] points" % oid,
                     obj=oid, field="path")
    else:
        for i, pt in enumerate(path):
            if (not isinstance(pt, (list, tuple)) or len(pt) != 3
                    or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in pt)):
                report.error("OBJ.FIELD_TYPE", "%s.path[%i] must be [x, y, z] numbers" % (oid, i),
                             obj=oid, field="path")
                break
    _num(report, obj, "radius", oid, required=False, positive=True)
    _num(report, obj, "sides", oid, required=False, minimum=3.0)
    _num(report, obj, "steps", oid, required=False, minimum=1.0)
    sides = obj.get("sides")
    if sides is not None and isinstance(sides, (int, float)) and int(sides) != sides:
        report.warn("OBJ.FIELD_RANGE", "%s.sides should be an integer" % oid, obj=oid, field="sides")
    steps = obj.get("steps")
    if steps is not None and isinstance(steps, (int, float)):
        if int(steps) != steps:
            report.warn("OBJ.FIELD_RANGE", "%s.steps should be an integer" % oid, obj=oid, field="steps")
        elif int(steps) > 200:
            report.error("OBJ.FIELD_RANGE", "%s.steps must be <= 200" % oid, obj=oid, field="steps")
    if "taper" in obj:
        t = _vec(report, obj, "taper", oid, count=2)
        if t is not None and any(v < 0 for v in t):
            report.error("OBJ.FIELD_RANGE", "%s.taper entries must be >= 0" % oid, obj=oid, field="taper")
    if "ellipse" in obj:
        e = _vec(report, obj, "ellipse", oid, count=2)
        if e is not None and any(v <= 0 for v in e):
            report.error("OBJ.FIELD_RANGE", "%s.ellipse entries must be > 0" % oid, obj=oid, field="ellipse")
    if "twist" in obj:
        _num(report, obj, "twist", oid, required=False)
    for bkey in ("closed", "cap"):
        if bkey in obj and not isinstance(obj[bkey], bool):
            report.error("OBJ.FIELD_TYPE", "%s.%s must be a bool" % (oid, bkey), obj=oid, field=bkey)
    if obj.get("curve", "catmull") not in ("catmull", "linear"):
        report.error("OBJ.FIELD_RANGE", "%s.curve must be catmull or linear" % oid, obj=oid, field="curve")
    prof = obj.get("profile")
    if prof is not None:
        if not isinstance(prof, list) or len(prof) < 3:
            report.error("SOLID.PROFILE_TOO_SHORT", "%s.profile needs at least 3 [u, v] points" % oid,
                         obj=oid, field="profile")
        else:
            for i, pt in enumerate(prof):
                if (not isinstance(pt, (list, tuple)) or len(pt) != 2
                        or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in pt)):
                    report.error("OBJ.FIELD_TYPE", "%s.profile[%i] must be [u, v] numbers" % (oid, i),
                                 obj=oid, field="profile")
                    break
    rk = obj.get("radius_keys")
    if rk is not None:
        if not isinstance(rk, list) or len(rk) < 2:
            report.error("OBJ.FIELD_TYPE", "%s.radius_keys needs >=2 [s_frac, scale] pairs" % oid,
                         obj=oid, field="radius_keys")
        else:
            for i, kv in enumerate(rk):
                if (not isinstance(kv, list) or len(kv) != 2
                        or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in kv)):
                    report.error("OBJ.FIELD_TYPE", "%s.radius_keys[%i] must be [s_frac, scale] numbers" % (oid, i),
                                 obj=oid, field="radius_keys")
                    break
                if not (0.0 <= kv[0] <= 1.0) or kv[1] < 0:
                    report.error("OBJ.FIELD_RANGE", "%s.radius_keys[%i] needs 0<=s_frac<=1 and scale>=0" % (oid, i),
                                 obj=oid, field="radius_keys")
                    break
    sc = obj.get("scales")
    if sc is not None:
        if not isinstance(sc, dict):
            report.error("OBJ.FIELD_TYPE", "%s.scales must be an object" % oid, obj=oid, field="scales")
        else:
            for k in sc:
                if k not in ("rows", "cols", "height", "belly_half_deg", "belly_depth", "engraved", "groove_width", "belly_rings", "start_frac", "end_frac"):
                    report.error("OBJ.FIELD_UNKNOWN", "%s.scales.%s is not a supported scale field" % (oid, k),
                                 obj=oid, field=k)
            if "engraved" in sc and not isinstance(sc["engraved"], bool):
                report.error("OBJ.FIELD_TYPE", "%s.scales.engraved must be bool" % oid, obj=oid, field="engraved")
            for nk, lo in (("rows", 4.0), ("cols", 6.0), ("height", 0.0), ("belly_half_deg", 0.0), ("belly_depth", 0.0), ("groove_width", 0.02), ("belly_rings", 0.0), ("start_frac", 0.0), ("end_frac", 0.0)):
                if nk in sc:
                    val = sc[nk]
                    if isinstance(val, bool) or not isinstance(val, (int, float)) or val < lo:
                        report.error("OBJ.FIELD_RANGE", "%s.scales.%s must be >= %s" % (oid, nk, lo),
                                     obj=oid, field=nk)
            if "belly_half_deg" in sc and isinstance(sc["belly_half_deg"], (int, float)) and sc["belly_half_deg"] > 120.0:
                report.error("OBJ.FIELD_RANGE", "%s.scales.belly_half_deg must be <= 120" % oid,
                             obj=oid, field="belly_half_deg")


def _validate_ellipse_keys(report, obj, oid):
    ek = obj.get("ellipse_keys")
    if ek is not None:
        if not isinstance(ek, list) or len(ek) < 2:
            report.error("OBJ.FIELD_TYPE", "%s.ellipse_keys needs >=2 [s,eu,ev]" % oid, obj=oid, field="ellipse_keys")
            return
        for kv in ek:
            if (not isinstance(kv, list) or len(kv) != 3
                    or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in kv)
                    or not (0.0 <= kv[0] <= 1.0) or kv[1] <= 0 or kv[2] <= 0):
                report.error("OBJ.FIELD_RANGE", "%s.ellipse_keys entries must be [0..1, eu>0, ev>0]" % oid,
                             obj=oid, field="ellipse_keys")
                return



def _validate_profile_loft_fields(report, obj, oid):
    path = obj.get("path")
    profs = obj.get("profiles")
    if not isinstance(path, list) or len(path) < 2:
        report.error("SOLID.PROFILE_TOO_SHORT", "%s.path needs >=2 points" % oid, obj=oid, field="path")
    if not isinstance(profs, list) or len(profs) < 2:
        report.error("OBJ.FIELD_TYPE", "%s.profiles needs >=2 profile rows" % oid, obj=oid, field="profiles")
    elif isinstance(path, list) and len(profs) != len(path):
        report.error("OBJ.FIELD_RANGE", "%s.profiles length must equal path length" % oid, obj=oid, field="profiles")
    if isinstance(profs, list) and profs:
        m0 = len(profs[0]) if isinstance(profs[0], list) else 0
        for row in profs:
            ok = (isinstance(row, list) and m0 >= 4 and len(row) == m0
                  and all(isinstance(pt, (list, tuple)) and len(pt) == 2
                          and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in pt) for pt in row))
            if not ok:
                report.error("OBJ.FIELD_RANGE", "%s.profiles rows must all have same count M>=4 of [u,v] numbers" % oid, obj=oid, field="profiles")
                break
    for ck in ("cap_start", "cap_end"):
        if obj.get(ck, "round" if ck == "cap_start" else "pole") not in ("round", "pole", "flat"):
            report.error("OBJ.FIELD_RANGE", "%s.%s must be round, pole or flat" % (oid, ck), obj=oid, field=ck)

def _validate_sculpt_loft_fields(report, obj, oid):
    path = obj.get("path")
    if not isinstance(path, list) or len(path) < 2:
        report.error("SOLID.PROFILE_TOO_SHORT", "%s.path needs >=2 [x,y,z] points" % oid, obj=oid, field="path")
    sections = obj.get("sections")
    if not isinstance(sections, list) or len(sections) < 2:
        report.error("OBJ.FIELD_TYPE", "%s.sections needs >=2 [s_frac, hw, hh...] rows" % oid, obj=oid, field="sections")
    else:
        for row in sections:
            if (not isinstance(row, list) or len(row) not in (3, 5)
                    or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in row)
                    or not (0.0 <= row[0] <= 1.0) or row[1] <= 0 or row[2] <= 0):
                report.error("OBJ.FIELD_RANGE", "%s.sections rows need [0..1, hw>0, hh>0, ou?, ov?]" % oid, obj=oid, field="sections")
                break
    si = _num(report, obj, "sides", oid, required=False, minimum=12.0)
    if si is not None and si > 128:
        report.error("OBJ.FIELD_RANGE", "%s.sides must be <=128" % oid, obj=oid, field="sides")
    st = _num(report, obj, "steps", oid, required=False, minimum=2.0)
    if st is not None and st > 60:
        report.error("OBJ.FIELD_RANGE", "%s.steps must be <=60" % oid, obj=oid, field="steps")
    for ck in ("cap_start", "cap_end"):
        if obj.get(ck, "round" if ck == "cap_start" else "pole") not in ("round", "pole", "flat"):
            report.error("OBJ.FIELD_RANGE", "%s.%s must be round, pole or flat" % (oid, ck), obj=oid, field=ck)
    ek = obj.get("exp_keys")
    if ek is not None:
        if not isinstance(ek, list):
            report.error("OBJ.FIELD_TYPE", "%s.exp_keys must be list" % oid, obj=oid, field="exp_keys")
        else:
            for r in ek:
                if not isinstance(r, list) or len(r) not in (2, 3) or not (0.0 <= r[0] <= 1.0):
                    report.error("OBJ.FIELD_RANGE", "%s.exp_keys row invalid" % oid, obj=oid, field="exp_keys")
                    break
    bp = obj.get("bumps")
    if bp is not None:
        if not isinstance(bp, list):
            report.error("OBJ.FIELD_TYPE", "%s.bumps must be list" % oid, obj=oid, field="bumps")
        else:
            for b in bp:
                if (not isinstance(b, list) or len(b) not in (5, 6)
                        or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in b)
                        or b[4] <= 0 or b[3] <= 0):
                    report.error("OBJ.FIELD_RANGE", "%s.bumps item needs 5 or 6 numeric entries (sigmas > 0)" % oid, obj=oid, field="bumps")
                    break
    sk = obj.get("strokes")
    if sk is not None:
        if not isinstance(sk, list):
            report.error("OBJ.FIELD_TYPE", "%s.strokes must be list of dicts" % oid, obj=oid, field="strokes")
        else:
            for st_item in sk:
                pts_ok = (isinstance(st_item, dict) and isinstance(st_item.get("pts"), list)
                          and len(st_item["pts"]) >= 2
                          and all(isinstance(pp, list) and len(pp) == 2
                                  and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in pp)
                                  for pp in st_item["pts"]))
                if not pts_ok or float(st_item.get("width", 0.45)) <= 1e-4 or "amp" not in st_item:
                    report.error("OBJ.FIELD_RANGE", "%s.strokes item needs pts(>=2 [x,z]) and width>0 and amp" % oid, obj=oid, field="strokes")
                    break

def _validate_blade_fields(report, obj, oid):
    path = obj.get("path")
    if not isinstance(path, list) or len(path) < 2:
        report.error("SOLID.PROFILE_TOO_SHORT", "%s.path needs >=2 [x,y,z] points" % oid, obj=oid, field="path")
    else:
        for pt in path:
            if (not isinstance(pt, (list, tuple)) or len(pt) != 3
                    or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in pt)):
                report.error("OBJ.FIELD_TYPE", "%s.path points must be [x,y,z] numbers" % oid, obj=oid, field="path")
                break
    _num(report, obj, "width", oid, positive=True)
    _num(report, obj, "thickness", oid, positive=True)
    _num(report, obj, "cup", oid, required=False)
    _num(report, obj, "twist", oid, required=False)
    nm = obj.get("normal")
    if nm is not None and (not isinstance(nm, list) or len(nm) != 3
                          or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in nm)):
        report.error("OBJ.FIELD_TYPE", "%s.normal must be [nx,ny,nz]" % oid, obj=oid, field="normal")
    if obj.get("profile", "lens") not in ("lens", "diamond", "round", "flat"):
        report.error("OBJ.FIELD_RANGE", "%s.profile must be lens, diamond, round or flat" % oid, obj=oid, field="profile")
    si = _num(report, obj, "sides", oid, required=False, minimum=4.0)
    if si is not None and si > 64:
        report.error("OBJ.FIELD_RANGE", "%s.sides must be <= 64" % oid, obj=oid, field="sides")
    st = _num(report, obj, "steps", oid, required=False, minimum=1.0)
    if st is not None and st > 200:
        report.error("OBJ.FIELD_RANGE", "%s.steps must be <= 200" % oid, obj=oid, field="steps")
    for wk in ("width_keys", "thickness_keys"):
        kv_list = obj.get(wk)
        if kv_list is not None:
            if not isinstance(kv_list, list) or len(kv_list) < 2:
                report.error("OBJ.FIELD_TYPE", "%s.%s needs >=2 [s_frac, mm]" % (oid, wk), obj=oid, field=wk)
                continue
            for kv in kv_list:
                if (not isinstance(kv, list) or len(kv) != 2
                        or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in kv)
                        or not (0.0 <= kv[0] <= 1.0) or kv[1] < 0):
                    report.error("OBJ.FIELD_RANGE", "%s.%s entries need 0<=s<=1, mm>=0" % (oid, wk), obj=oid, field=wk)
                    break


_SDF_ELEM_KEYS = {"shape", "pos", "rotate", "radius", "radii", "length", "size",
                  "round", "tube", "op", "blend", "normal"}


def _validate_smooth_fuse_fields(doc, obj, oid):
    report = doc.report
    elems = obj.get("elements")
    if not isinstance(elems, list) or not elems:
        report.error("OBJ.FIELD_TYPE", "%s.elements must be a non-empty list" % oid, obj=oid, field="elements")
        return
    _num(report, obj, "smooth", oid, required=False, minimum=0.0)
    res = _num(report, obj, "resolution", oid, required=False, minimum=12.0)
    if res is not None and res > 120:
        report.error("OBJ.FIELD_RANGE", "%s.resolution must be <= 120" % oid, obj=oid, field="resolution")
    rl = _num(report, obj, "relax", oid, required=False, minimum=0.0)
    if rl is not None and rl > 12:
        report.error("OBJ.FIELD_RANGE", "%s.relax must be <= 12" % oid, obj=oid, field="relax")
    nz = obj.get("noise")
    if nz is not None:
        if not isinstance(nz, dict):
            report.error("OBJ.FIELD_TYPE", "%s.noise must be an object" % oid, obj=oid, field="noise")
        else:
            for k in nz:
                if k not in ("amp", "freq", "octaves", "ridge", "seed"):
                    report.error("OBJ.FIELD_UNKNOWN", "%s.noise.%s is not a noise field" % (oid, k),
                                 obj=oid, field=k)
            for nk, lo, hi in (("amp", 0.0, 500.0), ("freq", 1e-5, 10.0),
                               ("octaves", 1.0, 5.0), ("ridge", 0.0, 1.0)):
                if nk in nz:
                    v = nz[nk]
                    if isinstance(v, bool) or not isinstance(v, (int, float)) or not (lo <= v <= hi):
                        report.error("OBJ.FIELD_RANGE", "%s.noise.%s must be in [%s, %s]" % (oid, nk, lo, hi),
                                     obj=oid, field=nk)
            if "octaves" in nz and isinstance(nz["octaves"], (int, float)) and int(nz["octaves"]) != nz["octaves"]:
                report.error("OBJ.FIELD_RANGE", "%s.noise.octaves must be an integer" % oid, obj=oid, field="octaves")
            if "seed" in nz and (isinstance(nz["seed"], bool) or not isinstance(nz["seed"], int)):
                report.error("OBJ.FIELD_TYPE", "%s.noise.seed must be an int" % oid, obj=oid, field="seed")
    for i, e in enumerate(elems):
        where = "%s.elements[%i]" % (oid, i)
        if not isinstance(e, dict):
            report.error("OBJ.FIELD_TYPE", "%s must be an object" % where, obj=oid, field="elements")
            continue
        for k in e:
            if k not in _SDF_ELEM_KEYS:
                emit = report.error if doc.strict else report.warn
                emit("OBJ.FIELD_UNKNOWN", "%s.%s is not an SDF element field" % (where, k),
                     obj=oid, field=k)
        shape = e.get("shape", "sphere")
        if shape not in ("sphere", "ellipsoid", "capsule", "box", "torus", "halfspace"):
            report.error("OBJ.FIELD_RANGE",
                         "%s.shape must be sphere, ellipsoid, capsule, box, torus or halfspace" % where,
                         obj=oid, field="shape")
        if e.get("op", "union") not in ("union", "subtract"):
            report.error("OBJ.FIELD_RANGE", "%s.op must be union or subtract" % where, obj=oid, field="op")
        if shape == "halfspace":
            if e.get("op", "union") != "subtract":
                report.error("OBJ.FIELD_RANGE", "%s halfspace only supports op=\"subtract\"" % where, obj=oid, field="op")
            if "size" in e:
                _vec(report, e, "size", oid, count=3, positive=True)
            if "normal" in e and "rotate" in e:
                report.warn("OBJ.FIELD_UNKNOWN", "%s specifies both normal and rotate on halfspace; rotate wins" % where, obj=oid, field="normal")
            nrm = e.get("normal")
            if "normal" in e or "rotate" not in e:
                if (not isinstance(nrm, list) or len(nrm) != 3
                        or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in nrm)
                        or sum(float(v) * float(v) for v in nrm) < 1e-12):
                    report.error("OBJ.FIELD_TYPE", "%s halfspace needs nonzero normal [nx,ny,nz] or rotate" % where, obj=oid, field="normal")
        if "pos" in e and (not isinstance(e["pos"], list) or len(e["pos"]) != 3):
            report.error("OBJ.FIELD_TYPE", "%s.pos must be [x, y, z]" % where, obj=oid, field="pos")
        if "rotate" in e and (not isinstance(e["rotate"], list) or len(e["rotate"]) != 3):
            report.error("OBJ.FIELD_TYPE", "%s.rotate must be [rx, ry, rz]" % where, obj=oid, field="rotate")
        if shape == "sphere" or shape == "torus":
            r = e.get("radius", 10.0 if shape == "torus" else None)
            if r is None or isinstance(r, bool) or not isinstance(r, (int, float)) or r <= 0:
                report.error("OBJ.FIELD_RANGE", "%s needs positive radius" % where, obj=oid, field="radius")
            if shape == "torus":
                t = e.get("tube")
                if t is None or isinstance(t, bool) or not isinstance(t, (int, float)) or t <= 0:
                    report.error("OBJ.FIELD_RANGE", "%s torus needs positive tube" % where, obj=oid, field="tube")
        elif shape == "ellipsoid":
            rads = e.get("radii")
            if (not isinstance(rads, list) or len(rads) != 3
                    or any(isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0 for v in rads)):
                report.error("OBJ.FIELD_TYPE", "%s.radii must be [rx, ry, rz] positive numbers" % where,
                             obj=oid, field="radii")
        elif shape == "capsule":
            r = e.get("radius")
            ln = e.get("length", 20.0)
            if r is None or isinstance(r, bool) or not isinstance(r, (int, float)) or r <= 0:
                report.error("OBJ.FIELD_RANGE", "%s capsule needs positive radius" % where, obj=oid, field="radius")
            if isinstance(ln, bool) or not isinstance(ln, (int, float)) or ln < 0:
                report.error("OBJ.FIELD_RANGE", "%s capsule length must be >= 0" % where, obj=oid, field="length")
        elif shape == "box":
            sz = e.get("size")
            if (not isinstance(sz, list) or len(sz) != 3
                    or any(isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0 for v in sz)):
                report.error("OBJ.FIELD_TYPE", "%s.size must be [sx, sy, sz] positive numbers" % where,
                             obj=oid, field="size")
            if "round" in e and (isinstance(e["round"], bool) or not isinstance(e["round"], (int, float)) or e["round"] < 0):
                report.error("OBJ.FIELD_RANGE", "%s.round must be >= 0" % where, obj=oid, field="round")
    if isinstance(elems, list) and not any(isinstance(e, dict) and e.get("op", "union") != "subtract" for e in elems):
        report.error("OBJ.FIELD_RANGE", "%s.elements needs at least one union element" % oid,
                     obj=oid, field="elements")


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
        elif t == "ellipsoid":
            _vec(rep, obj, "radii", oid, count=3, positive=True)
            _num(rep, obj, "segments", oid, required=False, minimum=3.0)
            _num(rep, obj, "rings", oid, required=False, minimum=2.0)
        elif t == "capsule":
            _num(rep, obj, "radius", oid, positive=True)
            _num(rep, obj, "length", oid, minimum=0.0)
            _num(rep, obj, "segments", oid, required=False, minimum=3.0)
            _num(rep, obj, "rings", oid, required=False, minimum=2.0)
        elif t == "sweep":
            _validate_sweep_fields(rep, obj, oid)
            _validate_ellipse_keys(rep, obj, oid)
        elif t == "blade":
            _validate_blade_fields(rep, obj, oid)
        elif t == "sculpt_loft":
            _validate_sculpt_loft_fields(rep, obj, oid)
        elif t == "profile_loft":
            _validate_profile_loft_fields(rep, obj, oid)
        elif t == "subdivide":
            it = _num(rep, obj, "iterations", oid, required=False, minimum=1.0)
            if it is not None and (int(it) != it or it > 4):
                rep.error("OBJ.FIELD_RANGE", "%s.iterations must be an integer 1..4" % oid,
                          obj=oid, field="iterations")
        elif t == "smooth_fuse":
            _validate_smooth_fuse_fields(doc, obj, oid)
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
            mesh = _clone_mesh(base)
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
                    copy = _clone_mesh(base)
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
                    copy = _clone_mesh(base)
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
        elif t == "ellipsoid":
            from ..organic import ellipsoid
            rads = obj.get("radii") or [1.0, 1.0, 1.0]
            mesh = ellipsoid([float(rads[0]) * s, float(rads[1]) * s, float(rads[2]) * s],
                             int(obj.get("segments", 32)), int(obj.get("rings", 16)))
        elif t == "capsule":
            from ..organic import capsule
            mesh = capsule(float(obj.get("radius", 1.0)) * s,
                           float(obj.get("length", 0.0) or 0.0) * s,
                           int(obj.get("segments", 32)), int(obj.get("rings", 8)))
        elif t == "sweep":
            from ..organic import sweep as sweep_op
            path = [[float(p[0]) * s, float(p[1]) * s, float(p[2]) * s]
                    for p in (obj.get("path") or [])]
            prof = obj.get("profile")
            prof_mm = ([[float(p[0]) * s, float(p[1]) * s] for p in prof]
                       if isinstance(prof, list) else None)
            sc_spec = obj.get("scales")
            sc_mm = None
            if isinstance(sc_spec, dict):
                sc_mm = dict(sc_spec)
                for hk in ("height", "belly_depth"):
                    if hk in sc_mm:
                        sc_mm[hk] = float(sc_mm[hk]) * s
            mesh = sweep_op(path,
                            radius=float(obj.get("radius", 10.0)) * s,
                            sides=int(obj.get("sides", 24)),
                            steps=int(obj.get("steps", 10)),
                            taper=obj.get("taper"),
                            twist=float(obj.get("twist", 0.0) or 0.0),
                            ellipse=obj.get("ellipse"),
                            profile=prof_mm,
                            closed=bool(obj.get("closed", False)),
                            cap=bool(obj.get("cap", True)),
                            curve=obj.get("curve", "catmull"),
                            radius_keys=obj.get("radius_keys"),
                            scales=sc_mm,
                            ellipse_keys=obj.get("ellipse_keys"))
        elif t == "blade":
            from ..organic import blade as blade_op
            path_b = [[float(p[0]) * s, float(p[1]) * s, float(p[2]) * s]
                      for p in (obj.get("path") or [])]
            def _abs_k(keys):
                return [[float(k[0]), float(k[1]) * s] for k in keys] if keys else None
            mesh = blade_op(path_b,
                            width=float(obj.get("width", 10.0)) * s,
                            thickness=float(obj.get("thickness", 2.0)) * s,
                            normal=tuple(float(v) for v in (obj.get("normal") or [0.0, 1.0, 0.0])),
                            profile=obj.get("profile", "lens"),
                            width_keys=_abs_k(obj.get("width_keys")),
                            thickness_keys=_abs_k(obj.get("thickness_keys")),
                            cup=float(obj.get("cup", 0.0)) * s,
                            sides=int(obj.get("sides", 16)),
                            steps=int(obj.get("steps", 8)),
                            twist=float(obj.get("twist", 0.0)))
        elif t == "profile_loft":
            from ..organic import profile_loft as profile_loft_op
            path_l = [[float(p[0]) * s, float(p[1]) * s, float(p[2]) * s] for p in (obj.get("path") or [])]
            profs_l = [[[float(pt[0]) * s, float(pt[1]) * s] for pt in row] for row in (obj.get("profiles") or [])]
            b_list_p = None
            if obj.get("bumps") is not None:
                b_list_p = []
                for b in obj.get("bumps"):
                    bb = list(b)
                    bb[2] = float(bb[2]) * s
                    b_list_p.append(bb)
            mesh = profile_loft_op(path_l, profs_l,
                                   sides=int(obj.get("sides", 96)),
                                   steps=int(obj.get("steps", 10)),
                                   curve=obj.get("curve", "catmull"),
                                   bumps=b_list_p,
                                   cap_start=obj.get("cap_start", "round"),
                                   cap_end=obj.get("cap_end", "pole"))
        elif t == "sculpt_loft":
            from ..organic import sculpt_loft as sculpt_loft_op
            path_l = [[float(p[0]) * s, float(p[1]) * s, float(p[2]) * s] for p in (obj.get("path") or [])]
            sec_l = []
            for row in (obj.get("sections") or []):
                rr = list(row)
                rr[1] = float(rr[1]) * s
                rr[2] = float(rr[2]) * s
                if len(rr) > 3:
                    rr[3] = float(rr[3]) * s
                if len(rr) > 4:
                    rr[4] = float(rr[4]) * s
                sec_l.append(rr)
            b_list = None
            if obj.get("bumps") is not None:
                b_list = []
                for b in obj.get("bumps"):
                    bb = list(b)
                    bb[2] = float(bb[2]) * s
                    b_list.append(bb)
            mesh = sculpt_loft_op(path_l,
                                  sections=sec_l,
                                  sides=int(obj.get("sides", 64)),
                                  steps=int(obj.get("steps", 10)),
                                  curve=obj.get("curve", "catmull"),
                                  exp_keys=obj.get("exp_keys"),
                                  bumps=b_list,
                                  strokes=([{"pts": [[float(p[0]) * s, float(p[1]) * s] for p in st.get("pts", [])],
                                              "amp": float(st.get("amp", 0.0)) * s,
                                              "width": float(st.get("width", 0.45)) * s,
                                              "taper": float(st.get("taper", 0.18)),
                                              "side_max": float(st.get("side_max", 42.0)),
                                              "side_fade": float(st.get("side_fade", 10.0))}
                                             for st in obj["strokes"]] if obj.get("strokes") is not None else None),
                                  cap_start=obj.get("cap_start", "round"),
                                  cap_end=obj.get("cap_end", "pole"))
        elif t == "subdivide":
            from ..organic import subdivide_loop
            base = mesh_of(doc, obj.get("target"), cache, stack)
            if base is None:
                return None
            mesh = subdivide_loop(base, int(obj.get("iterations", 1)))
        elif t == "smooth_fuse":
            from ..organic import smooth_fuse
            s_elems = []
            for e in (obj.get("elements") or []):
                ec = dict(e)
                if ec.get("shape") == "halfspace" and "rotate" not in ec and "normal" in ec:
                    nx, ny, nz = float(ec["normal"][0]), float(ec["normal"][1]), float(ec["normal"][2])
                    nl = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
                    nx, ny, nz = nx / nl, ny / nl, nz / nl
                    ry_h = math.degrees(math.acos(max(-1.0, min(1.0, nz))))
                    rz_h = math.degrees(math.atan2(ny, nx)) if math.hypot(nx, ny) > 1e-9 else 0.0
                    ec["rotate"] = [0.0, ry_h, rz_h]
                for key in ("radius", "length", "tube", "round", "blend"):
                    if key in ec and ec[key] is not None:
                        ec[key] = float(ec[key]) * s
                for vkey in ("pos", "radii", "size"):
                    if vkey in ec and ec[vkey] is not None:
                        ec[vkey] = [float(x) * s for x in ec[vkey]]
                s_elems.append(ec)
            n_spec = obj.get("noise")
            n_mm = None
            if isinstance(n_spec, dict):
                n_mm = dict(n_spec)
                n_mm["amp"] = float(n_mm.get("amp", 2.0)) * s
                if s > 0 and s != 1.0 and "freq" in n_mm:
                    n_mm["freq"] = float(n_mm["freq"]) / s
            mesh, _sdf_info = smooth_fuse(s_elems,
                                          smooth=float(obj.get("smooth", 8.0)) * s,
                                          resolution=int(obj.get("resolution", 40)),
                                          max_axis_cells=160,
                                          noise=n_mm,
                                          relax=int(obj.get("relax", 0) or 0))
    except ValueError as exc:
        rep.error("SOLID.PROFILE_DEGENERATE", "%s: %s" % (oid, exc), obj=oid)
        return None

    if mesh is not None:
        if obj.get("material") is not None:
            mk = resolve_object_material(doc, obj)
            if mk is not None:
                mesh.face_materials = [mk] * len(mesh.tris)
        cache[oid] = mesh
    return mesh


def build(doc, out_dir, formats=("stl", "obj", "glb")):
    """Validate and export every root object plus a combined model."""
    rep = validate(doc)
    if not rep.ok:
        return rep
    os.makedirs(out_dir, exist_ok=True)
    mats_lib = all_material_defs(doc)
    for mkey, md in mats_lib.items():
        for ikey in ("albedo_image", "normal_image", "orm_image"):
            pth = md.get(ikey)
            if pth and not os.path.isfile(pth):
                rep.error("MAT.FIELD_TYPE", "material '%s' %s file not found: %s" % (mkey, ikey, pth),
                          field=ikey, data={"material": mkey})
    if not rep.ok:
        return rep
    cache = {}
    roots = doc.roots()
    if not roots:
        rep.error("SOLID.EMPTY_MESH", "document has no root object to export")
        return rep

    parts = []
    total = geom.Mesh()
    root_pairs = []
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
            write_obj(path, mesh, oid, material_defs=mats_lib)
            register_file(rep, path, out_dir, "obj")
            mtl_path = os.path.splitext(path)[0] + ".mtl"
            if os.path.exists(mtl_path):
                register_file(rep, mtl_path, out_dir, "mtl")
        if "glb" in formats:
            from ..exporters.gltf import write_glb
            path = os.path.join(out_dir, base + ".glb")
            write_glb(path, [(oid, mesh)], mats_lib, name=oid)
            register_file(rep, path, out_dir, "glb")
        if "fbx" in formats:
            from ..exporters.fbx import write_fbx
            path = os.path.join(out_dir, base + ".fbx")
            write_fbx(path, [(oid, mesh)], material_defs=mats_lib, name=oid)
            register_file(rep, path, out_dir, "fbx")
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
        part_info = {"id": oid, "type": root.get("type"), "mesh": mesh.stats()}
        used_mats = sorted({str(k) for k in (mesh.face_materials or []) if k is not None})
        if used_mats:
            part_info["materials"] = used_mats
        parts.append(part_info)
        root_pairs.append((oid, mesh))

    if total.tris:
        path = os.path.join(out_dir, "model.stl")
        write_stl_binary(path, total, doc.name)
        register_file(rep, path, out_dir, "stl")
        if "glb" in formats and len(root_pairs) > 1:
            from ..exporters.gltf import write_glb
            mpath = os.path.join(out_dir, "model.glb")
            write_glb(mpath, root_pairs, mats_lib, name=doc.name)
            register_file(rep, mpath, out_dir, "glb")

    used_all = {m for p in parts for m in (p.get("materials") or [])}
    mat_summary = []
    for key in sorted(used_all):
        md = mats_lib.get(key) or {}
        mat_summary.append({
            "id": key,
            "color": md.get("color"),
            "roughness": md.get("roughness"),
            "metallic": md.get("metallic"),
            "has_texture": bool(md.get("texture")),
        })

    rep.stats.update({
        "kind": "solid",
        "name": doc.name,
        "units": doc.units,
        "parts": parts,
        "materials": mat_summary,
        "combined": total.stats() if total.tris else None,
    })
    return rep
