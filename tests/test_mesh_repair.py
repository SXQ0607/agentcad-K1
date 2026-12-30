"""The T-junction repair: closes a shell without moving it."""

import os
import tempfile
import unittest

from k1cad import mesh_repair
from k1cad.build import build
from k1cad.model import load


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FakeMesh:
    """Just the two attributes the repair reads and writes."""

    def __init__(self, verts, tris):
        self.verts = verts
        self.tris = tris


class TestMeshRepair(unittest.TestCase):
    def test_splits_an_edge_that_has_a_vertex_inside(self):
        verts = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0),
                 (0.0, 10.0, 0.0), (5.0, 0.0, 0.0)]
        tris = [(0, 1, 2), (0, 2, 3)]
        mesh = FakeMesh(list(verts), list(tris))
        repaired, splits, skipped = mesh_repair.repair(mesh)
        self.assertFalse(skipped)
        self.assertGreaterEqual(splits, 1)
        edges = mesh_repair.boundary_edges(repaired)
        self.assertNotIn((0, 1), edges)
        self.assertIn((0, 4), edges)
        self.assertIn((4, 1), edges)

    def test_boolean_example_is_closed_and_keeps_its_volume(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = load(os.path.join(ROOT, "examples", "boolean.solid.json"))
            report = build(doc, out_dir=tmp, formats=("stl",))
        self.assertTrue(report.ok, report.errors)
        mesh = report.stats["parts"][0]["mesh"]
        self.assertTrue(mesh["watertight"])
        self.assertAlmostEqual(mesh["volume"], 47411.527, delta=1e-3)
        self.assertTrue(report.to_dict()["delivery_ready"])

    def test_repair_is_idempotent(self):
        from k1cad import csg, geom
        plate = geom.box(60.0, 40.0, 10.0)
        drill = geom.cylinder(6.0, 20.0, 12, z0=-5.0)
        cut = csg.boolean([plate, drill], "subtract")
        second, splits, _ = mesh_repair.repair(cut)
        self.assertEqual(splits, 0)

    def test_budget_is_respected(self):
        verts = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0),
                 (0.0, 10.0, 0.0), (5.0, 0.0, 0.0)]
        mesh = FakeMesh(list(verts), [(0, 1, 2), (0, 2, 3)])
        repaired, splits, skipped = mesh_repair.repair(mesh, budget=0)
        self.assertTrue(skipped)


if __name__ == "__main__":
    unittest.main()
