"""Self contained test suite: python -m unittest discover -s tests -v"""

from __future__ import annotations

import json
import math
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agentcad import geom, model  # noqa: E402
from agentcad.build import build as do_build, validate as do_validate  # noqa: E402
from agentcad.model import Document  # noqa: E402
from agentcad.mcp_server import handle  # noqa: E402

EXAMPLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples")


def doc_of(name):
    with open(os.path.join(EXAMPLES, name), "r", encoding="utf-8") as fh:
        return Document(json.load(fh))


def stl_triangle_count(path):
    with open(path, "rb") as fh:
        data = fh.read()
    assert len(data) >= 84
    return struct.unpack("<I", data[80:84])[0], len(data)


class TestGeometry(unittest.TestCase):
    def test_box_is_watertight_and_has_expected_volume(self):
        mesh = geom.box(10, 20, 30)
        self.assertEqual(len(mesh.tris), 12)
        self.assertTrue(mesh.is_watertight())
        self.assertAlmostEqual(mesh.signed_volume(), 6000.0, places=6)

    def test_extrude_with_hole_removes_area(self):
        outer = [[0, 0], [40, 0], [40, 40], [0, 40]]
        hole = [[15, 15], [25, 15], [25, 25], [15, 25]]
        mesh, complete = geom.extrude(outer, [hole], 4.0)
        self.assertTrue(complete)
        self.assertTrue(mesh.is_watertight())
        self.assertAlmostEqual(mesh.signed_volume(), (1600.0 - 100.0) * 4.0, places=4)

    def test_revolve_matches_cylinder_volume(self):
        mesh = geom.revolve([[0, 0], [10, 0], [10, 20], [0, 20]], segments=180)
        self.assertTrue(mesh.is_watertight())
        self.assertAlmostEqual(mesh.signed_volume(), 3.14159265 * 100 * 20, delta=4.0)

    def test_orientation_is_repaired(self):
        mesh = geom.box(2, 2, 2)
        mesh.flip()
        self.assertLess(mesh.signed_volume(), 0)
        mesh.fix_orientation()
        self.assertGreater(mesh.signed_volume(), 0)

    def test_degenerate_profile_raises(self):
        with self.assertRaises(ValueError):
            geom.extrude([[0, 0], [1, 0], [2, 0]], None, 1.0)


class TestDocuments(unittest.TestCase):
    def test_missing_schema_is_reported(self):
        doc = Document({"kind": "solid", "objects": []})
        self.assertFalse(doc.ok)
        self.assertIn("DOC.SCHEMA_MISSING", [e["code"] for e in doc.report.errors])

    def test_unknown_type_is_reported(self):
        doc = Document({"schema": "agentcad/1", "kind": "solid", "objects": [
            {"id": "a", "type": "boolean_magic", "size": [1, 1, 1]}]})
        self.assertIn("OBJ.TYPE_UNKNOWN", [e["code"] for e in doc.report.errors])

    def test_missing_reference_is_reported(self):
        doc = Document({"schema": "agentcad/1", "kind": "solid", "objects": [
            {"id": "t", "type": "transform", "target": "nope"}]})
        do_validate(doc)
        self.assertIn("OBJ.REF_UNKNOWN", [e["code"] for e in doc.report.errors])

    def test_reference_cycle_is_reported(self):
        doc = Document({"schema": "agentcad/1", "kind": "solid", "objects": [
            {"id": "a", "type": "transform", "target": "b"},
            {"id": "b", "type": "transform", "target": "a"}]})
        do_validate(doc)
        self.assertIn("OBJ.CYCLE", [e["code"] for e in doc.report.errors])


class TestSolidBuild(unittest.TestCase):
    def test_bracket_exports_watertight_stl(self):
        doc = doc_of("bracket.solid.json")
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            stl = os.path.join(tmp, "bracket.stl")
            self.assertTrue(os.path.exists(stl))
            count, size = stl_triangle_count(stl)
            self.assertGreater(count, 100)
            self.assertEqual(size, 84 + count * 50)
            self.assertEqual(report.stats["parts"][0]["mesh"]["watertight"], True)
            self.assertGreater(report.stats["parts"][0]["mesh"]["volume"], 40000.0)

    def test_flange_is_a_revolved_solid(self):
        doc = doc_of("flange.solid.json")
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            self.assertTrue(os.path.exists(os.path.join(tmp, "flange.stl")))
            self.assertTrue(os.path.exists(os.path.join(tmp, "model.stl")))
            self.assertEqual(report.stats["parts"][0]["mesh"]["watertight"], True)

    def test_obj_export(self):
        doc = doc_of("flange.solid.json")
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp, formats=("obj",))
            self.assertTrue(report.ok, report.errors)
            path = os.path.join(tmp, "flange.obj")
            with open(path, "r", encoding="utf-8") as fh:
                text = fh.read()
            self.assertIn("\nv ", text)
            self.assertIn("\nf ", text)


class TestEcad(unittest.TestCase):
    def test_netlist_groups_named_nets(self):
        doc = doc_of("control-panel.ecad.json")
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            with open(os.path.join(tmp, "netlist.json"), "r", encoding="utf-8") as fh:
                netlist = json.load(fh)
        nets = {n["name"]: set(n["pins"]) for n in netlist["nets"]}
        self.assertEqual(netlist["conflicts"], [])
        self.assertIn("PS1.V+", nets["+24V"])
        self.assertIn("QF1.1", nets["+24V"])
        self.assertIn("KA1.14", nets["+24V"])
        self.assertEqual(nets["0V"], {"PS1.V-", "KA1.A2", "KM1.A2"})
        self.assertEqual(nets["KM_COIL"], {"KA1.13", "KM1.A1"})

    def test_bom_and_schematic_written(self):
        doc = doc_of("control-panel.ecad.json")
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            with open(os.path.join(tmp, "bom.csv"), "r", encoding="utf-8-sig") as fh:
                rows = fh.read().strip().splitlines()
            self.assertEqual(rows[0], "part,qty,references")
            self.assertGreaterEqual(len(rows), 6)
            svg = os.path.join(tmp, "control-panel_schematic.svg")
            with open(svg, "r", encoding="utf-8") as fh:
                self.assertIn("<svg", fh.read())

    def test_unknown_pin_is_reported(self):
        doc = Document({"schema": "agentcad/1", "kind": "ecad", "objects": [
            {"id": "U1", "type": "device", "part": "P", "pins": ["1"]},
            {"id": "w", "type": "wire", "from": "U1.9", "to": "U1.1"}]})
        do_validate(doc)
        self.assertIn("ECAD.PIN_UNKNOWN", [e["code"] for e in doc.report.errors])

    def test_floating_pin_warning(self):
        doc = Document({"schema": "agentcad/1", "kind": "ecad", "objects": [
            {"id": "U1", "type": "device", "part": "P", "pins": ["1", "2"]}]})
        do_validate(doc)
        self.assertIn("ECAD.PIN_FLOATING", [w["code"] for w in doc.report.warnings])

    def test_net_alias_short_circuit_is_reported(self):
        doc = Document({"schema": "agentcad/1", "kind": "ecad", "objects": [
            {"id": "U1", "type": "device", "part": "P", "pins": ["1", "2", "3", "4"]},
            {"id": "w1", "type": "wire", "from": "U1.1", "to": "U1.2", "net": "A"},
            {"id": "w2", "type": "wire", "from": "U1.3", "to": "U1.4", "net": "B"},
            {"id": "w3", "type": "wire", "from": "U1.2", "to": "U1.3"}]})
        do_validate(doc)
        self.assertIn("ECAD.PIN_SHORTED", [e["code"] for e in doc.report.errors])


class TestDraft(unittest.TestCase):
    def test_dxf_and_svg(self):
        doc = doc_of("plate.draft.json")
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            dxf = os.path.join(tmp, "plate.dxf")
            with open(dxf, "r", encoding="ascii") as fh:
                text = fh.read()
            self.assertIn("AC1009", text)
            self.assertIn("ENTITIES", text)
            self.assertIn("CIRCLE", text)
            self.assertIn("TEXT", text)
            self.assertTrue(text.rstrip().endswith("EOF"))
            self.assertTrue(os.path.exists(os.path.join(tmp, "plate_preview.svg")))
            with open(os.path.join(tmp, "bounds.json"), "r", encoding="utf-8") as fh:
                bounds = json.load(fh)
            self.assertGreater(bounds["size"][0], 120.0)

    def test_svg_rect_uses_lower_left_corner(self):
        """Regression: rect(c, w, h) must cover CAD y in [c.y, c.y + h].

        The first version started the SVG rect at pt(c), which in a Y-flipped
        canvas drew the box one height too low - device bodies ended up below
        their own pins.
        """
        from agentcad.exporters.svg import SvgCanvas
        canvas = SvgCanvas(0.0, 0.0, 100.0, 50.0, margin=0.0, scale=1.0)
        canvas.rect((10.0, 20.0), 30.0, 10.0)
        markup = canvas.render()
        # pt(10, 20 + 10) = (10, 20); height 10 covers svg y 20..30 -> CAD 20..30
        self.assertIn('x="10.0" y="20.0" width="30.0" height="10.0"', markup)

    def test_unknown_layer_is_reported(self):
        doc = Document({"schema": "agentcad/1", "kind": "draft", "objects": [
            {"id": "l", "type": "line", "a": [0, 0], "b": [1, 1], "layer": "ghost"}]})
        do_validate(doc)
        self.assertIn("DRAFT.LAYER_UNKNOWN", [e["code"] for e in doc.report.errors])


class TestMcp(unittest.TestCase):
    def test_initialize_and_tools_list(self):
        response = handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(response["result"]["serverInfo"]["name"], "agentcad")
        listed = handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = [t["name"] for t in listed["result"]["tools"]]
        self.assertEqual(sorted(names), ["agentcad_build", "agentcad_describe",
                                         "agentcad_import_step", "agentcad_info",
                                         "agentcad_inspect", "agentcad_step",
                                         "agentcad_validate", "agentcad_views"])

    def test_notification_returns_nothing(self):
        self.assertIsNone(handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_build_tool_writes_files(self):
        with open(os.path.join(EXAMPLES, "flange.solid.json"), "r", encoding="utf-8") as fh:
            doc = json.load(fh)
        with tempfile.TemporaryDirectory() as tmp:
            response = handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                               "params": {"name": "agentcad_build",
                                          "arguments": {"document": doc, "out_dir": tmp,
                                                        "formats": ["stl"]}}})
            payload = json.loads(response["result"]["content"][0]["text"])
            self.assertTrue(payload["ok"], payload["errors"])
            self.assertTrue(os.path.exists(os.path.join(tmp, "flange.stl")))

    def test_unknown_tool(self):
        response = handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                           "params": {"name": "nope", "arguments": {}}})
        self.assertEqual(response["error"]["code"], -32602)


class TestPattern(unittest.TestCase):
    def test_solid_linear_pattern_repeats_volume(self):
        doc = Document({"schema": "agentcad/1", "kind": "solid", "name": "p", "objects": [
            {"id": "b", "type": "box", "size": [10, 10, 10]},
            {"id": "arr", "type": "pattern", "target": "b", "mode": "linear",
             "axis": "x", "step": 20, "count": 3}]})
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            part = report.stats["parts"][0]
            self.assertEqual(part["id"], "arr")
            self.assertAlmostEqual(part["mesh"]["volume"], 3000.0, places=3)
            self.assertEqual(part["mesh"]["triangles"], 36)

    def test_solid_circular_pattern_keeps_volume(self):
        doc = Document({"schema": "agentcad/1", "kind": "solid", "name": "c", "objects": [
            {"id": "b", "type": "box", "size": [2, 2, 2]},
            {"id": "at", "type": "transform", "target": "b", "translate": [10, 0, 0]},
            {"id": "ring", "type": "pattern", "target": "at", "mode": "circular",
             "center": [0, 0, 0], "count": 4}]})
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            self.assertAlmostEqual(report.stats["parts"][0]["mesh"]["volume"], 32.0, places=3)

    def test_nested_pattern_is_refused(self):
        doc = Document({"schema": "agentcad/1", "kind": "solid", "objects": [
            {"id": "b", "type": "box", "size": [1, 1, 1]},
            {"id": "p1", "type": "pattern", "target": "b", "mode": "linear", "step": 2, "count": 2},
            {"id": "p2", "type": "pattern", "target": "p1", "mode": "linear", "step": 5, "count": 2}]})
        do_validate(doc)
        self.assertIn("OBJ.REF_KIND", [e["code"] for e in doc.report.errors])

    def test_draft_linear_pattern_repeats_entities(self):
        doc = Document({"schema": "agentcad/1", "kind": "draft", "name": "d", "objects": [
            {"id": "c", "type": "circle", "c": [10, 10], "r": 3},
            {"id": "row", "type": "pattern", "target": "c", "mode": "linear",
             "axis": "x", "step": 15, "count": 4}]})
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            self.assertEqual(report.stats["entities"], 4)

    def test_draft_circular_pattern_rotates_text(self):
        doc = Document({"schema": "agentcad/1", "kind": "draft", "name": "d", "objects": [
            {"id": "t", "type": "text", "at": [10, 0], "text": "X", "rotation": 0},
            {"id": "ring", "type": "pattern", "target": "t", "mode": "circular",
             "center": [0, 0], "count": 4}]})
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            self.assertEqual(report.stats["entities"], 4)


class TestViews(unittest.TestCase):
    def test_bracket_projects_three_views(self):
        from agentcad.views import build as build_views
        doc = doc_of("bracket.solid.json")
        with tempfile.TemporaryDirectory() as tmp:
            report = build_views(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            self.assertEqual(sorted(report.stats["views"]), ["front", "side", "top"])
            for name in ("front", "side", "top"):
                self.assertGreater(report.stats["views"][name], 10)
            dxf = os.path.join(tmp, "bracket_views.dxf")
            with open(dxf, "r", encoding="ascii") as fh:
                text = fh.read()
            self.assertIn("FRONT", text)
            self.assertIn("ENTITIES", text)
            self.assertTrue(os.path.exists(os.path.join(tmp, "bracket_views_preview.svg")))

    def test_views_rejects_draft(self):
        from agentcad.views import build as build_views
        doc = doc_of("plate.draft.json")
        with tempfile.TemporaryDirectory() as tmp:
            report = build_views(doc, out_dir=tmp)
            self.assertFalse(report.ok)
            self.assertIn("VIEWS.NO_SOLID", [e["code"] for e in report.errors])


class TestBatch(unittest.TestCase):
    def test_two_variants_from_template(self):
        from agentcad.batch import run as run_batch
        template = ('{"schema": "agentcad/1", "kind": "solid", "name": "{{name}}",'
                    ' "units": "mm", "objects": [{"id": "b", "type": "box",'
                    ' "size": [{{length}}, 20, 4]}]}')
        table = "name,length\nv1,60\nv2,100\n"
        with tempfile.TemporaryDirectory() as tmp:
            tp = os.path.join(tmp, "tpl.json")
            cp = os.path.join(tmp, "table.csv")
            with open(tp, "w", encoding="utf-8") as fh:
                fh.write(template)
            with open(cp, "w", encoding="utf-8") as fh:
                fh.write(table)
            out = os.path.join(tmp, "out")
            report = run_batch(tp, cp, out)
            self.assertTrue(report.ok, report.errors)
            self.assertEqual(report.stats["variants"], 2)
            self.assertEqual(report.stats["failed"], 0)
            self.assertTrue(os.path.exists(os.path.join(out, "v1", "model.stl")))
            self.assertTrue(os.path.exists(os.path.join(out, "v2", "b.stl")))
            with open(os.path.join(out, "summary.json"), "r", encoding="utf-8") as fh:
                summary = json.load(fh)
            self.assertEqual(summary["variants"][1]["volume"], 8000.0)

    def test_missing_parameter_is_reported(self):
        from agentcad.batch import run as run_batch
        template = '{"schema": "agentcad/1", "kind": "solid", "objects": [{"id": "b", "type": "box", "size": [{{length}}, 20, 4]}]}'
        table = "name,other\nv1,1\n"
        with tempfile.TemporaryDirectory() as tmp:
            tp = os.path.join(tmp, "tpl.json")
            cp = os.path.join(tmp, "table.csv")
            with open(tp, "w", encoding="utf-8") as fh:
                fh.write(template)
            with open(cp, "w", encoding="utf-8") as fh:
                fh.write(table)
            report = run_batch(tp, cp, os.path.join(tmp, "out"))
            self.assertFalse(report.ok)
            self.assertIn("BATCH.PARAM_MISSING", [e["code"] for e in report.errors])



class TestPrimitives(unittest.TestCase):
    def test_sphere_matches_analytic_volume(self):
        mesh = geom.sphere(10.0, 48, 24)
        self.assertTrue(mesh.is_watertight())
        self.assertAlmostEqual(mesh.signed_volume(), 4.0 / 3.0 * math.pi * 1000, delta=40)

    def test_torus_matches_analytic_volume(self):
        mesh = geom.torus(10.0, 2.0, 64, 32)
        self.assertTrue(mesh.is_watertight())
        self.assertAlmostEqual(mesh.signed_volume(), 2 * math.pi ** 2 * 10 * 4, delta=12)

    def test_prism_is_hexagonal(self):
        mesh = geom.prism(6, 10.0, 5.0)
        self.assertTrue(mesh.is_watertight())
        expected = 0.5 * 6 * 100 * math.sin(math.radians(60)) * 5
        self.assertAlmostEqual(mesh.signed_volume(), expected, delta=1.0)

    def test_cone_is_a_cone(self):
        mesh = geom.cone(10.0, 0.0, 20.0, 96)
        self.assertTrue(mesh.is_watertight())
        self.assertAlmostEqual(mesh.signed_volume(), math.pi * 100 * 20 / 3.0, delta=8)

    def test_new_primitives_build_end_to_end(self):
        doc = Document({"schema": "agentcad/1", "kind": "solid", "name": "mixed", "objects": [
            {"id": "s", "type": "sphere", "radius": 10},
            {"id": "t", "type": "torus", "radius": 20, "tube": 4},
            {"id": "p", "type": "prism", "sides": 6, "radius": 12, "height": 8},
            {"id": "c", "type": "cone", "radius": 10, "height": 15},
            {"id": "all", "type": "union", "parts": ["s", "t", "p", "c"]}]})
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            self.assertGreater(report.stats["parts"][0]["mesh"]["triangles"], 1000)


class TestAnnotation(unittest.TestCase):
    def _build(self, objects):
        doc = Document({"schema": "agentcad/1", "kind": "draft", "name": "ann",
                        "layers": [{"id": "0"}, {"id": "dim"}], "objects": objects})
        tmp = tempfile.mkdtemp()
        report = do_build(doc, out_dir=tmp)
        return report, tmp

    def test_diameter_radius_use_control_codes(self):
        report, tmp = self._build([
            {"id": "c1", "type": "circle", "c": [20, 20], "r": 10},
            {"id": "d1", "type": "dim", "kind": "diameter", "target": "c1",
             "layer": "dim", "tol": [0.1, -0.2]},
            {"id": "d2", "type": "dim", "kind": "radius", "target": "c1", "layer": "dim"},
        ])
        self.assertTrue(report.ok, report.errors)
        with open(os.path.join(tmp, "ann.dxf"), "r", encoding="ascii") as fh:
            text = fh.read()
        self.assertIn("%%c", text)
        self.assertIn("R10", text)
        self.assertIn("+0.10/-0.20", text)

    def test_aligned_and_angular_and_leader(self):
        report, tmp = self._build([
            {"id": "p1", "type": "polyline", "points": [[0, 0], [80, 40]], "closed": False},
            {"id": "d1", "type": "dim", "kind": "aligned", "a": [0, 0], "b": [80, 40],
             "offset": 8, "layer": "dim"},
            {"id": "d2", "type": "dim", "kind": "angular", "center": [0, 0],
             "radius": 20, "start": 0, "end": 90, "layer": "dim"},
            {"id": "l1", "type": "leader", "points": [[10, 10], [30, 40], [45, 40]],
             "text": "DATUM A", "layer": "dim"},
        ])
        self.assertTrue(report.ok, report.errors)
        self.assertGreater(report.stats["entities"], 8)
        with open(os.path.join(tmp, "ann.dxf"), "r", encoding="ascii") as fh:
            text = fh.read()
        self.assertIn("%%d", text)
        self.assertIn("DATUM A", text)


class TestInspect(unittest.TestCase):
    def test_bracket_report(self):
        from agentcad.inspect import build as build_inspect
        doc = doc_of("bracket.solid.json")
        with tempfile.TemporaryDirectory() as tmp:
            report = build_inspect(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            data = report.stats["report"]
            self.assertTrue(data["watertight"])
            self.assertAlmostEqual(data["volume"], 53103.419, delta=1.0)
            self.assertGreater(data["equivalent_thickness"], 1.0)
            self.assertTrue(os.path.exists(os.path.join(tmp, "bracket_inspect.json")))

    def test_thin_wall_warning(self):
        from agentcad.inspect import build as build_inspect
        doc = Document({"schema": "agentcad/1", "kind": "solid", "name": "thin",
                        "objects": [{"id": "b", "type": "box", "size": [100, 100, 0.6]}]})
        with tempfile.TemporaryDirectory() as tmp:
            report = build_inspect(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            self.assertIn("INSPECT.THIN_WALL", [w["code"] for w in report.warnings])

    def test_inspect_rejects_draft(self):
        from agentcad.inspect import build as build_inspect
        doc = doc_of("plate.draft.json")
        with tempfile.TemporaryDirectory() as tmp:
            report = build_inspect(doc, out_dir=tmp)
            self.assertIn("INSPECT.NOT_SOLID", [e["code"] for e in report.errors])


class TestImport(unittest.TestCase):
    def test_plate_roundtrip(self):
        from agentcad.dxf_import import run as run_import
        doc = doc_of("plate.draft.json")
        with tempfile.TemporaryDirectory() as tmp:
            do_build(doc, out_dir=tmp)
            out_json = os.path.join(tmp, "round.json")
            report, imported = run_import(os.path.join(tmp, "plate.dxf"), out_json)
            self.assertTrue(report.ok, report.errors)
            # every entity written to the DXF comes back, arrows included
            built = do_build(doc, out_dir=os.path.join(tmp, "again"))
            self.assertTrue(built.ok, built.errors)
            self.assertEqual(report.stats["entities"], built.stats["entities"])
            rebuilt = Document(imported)
            report2 = do_build(rebuilt, out_dir=os.path.join(tmp, "rebuilt"))
            self.assertTrue(report2.ok, report2.errors)

    def test_unsupported_entity_is_a_warning(self):
        from agentcad.dxf_import import run as run_import
        raw = ("0\nSECTION\n2\nENTITIES\n0\nDIMENSION\n8\n0\n"
               "0\nLINE\n8\n0\n10\n0\n20\n0\n11\n10\n21\n0\n0\nENDSEC\n0\nEOF\n")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.dxf")
            with open(path, "w", encoding="ascii") as fh:
                fh.write(raw)
            report, imported = run_import(path, os.path.join(tmp, "x.json"))
            self.assertTrue(report.ok, report.errors)
            self.assertIn("IMPORT.UNSUPPORTED", [w["code"] for w in report.warnings])
            self.assertEqual(report.stats["entities"], 1)


class TestTerminal(unittest.TestCase):
    def test_terminal_in_bom_and_netlist(self):
        doc = Document({"schema": "agentcad/1", "kind": "ecad", "name": "t", "objects": [
            {"id": "U1", "type": "device", "part": "P1", "pins": ["1", "2"]},
            {"id": "X1", "type": "terminal", "part": "TB-2", "pins": ["1", "2"]},
            {"id": "w1", "type": "wire", "from": "U1.1", "to": "X1.1", "net": "A"}]})
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            with open(os.path.join(tmp, "bom.csv"), "r", encoding="utf-8-sig") as fh:
                self.assertIn("TB-2", fh.read())
            nets = {n["name"]: set(n["pins"]) for n in report.stats["nets"]}
            self.assertEqual(nets["A"], {"U1.1", "X1.1"})
            with open(os.path.join(tmp, "connections.csv"), "r", encoding="utf-8-sig") as fh:
                self.assertEqual(fh.readline().strip(),
                                 "tag,wire,from,to,net,from_sheet,to_sheet")



class TestExtra2D(unittest.TestCase):
    def test_spline_samples_through_points(self):
        from agentcad.domains.draft_extra import spline_points
        pts = spline_points([[0, 0], [10, 10], [20, 0]], 8)
        self.assertGreater(len(pts), 10)
        self.assertAlmostEqual(pts[-1][0], 20.0, places=6)
        self.assertAlmostEqual(pts[-1][1], 0.0, places=6)

    def test_hatch_fills_inside_polygon(self):
        from agentcad.domains.draft_extra import hatch_segments
        segs = hatch_segments([[0, 0], [40, 0], [40, 40], [0, 40]], 5.0, 0.0)
        self.assertGreater(len(segs), 5)
        for (p1, p2) in segs:
            self.assertAlmostEqual(p1[1], p2[1], places=6)
            self.assertGreaterEqual(min(p1[0], p2[0]), -1e-6)
            self.assertLessEqual(max(p1[0], p2[0]), 40.0 + 1e-6)

    def test_hatch_skips_the_hole(self):
        from agentcad.domains.draft_extra import hatch_segments
        outer = [[0, 0], [40, 0], [40, 40], [0, 40]]
        hole = [[15, 15], [25, 15], [25, 25], [15, 25]]
        segs = hatch_segments([outer, hole], 2.0, 0.0)
        for (p1, p2) in segs:
            y = p1[1]
            if 15.0 < y < 25.0:
                self.assertFalse(min(p1[0], p2[0]) < 15.0 and max(p1[0], p2[0]) > 25.0)

    def test_insert_translate_and_scale_a_block(self):
        doc = Document({"schema": "agentcad/1", "kind": "draft", "name": "ins",
                        "layers": [{"id": "0"}],
                        "blocks": {"bolt": [{"id": "b1", "type": "circle",
                                             "c": [0, 0], "r": 5}]},
                        "objects": [{"id": "i1", "type": "insert", "block": "bolt",
                                     "translate": [30, 40], "scale": 2}]})
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            self.assertEqual(report.stats["entities"], 1)
            with open(os.path.join(tmp, "ins.dxf"), "r", encoding="ascii") as fh:
                text = fh.read()
            self.assertIn("CIRCLE", text)
            self.assertIn("30.000000", text)
            self.assertIn("10.000000", text)

    def test_unknown_block_is_reported(self):
        doc = Document({"schema": "agentcad/1", "kind": "draft", "name": "x", "objects": [
            {"id": "i1", "type": "insert", "block": "ghost"}]})
        do_validate(doc)
        self.assertIn("DRAFT.BLOCK_UNKNOWN", [e["code"] for e in doc.report.errors])

    def test_frame_draws_border_and_title_fields(self):
        doc = Document({"schema": "agentcad/1", "kind": "draft", "name": "sheet",
                        "layers": [{"id": "frame"}],
                        "objects": [{"id": "f", "type": "frame", "size": "A4",
                                     "landscape": True, "layer": "frame",
                                     "fields": {"title": "BRACKET", "number": "A-102",
                                                "scale": "1:1"}}]})
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            self.assertGreaterEqual(report.stats["entities"], 18)
            with open(os.path.join(tmp, "sheet.dxf"), "r", encoding="ascii") as fh:
                text = fh.read()
            self.assertIn("A-102", text)


class TestAssemblyInspect(unittest.TestCase):
    def test_overlapping_bounding_boxes_are_reported(self):
        from agentcad.inspect import build as build_inspect
        doc = Document({"schema": "agentcad/1", "kind": "solid", "name": "asm", "objects": [
            {"id": "a", "type": "box", "size": [40, 40, 20]},
            {"id": "b", "type": "box", "size": [40, 40, 20], "center": False}]})
        with tempfile.TemporaryDirectory() as tmp:
            report = build_inspect(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            pairs = report.stats["report"]["interference"]["pairs"]
            self.assertEqual(len(pairs), 1)
            self.assertAlmostEqual(pairs[0]["overlap_volume"], 4000.0, delta=1.0)
            self.assertIn("INSPECT.INTERFERENCE", [w["code"] for w in report.warnings])

    def test_single_part_has_no_interference_block(self):
        from agentcad.inspect import build as build_inspect
        doc = doc_of("bracket.solid.json")
        with tempfile.TemporaryDirectory() as tmp:
            report = build_inspect(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            self.assertNotIn("interference", report.stats["report"])


class TestSheetAndTerminals(unittest.TestCase):
    def test_sheet_columns_and_auto_terminal_label(self):
        doc = Document({"schema": "agentcad/1", "kind": "ecad", "name": "s", "objects": [
            {"id": "U1", "type": "device", "part": "P1", "pins": ["1", "2"],
             "sheet": "1", "place": [10, 10]},
            {"id": "X1", "type": "terminal", "part": "TB-2", "pins": ["1", "2"],
             "sheet": "2", "place": [90, 10]},
            {"id": "w1", "type": "wire", "from": "U1.1", "to": "X1.1", "net": "A"}]})
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            with open(os.path.join(tmp, "connections.csv"), "r", encoding="utf-8-sig") as fh:
                rows = fh.read().strip().splitlines()
            self.assertEqual(rows[0], "tag,wire,from,to,net,from_sheet,to_sheet")
            self.assertEqual(rows[1].split(",")[-2:], ["1", "2"])
            with open(os.path.join(tmp, "s_schematic.svg"), "r", encoding="utf-8") as fh:
                svg = fh.read()
            self.assertIn("X1", svg)
            self.assertIn("&gt;2", svg)




class TestBoolean(unittest.TestCase):
    def test_box_operations_are_exact(self):
        from agentcad import csg
        from agentcad import geom
        a = geom.box(40, 40, 20)
        b = geom.box(40, 40, 20, center=False)
        self.assertAlmostEqual(csg.boolean([a, b], "union").signed_volume(), 60000.0, delta=0.5)
        self.assertAlmostEqual(csg.boolean([a, b], "subtract").signed_volume(), 28000.0, delta=0.5)
        self.assertAlmostEqual(csg.boolean([a, b], "intersect").signed_volume(), 4000.0, delta=0.5)

    def test_subtract_matches_intersect_on_turned_solid(self):
        import math
        from agentcad import csg
        from agentcad import geom
        plate = geom.box(60, 40, 10, center=False)
        tool = geom.cylinder(8, 20, 8, z0=-5)
        tool.transform(geom.mat_translate(30, 20, 0))
        inter = csg.boolean([plate, tool], "intersect").signed_volume()
        sub = csg.boolean([plate, tool], "subtract").signed_volume()
        self.assertAlmostEqual(sub, 24000.0 - inter, delta=0.5)
        octagon = 0.5 * 8 * 64 * math.sin(2 * math.pi / 8)
        self.assertAlmostEqual(inter, octagon * 10, delta=1.0)

    def test_boolean_object_in_document(self):
        doc = doc_of("boolean.solid.json")
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            volume = report.stats["parts"][0]["mesh"]["volume"]
            self.assertLess(volume, 120 * 60 * 8)
            self.assertGreater(volume, 40000)


class TestBrepAndStep(unittest.TestCase):
    def test_brep_of_box_is_six_faces(self):
        from agentcad import geom
        from agentcad.brep import Brep
        brep = Brep.from_mesh(geom.box(10, 10, 10))
        stats = brep.stats()
        self.assertEqual(stats["faces"], 6)
        self.assertEqual(stats["edges"], 12)
        self.assertTrue(stats["manifold"])
        self.assertEqual(stats["open_rings"], 0)

    def test_brep_of_cut_stitches_t_vertices(self):
        from agentcad import csg
        from agentcad import geom
        from agentcad.brep import Brep
        plate = geom.box(60, 40, 10, center=False)
        tool = geom.cylinder(8, 20, 8, z0=-5)
        tool.transform(geom.mat_translate(30, 20, 0))
        mesh = csg.boolean([plate, tool], "subtract")
        brep = Brep.from_mesh(mesh)
        self.assertEqual(brep.open_rings, 0)
        self.assertTrue(brep.manifold(), brep.stats())

    def test_step_file_is_well_formed(self):
        from agentcad import geom
        from agentcad.brep import Brep
        from agentcad.exporters.step import check_step, write_step
        brep = Brep.from_mesh(geom.box(30, 20, 10))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "box.step")
            info = write_step(path, brep, name="box")
            self.assertEqual(info["faces"], 6)
            check = check_step(path)
            self.assertTrue(check["ok"], check["problems"])
            self.assertEqual(check["counts"]["ADVANCED_FACE"], 6)
            self.assertEqual(check["counts"]["EDGE_CURVE"], 12)
            self.assertEqual(check["counts"]["MANIFOLD_SOLID_BREP"], 1)
            with open(path, "r", encoding="utf-8") as fh:
                text = fh.read()
            self.assertTrue(text.startswith("ISO-10303-21;"))
            self.assertTrue(text.rstrip().endswith("END-ISO-10303-21;"))

    def test_step_command_exports_every_root(self):
        from agentcad.steper import build as build_step
        doc = doc_of("bracket.solid.json")
        with tempfile.TemporaryDirectory() as tmp:
            report = build_step(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            formats = [f["format"] for f in report.files]
            self.assertIn("step", formats)
            for item in report.files:
                if item["format"] == "step":
                    self.assertGreater(item["bytes"], 1000)
            self.assertTrue(report.stats["parts"])
            self.assertTrue(report.stats["parts"][0]["closed"])




class TestAnalyticStep(unittest.TestCase):
    def test_cylinder_is_an_exact_surface(self):
        from agentcad import analytic_brep
        from agentcad.exporters.step import check_step, write_step_analytic
        brep = analytic_brep.cylinder(12, 40)
        stats = analytic_brep.stats(brep)
        self.assertEqual(stats["faces"], 3)
        self.assertEqual(stats["surfaces"], {"cylinder": 1, "plane": 2})
        self.assertEqual(stats["edge_kinds"], {"circle": 2, "line": 1})
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "pin.step")
            write_step_analytic(path, brep, name="pin")
            check = check_step(path)
            self.assertTrue(check["ok"], check["problems"])
            self.assertEqual(check["counts"]["CYLINDRICAL_SURFACE"], 1)
            self.assertEqual(check["counts"]["CIRCLE"], 2)
            self.assertEqual(check["counts"]["ADVANCED_FACE"], 3)

    def test_cone_semi_angle_matches_the_wall(self):
        import math
        from agentcad import analytic_brep
        brep = analytic_brep.cone(20, 30)
        cone = [f for f in brep["faces"] if f["surface"]["kind"] == "cone"][0]
        self.assertAlmostEqual(cone["surface"]["semi_angle"], math.atan(20 / 30.0), places=9)

    def test_step_report_prefers_analytic_for_a_cylinder(self):
        from agentcad.steper import build as build_step
        doc = Document({"schema": "agentcad/1", "kind": "solid", "name": "pin",
                        "units": "mm",
                        "objects": [{"id": "pin", "type": "cylinder",
                                     "radius": 12, "height": 40}]})
        with tempfile.TemporaryDirectory() as tmp:
            report = build_step(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            part = report.stats["parts"][0]
            self.assertEqual(part["surface"], "analytic")
            self.assertEqual(part["counts"]["CYLINDRICAL_SURFACE"], 1)

    def test_faceted_switch_forces_the_polyhedral_path(self):
        from agentcad.steper import build as build_step
        doc = Document({"schema": "agentcad/1", "kind": "solid", "name": "pin",
                        "units": "mm",
                        "objects": [{"id": "pin", "type": "cylinder",
                                     "radius": 12, "height": 40}]})
        with tempfile.TemporaryDirectory() as tmp:
            report = build_step(doc, out_dir=tmp, surface="faceted")
            self.assertTrue(report.ok, report.errors)
            part = report.stats["parts"][0]
            self.assertEqual(part["surface"], "polyhedral")
            self.assertGreater(part["faces"], 3)

    def test_boolean_result_never_takes_the_analytic_path(self):
        from agentcad.steper import build as build_step
        doc = doc_of("boolean.solid.json")
        with tempfile.TemporaryDirectory() as tmp:
            report = build_step(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            self.assertEqual(report.stats["parts"][0]["surface"], "polyhedral")




class TestStepImport(unittest.TestCase):
    def test_reads_own_analytic_cylinder(self):
        from agentcad import analytic_brep
        from agentcad.exporters.step import write_step_analytic
        from agentcad.step_import import load, to_document
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "pin.step")
            write_step_analytic(path, analytic_brep.cylinder(12, 40), name="pin")
            model = load(path)
            counts = model.summary()["counts"]
            self.assertEqual(counts["faces"], 3)
            self.assertEqual(counts["curves"], {"circle": 2, "line": 1})
            self.assertEqual(counts["surfaces"], {"cylinder": 1, "plane": 2})
            self.assertEqual(counts["solids"], 1)
            document = to_document(model)
            self.assertIsNotNone(document)
            body = document["objects"][0]
            self.assertEqual(body["type"], "cylinder")
            self.assertAlmostEqual(body["radius"], 12.0, places=6)
            self.assertAlmostEqual(body["height"], 40.0, places=6)
            self.assertAlmostEqual(body["z0"], 0.0, places=6)

    def test_reads_own_faceted_box_without_inventing_a_primitive(self):
        from agentcad import geom
        from agentcad.brep import Brep
        from agentcad.exporters.step import write_step
        from agentcad.step_import import load, to_document
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "box.step")
            write_step(path, Brep.from_mesh(geom.box(30, 20, 10)), name="box")
            model = load(path)
            counts = model.summary()["counts"]
            self.assertEqual(counts["faces"], 6)
            self.assertEqual(counts["edges"], 12)
            self.assertEqual(counts["vertices"], 8)
            self.assertEqual(counts["surfaces"], {"plane": 6})
            self.assertIsNone(to_document(model))

    def test_reads_cone_and_recovers_the_top_radius(self):
        from agentcad import analytic_brep
        from agentcad.exporters.step import write_step_analytic
        from agentcad.step_import import load, to_document
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "nozzle.step")
            write_step_analytic(path, analytic_brep.cone(20, 30, 6), name="nozzle")
            model = load(path)
            self.assertEqual(model.summary()["counts"]["surfaces"],
                             {"cone": 1, "plane": 2})
            body = to_document(model)["objects"][0]
            self.assertEqual(body["type"], "cone")
            self.assertAlmostEqual(body["radius"], 20.0, places=6)
            self.assertAlmostEqual(body["radius_top"], 6.0, places=3)
            self.assertAlmostEqual(body["height"], 30.0, places=6)

    def test_garbage_is_reported_not_crashed(self):
        from agentcad.step_import import StepModel
        model = StepModel("hello world")
        summary = model.summary()
        self.assertFalse(summary["ok"])
        self.assertTrue(any("ISO-10303-21" in p for p in summary["problems"]))
        self.assertEqual(summary["counts"]["faces"], 0)
        self.assertEqual(summary["counts"]["solids"], 0)




class TestChamfer(unittest.TestCase):
    def test_chamfer_takes_the_same_edges_and_scales_with_distance_squared(self):
        from agentcad import geom, rounding
        small = geom.box(60, 60, 60)
        out_small, info = rounding.chamfer(small, 3)
        big = geom.box(60, 60, 60)
        out_big, _info = rounding.chamfer(big, 6)
        removed_small = small.signed_volume() - out_small.signed_volume()
        removed_big = big.signed_volume() - out_big.signed_volume()
        self.assertEqual(info["edges"], 12)
        self.assertEqual(info["concave"], 0)
        self.assertGreater(removed_small, 2000)
        self.assertLess(removed_small, 5000)
        self.assertGreater(removed_big / removed_small, 3.5)
        self.assertLess(removed_big / removed_small, 4.5)

    def test_round_object_builds_and_keeps_the_bounding_box(self):
        doc = Document({"schema": "agentcad/1", "kind": "solid", "name": "chamfered",
                        "units": "mm",
                        "objects": [
                            {"id": "block", "type": "box", "size": [100, 100, 100]},
                            {"id": "chamfered", "type": "round", "target": "block",
                             "distance": 5},
                        ]})
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp)
            self.assertTrue(report.ok, report.errors)
            volume = report.stats["parts"][0]["mesh"]["volume"]
            self.assertLess(volume, 1e6)
            self.assertGreater(volume, 980000)
            codes = [w["code"] for w in report.warnings]
            self.assertNotIn("ROUND.EDGE_NOT_CONVEX", codes)

    def test_round_rejects_a_radius(self):
        doc = Document({"schema": "agentcad/1", "kind": "solid", "name": "fillet",
                        "units": "mm",
                        "objects": [
                            {"id": "block", "type": "box", "size": [10, 10, 10]},
                            {"id": "r1", "type": "round", "target": "block",
                             "distance": 1, "mode": "fillet"},
                        ]})
        with tempfile.TemporaryDirectory() as tmp:
            report = do_build(doc, out_dir=tmp)
            codes = [e["code"] for e in report.errors]
            self.assertIn("ROUND.INVALID", codes)


class TestStepMesh(unittest.TestCase):
    def test_analytic_cylinder_triangulates_to_more_than_its_caps(self):
        from agentcad import analytic_brep, step_mesh
        from agentcad.exporters.step import write_step_analytic
        from agentcad.step_import import load
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "pin.step")
            write_step_analytic(path, analytic_brep.cylinder(12, 40), name="pin")
            model = load(path)
            mesh = step_mesh.mesh_of(model)
            self.assertTrue(mesh.is_watertight())
            self.assertGreater(len(mesh.tris), 100)
            self.assertAlmostEqual(mesh.signed_volume(), 18095.57, delta=60.0)

    def test_faceted_box_triangulates_exactly(self):
        from agentcad import geom, step_mesh
        from agentcad.brep import Brep
        from agentcad.exporters.step import write_step
        from agentcad.step_import import load
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "box.step")
            write_step(path, Brep.from_mesh(geom.box(30, 20, 10)), name="box")
            mesh = step_mesh.mesh_of(load(path))
            self.assertEqual(len(mesh.tris), 12)
            self.assertAlmostEqual(mesh.signed_volume(), 6000.0, delta=1e-6)
            self.assertTrue(mesh.is_watertight())


if __name__ == "__main__":
    unittest.main()
