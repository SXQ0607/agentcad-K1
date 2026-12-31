
"""STEP export as a first-class job: solid document in, .step out.

Two paths, chosen per root:

    analytic    a cylinder or cone (also under a pure translation) is written
                with CYLINDRICAL_SURFACE / CONICAL_SURFACE and CIRCLE edges -
                exact surfaces, no facets
    polyhedral  everything else - booleans, extrusions, unions - is merged into
                planar faces with T-vertices stitched

The default is auto: exact when the shape is unambiguous, faceted otherwise.
A boolean result never takes the analytic path, because a mesh does not
remember which triangles used to lie on a cylinder.
"""

from __future__ import annotations

import os

from . import __version__, analytic_brep
from .brep import Brep
from .build_util import register_file, safe_name
from .domains import solid
from .exporters.step import (check_step, write_step, write_step_analytic,
                             write_step_assembly)

SURFACES = ("auto", "analytic", "faceted")


def _analytic(doc, oid, scale):
    """Exact b-rep for a primitive, or None when the shape is not that simple."""
    obj = doc.get(oid)
    if obj is None:
        return None
    kind = obj.get("type")
    offset = None
    if kind == "transform":
        target = obj.get("target")
        base = doc.get(target) if target else None
        scale_vec = obj.get("scale")
        non_default_scale = scale_vec is not None and [
            float(v) for v in scale_vec
        ] != [1.0, 1.0, 1.0]
        if (base is None or obj.get("rotate") or obj.get("mirror")
                or non_default_scale):
            return None
        offset = obj.get("translate") or [0.0, 0.0, 0.0]
        obj = base
        kind = obj.get("type")
    try:
        if kind == "cylinder":
            if float(obj.get("inner_radius", 0.0) or 0.0) > 0.0:
                return None
            brep = analytic_brep.cylinder(
                float(obj.get("radius", 1.0)) * scale,
                float(obj.get("height", 1.0)) * scale,
                float(obj.get("z0", 0.0) or 0.0) * scale)
        elif kind == "cone":
            brep = analytic_brep.cone(
                float(obj.get("radius", 1.0)) * scale,
                float(obj.get("height", 1.0)) * scale,
                float(obj.get("radius_top", 0.0) or 0.0) * scale,
                float(obj.get("z0", 0.0) or 0.0) * scale)
        else:
            return None
    except (ValueError, KeyError):
        return None
    if offset:
        analytic_brep.translate_in_place(
            brep, [float(v) * scale for v in offset])
    return brep


def _assembly(doc, rep, roots, out_dir, surface):
    """Many roots, one file: a product per part plus a NAUO/CDSR tree.

    Every part is faceted, whatever --surface says: the analytic writer covers
    single primitives, and a tree of them would need analytic parts with their
    own transforms, which this writer does not have yet.
    """
    if surface == "analytic":
        rep.warn("STEP.ASSEMBLY_FACETED",
                 "an assembly is always written with planar facets",
                 hint="--surface analytic applies to single parts only")
    cache = {}
    parts = []
    for root in roots:
        oid = root.get("id")
        brep = Brep.from_solid(doc, oid, cache)
        if brep is None or not brep.faces:
            rep.error("SOLID.EMPTY_MESH", "%s produced no faces" % oid, obj=oid)
            continue
        if not brep.closed:
            rep.warn("STEP.NOT_CLOSED",
                     "%s exports an open or non-manifold shell (%d open rings)"
                     % (oid, brep.open_rings), obj=oid, data={"stats": brep.stats()})
        parts.append((oid, brep))
    if not parts:
        return rep
    label = doc.name or "assembly"
    path = os.path.join(out_dir, safe_name(label) + ".step")
    info = write_step_assembly(path, parts, name=label, version=__version__,
                               author=doc.raw.get("author", "") or "")
    check = check_step(path)
    if not check["ok"]:
        rep.error("STEP.CHECK_FAILED",
                  "assembly failed the structural check: %s"
                  % "; ".join(check["problems"]),
                  data={"check": check})
        return rep
    register_file(rep, path, out_dir, "step")
    rep.stats.update({
        "kind": "step",
        "name": doc.name,
        "units": doc.units,
        "assembly": True,
        "entities": info["entities"],
        "faces": info["faces"],
        "bytes": info["bytes"],
        "counts": check["counts"],
        "parts": [{"id": oid, "surface": "polyhedral", "brep": brep.stats(),
                   "closed": brep.closed, "faces": len(brep.faces)}
                  for oid, brep in parts],
    })
    return rep


def build(doc, out_dir=None, part=None, surface="auto", assembly=False):
    if out_dir is None:
        out_dir = os.path.join("out", safe_name(doc.name or "step"))
    if surface not in SURFACES:
        doc.report.error("STEP.SURFACE_UNKNOWN",
                         "surface must be one of %s" % ", ".join(SURFACES),
                         hint="auto picks analytic for cylinders and cones")
        return doc.report
    rep = solid.validate(doc)
    if not rep.ok:
        return rep
    os.makedirs(out_dir, exist_ok=True)
    roots = doc.roots()
    if part is not None:
        roots = [o for o in roots if o.get("id") == part]
        if not roots:
            rep.error("OBJ.REF_UNKNOWN", "no root object with id %r" % (part,), obj=part)
            return rep
    if not roots:
        rep.error("SOLID.EMPTY_MESH", "document has no root object to export")
        return rep
    if assembly and len(roots) > 1:
        return _assembly(doc, rep, roots, out_dir, surface)

    scale = doc.scale()
    cache = {}
    parts = []
    for root in roots:
        oid = root.get("id")
        exact = None
        if surface != "faceted":
            exact = _analytic(doc, oid, scale)
        if exact is not None:
            path = os.path.join(out_dir, safe_name(oid) + ".step")
            info = write_step_analytic(path, exact, name=oid, version=__version__,
                                       author=doc.raw.get("author", "") or "")
            check = check_step(path)
            if not check["ok"]:
                rep.error("STEP.CHECK_FAILED",
                          "%s failed the structural check: %s"
                          % (oid, "; ".join(check["problems"])),
                          obj=oid, data={"check": check})
                continue
            register_file(rep, path, out_dir, "step")
            parts.append({
                "id": oid,
                "surface": "analytic",
                "brep": analytic_brep.stats(exact),
                "closed": True,
                "entities": info["entities"],
                "faces": info["faces"],
                "counts": check["counts"],
            })
            continue

        brep = Brep.from_solid(doc, oid, cache)
        if brep is None or not brep.faces:
            rep.error("SOLID.EMPTY_MESH", "%s produced no faces" % oid, obj=oid)
            continue
        closed = brep.closed
        if not closed:
            rep.warn("STEP.NOT_CLOSED",
                     "%s exports an open or non-manifold shell (%d open rings);"
                     " a reader may refuse it" % (oid, brep.open_rings),
                     obj=oid, data={"stats": brep.stats()})
        path = os.path.join(out_dir, safe_name(oid) + ".step")
        info = write_step(path, brep, name=oid, version=__version__,
                          author=doc.raw.get("author", "") or "")
        check = check_step(path)
        if not check["ok"]:
            rep.error("STEP.CHECK_FAILED",
                      "%s failed the structural check: %s"
                      % (oid, "; ".join(check["problems"])),
                      obj=oid, data={"check": check})
            continue
        register_file(rep, path, out_dir, "step")
        parts.append({
            "id": oid,
            "surface": "polyhedral",
            "brep": brep.stats(),
            "closed": closed,
            "entities": info["entities"],
            "faces": info["faces"],
            "counts": check["counts"],
        })

    rep.stats.update({
        "kind": "step",
        "name": doc.name,
        "units": doc.units,
        "parts": parts,
    })
    return rep
