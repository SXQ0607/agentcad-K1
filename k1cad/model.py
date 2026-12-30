"""The document model: one JSON shape, three domains.

A document is deliberately flat and declarative:

    {
      "schema": "agentcad/1",
      "kind": "solid | ecad | draft",
      "name": "bracket",
      "units": "mm",
      "objects": [ { "id": "plate", "type": "extrude", ... } ]
    }

Objects reference each other by id, never by index or tree position. That is
the whole trick: an agent can append one object, rename one id, or reorder the
list without silently rewriting geometry it did not touch.
"""

from __future__ import annotations

import difflib
import json

from .diagnostics import Report
from .units import FACTORS

SCHEMA = "agentcad/1"
KINDS = ("solid", "ecad", "draft")

ID_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-")


SPECS = {
    "solid": {
        "box": {
            "desc": "Axis-aligned box. size is [x, y, z].",
            "required": ["size"],
            "optional": {"center": "bool (default true)"},
        },
        "cylinder": {
            "desc": "Cylinder or tube along +Z from z0.",
            "required": ["radius", "height"],
            "optional": {"segments": "int (default 64)", "inner_radius": "number (tube)", "z0": "number"},
        },
        "extrude": {
            "desc": "Extrude a closed 2D profile along +Z. profile = {outer: [[x,y]...], holes: [[[x,y]...]...]}.",
            "required": ["profile", "height"],
            "optional": {"z0": "number"},
        },
        "revolve": {
            "desc": "Revolve an (r, z) polyline around Z. Use r=0 to close on the axis.",
            "required": ["profile"],
            "optional": {"segments": "int (default 64)", "cap": "bool (default true)"},
        },
        "transform": {
            "desc": "Place a referenced object with translate/rotate/scale/mirror.",
            "required": ["target"],
            "optional": {"translate": "[x,y,z]", "rotate": "[rx,ry,rz] degrees",
                         "scale": "[x,y,z]", "mirror": "x|y|z"},
        },
        "union": {
            "desc": "Fuse several referenced objects into one part (mesh merge, no cut).",
            "required": ["parts"],
            "optional": {},
        },
        "boolean": {
            "desc": "Real boolean between referenced solids: a cut, a fuse or an intersection.",
            "required": ["parts"],
            "optional": {"op": "union | subtract | intersect (default union)"},
        },
        "round": {
            "desc": "Chamfer every convex edge of a referenced solid (stage A; planar faces only).",
            "required": ["target", "distance"],
            "optional": {"mode": "chamfer (default)"},
        },
        "sphere": {
            "desc": "UV sphere centred on the origin.",
            "required": ["radius"],
            "optional": {"segments": "int (default 32)", "rings": "int (default 16)"},
        },
        "torus": {
            "desc": "Torus around the Z axis.",
            "required": ["radius", "tube"],
            "optional": {"segments": "int (default 48)", "tube_segments": "int (default 24)"},
        },
        "prism": {
            "desc": "Regular prism: polygon of circumradius radius, extruded along Z.",
            "required": ["sides", "radius", "height"],
            "optional": {"z0": "number"},
        },
        "cone": {
            "desc": "Truncated cone. radius is the bottom radius, radius_top defaults to 0.",
            "required": ["radius", "height"],
            "optional": {"radius_top": "number (default 0)", "segments": "int (default 64)"},
        },
        "pattern": {
            "desc": "Repeat a referenced object. linear: axis + step. circular: rotate copies around centre.",
            "required": ["target", "mode", "count"],
            "optional": {"axis": "x|y|z (linear, default x)", "step": "number (linear, default 0)",
                         "center": "[x,y] or [x,y,z] (circular)", "start": "degrees (default 0)",
                         "sweep": "degrees (default 360)", "closed": "bool (default true)"},
        },
    },
    "ecad": {
        "device": {
            "desc": "A schematic device with pins. place is the top-left corner in mm.",
            "required": ["part", "pins"],
            "optional": {"label": "string", "place": "[x,y]", "size": "[w,h]",
                         "sheet": "sheet number, used for cross-page marks"},
        },
        "wire": {
            "desc": "Connect two pins. Endpoints are deviceId.pinId.",
            "required": ["from", "to"],
            "optional": {"net": "string"},
        },
        "terminal": {
            "desc": "Terminal block: same shape as a device, usually two pins.",
            "required": ["part", "pins"],
            "optional": {"label": "string (auto X1..Xn when absent)", "place": "[x,y]",
                         "size": "[w,h]", "sheet": "sheet number"},
        },
        "note": {
            "desc": "Free text on the sheet.",
            "required": ["text"],
            "optional": {"place": "[x,y]"},
        },
    },
    "draft": {
        "line": {
            "desc": "Straight segment from a to b.",
            "required": ["a", "b"],
            "optional": {"layer": "layer id"},
        },
        "polyline": {
            "desc": "Connected segments; set closed=true to close the loop.",
            "required": ["points"],
            "optional": {"layer": "layer id", "closed": "bool"},
        },
        "circle": {
            "desc": "Circle at centre c with radius r.",
            "required": ["c", "r"],
            "optional": {"layer": "layer id"},
        },
        "arc": {
            "desc": "Counter-clockwise arc, angles in degrees.",
            "required": ["c", "r", "start", "end"],
            "optional": {"layer": "layer id"},
        },
        "text": {
            "desc": "Single line text at point at.",
            "required": ["at", "text"],
            "optional": {"height": "number", "rotation": "degrees", "layer": "layer id"},
        },
        "dim": {
            "desc": "Dimension. linear/aligned use a and b; diameter/radius use target; angular uses center.",
            "required": [],
            "optional": {"kind": "linear | aligned | diameter | radius | angular (default linear)",
                         "a": "[x,y] (linear, aligned)", "b": "[x,y] (linear, aligned)",
                         "target": "circle or arc id (diameter, radius)",
                         "center": "[x,y] (angular)", "radius": "number (angular)",
                         "start": "degrees (angular)", "end": "degrees (angular)",
                         "angle": "degrees (diameter/radius)", "offset": "number", "text": "string override",
                         "tol": "string or [upper, lower]", "layer": "layer id"},
        },
        "spline": {
            "desc": "Catmull-Rom spline through points, emitted as a polyline.",
            "required": ["points"],
            "optional": {"resolution": "int per segment (default 12)", "closed": "bool",
                         "layer": "layer id"},
        },
        "hatch": {
            "desc": "Scanline hatch inside a polygon (or a list of polygons for holes).",
            "required": ["boundary"],
            "optional": {"spacing": "number (default 5)", "angle": "degrees (default 45)",
                         "layer": "layer id"},
        },
        "insert": {
            "desc": "Place a block defined in document.blocks. Supports translate, rotate, scale.",
            "required": ["block"],
            "optional": {"translate": "[x,y]", "rotate": "degrees", "scale": "number",
                         "origin": "[x,y] block base point", "layer": "layer id override"},
        },
        "frame": {
            "desc": "Drawing sheet frame with a title block (A0..A4).",
            "required": ["size"],
            "optional": {"landscape": "bool", "origin": "[x,y]", "fields": "dict of title fields",
                         "layer": "layer id"},
        },
        "leader": {
            "desc": "Leader: polyline through points, horizontal shoulder, text at the end.",
            "required": ["points", "text"],
            "optional": {"shoulder": "number (default 8)", "side": "1|-1", "height": "number",
                         "layer": "layer id"},
        },
        "pattern": {
            "desc": "Repeat a referenced draft object linearly (axis x|y + step) or rotated around a 2D centre.",
            "required": ["target", "mode", "count"],
            "optional": {"axis": "x|y (linear)", "step": "number", "center": "[x,y] (circular)",
                         "start": "degrees", "sweep": "degrees", "closed": "bool",
                         "layer": "layer id override"},
        },
    },
}

#: keys allowed inside the optional document-level ``spec`` block
SPEC_KEYS = ("bbox", "bbox_tol", "volume", "volume_tol", "min_thickness")


class Document:
    """Validated wrapper around the raw JSON dictionary."""

    def __init__(self, raw, strict=False):
        self.raw = raw if isinstance(raw, dict) else {}
        self.strict = bool(strict)
        self.report = Report()
        self.kind = None
        self.units = "mm"
        self.name = ""
        self.meta = {}
        self.objects = []
        self.layers = []
        self.blocks = {}
        self._by_id = {}
        self._validate_header()
        self._index()
        self.check_unknown_fields(SPECS.get(self.kind or "", {}))
        self.check_spec()

    # -- public ------------------------------------------------------------
    @property
    def ok(self):
        return self.report.ok

    def get(self, oid):
        return self._by_id.get(oid)

    def of_type(self, type_name):
        return [o for o in self.objects if o.get("type") == type_name]

    def ids(self):
        return [o.get("id") for o in self.objects]

    def scale(self):
        return FACTORS[self.units]

    # -- header ------------------------------------------------------------
    def _validate_header(self):
        raw = self.raw
        if not isinstance(raw, dict) or not raw:
            self.report.error("DOC.NOT_OBJECT", "document must be a non-empty JSON object")
            return
        schema = raw.get("schema")
        if not schema:
            self.report.error("DOC.SCHEMA_MISSING", "missing schema field",
                              hint='set "schema": "agentcad/1"')
        elif schema != SCHEMA:
            self.report.error("DOC.SCHEMA_UNSUPPORTED", "unsupported schema: %r" % (schema,),
                              hint="this build supports %s" % SCHEMA)
        kind = raw.get("kind")
        if not kind:
            self.report.error("DOC.KIND_MISSING", "missing kind field",
                              hint="kind must be one of: %s" % ", ".join(KINDS))
        elif kind not in KINDS:
            self.report.error("DOC.KIND_UNKNOWN", "unknown kind: %r" % (kind,),
                              hint="kind must be one of: %s" % ", ".join(KINDS))
        else:
            self.kind = kind
        units = raw.get("units", "mm")
        if units not in FACTORS:
            self.report.error("DOC.UNITS_UNKNOWN", "unknown unit: %r" % (units,),
                              hint="supported: %s" % ", ".join(sorted(FACTORS)))
        else:
            self.units = units
        self.name = str(raw.get("name", "")) or "untitled"
        self.meta = raw.get("meta", {}) if isinstance(raw.get("meta"), dict) else {}
        layers = raw.get("layers", [])
        if isinstance(layers, list):
            for layer in layers:
                if isinstance(layer, dict) and layer.get("id"):
                    self.layers.append(layer)
        blocks = raw.get("blocks", {})
        if isinstance(blocks, dict):
            for bid, members in blocks.items():
                if isinstance(members, list):
                    self.blocks[str(bid)] = [m for m in members if isinstance(m, dict)]
        objects = raw.get("objects")
        if not isinstance(objects, list):
            self.report.error("DOC.OBJECTS_MISSING", "objects must be a list",
                              hint='[{"id": "plate", "type": "extrude", ...}]')
            self.objects = []

    # -- objects -----------------------------------------------------------
    def _index(self):
        for i, obj in enumerate(self.raw.get("objects") or []):
            if not isinstance(obj, dict):
                self.report.error("OBJ.NOT_OBJECT", "objects[%i] is not an object" % i)
                continue
            oid = obj.get("id")
            if not oid:
                self.report.error("OBJ.ID_MISSING", "objects[%i] has no id" % i,
                                  hint="give every object a stable id")
                continue
            if not isinstance(oid, str) or not set(oid) <= ID_CHARS:
                self.report.error("OBJ.ID_INVALID",
                                  "invalid id %r" % (oid,),
                                  obj=str(oid),
                                  hint="allowed characters: letters, digits, underscore, dot, dash")
                continue
            if oid in self._by_id:
                self.report.error("OBJ.ID_DUPLICATE", "duplicate id %r" % (oid,), obj=oid)
                continue
            type_name = obj.get("type")
            if not type_name:
                self.report.error("OBJ.TYPE_MISSING", "%s has no type" % oid, obj=oid)
                continue
            allowed = SPECS.get(self.kind or "", {})
            if type_name not in allowed:
                self.report.error(
                    "OBJ.TYPE_UNKNOWN",
                    "%s has type %r which is not valid for kind %r" % (oid, type_name, self.kind),
                    obj=oid,
                    hint="valid types: %s" % ", ".join(sorted(allowed)) if allowed else "unknown kind",
                )
                continue
            self._by_id[oid] = obj
            self.objects.append(obj)

    # -- design intent -----------------------------------------------------
    def check_spec(self):
        """Validate the optional document-level spec block, structure only.

        Whether the numbers are met needs the mesh, so it is decided after the
        build; this pass only makes sure the block itself is well formed. An
        unknown key warns, and errors in strict mode like any other field.
        """
        spec = self.raw.get("spec")
        if spec is None:
            return
        if not isinstance(spec, dict):
            self.report.error("DOC.SPEC_TYPE", "spec must be an object", field="spec",
                              hint='{"bbox": [x, y, z], "volume": 1234.5}')
            return
        for key in spec:
            if key not in SPEC_KEYS:
                message = "spec.%s is not a documented field" % key
                hint = "known fields: %s" % ", ".join(SPEC_KEYS)
                if self.strict:
                    self.report.error("DOC.SPEC_UNKNOWN", message, field=key, hint=hint)
                else:
                    self.report.warn("DOC.SPEC_UNKNOWN", message, field=key, hint=hint)
        bbox = spec.get("bbox")
        if bbox is not None:
            ok = (isinstance(bbox, list) and len(bbox) == 3
                  and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in bbox))
            if not ok:
                self.report.error("DOC.SPEC_TYPE", "spec.bbox must be [x, y, z] numbers",
                                  field="bbox")
            elif any(v <= 0 for v in bbox):
                self.report.error("DOC.SPEC_RANGE", "spec.bbox entries must be positive",
                                  field="bbox")
        for key in ("bbox_tol", "volume", "volume_tol", "min_thickness"):
            value = spec.get(key)
            if value is None:
                continue
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                self.report.error("DOC.SPEC_TYPE", "spec.%s must be a number" % key, field=key)
            elif value < 0:
                self.report.error("DOC.SPEC_RANGE", "spec.%s must not be negative" % key, field=key)
            elif key in ("volume", "min_thickness") and value == 0:
                self.report.error("DOC.SPEC_RANGE", "spec.%s must be positive" % key, field=key)

    def check_unknown_fields(self, specs):
        """Report every undocumented object field, without silently dropping any.

        Non-strict mode keeps the legacy warning behaviour. Strict mode turns
        all unknown fields into errors so a misspelt parameter cannot silently
        change the geometry while the build still reports success.
        """
        found = 0
        for obj in self.objects:
            spec = specs.get(obj.get("type"))
            if not spec:
                continue
            known = set(spec.get("required") or []) | set(spec.get("optional") or {})
            known |= {"id", "type"}
            for key in obj.keys():
                if key in known:
                    continue
                close = difflib.get_close_matches(key, sorted(known), n=1, cutoff=0.75)
                data = {}
                if close:
                    data["known"] = close[0]
                    message = "%s.%s is not documented; did you mean %s?" % (
                        obj.get("id"), key, close[0])
                else:
                    message = "%s.%s is not a documented field" % (obj.get("id"), key)
                emit = self.report.error if self.strict else self.report.warn
                emit("OBJ.FIELD_UNKNOWN", message,
                     obj=obj.get("id"), field=key, data=data or None)
                found += 1
        return found

    # -- references --------------------------------------------------------
    def refs_of(self, obj):
        """Ids this object depends on."""
        type_name = obj.get("type")
        out = []
        if type_name in ("transform", "round"):
            if obj.get("target"):
                out.append(obj["target"])
        elif type_name in ("union", "boolean"):
            parts = obj.get("parts")
            if isinstance(parts, list):
                out.extend(p for p in parts if isinstance(p, str))
        elif type_name == "pattern":
            if obj.get("target"):
                out.append(obj["target"])
        return out

    def check_refs(self, valid_types):
        """Verify every reference exists and points at an allowed type."""
        for obj in self.objects:
            oid = obj.get("id")
            for ref in self.refs_of(obj):
                target = self._by_id.get(ref)
                if target is None:
                    self.report.error(
                        "OBJ.REF_UNKNOWN",
                        "%s references missing id %r" % (oid, ref),
                        obj=oid, field="target",
                        hint="ids currently defined: %s" % ", ".join(sorted(self._by_id))[:400],
                    )
                    continue
                types = valid_types.get(obj.get("type"), ())
                if types and target.get("type") not in types:
                    self.report.error(
                        "OBJ.REF_KIND",
                        "%s cannot reference a %s object" % (oid, target.get("type")),
                        obj=oid, field="target",
                        hint="allowed target types: %s" % ", ".join(sorted(types)),
                    )

    def topo_order(self):
        """Object ids with dependencies first. Raises ValueError on cycles."""
        order = []
        state = {}

        def visit(oid, trail):
            if state.get(oid) == 2:
                return
            if state.get(oid) == 1:
                raise ValueError("reference cycle: " + " -> ".join(trail + [oid]))
            state[oid] = 1
            obj = self._by_id.get(oid)
            if obj is not None:
                for ref in self.refs_of(obj):
                    if ref in self._by_id:
                        visit(ref, trail + [oid])
            state[oid] = 2
            order.append(oid)

        for obj in self.objects:
            visit(obj.get("id"), [])
        return order

    def roots(self):
        """Objects that no other object references."""
        used = set()
        for obj in self.objects:
            used.update(self.refs_of(obj))
        return [o for o in self.objects if o.get("id") not in used]


def _invalid_json(exc, strict):
    """A malformed document still has to come back as a document, not a traceback."""
    doc = Document({}, strict=strict)
    doc.report.errors = []
    doc.report.error("DOC.JSON_INVALID", "not valid JSON: %s" % exc,
                     hint="check for a truncated file, a trailing comma or a bad escape")
    return doc


def loads(text, strict=False):
    try:
        return Document(json.loads(text), strict=strict)
    except json.JSONDecodeError as exc:
        return _invalid_json(exc, strict)


def load(path, strict=False):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return Document(json.load(fh), strict=strict)
    except json.JSONDecodeError as exc:
        return _invalid_json(exc, strict)


def document_schema(strict=False):
    """Build JSON Schema 2020-12 from the same SPECS used by the validator.

    ``kind`` selects the allowed object variants. When ``strict`` is true,
    undocumented fields are rejected just like ``Document(..., strict=True)``.
    """
    defs = {}
    for kind, types in SPECS.items():
        variants = []
        for name, spec in types.items():
            if kind == "draft" and name == "dim":
                choices = [
                    (["linear", "aligned"], ["a", "b"]),
                    (["diameter", "radius"], ["target"]),
                    (["angular"], ["center"]),
                ]
            else:
                choices = [(None, list(spec.get("required") or []))]
            for kinds_for_choice, required in choices:
                properties = {"id": {"type": "string"}, "type": {"const": name}}
                for key, note in (spec.get("optional") or {}).items():
                    properties[key] = {"description": note}
                for key in required:
                    properties.setdefault(key, {})
                req = ["id", "type"] + list(required)
                if kinds_for_choice:
                    properties["kind"] = {"enum": kinds_for_choice}
                    if kinds_for_choice == ["diameter", "radius"] or kinds_for_choice == ["angular"]:
                        req.append("kind")
                required_keys = list(dict.fromkeys(req))
                variants.append({
                    "type": "object",
                    "required": required_keys,
                    "properties": properties,
                    "additionalProperties": not strict,
                })
        defs[kind] = {"oneOf": variants}

    root_properties = {
        "schema": {"const": SCHEMA},
        "kind": {"enum": list(KINDS)},
        "name": {"type": "string"},
        "units": {"enum": sorted(FACTORS)},
        "objects": {"type": "array"},
        "layers": {"type": "array"},
        "blocks": {"type": "object"},
        "meta": {"type": "object"},
        "spec": {
            "type": "object",
            "properties": {
                "bbox": {"type": "array", "items": {"type": "number"},
                         "minItems": 3, "maxItems": 3},
                "bbox_tol": {"type": "number"},
                "volume": {"type": "number"},
                "volume_tol": {"type": "number"},
                "min_thickness": {"type": "number"},
            },
            "additionalProperties": not strict,
        },
    }
    branches = []
    for kind in KINDS:
        props = dict(root_properties)
        props["kind"] = {"const": kind}
        props["objects"] = {
            "type": "array",
            "items": {"$ref": "#/$defs/" + kind},
        }
        branches.append({
            "type": "object",
            "required": ["schema", "kind", "objects"],
            "properties": props,
            "additionalProperties": not strict,
        })
    return {
        "schema": SCHEMA,
        "json_schema": {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "title": "K1CAD document",
            "oneOf": branches,
            "$defs": defs,
        },
    }


def describe():
    """Machine-readable capability listing: kinds, types, fields, codes."""
    from .diagnostics import CODES
    return {
        "schema": SCHEMA,
        "product": "k1cad",
        "kinds": {k: SPECS[k] for k in KINDS},
        "reference_rules": {
            "solid": {
                "transform.target": "any solid type",
                "union.parts": "any solid type",
            },
            "ecad": {"wire.from/to": "deviceId.pinId"},
            "draft": {"layer": "id declared in document.layers"},
        },
        "units": sorted(FACTORS),
        "outputs": {
            "solid": ["stl", "obj", "step"],
            "ecad": ["svg", "netlist.json", "bom.csv", "connections.csv"],
            "draft": ["dxf", "svg", "bounds.json"],
        },
        "codes": CODES,
        "spec": {
            "where": "document.spec, solid only, checked after the files are written",
            "fields": {
                "bbox": "[x, y, z] expected bounding box size, in document units",
                "bbox_tol": "absolute tolerance, default 0.5",
                "volume": "expected volume, document units cubed",
                "volume_tol": "absolute tolerance, default max(1e-3, 1e-4 * volume)",
                "min_thickness": "minimum equivalent wall thickness 2V/S, document units",
            },
            "codes": ["SPEC.BBOX_MISMATCH", "SPEC.VOLUME_MISMATCH", "SPEC.THIN_WALL"],
            "note": "a mismatch is a design failure: files are still written, ok turns false",
        },
        "strict": "Document(raw, strict=True) or --strict on validate/build rejects unknown fields",
        "delivery_ready": "ok is true and there are no warnings; external spec and kernel checks are still required",
        "cli": [
            "k1cad describe", "k1cad schema", "k1cad validate FILE [--strict]",
            "k1cad build FILE -o DIR [--strict]", "k1cad info FILE",
            "k1cad views FILE -o DIR", "k1cad batch TEMPLATE CSV -o DIR [--jobs N]",
            "k1cad inspect FILE -o DIR", "k1cad import-dxf FILE -o JSON [--build]",
            "k1cad import-step FILE [-o JSON] [--mesh STL]", "k1cad step FILE -o DIR",
            "k1cad mcp",
        ],
    }
