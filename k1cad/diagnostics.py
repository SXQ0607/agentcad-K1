"""Structured diagnostics.

Every failure an agent can hit is reported as a stable machine code, a human
sentence, and a hint. An agent branches on code, a person reads message, and
nobody has to scrape a stack trace.
"""

from __future__ import annotations

SEVERITY_ERROR = "error"
SEVERITY_WARNING = "warning"

#: code -> one-line meaning, surfaced by the describe tool
CODES = {
    "CLI.INTERNAL": "an unexpected exception was caught and reported as JSON",
    "CLI.USAGE": "the command line could not be parsed",
    "SKILL.EXISTS": "the skill directory already exists; pass --force",
    "DOC.JSON_INVALID": "the file or text is not valid JSON",
    "DOC.NOT_OBJECT": "document must be a JSON object",
    "DOC.SCHEMA_MISSING": "missing schema field",
    "DOC.SCHEMA_UNSUPPORTED": "schema is not agentcad/1",
    "DOC.KIND_MISSING": "missing kind field",
    "DOC.KIND_UNKNOWN": "kind must be solid, ecad or draft",
    "DOC.UNITS_UNKNOWN": "unknown unit name",
    "DOC.OBJECTS_MISSING": "objects must be a list",
    "DOC.SPEC_TYPE": "spec or one of its fields has the wrong JSON type",
    "DOC.SPEC_UNKNOWN": "spec field is not documented",
    "DOC.SPEC_RANGE": "spec number is out of range",
    "OBJ.NOT_OBJECT": "an object entry is not a JSON object",
    "OBJ.ID_MISSING": "object has no id",
    "OBJ.ID_INVALID": "id must match [A-Za-z0-9_.-]+",
    "OBJ.ID_DUPLICATE": "two objects or pins share an id",
    "OBJ.TYPE_MISSING": "object has no type",
    "OBJ.TYPE_UNKNOWN": "type is not valid for this kind",
    "OBJ.FIELD_MISSING": "a required field is absent",
    "OBJ.FIELD_TYPE": "a field has the wrong JSON type",
    "OBJ.FIELD_RANGE": "a numeric field is out of range",
    "OBJ.FIELD_UNKNOWN": "a field is not documented; it may be a typo",
    "SOLID.BOOLEAN_FAILED": "the boolean operands could not be combined",
    "SOLID.GEOMETRY_FAILED": "the kernel could not build this shape",
    "SOLID.PROFILE_DEGENERATE": "the profile sweeps no volume",
    "ROUND.INVALID": "the round object is not usable as given",
    "ROUND.EDGE_NOT_CONVEX": "a concave edge was skipped",
    "ROUND.EDGE_TOO_SHORT": "an edge is shorter than the bevel needs",
    "ROUND.DEGENERATE": "the cutting section degenerated to a sliver",
    "MAT.FIELD_TYPE": "a material field or document.materials entry has the wrong type",
    "MAT.FIELD_RANGE": "a material numeric field is out of range",
    "MAT.COLOR_INVALID": "a material color is not a valid #RRGGBB hex string",
    "MAT.REF_UNKNOWN": "object.material references an undeclared material id",
    "STEP.NOT_CLOSED": "the shell is not closed after stitching",
    "STEP.CHECK_FAILED": "the written STEP file failed the structural check",
    "STEP.SURFACE_UNKNOWN": "unknown surface mode",
    "STEP.ASSEMBLY_FACETED": "an assembly is written with planar facets",
    "SPEC.BBOX_MISMATCH": "bounding box does not match the spec",
    "SPEC.VOLUME_MISMATCH": "volume does not match the spec",
    "SPEC.THIN_WALL": "equivalent wall thickness is below the spec",
    "SPEC.EMPTY": "spec has no value that can be checked",
    "SPEC.UNSUPPORTED": "spec is only checked on solid documents",
    "SPEC.NO_GEOMETRY": "spec is set but no solid was built",
    "OBJ.REF_UNKNOWN": "reference points at a missing id",
    "OBJ.REF_KIND": "reference points at the wrong object type",
    "OBJ.CYCLE": "references form a cycle",
    "SOLID.PROFILE_TOO_SHORT": "a profile needs at least 3 points",
    "SOLID.PROFILE_DEGENERATE": "profile area is zero",
    "SOLID.TRIANGULATE_FAILED": "polygon triangulation stopped early",
    "SOLID.EMPTY_MESH": "object produced no triangles",
    "SOLID.NOT_WATERTIGHT": "mesh has boundary edges, it is not a closed solid",
    "OBJ.PATTERN_INVALID": "pattern mode, count, axis or centre is invalid",
    "DRAFT.PATTERN_UNSUPPORTED": "pattern target type cannot be arrayed",
    "VIEWS.NO_SOLID": "views needs a solid document",
    "VIEWS.EMPTY": "orthographic projection produced no edges",
    "BATCH.TEMPLATE_INVALID": "template is not valid JSON after substitution",
    "BATCH.PARAM_MISSING": "a placeholder has no value in the parameter table",
    "BATCH.VARIANT_FAILED": "one or more variants failed to build",
    "INSPECT.NOT_SOLID": "inspect works on solid documents only",
    "INSPECT.THIN_WALL": "equivalent wall thickness looks too thin",
    "INSPECT.SMALL_FEATURE": "a triangle is smaller than the feature threshold",
    "INSPECT.OVERHANG": "a large share of the surface is an overhang",
    "IMPORT.UNSUPPORTED": "DXF entity type is not imported",
    "IMPORT.EMPTY": "DXF file contains no usable entities",
    "INSPECT.INTERFERENCE": "two parts overlap in their bounding boxes",
    "DRAFT.BLOCK_UNKNOWN": "insert references a block that is not defined",
    "DRAFT.HATCH_INVALID": "hatch boundary or spacing is invalid",
    "DRAFT.FRAME_INVALID": "frame size is not one of A0..A4",
    "ECAD.PIN_UNKNOWN": "wire endpoint names a device or pin that does not exist",
    "ECAD.PIN_SHORTED": "two different nets are joined to the same pin",
    "ECAD.PIN_FLOATING": "pin has no connection",
    "ECAD.WIRE_SELF": "wire connects a pin to itself",
    "ECAD.WIRE_DUPLICATE": "duplicate wire between the same two pins",
    "ECAD.PART_MISSING": "device has no part number",
    "DRAFT.LAYER_UNKNOWN": "object references an undeclared layer",
    "DRAFT.GEOM_DEGENERATE": "zero-length line or non-positive radius",
    "DRAFT.TEXT_EMPTY": "text content is empty",
    "DRAFT.NON_ASCII_TEXT": "DXF R12 ASCII writer cannot preserve non-ASCII text",
    "EXPORT.FORMAT_UNKNOWN": "unknown export format",
    "IO.NOT_FOUND": "input file does not exist",
    "IO.BAD_JSON": "input file is not valid JSON",
    "MCP.TOOL_FAILED": "the MCP tool raised an exception",
}


def issue(code, message, hint=None, obj=None, field=None, data=None):
    item = {"code": code, "message": message}
    if obj is not None:
        item["object"] = obj
    if field is not None:
        item["field"] = field
    if hint:
        item["hint"] = hint
    if data is not None:
        item["data"] = data
    return item


class Report:
    """Collects errors, warnings and summary statistics for one operation."""

    def __init__(self):
        self.errors = []
        self.warnings = []
        self.stats = {}
        self.files = []

    # -- recording ---------------------------------------------------------
    def error(self, code, message, hint=None, obj=None, field=None, data=None):
        self.errors.append(issue(code, message, hint, obj, field, data))
        return False

    def warn(self, code, message, hint=None, obj=None, field=None, data=None):
        self.warnings.append(issue(code, message, hint, obj, field, data))
        return True

    def add_file(self, path, fmt, size=None, sha256=None):
        entry = {"path": path, "format": fmt}
        if size is not None:
            entry["bytes"] = size
        if sha256 is not None:
            entry["sha256"] = sha256
        self.files.append(entry)

    # -- output ------------------------------------------------------------
    @property
    def ok(self):
        return not self.errors

    @property
    def delivery_ready(self):
        """True only when there are no errors and no warnings.

        This is a conservative gate for automation. It still does not replace
        design-intent checks or validation in a downstream CAD kernel.
        """
        return self.ok and not self.warnings

    def to_dict(self, include_files=True):
        out = {
            "ok": self.ok,
            "delivery_ready": self.delivery_ready,
            "errors": self.errors,
            "warnings": self.warnings,
            "stats": self.stats,
        }
        if include_files:
            out["files"] = self.files
        return out

    def summary(self):
        return {
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "codes": sorted({e["code"] for e in self.errors})
            + sorted({w["code"] for w in self.warnings}),
        }
