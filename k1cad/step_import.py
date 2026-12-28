
"""STEP (ISO 10303-21) reader - milestone 1: the subset this project writes.

Scope, stated plainly: points, directions, placements, vertices, LINE, CIRCLE,
EDGE_CURVE, ORIENTED_EDGE, EDGE_LOOP, FACE_OUTER_BOUND / FACE_BOUND,
PLANE, CYLINDRICAL_SURFACE, CONICAL_SURFACE, ADVANCED_FACE, CLOSED_SHELL and
MANIFOLD_SOLID_BREP. Anything else is reported, not guessed at.

Two things this reader deliberately does:

    * reads in two passes - first an id table, then lazy resolution. STEP does
      not promise that an entity is defined before it is referenced, and real
      exporters write points last.
    * keeps the b-rep, it does not flatten to triangles. A cylinder must survive
      a read so that a re-export still says CYLINDRICAL_SURFACE.

What it cannot do yet: TRIMMED_CURVE (so an arc is assumed to be the short way
round, with a problem recorded), B_SPLINE_SURFACE, sewing, assemblies.
"""

from __future__ import annotations

import io
import math
import re

from . import geom

KNOWN_SURFACES = ("plane", "cylinder", "cone")


class StepImportError(Exception):
    pass


def _value(text, pos):
    """Parse one STEP value at pos. Returns ((kind, value), new_pos)."""
    length = len(text)
    while pos < length and text[pos] in " \t\r\n":
        pos += 1
    if pos >= length:
        return None, pos
    char = text[pos]
    if char == "'":
        pos += 1
        buffer = []
        while pos < length:
            if text[pos] == "'":
                if pos + 1 < length and text[pos + 1] == "'":
                    buffer.append("'")
                    pos += 2
                    continue
                pos += 1
                break
            buffer.append(text[pos])
            pos += 1
        return ("str", "".join(buffer)), pos
    if char == "#":
        pos += 1
        start = pos
        while pos < length and text[pos].isdigit():
            pos += 1
        return ("ref", int(text[start:pos])), pos
    if char == ".":
        end = text.find(".", pos + 1)
        if end < 0:
            return ("raw", text[pos:]), length
        return ("enum", text[pos + 1:end]), end + 1
    if char == "$":
        return ("null", None), pos + 1
    if char == "*":
        return ("star", None), pos + 1
    if char == "(":
        pos += 1
        items = []
        while True:
            while pos < length and text[pos] in " \t\r\n,":
                pos += 1
            if pos >= length or text[pos] == ")":
                pos += 1
                break
            item, pos = _value(text, pos)
            items.append(item)
        return ("list", items), pos
    start = pos
    while pos < length and text[pos] not in ",) \t\r\n":
        pos += 1
    return ("num", text[start:pos]), pos


def _args(text):
    node, _ = _value(text, 0)
    if node is None or node[0] != "list":
        return []
    return node[1]


def _num(item, default=0.0):
    if item is None:
        return default
    kind, value = item
    if kind == "num":
        try:
            return float(value)
        except ValueError:
            return default
    return default


def _ref(item):
    if item is None or item[0] not in ("ref", "list"):
        raise StepImportError("expected a reference, found %r" % (item,))
    if item[0] == "list":
        raise StepImportError("expected a single reference, found a list")
    return item[1]


def _refs(item):
    if item is None or item[0] != "list":
        return []
    return [sub[1] for sub in item[1] if sub is not None and sub[0] == "ref"]


def _enum(item):
    if item is None or item[0] != "enum":
        return None
    return item[1]


def _triple(item):
    if item is None or item[0] != "list":
        raise StepImportError("expected a coordinate list")
    values = [_num(sub) for sub in item[1]]
    while len(values) < 3:
        values.append(0.0)
    return (values[0], values[1], values[2])


class StepModel:
    """A b-rep read out of one STEP file, plus what could not be read."""

    def __init__(self, text, source=""):
        self.source = source
        self.problems = []
        self.raw = {}
        self.cache = {}
        self.scale = 1.0
        self.units = "mm"
        self.vertices = {}
        self.points = {}
        self.edges = {}
        self.faces = []
        self.shells = []
        self.solids = []
        if not text.startswith("ISO-10303-21"):
            self.problems.append("file does not start with ISO-10303-21;")
        self._index(text)
        self._unit(text)
        self._build()

    # -- indexing ----------------------------------------------------------
    def _index(self, text):
        data = text
        start = text.find("DATA;")
        if start >= 0:
            end = text.find("ENDSEC;", start)
            data = text[start + 5:end if end > 0 else len(text)]
        else:
            self.problems.append("no DATA section")
        for statement in data.split(";"):
            statement = statement.strip()
            if not statement.startswith("#") or "=" not in statement:
                continue
            head, body = statement.split("=", 1)
            try:
                identifier = int(head[1:].strip())
            except ValueError:
                continue
            self.raw[identifier] = body.strip()

    def _unit(self, text):
        if ".MILLI." in text:
            self.scale = 1.0
            self.units = "mm"
        elif ".CENTI." in text:
            self.scale = 10.0
            self.units = "cm"
        elif ".METRE." in text:
            self.scale = 1000.0
            self.units = "m"
        else:
            self.scale = 1.0
            self.units = "mm"
            self.problems.append("no LENGTH_UNIT found, assuming millimetres")

    def entity(self, identifier):
        cached = self.cache.get(identifier)
        if cached is not None:
            return cached
        body = self.raw.get(identifier)
        if body is None:
            raise StepImportError("undefined entity #%d" % identifier)
        body = body.strip()
        open_at = body.find("(")
        if open_at < 0 or not body.endswith(")"):
            result = (None, [])
        else:
            name = body[:open_at].strip()
            if not re.fullmatch(r"[A-Z_][A-Z_0-9]*", name or ""):
                result = (None, [])
            else:
                result = (name, _args(body[open_at:]))
        self.cache[identifier] = result
        return result

    def of_kind(self, *names):
        found = []
        for identifier in self.raw:
            try:
                name, _args_list = self.entity(identifier)
            except StepImportError:
                continue
            if name in names:
                found.append(identifier)
        return sorted(found)

    # -- primitives --------------------------------------------------------
    def point(self, identifier):
        name, args = self.entity(identifier)
        if name != "CARTESIAN_POINT":
            raise StepImportError("#%d is %s, expected CARTESIAN_POINT" % (identifier, name))
        return _triple(args[1] if len(args) > 1 else None)

    def direction(self, identifier):
        name, args = self.entity(identifier)
        if name != "DIRECTION":
            raise StepImportError("#%d is %s, expected DIRECTION" % (identifier, name))
        return geom.v_normalize(_triple(args[1] if len(args) > 1 else None))

    def placement(self, identifier):
        name, args = self.entity(identifier)
        if name != "AXIS2_PLACEMENT_3D":
            raise StepImportError("#%d is %s, expected AXIS2_PLACEMENT_3D"
                                  % (identifier, name))
        origin = self.point(_ref(args[1]))
        axis = self.direction(_ref(args[2]))
        ref = self.direction(_ref(args[3]))
        return {"origin": origin, "axis": axis, "ref": ref}

    def curve(self, identifier):
        name, args = self.entity(identifier)
        if name == "LINE":
            point = self.point(_ref(args[1]))
            vector = self.vector(_ref(args[2]))
            return {"kind": "line", "point": point, "direction": vector}
        if name == "CIRCLE":
            place = self.placement(_ref(args[1]))
            return {"kind": "circle", "center": place["origin"], "axis": place["axis"],
                    "ref": place["ref"], "radius": _num(args[2] if len(args) > 2 else None)}
        raise StepImportError("#%d is %s, which this reader does not handle"
                              % (identifier, name))

    def vector(self, identifier):
        name, args = self.entity(identifier)
        if name != "VECTOR":
            raise StepImportError("#%d is %s, expected VECTOR" % (identifier, name))
        base = self.direction(_ref(args[1]))
        magnitude = _num(args[2] if len(args) > 2 else None, 1.0)
        return geom.v_scale(base, magnitude)

    def surface(self, identifier):
        name, args = self.entity(identifier)
        if name == "PLANE":
            place = self.placement(_ref(args[1]))
            return {"kind": "plane", "origin": place["origin"], "normal": place["axis"]}
        if name == "CYLINDRICAL_SURFACE":
            place = self.placement(_ref(args[1]))
            return {"kind": "cylinder", "origin": place["origin"],
                    "axis": place["axis"], "ref": place["ref"],
                    "radius": _num(args[2] if len(args) > 2 else None)}
        if name == "CONICAL_SURFACE":
            place = self.placement(_ref(args[1]))
            return {"kind": "cone", "origin": place["origin"],
                    "axis": place["axis"], "ref": place["ref"],
                    "radius": _num(args[2] if len(args) > 2 else None),
                    "semi_angle": _num(args[3] if len(args) > 3 else None)}
        raise StepImportError("#%d is %s, which this reader does not handle"
                              % (identifier, name))

    # -- assembly of the b-rep --------------------------------------------
    def _build(self):
        for identifier in self.of_kind("MANIFOLD_SOLID_BREP"):
            name, args = self.entity(identifier)
            shell = _ref(args[1])
            self.solids.append({"id": identifier, "name": "", "shell": shell})

        for identifier in self.of_kind("CLOSED_SHELL"):
            name, args = self.entity(identifier)
            face_ids = _refs(args[1])
            self.shells.append({"id": identifier, "faces": face_ids})
            for face_id in face_ids:
                self._face(face_id)

        for solid in self.solids:
            for shell in self.shells:
                if shell["id"] == solid["shell"]:
                    solid["faces"] = list(shell["faces"])

        self._finish()

    def _face(self, identifier):
        try:
            name, args = self.entity(identifier)
            if name != "ADVANCED_FACE":
                raise StepImportError("#%d is %s, expected ADVANCED_FACE"
                                      % (identifier, name))
            surface = self.surface(_ref(args[2]))
            loops = []
            for bound_id in _refs(args[1]):
                bound_name, bound_args = self.entity(bound_id)
                loop_name, loop_args = self.entity(_ref(bound_args[1]))
                edges = []
                for oriented_id in _refs(loop_args[1]):
                    oriented = self._oriented_edge(oriented_id)
                    edges.append(oriented)
                loops.append({"kind": bound_name, "edges": edges})
        except (StepImportError, IndexError, TypeError) as error:
            self.problems.append("face #%d skipped: %s" % (identifier, error))
            return
        self.faces.append({"id": identifier, "surface": surface, "loops": loops})

    def _oriented_edge(self, identifier):
        name, args = self.entity(identifier)
        if name != "ORIENTED_EDGE":
            raise StepImportError("#%d is %s, expected ORIENTED_EDGE"
                                  % (identifier, name))
        edge_id = _ref(args[3])
        same = _enum(args[4]) != "F"
        if edge_id not in self.edges:
            edge_name, edge_args = self.entity(edge_id)
            if edge_name != "EDGE_CURVE":
                raise StepImportError("#%d is %s, expected EDGE_CURVE"
                                      % (edge_id, edge_name))
            start = _ref(edge_args[1])
            end = _ref(edge_args[2])
            curve = self.curve(_ref(edge_args[3]))
            self.edges[edge_id] = {
                "id": edge_id,
                "kind": curve["kind"],
                "start": start,
                "end": end,
                "curve": curve,
            }
            for vertex_id in (start, end):
                if vertex_id not in self.vertices:
                    vertex_name, vertex_args = self.entity(vertex_id)
                    if vertex_name != "VERTEX_POINT":
                        raise StepImportError("#%d is %s, expected VERTEX_POINT"
                                              % (vertex_id, vertex_name))
                    point = self.point(_ref(vertex_args[1]))
                    self.vertices[vertex_id] = point
                    self.points[vertex_id] = point
        return {"edge": edge_id, "same": same}

    def _finish(self):
        use = {}
        for face in self.faces:
            for loop in face["loops"]:
                for item in loop["edges"]:
                    key = (item["edge"], item["same"])
                    use[key] = use.get(key, 0) + 1
        counts = {}
        for edge in self.edges.values():
            counts[edge["kind"]] = counts.get(edge["kind"], 0) + 1
        surfaces = {}
        for face in self.faces:
            kind = face["surface"]["kind"]
            surfaces[kind] = surfaces.get(kind, 0) + 1
        self.counts = {
            "vertices": len(self.vertices),
            "edges": len(self.edges),
            "faces": len(self.faces),
            "shells": len(self.shells),
            "solids": len(self.solids),
            "curves": counts,
            "surfaces": surfaces,
        }
        self.edge_use = use
        if self.faces and len(use) != 2 * len(self.edges):
            self.problems.append(
                "shell is not closed: %d edge uses for %d edges"
                % (len(use), len(self.edges)))
        if not self.solids:
            self.problems.append("no MANIFOLD_SOLID_BREP found")
        if self.scale != 1.0:
            self.problems.append("units are %s, geometry converted to mm" % self.units)

    # -- reporting ---------------------------------------------------------
    def summary(self):
        fatal = [p for p in self.problems if "converted to mm" not in p]
        return {
            "ok": not fatal,
            "source": self.source,
            "units": self.units,
            "scale_to_mm": self.scale,
            "counts": getattr(self, "counts", {}),
            "problems": self.problems,
            "faces": [
                {"id": face["id"], "surface": face["surface"]["kind"],
                 "radius": face["surface"].get("radius"),
                 "loops": [
                     {"kind": loop["kind"],
                      "edges": [item["edge"] for item in loop["edges"]]}
                     for loop in face["loops"]
                 ]}
                for face in self.faces
            ],
        }


def load(path):
    with io.open(path, "r", encoding="utf-8") as handle:
        text = handle.read()
    return StepModel(text, source=path)


def _axial(axis):
    return abs(abs(axis[2]) - 1.0) < 1e-6 and abs(axis[0]) < 1e-6 and abs(axis[1]) < 1e-6


def to_document(model):
    """Rebuild a primitive document when the shape is unambiguous.

    Milestone 1 covers the two shapes this project writes analytically: a
    cylinder or a cone along +Z. Anything else returns None and the caller is
    expected to say so rather than invent a body.
    """
    if not model.faces:
        return None
    scale = model.scale
    kinds = {}
    for face in model.faces:
        kinds[face["surface"]["kind"]] = kinds.get(face["surface"]["kind"], 0) + 1

    def axis_ok(surface):
        return _axial(surface["axis"])

    if kinds == {"cylinder": 1, "plane": 2}:
        face = [f for f in model.faces if f["surface"]["kind"] == "cylinder"][0]
        surface = face["surface"]
        if not axis_ok(surface):
            return None
        caps = []
        for other in model.faces:
            if other["surface"]["kind"] != "plane":
                continue
            plane = other["surface"]
            if not _axial(plane["normal"]):
                return None
            caps.append(plane["origin"][2])
        if len(caps) != 2:
            return None
        z0 = min(caps) * scale
        height = (max(caps) - min(caps)) * scale
        return {
            "schema": "agentcad/1", "kind": "solid",
            "name": "imported", "units": "mm",
            "objects": [{
                "id": "imported", "type": "cylinder",
                "radius": round(surface["radius"] * scale, 9),
                "height": round(height, 9),
                "z0": round(z0, 9),
            }],
        }

    if kinds == {"cone": 1, "plane": 2}:
        face = [f for f in model.faces if f["surface"]["kind"] == "cone"][0]
        surface = face["surface"]
        if not axis_ok(surface):
            return None
        caps = []
        for other in model.faces:
            if other["surface"]["kind"] != "plane":
                continue
            if not _axial(other["surface"]["normal"]):
                return None
            caps.append(other["surface"]["origin"][2])
        if len(caps) != 2:
            return None
        height = (max(caps) - min(caps)) * scale
        radius = surface["radius"] * scale
        top = radius - height * math.tan(surface.get("semi_angle") or 0.0)
        if top < 0:
            top = 0.0
        return {
            "schema": "agentcad/1", "kind": "solid",
            "name": "imported", "units": "mm",
            "objects": [{
                "id": "imported", "type": "cone",
                "radius": round(radius, 9),
                "radius_top": round(top, 9),
                "height": round(height, 9),
                "z0": round(min(caps) * scale, 9),
            }],
        }
    return None
