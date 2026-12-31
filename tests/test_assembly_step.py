"""STEP assembly export: one file, one product per part, a NAUO tree."""

import os
import tempfile
import unittest

from k1cad import load, loads
from k1cad.exporters.step import check_step, write_step_assembly
from k1cad.steper import build

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


class AssemblyStepTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_example_writes_one_tree(self):
        doc = load(os.path.join(ROOT, "examples", "assembly.solid.json"))
        report = build(doc, out_dir=self.dir, assembly=True)
        self.assertTrue(report.ok, report.to_dict())
        stats = report.to_dict()["stats"]
        self.assertTrue(stats.get("assembly"))
        self.assertEqual(len(stats["parts"]), 3)
        path = os.path.join(self.dir, "assembly.step")
        self.assertTrue(os.path.isfile(path))
        check = check_step(path)
        self.assertTrue(check["ok"], check["problems"])
        self.assertEqual(check["counts"]["MANIFOLD_SOLID_BREP"], 3)
        self.assertEqual(check["counts"]["NEXT_ASSEMBLY_USAGE_OCCURRENCE"], 3)
        self.assertEqual(check["counts"]["CONTEXT_DEPENDENT_SHAPE_REPRESENTATION"], 3)
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        for name in ("base", "cover_at", "boss_at"):
            self.assertIn("'%s'" % name, text)
        self.assertEqual(stats["counts"]["NEXT_ASSEMBLY_USAGE_OCCURRENCE"], 3)

    def test_single_root_keeps_per_part_file(self):
        doc = loads('{"schema":"agentcad/1","kind":"solid","name":"one","units":"mm",'
                    '"objects":[{"id":"b","type":"box","size":[10,10,10]}]}')
        report = build(doc, out_dir=self.dir, assembly=True)
        self.assertTrue(report.ok, report.to_dict())
        stats = report.to_dict()["stats"]
        self.assertNotIn("assembly", stats)
        self.assertEqual(len(stats["parts"]), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.dir, "b.step")))

    def test_assembly_ignores_analytic_and_says_so(self):
        doc = load(os.path.join(ROOT, "examples", "assembly.solid.json"))
        report = build(doc, out_dir=self.dir, surface="analytic", assembly=True)
        self.assertTrue(report.ok, report.to_dict())
        codes = [w["code"] for w in report.to_dict()["warnings"]]
        self.assertIn("STEP.ASSEMBLY_FACETED", codes)

    def test_empty_assembly_is_refused(self):
        with self.assertRaises(ValueError):
            write_step_assembly(os.path.join(self.dir, "empty.step"), [])


if __name__ == "__main__":
    unittest.main()
