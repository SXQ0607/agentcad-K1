"""Orchestrator: route a document to its domain builder."""

from __future__ import annotations

import os

from . import spec_check
from .build_util import safe_name
from .domains import draft, ecad, solid

VALIDATORS = {
    "solid": solid.validate,
    "ecad": ecad.validate,
    "draft": draft.validate,
}

BUILDERS = {
    "solid": solid.build,
    "ecad": ecad.build,
    "draft": draft.build,
}

DEFAULT_FORMATS = {
    "solid": ("stl", "obj", "glb"),
    "ecad": ("svg", "netlist", "bom", "connections"),
    "draft": ("dxf", "svg", "bounds"),
}


def validate(doc):
    """Validate the whole document, domain specific rules included."""
    fn = VALIDATORS.get(doc.kind)
    if fn is not None:
        fn(doc)
    return doc.report


def build(doc, out_dir=None, formats=None):
    """Validate, then export. Returns the report (with stats and files)."""
    fn = BUILDERS.get(doc.kind)
    if fn is None:
        doc.report.error("DOC.KIND_UNKNOWN",
                         "cannot build kind %r" % (doc.kind,),
                         hint="supported: solid, ecad, draft")
        return doc.report
    if out_dir is None:
        out_dir = os.path.join("out", safe_name(doc.name))
    if formats is None:
        formats = DEFAULT_FORMATS.get(doc.kind, ())
    report = fn(doc, out_dir, formats)
    report.stats["out_dir"] = os.path.abspath(out_dir)
    spec_check.check(doc, report)
    return report
