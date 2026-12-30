"""Interference is decided by triangles, not by bounding boxes."""

import math
import tempfile
import unittest

from k1cad import interference
from k1cad.inspect import build as build_inspect
from k1cad.model import Document


def rig_doc(pin_radius):
    hole = [[round(8.0 * math.cos(2 * math.pi * k / 24), 4),
             round(8.0 * math.sin(2 * math.pi * k / 24), 4)] for k in range(24)]
    return {
        "schema": "agentcad/1", "kind": "solid", "name": "rig", "units": "mm",
        "objects": [
            {"id": "plate", "type": "extrude",
             "profile": {"outer": [[-50, -40], [50, -40], [50, 40], [-50, 40]],
                         "holes": [hole]},
             "height": 10},
            {"id": "pin", "type": "cylinder", "radius": pin_radius, "height": 30,
             "z0": -10, "segments": 24},
        ],
    }


class TestTriangles(unittest.TestCase):
    def test_vertical_triangle_through_a_flat_one(self):
        flat = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0)]
        upright = [(2.0, 2.0, -5.0), (2.0, 2.0, 5.0), (6.0, 2.0, 0.0)]
        self.assertTrue(interference.triangles_intersect(flat, upright))

    def test_far_apart(self):
        flat = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0)]
        other = [(20.0, 20.0, 5.0), (30.0, 20.0, 5.0), (20.0, 30.0, 5.0)]
        self.assertFalse(interference.triangles_intersect(flat, other))

    def test_coplanar_overlap(self):
        flat = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0)]
        moved = [(v[0] + 5.0, v[1] + 5.0, 0.0) for v in flat]
        self.assertTrue(interference.triangles_intersect(flat, moved))


class TestAssembly(unittest.TestCase):
    def inspect(self, pin_radius):
        doc = Document(rig_doc(pin_radius))
        with tempfile.TemporaryDirectory() as tmp:
            report = build_inspect(doc, out_dir=tmp)
        return report

    def test_pin_in_clearance_hole_is_not_interference(self):
        report = self.inspect(5.0)
        data = report.stats["report"]["interference"]
        self.assertEqual(data["method"], "mesh")
        self.assertEqual(data["pairs"], [])
        self.assertTrue(data["bbox_overlap_without_contact"])
        self.assertNotIn("INSPECT.INTERFERENCE", [w["code"] for w in report.warnings])

    def test_oversized_pin_is_interference(self):
        report = self.inspect(9.0)
        data = report.stats["report"]["interference"]
        self.assertEqual(data["method"], "mesh")
        self.assertTrue(data["pairs"])
        self.assertIn("INSPECT.INTERFERENCE", [w["code"] for w in report.warnings])


class TestBudget(unittest.TestCase):
    def test_budget_degrades_to_the_box_answer(self):
        from k1cad import geom
        a = geom.box(10.0, 10.0, 10.0)
        # boxes overlap in x and y but not in z: no triangle ever meets, so the
        # loop keeps checking until the budget stops it
        b = geom.box(10.0, 10.0, 10.0).transform(geom.mat_translate(5.0, 0.0, 5.0))
        hit = interference.meshes_intersect(a, b, budget=0)
        self.assertTrue(hit["skipped"])
        self.assertIsNone(hit["intersect"])


if __name__ == "__main__":
    unittest.main()
