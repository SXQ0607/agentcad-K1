
"""STEP export as a first-class job: solid document in, .step out."""

from __future__ import annotations

import os

from .brep import Brep
from .build_util import register_file, safe_name
from .domains import solid
from .exporters.step import check_step, write_step


def build(doc, out_dir, part=None):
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

    cache = {}
    parts = []
    for root in roots:
        oid = root.get("id")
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
        info = write_step(path, brep, name=oid, version="0.5.0",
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
            "brep": brep.stats(),
            "closed": closed,
            "entities": info["entities"],
            "faces": info["faces"],
        })

    rep.stats.update({
        "kind": "step",
        "name": doc.name,
        "units": doc.units,
        "parts": parts,
    })
    return rep
