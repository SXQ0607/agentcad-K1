"""Self contained test suite: python -m unittest discover -s tests -v"""

from __future__ import annotations

import json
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
                                         "agentcad_info", "agentcad_validate"])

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


if __name__ == "__main__":
    unittest.main()
