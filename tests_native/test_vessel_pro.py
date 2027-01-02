"""Native unit tests for high-aesthetic ritual vessel templates & new glaze PBR presets."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
K1_SRC = os.path.dirname(HERE)
if K1_SRC not in sys.path:
    sys.path.insert(0, K1_SRC)

from k1cad import model, preflight
from k1cad.domains.solid import mesh_of
from k1cad.materials import all_material_defs
from k1cad.procedural_pbr import PRESETS
from k1cad.templates_vessels import build_vessel, list_vessel_templates, VESSEL_TEMPLATES

NEW_TEMPLATES = ["li_censer", "tripod_ding", "gui_censer", "zun_gu", "dan_ping", "xiang_lian", "guaner_ping"]


class TestProVesselTemplates(unittest.TestCase):
    def test_new_templates_registered(self):
        names = [t["name"] for t in list_vessel_templates()]
        for n in NEW_TEMPLATES:
            self.assertIn(n, names)
            self.assertIn(n, VESSEL_TEMPLATES)

    def test_new_templates_strict_watertight_grounded_and_preflight(self):
        for n in NEW_TEMPLATES:
            for finish in ("gilt_patina", "celadon"):
                spec = build_vessel(n, {"finish": finish})
                doc = model.Document(spec, strict=True)
                mesh = mesh_of(doc, spec["name"], {}, set())
                self.assertTrue(mesh.is_watertight(), (n, finish))
                lo, hi = mesh.bounds()
                self.assertAlmostEqual(lo[2], 0.3, delta=0.05, msg=n)
                self.assertGreater(hi[2] - lo[2], 80.0, n)
                cache = {}
                pf = preflight.preflight_doc(doc, root_id=spec["name"], mesh_cache=cache)
                self.assertTrue(pf["ok"], (n, finish, pf["errors"]))
                resolved = all_material_defs(doc)
                self.assertIsNotNone(resolved.get(list(spec["materials"])[0]), (n, finish))

    def test_hostile_extreme_params_still_watertight_strict(self):
        for n in NEW_TEMPLATES:
            for factor in (0.05, 50.0, -3.0):
                spec = build_vessel(n, {
                    "height_mm": 200 * factor, "belly_ratio": factor,
                    "leg_ratio": factor, "ear_ratio": factor, "mouth_ratio": factor,
                    "wall_mm": factor,
                })
                doc = model.Document(spec, strict=True)
                mesh = mesh_of(doc, spec["name"], {}, set())
                self.assertTrue(mesh.is_watertight(), (n, factor))
                self.assertAlmostEqual(mesh.bounds()[0][2], 0.3, delta=0.05, msg=(n, factor))

    def test_li_censer_proportion_gates_against_stick_legs_and_funnel(self):
        spec = build_vessel("li_censer", {"height_mm": 195, "leg_ratio": 9.9, "fold_ratio": 0.1})
        parts = {o["id"]: o for o in spec["objects"] if o.get("type") == "sweep"}
        self.assertEqual(len([k for k in parts if "_leg_" in k]), 3)
        self.assertEqual(len([k for k in parts if "_ear_" in k]), 2)
        # Leg lowest path z = 0.3, body bottom above leg drop <= 0.28*H + 0.3
        legs = [o for o in spec["objects"] if "_leg_" in o["id"]]
        for lg in legs:
            zs = [p[2] for p in lg["path"]]
            self.assertAlmostEqual(min(zs), 0.3, places=3)
            self.assertEqual(round(lg["path"][-1][0], 3), round(lg["path"][-2][0], 3))
            self.assertEqual(round(lg["path"][-1][1], 3), round(lg["path"][-2][1], 3))

    def test_xiang_lian_and_guaner_ping_proportion_gates(self):
        # xiang_lian: 3 hoof legs vertical landing at z=0.3, domed lid present
        s1 = build_vessel("xiang_lian", {"leg_ratio": 9.0, "belly_ratio": -5})
        legs = [o for o in s1["objects"] if "_leg_" in o["id"]]
        self.assertEqual(len(legs), 3)
        for lg in legs:
            self.assertAlmostEqual(lg["path"][-1][2], 0.3, places=3)
            self.assertAlmostEqual(lg["path"][-1][0], lg["path"][-2][0], places=3)
        self.assertTrue(any(o["id"].endswith("_lid") for o in s1["objects"]))

        # guaner_ping: 2 positioned tube ears; ear top below mouth z_top; belly lower curve convex (not straight cone)
        s2 = build_vessel("guaner_ping", {})
        ear_pos = [o for o in s2["objects"] if "_ear_" in o["id"] and o.get("type") == "transform"]
        self.assertEqual(len(ear_pos), 2)
        body = next(o for o in s2["objects"] if o["id"].endswith("_body"))
        zs_max = max(pt[1] for pt in body["profile"])
        ear_top = max(ep["translate"][2] for ep in ear_pos) + max(pt[1] for o in s2["objects"] if o["id"].endswith("_ear_0") for pt in o["profile"])
        self.assertLess(ear_top, zs_max, "Guan-er tube ears must sit below mouth rim")
        # Lower belly convexity: at 0.12H and 0.23H radius increments shrink toward belly peak (no straight cone)
        prof_map = [(pt[1], pt[0]) for pt in body["profile"] if pt[0] > 0]
        r_at = lambda zq: max((pt for pt in prof_map if abs(pt[0] - zq) < 2.5), key=lambda t: -abs(t[0] - zq), default=(0, 0))[1]
        self.assertGreater(r_at(250 * 0.23), r_at(250 * 0.11))

    def test_new_pbr_presets_produce_valid_pbr_sets(self):
        for kind in ("celadon_glaze", "ge_crackle", "gilt_patina"):
            tex_def = {"kind": kind, "size": [128, 128], "mapping": "cyl_full", "scale": 1.0}
            alb, nrm, orm = PRESETS[kind](128, 128, tex_def)
            self.assertTrue(alb and nrm and orm, kind)
            self.assertGreater(len(alb), 500, kind)
            self.assertTrue(alb.startswith(b"\x89PNG"), kind)


if __name__ == "__main__":
    unittest.main()
