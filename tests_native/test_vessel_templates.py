"""Native unit tests for proportion-driven vessel templates (yuhuchun, meiping, gold cup)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
K1_SRC = os.path.dirname(HERE)
if K1_SRC not in sys.path:
    sys.path.insert(0, K1_SRC)

from k1cad import model
from k1cad.domains.solid import mesh_of
from k1cad.templates_vessels import build_vessel, list_vessel_templates, VESSEL_TEMPLATES


class TestVesselTemplates(unittest.TestCase):
    def test_default_templates_all_watertight_strict(self):
        for name in VESSEL_TEMPLATES:
            spec = build_vessel(name, {"out": 123})
            doc = model.Document(spec, strict=True)
            mesh = mesh_of(doc, spec["name"], {}, set())
            lo, hi = mesh.bounds()
            self.assertTrue(mesh.is_watertight(), name)
            self.assertAlmostEqual(lo[2], 0.3, delta=0.05)
            self.assertGreater(hi[2] - lo[2], 30.0)

    def test_out_of_range_params_clamped_safely(self):
        # Even hostile extreme values from weak models must not break strict build or watertightness
        for name in VESSEL_TEMPLATES:
            for factor in (0.05, 50.0):
                spec = build_vessel(name, {"height_mm": 100 * factor, "belly_ratio": factor, "neck_ratio": factor * 0.2})
                doc = model.Document(spec, strict=True)
                mesh = mesh_of(doc, spec["name"], {}, set())
                self.assertTrue(mesh.is_watertight(), (name, factor))

    def test_yuhuchun_proportions(self):
        spec = build_vessel("qinghua_yuhuchun", {"height_mm": 280})
        # mouth/neck ratio must be in classic range (no funnel mouth)
        d = VESSEL_TEMPLATES["qinghua_yuhuchun"]["defaults"]
        self.assertTrue(1.5 <= d["mouth_ratio"] / d["neck_ratio"] <= 1.85)
        self.assertGreaterEqual(len(list_vessel_templates()), 3)


if __name__ == "__main__":
    unittest.main()
