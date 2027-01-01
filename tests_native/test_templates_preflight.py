"""Regression tests for K1 native parametric dragon template and zero-credit preflight."""
from __future__ import annotations

import json
import os
import struct
import tempfile
import unittest

from k1cad import model, preflight
from k1cad.templates import tang_dragon_spec, DEFAULT_PARAMS
from k1cad.domains.solid import mesh_of


class TestTangDragonTemplateAndPreflight(unittest.TestCase):
    def test_default_spec_strict_and_semantic_params_present(self):
        spec = tang_dragon_spec({"neck_height_mm": 88.0, "head_pitch_deg": 8.0}, name="d_test")
        self.assertEqual(spec["schema"], "agentcad/1")
        self.assertEqual(spec["units"], "mm")
        self.assertEqual(spec["name"], "d_test")
        ids = [o["id"] for o in spec["objects"]]
        self.assertIn("body_neck_tail", ids)
        self.assertIn("head_profile_loft", ids)
        self.assertEqual(len(ids), len(set(ids)), "object ids must be unique")
        doc = model.Document(spec, strict=True)
        self.assertIsNotNone(doc)

    def test_preflight_catches_floor_penetration_with_offender_ids(self):
        # Inject a primitive box buried deep below floor to trigger exact offender report
        spec = tang_dragon_spec(name="d_pen")
        spec["objects"].insert(-1, {
            "id": "bad_underground_block", "type": "smooth_fuse",
            "elements": [{"shape": "ellipsoid", "pos": [0.0, 0.0, -12.0], "radii": [2.0, 2.0, 2.0],
                          "op": "union", "rotate": [0.0, 0.0, 0.0], "blend": 0.5}],
            "smooth": 0.5, "resolution": 24, "material": "gilt_bronze",
        })
        spec["objects"][-1]["parts"].append("bad_underground_block")
        doc = model.Document(spec, strict=True)
        rep = preflight.preflight_doc(doc, root_id="d_pen", check_attachments=False)
        self.assertFalse(rep["ok"])
        joined = " ".join(rep["errors"])
        self.assertIn("穿地", joined)
        self.assertIn("bad_underground_block", joined)

    def test_preflight_catches_dropped_material_instantly(self):
        spec = tang_dragon_spec(name="d_mat")
        # Unknown texture field causes material normalizer to drop gilt_bronze -> __default__
        spec["materials"]["gilt_bronze"]["texture"]["nonexistent_key_xyz"] = 123
        doc = model.Document(spec, strict=False)
        rep = preflight.preflight_doc(doc, root_id="d_mat", check_attachments=False)
        self.assertFalse(rep["ok"])
        self.assertTrue(any("gilt_bronze" in e and "丢弃" in e for e in rep["errors"]))

    def test_preflight_glb_detects_stripped_pbr_textures(self):
        # Write a minimal valid GLB whose material has NO texture references
        gltf = {
            "asset": {"version": "2.0"},
            "materials": [{"name": "gilt_bronze", "pbrMetallicRoughness": {"metallicFactor": 0.88}}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "material": 0}]}],
            "images": [],
        }
        js_bytes = json.dumps(gltf).encode("utf-8")
        pad = (4 - (len(js_bytes) % 4)) % 4
        js_bytes += b" " * pad
        total_len = 12 + 8 + len(js_bytes)
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "bad.glb")
            with open(p, "wb") as f:
                f.write(struct.pack("<4sII", b"glTF", 2, total_len))
                f.write(struct.pack("<II", len(js_bytes), 0x4E4F534A))
                f.write(js_bytes)
            rep = preflight.preflight_glb(p, expect_pbr=True, expect_ao=True)
            self.assertFalse(rep["ok"])
            self.assertTrue(any("baseColorTexture" in e for e in rep["errors"]))
            self.assertTrue(any("COLOR_0" in e for e in rep["errors"]))

    def test_default_params_keys_stable(self):
        self.assertIn("neck_height_mm", DEFAULT_PARAMS)
        self.assertIn("head_pitch_deg", DEFAULT_PARAMS)


if __name__ == "__main__":
    unittest.main()
