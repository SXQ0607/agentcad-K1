
"""STEP (ISO 10303-21) writer for polyhedral b-reps.

The file is AP214 (AUTOMOTIVE_DESIGN) with the smallest entity set a reader
needs: product/definition scaffolding, one ADVANCED_FACE per planar face, one
CLOSED_SHELL, one MANIFOLD_SOLID_BREP.

What is exact and what is not
    * topology is exact: faces, loops, shared edges and vertices come from
      Brep, so a reader sees real faces rather than a triangle soup.
    * surfaces are planar. A cylinder is exported as its facet ring, so the
      radius is right to the facet tolerance and the surface type is PLANE,
      not CYLINDRICAL_SURFACE. Analytic surfaces are the next milestone.
    * units are millimetres, angles radians, uncertainty 1e-6 mm.

check_step() re-reads the file and verifies structure: header, closed data
section, unique ids, every reference resolving, balanced parentheses, and the
presence of the b-rep entities. It proves the file is well formed, not that a
particular commercial kernel accepts it.
"""

from __future__ import annotations

import io
import os
import re

from .. import geom


def _real(value):
    text = "%.6f" % float(value)
    if text == "-0.000000":
        text = "0.000000"
    return text


def _coords(point):
    return "(%s,%s,%s)" % (_real(point[0]), _real(point[1]), _real(point[2]))


def _text(value):
    return str(value).replace("'", "''")


def _perpendicular(n):
    if abs(n[0]) < 0.9:
        ref = geom.v_cross(n, (1.0, 0.0, 0.0))
    else:
        ref = geom.v_cross(n, (0.0, 1.0, 0.0))
    return geom.v_normalize(ref)


class _Writer:
    def __init__(self, brep, name):
        self.brep = brep
        self.name = name
        self.entities = []
        self.next_id = 1
        self.points = {}
        self.directions = {}
        self.vectors = {}
        self.vertices = {}
        self.edges = {}

    def emit(self, text):
        eid = self.next_id
        self.next_id += 1
        self.entities.append("#%d=%s;" % (eid, text))
        return eid

    # -- geometry helpers ---------------------------------------------------
    def point(self, p):
        key = (round(float(p[0]), 6), round(float(p[1]), 6), round(float(p[2]), 6))
        got = self.points.get(key)
        if got is None:
            got = self.emit("CARTESIAN_POINT('',%s)" % _coords(p))
            self.points[key] = got
        return got

    def direction(self, d):
        unit = geom.v_normalize((float(d[0]), float(d[1]), float(d[2])))
        key = (round(unit[0], 6), round(unit[1], 6), round(unit[2], 6))
        got = self.directions.get(key)
        if got is None:
            got = self.emit("DIRECTION('',%s)" % _coords(unit))
            self.directions[key] = got
        return got

    def vector(self, d):
        did = self.direction(d)
        got = self.vectors.get(did)
        if got is None:
            got = self.emit("VECTOR('',#%d,1.)" % did)
            self.vectors[did] = got
        return got

    def vertex(self, p):
        key = (round(float(p[0]), 6), round(float(p[1]), 6), round(float(p[2]), 6))
        got = self.vertices.get(key)
        if got is None:
            got = self.emit("VERTEX_POINT('',#%d)" % self.point(p))
            self.vertices[key] = got
        return got

    def placement(self, origin, axis, ref):
        return self.emit("AXIS2_PLACEMENT_3D('',#%d,#%d,#%d)"
                         % (self.point(origin), self.direction(axis), self.direction(ref)))

    # -- topology ----------------------------------------------------------
    def edge_curve(self, a, b):
        """Return (edge id, forward key) for the edge between vertices a and b.

        The cache is keyed by coordinates, not by indices: an assembly switches
        self.brep between parts, and index 0 is a different point in each of
        them. The forward key is the direction the EDGE_CURVE was written in, so
        oriented_edge() can decide .T. / .F. without trusting index order.
        """
        pa = self.brep.vertices[a]
        pb = self.brep.vertices[b]
        ka = (round(pa[0], 6), round(pa[1], 6), round(pa[2], 6))
        kb = (round(pb[0], 6), round(pb[1], 6), round(pb[2], 6))
        key = (ka, kb) if ka < kb else (kb, ka)
        got = self.edges.get(key)
        if got is not None:
            return got
        va = self.vertex(pa)
        vb = self.vertex(pb)
        line = self.emit("LINE('',#%d,#%d)" % (self.point(pa), self.vector(geom.v_sub(pb, pa))))
        got = (self.emit("EDGE_CURVE('',#%d,#%d,#%d,.T.)" % (va, vb, line)), (ka, kb))
        self.edges[key] = got
        return got

    def oriented_edge(self, a, b):
        curve, forward = self.edge_curve(a, b)
        pa = self.brep.vertices[a]
        pb = self.brep.vertices[b]
        ka = (round(pa[0], 6), round(pa[1], 6), round(pa[2], 6))
        kb = (round(pb[0], 6), round(pb[1], 6), round(pb[2], 6))
        same = (ka, kb) == forward
        return self.emit("ORIENTED_EDGE('',*,*,#%d,%s)" % (curve, ".T." if same else ".F."))

    def face(self, face):
        bounds = []
        for position, loop in enumerate(face.loops):
            count = len(loop)
            oriented = [self.oriented_edge(loop[i], loop[(i + 1) % count])
                        for i in range(count)]
            edge_loop = self.emit("EDGE_LOOP('',(%s))"
                                  % ",".join("#%d" % oid for oid in oriented))
            if position == 0:
                bounds.append(self.emit("FACE_OUTER_BOUND('',#%d,.T.)" % edge_loop))
            else:
                bounds.append(self.emit("FACE_BOUND('',#%d,.T.)" % edge_loop))
        origin = self.brep.vertices[face.loops[0][0]]
        plane = self.emit("PLANE('',#%d)"
                          % self.placement(origin, face.normal,
                                           _perpendicular(face.normal)))
        return self.emit("ADVANCED_FACE('',(%s),#%d,.T.)"
                         % (",".join("#%d" % b for b in bounds), plane))


def write_step(path, brep, name="", author="", organisation="", version="", timestamp=None):
    """Write one b-rep as an AP214 STEP file. Returns a small statistics dict."""
    if timestamp is None:
        import datetime
        timestamp = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    label = name or "part"
    writer = _Writer(brep, label)

    context = writer.emit("APPLICATION_CONTEXT('automotive design')")
    writer.emit("APPLICATION_PROTOCOL_DEFINITION('international standard',"
                "'automotive_design',2000,#%d)" % context)
    product_context = writer.emit("PRODUCT_CONTEXT('',#%d,'mechanical')" % context)
    product = writer.emit("PRODUCT('%s','%s','',(#%d))"
                          % (_text(label), _text(label), product_context))
    formation = writer.emit("PRODUCT_DEFINITION_FORMATION('','',#%d)" % product)
    definition_context = writer.emit("PRODUCT_DEFINITION_CONTEXT('part definition',"
                                     "#%d,'design')" % context)
    definition = writer.emit("PRODUCT_DEFINITION('design','',#%d,#%d)"
                             % (formation, definition_context))
    definition_shape = writer.emit("PRODUCT_DEFINITION_SHAPE('','',#%d)" % definition)

    length_unit = writer.emit("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    angle_unit = writer.emit("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    solid_angle_unit = writer.emit("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    uncertainty = writer.emit("UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-06),"
                              "#%d,'distance_accuracy_value','')" % length_unit)
    representation_context = writer.emit(
        "(GEOMETRIC_REPRESENTATION_CONTEXT(3)"
        "GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#%d))"
        "GLOBAL_UNIT_ASSIGNED_CONTEXT((#%d,#%d,#%d))"
        "REPRESENTATION_CONTEXT('',''))"
        % (uncertainty, length_unit, angle_unit, solid_angle_unit))

    faces = [writer.face(face) for face in brep.faces]
    shell = writer.emit("CLOSED_SHELL('',(%s))"
                        % ",".join("#%d" % fid for fid in faces))
    solid = writer.emit("MANIFOLD_SOLID_BREP('%s',#%d)" % (_text(label), shell))
    axes = writer.placement((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))
    representation = writer.emit(
        "ADVANCED_BREP_SHAPE_REPRESENTATION('%s',(#%d,#%d),#%d)"
        % (_text(label), solid, axes, representation_context))
    writer.emit("SHAPE_DEFINITION_REPRESENTATION(#%d,#%d)" % (definition_shape, representation))

    header = "\n".join([
        "ISO-10303-21;",
        "HEADER;",
        "FILE_DESCRIPTION(('K1CAD polyhedral b-rep'),'2;1');",
        "FILE_NAME('%s','%s',('%s'),('%s'),'k1cad %s','k1cad','');"
        % (_text(label), timestamp, _text(author), _text(organisation), _text(version)),
        "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));",
        "ENDSEC;",
        "DATA;",
    ])
    body = "\n".join(header.split("\n") + writer.entities + [
        "ENDSEC;",
        "END-ISO-10303-21;",
    ]) + "\n"
    folder = os.path.dirname(os.path.abspath(path))
    if folder and not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(body)
    return {
        "entities": len(writer.entities),
        "faces": len(faces),
        "bytes": len(body.encode("utf-8")),
    }


def write_step_assembly(path, parts, name="", author="", organisation="",
                        version="", timestamp=None):
    """Write several b-reps as one AP214 assembly.

    Each part keeps its own PRODUCT, definition and shape, and one
    NEXT_ASSEMBLY_USAGE_OCCURRENCE connects it to the assembly definition with a
    CONTEXT_DEPENDENT_SHAPE_REPRESENTATION. A reader therefore shows a tree with
    names instead of one anonymous blob.

    Geometry is written in world coordinates and every part placement is the
    identity: the tree says what the parts are called and that they are used,
    not where each one was moved to. Feeding real transforms through is the
    next step, and docs/STEP.md says so.
    """
    if timestamp is None:
        import datetime
        timestamp = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    if not parts:
        raise ValueError("an assembly needs at least one part")
    label = name or "assembly"
    writer = _Writer(parts[0][1], label)

    context = writer.emit("APPLICATION_CONTEXT('automotive design')")
    writer.emit("APPLICATION_PROTOCOL_DEFINITION('international standard',"
                "'automotive_design',2000,#%d)" % context)
    product_context = writer.emit("PRODUCT_CONTEXT('',#%d,'mechanical')" % context)
    definition_context = writer.emit("PRODUCT_DEFINITION_CONTEXT('part definition',"
                                     "#%d,'design')" % context)

    length_unit = writer.emit("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    angle_unit = writer.emit("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    solid_angle_unit = writer.emit("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    uncertainty = writer.emit("UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-06),"
                              "#%d,'distance_accuracy_value','')" % length_unit)
    representation_context = writer.emit(
        "(GEOMETRIC_REPRESENTATION_CONTEXT(3)"
        "GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#%d))"
        "GLOBAL_UNIT_ASSIGNED_CONTEXT((#%d,#%d,#%d))"
        "REPRESENTATION_CONTEXT('',''))"
        % (uncertainty, length_unit, angle_unit, solid_angle_unit))

    identity = writer.placement((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))
    asm_product = writer.emit("PRODUCT('%s','%s','',(#%d))"
                              % (_text(label), _text(label), product_context))
    asm_formation = writer.emit("PRODUCT_DEFINITION_FORMATION('','',#%d)" % asm_product)
    asm_definition = writer.emit("PRODUCT_DEFINITION('design','',#%d,#%d)"
                                 % (asm_formation, definition_context))
    asm_shape = writer.emit("PRODUCT_DEFINITION_SHAPE('','',#%d)" % asm_definition)
    asm_rep = writer.emit("SHAPE_REPRESENTATION('%s',(#%d),#%d)"
                          % (_text(label), identity, representation_context))
    writer.emit("SHAPE_DEFINITION_REPRESENTATION(#%d,#%d)" % (asm_shape, asm_rep))

    counts = {"faces": 0, "parts": 0}
    for index, (part_name, brep) in enumerate(parts, start=1):
        text = _text(part_name or ("part_%02d" % index))
        writer.brep = brep
        product = writer.emit("PRODUCT('%s','%s','',(#%d))" % (text, text, product_context))
        formation = writer.emit("PRODUCT_DEFINITION_FORMATION('','',#%d)" % product)
        definition = writer.emit("PRODUCT_DEFINITION('design','',#%d,#%d)"
                                 % (formation, definition_context))
        shape = writer.emit("PRODUCT_DEFINITION_SHAPE('','',#%d)" % definition)
        faces = [writer.face(face) for face in brep.faces]
        counts["faces"] += len(faces)
        counts["parts"] += 1
        shell = writer.emit("CLOSED_SHELL('',(%s))"
                            % ",".join("#%d" % fid for fid in faces))
        solid = writer.emit("MANIFOLD_SOLID_BREP('%s',#%d)" % (text, shell))
        axes = writer.placement((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))
        rep = writer.emit("ADVANCED_BREP_SHAPE_REPRESENTATION('%s',(#%d,#%d),#%d)"
                          % (text, solid, axes, representation_context))
        writer.emit("SHAPE_DEFINITION_REPRESENTATION(#%d,#%d)" % (shape, rep))
        writer.emit("NEXT_ASSEMBLY_USAGE_OCCURRENCE('%d','%s','',#%d,#%d,$)"
                    % (index, text, asm_definition, definition))
        transform = writer.emit("ITEM_DEFINED_TRANSFORMATION('','',#%d,#%d)"
                                % (axes, identity))
        relation = writer.emit(
            "(REPRESENTATION_RELATIONSHIP('','',#%d,#%d)"
            "REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION(#%d)"
            "SHAPE_REPRESENTATION_RELATIONSHIP())"
            % (rep, asm_rep, transform))
        writer.emit("CONTEXT_DEPENDENT_SHAPE_REPRESENTATION(#%d,#%d)"
                    % (relation, shape))

    header = "\n".join([
        "ISO-10303-21;",
        "HEADER;",
        "FILE_DESCRIPTION(('K1CAD polyhedral assembly'),'2;1');",
        "FILE_NAME('%s','%s',('%s'),('%s'),'k1cad %s','k1cad','');"
        % (_text(label), timestamp, _text(author), _text(organisation), _text(version)),
        "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));",
        "ENDSEC;",
        "DATA;",
    ])
    body = "\n".join(header.split("\n") + writer.entities + [
        "ENDSEC;",
        "END-ISO-10303-21;",
    ]) + "\n"
    folder = os.path.dirname(os.path.abspath(path))
    if folder and not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(body)
    return {"entities": len(writer.entities), "faces": counts["faces"],
            "parts": counts["parts"], "bytes": len(body.encode("utf-8"))}


def check_step(path):
    """Structural self check of a written STEP file."""
    with io.open(path, "r", encoding="utf-8") as handle:
        text = handle.read()
    problems = []
    if not text.startswith("ISO-10303-21;"):
        problems.append("file does not start with ISO-10303-21;")
    stripped = text.rstrip()
    if not stripped.endswith("END-ISO-10303-21;"):
        problems.append("file does not end with END-ISO-10303-21;")
    if "DATA;" not in text:
        problems.append("missing DATA section")
    if text.count("(") != text.count(")"):
        problems.append("unbalanced parentheses")
    defined = [int(m.group(1)) for m in re.finditer(r"(?m)^#(\d+)=", text)]
    seen = set()
    duplicates = sorted({i for i in defined if i in seen or seen.add(i)})
    if duplicates:
        problems.append("duplicate entity ids: %s" % duplicates[:5])
    referenced = {int(m.group(1)) for m in re.finditer(r"#(\d+)", text)}
    missing = sorted(referenced - set(defined))
    if missing:
        problems.append("references to undefined ids: %s" % missing[:5])
    counts = {}
    for key in ("ADVANCED_FACE", "EDGE_CURVE", "ORIENTED_EDGE", "EDGE_LOOP",
                "CLOSED_SHELL", "MANIFOLD_SOLID_BREP", "ADVANCED_BREP_SHAPE_REPRESENTATION",
                "CYLINDRICAL_SURFACE", "CONICAL_SURFACE", "CIRCLE",
                "NEXT_ASSEMBLY_USAGE_OCCURRENCE", "CONTEXT_DEPENDENT_SHAPE_REPRESENTATION"):
        counts[key] = text.count(key)
    if not counts["MANIFOLD_SOLID_BREP"]:
        problems.append("no MANIFOLD_SOLID_BREP")
    if not counts["CLOSED_SHELL"]:
        problems.append("no CLOSED_SHELL")
    if counts["ADVANCED_FACE"] == 0:
        problems.append("no ADVANCED_FACE")
    return {
        "ok": not problems,
        "problems": problems,
        "counts": counts,
        "entities": len(defined),
        "bytes": len(text.encode("utf-8")),
    }


class _AnalyticWriter(_Writer):
    """Same scaffolding as _Writer, plus exact surfaces and circle edges."""

    def __init__(self, brep, name):
        _Writer.__init__(self, {"vertices": brep["vertices"], "faces": []}, name)
        self.model = brep
        self.edge_ids = {}

    def surface(self, spec):
        kind = spec["kind"]
        if kind == "plane":
            return self.emit("PLANE('',#%d)"
                             % self.placement(spec["origin"], spec["normal"],
                                              _perpendicular(spec["normal"])))
        if kind == "cylinder":
            place = self.placement(spec["origin"], spec["axis"], spec["ref"])
            return self.emit("CYLINDRICAL_SURFACE('',#%d,%s)"
                             % (place, _real(spec["radius"])))
        if kind == "cone":
            place = self.placement(spec["origin"], spec["axis"], spec["ref"])
            return self.emit("CONICAL_SURFACE('',#%d,%s,%s)"
                             % (place, _real(spec["radius"]), _real(spec["semi_angle"])))
        raise ValueError("unknown surface kind %r" % (kind,))

    def analytic_edge(self, index):
        got = self.edge_ids.get(index)
        if got is not None:
            return got
        edge = self.model["edges"][index]
        if edge["kind"] == "line":
            pa = self.model["vertices"][edge["a"]]
            pb = self.model["vertices"][edge["b"]]
            line = self.emit("LINE('',#%d,#%d)"
                             % (self.point(pa), self.vector(geom.v_sub(pb, pa))))
            got = self.emit("EDGE_CURVE('',#%d,#%d,#%d,.T.)"
                            % (self.vertex(pa), self.vertex(pb), line))
        else:
            place = self.placement(edge["center"], edge["axis"], edge["ref"])
            circle = self.emit("CIRCLE('',#%d,%s)" % (place, _real(edge["radius"])))
            point = self.model["vertices"][edge["a"]]
            vertex = self.vertex(point)
            got = self.emit("EDGE_CURVE('',#%d,#%d,#%d,.T.)" % (vertex, vertex, circle))
        self.edge_ids[index] = got
        return got

    def analytic_face(self, face):
        bounds = []
        for position, loop in enumerate(face["loops"]):
            oriented = []
            for (index, same) in loop:
                curve = self.analytic_edge(index)
                oriented.append(self.emit("ORIENTED_EDGE('',*,*,#%d,%s)"
                                          % (curve, ".T." if same else ".F.")))
            edge_loop = self.emit("EDGE_LOOP('',(%s))"
                                  % ",".join("#%d" % oid for oid in oriented))
            name = "FACE_OUTER_BOUND" if position == 0 else "FACE_BOUND"
            bounds.append(self.emit("%s('',#%d,.T.)" % (name, edge_loop)))
        surface = self.surface(face["surface"])
        return self.emit("ADVANCED_FACE('',(%s),#%d,.T.)"
                         % (",".join("#%d" % b for b in bounds), surface))


def write_step_analytic(path, brep, name="", author="", organisation="",
                        version="", timestamp=None):
    """Write an analytic b-rep (exact cylinders, cones, planes)."""
    if timestamp is None:
        import datetime
        timestamp = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    label = name or "part"
    writer = _AnalyticWriter(brep, label)

    context = writer.emit("APPLICATION_CONTEXT('automotive design')")
    writer.emit("APPLICATION_PROTOCOL_DEFINITION('international standard',"
                "'automotive_design',2000,#%d)" % context)
    product_context = writer.emit("PRODUCT_CONTEXT('',#%d,'mechanical')" % context)
    product = writer.emit("PRODUCT('%s','%s','',(#%d))"
                          % (_text(label), _text(label), product_context))
    formation = writer.emit("PRODUCT_DEFINITION_FORMATION('','',#%d)" % product)
    definition_context = writer.emit("PRODUCT_DEFINITION_CONTEXT('part definition',"
                                     "#%d,'design')" % context)
    definition = writer.emit("PRODUCT_DEFINITION('design','',#%d,#%d)"
                             % (formation, definition_context))
    definition_shape = writer.emit("PRODUCT_DEFINITION_SHAPE('','',#%d)" % definition)

    length_unit = writer.emit("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")
    angle_unit = writer.emit("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    solid_angle_unit = writer.emit("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    uncertainty = writer.emit("UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-06),"
                              "#%d,'distance_accuracy_value','')" % length_unit)
    representation_context = writer.emit(
        "(GEOMETRIC_REPRESENTATION_CONTEXT(3)"
        "GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#%d))"
        "GLOBAL_UNIT_ASSIGNED_CONTEXT((#%d,#%d,#%d))"
        "REPRESENTATION_CONTEXT('',''))"
        % (uncertainty, length_unit, angle_unit, solid_angle_unit))

    faces = [writer.analytic_face(face) for face in brep["faces"]]
    shell = writer.emit("CLOSED_SHELL('',(%s))"
                        % ",".join("#%d" % fid for fid in faces))
    solid = writer.emit("MANIFOLD_SOLID_BREP('%s',#%d)" % (_text(label), shell))
    axes = writer.placement((0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0))
    representation = writer.emit(
        "ADVANCED_BREP_SHAPE_REPRESENTATION('%s',(#%d,#%d),#%d)"
        % (_text(label), solid, axes, representation_context))
    writer.emit("SHAPE_DEFINITION_REPRESENTATION(#%d,#%d)" % (definition_shape, representation))

    header = "\n".join([
        "ISO-10303-21;",
        "HEADER;",
        "FILE_DESCRIPTION(('K1CAD analytic b-rep'),'2;1');",
        "FILE_NAME('%s','%s',('%s'),('%s'),'k1cad %s','k1cad','');"
        % (_text(label), timestamp, _text(author), _text(organisation), _text(version)),
        "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));",
        "ENDSEC;",
        "DATA;",
    ])
    body = "\n".join(header.split("\n") + writer.entities + [
        "ENDSEC;",
        "END-ISO-10303-21;",
    ]) + "\n"
    folder = os.path.dirname(os.path.abspath(path))
    if folder and not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    with io.open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(body)
    return {"entities": len(writer.entities), "faces": len(faces),
            "bytes": len(body.encode("utf-8"))}
