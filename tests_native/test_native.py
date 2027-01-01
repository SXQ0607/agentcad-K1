"""Unit and integration tests for K1 native organic + material + GLB extensions.

Runs on pure Python 3.11+ standard library (numpy not required):
    python -m unittest discover -s tests_native -v
"""

from __future__ import annotations

import io
import json
import math
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from array import array

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import k1cad  # noqa: E402
from k1cad import model  # noqa: E402
from k1cad.build import build as build_doc  # noqa: E402
from k1cad.domains.solid import mesh_of, validate  # noqa: E402
from k1cad.materials import encode_png_rgb, render_texture_png  # noqa: E402
from k1cad.organic import (capsule, ellipsoid, smooth_fuse,  # noqa: E402
                          subdivide_loop, sweep)


def _make_doc(objects, materials=None, strict=True):
    raw = {"schema": "agentcad/1", "kind": "solid", "name": "t", "units": "mm",
           "objects": objects}
    if materials is not None:
        raw["materials"] = materials
    return model.Document(raw, strict=strict)


class TestOrganicKernels(unittest.TestCase):
    def _assert_closed_positive(self, mesh, label=""):
        self.assertTrue(len(mesh.tris) > 0, label + " empty")
        self.assertTrue(mesh.is_watertight(),
                       label + " not watertight (%d boundary edges)" % len(mesh.boundary_edges()))
        # Check manifold edges: every undirected edge used at most twice.
        for edge, count in mesh.edge_use().items():
            self.assertLessEqual(count, 2, label + " non-manifold edge %r used %d" % (edge, count))
        self.assertGreater(mesh.signed_volume(), 0.0, label + " non-positive signed volume")

    def test_ellipsoid_and_capsule(self):
        self._assert_closed_positive(ellipsoid([20, 12, 30]), "ellipsoid")
        c = capsule(8, 40, segments=32, rings=8)
        self._assert_closed_positive(c, "capsule")
        lo, hi = c.bounds()
        self.assertAlmostEqual(hi[2] - lo[2], 40 + 16, delta=0.2)

    def test_sweep_variants(self):
        s1 = sweep([[0, 0, 0], [30, 20, 10], [60, -20, 30], [90, 0, 50]],
                   radius=6, taper=[1, 0], twist=270, ellipse=[1.5, 0.7])
        self._assert_closed_positive(s1, "sweep_taper_twist")
        s2 = sweep([[40 * math.cos(a), 40 * math.sin(a), 6 * math.sin(2 * a)]
                    for a in [i * math.pi / 8 for i in range(16)]],
                   radius=4, closed=True)
        self._assert_closed_positive(s2, "sweep_closed_loop")
        s3 = sweep([[0, 0, 0], [0, 0, 50]], radius=5, profile=[[-1, -1], [1, -1], [1, 1], [-1, 1]])
        self._assert_closed_positive(s3, "sweep_custom_profile")

    def test_subdivide_preserves_materials_and_manifold(self):
        from k1cad import geom
        b = geom.box(20, 20, 20)
        b.face_materials = ["red" if i < 6 else "blue" for i in range(len(b.tris))]
        s = subdivide_loop(b, iterations=2)
        self._assert_closed_positive(s, "subdivide_box")
        self.assertEqual(len(s.face_materials), len(s.tris))
        self.assertEqual(len(s.tris), len(b.tris) * 16)
        self.assertIn("red", s.face_materials)
        self.assertIn("blue", s.face_materials)

    def test_smooth_fuse_union_and_subtract(self):
        t0 = __import__("time").perf_counter()
        mesh, info = smooth_fuse([
            {"shape": "ellipsoid", "pos": [0, 0, 0], "radii": [22, 14, 12]},
            {"shape": "capsule", "pos": [20, 0, 12], "radius": 7, "length": 18, "rotate": [0, 40, 0]},
            {"shape": "sphere", "pos": [-18, 0, 6], "radius": 9},
            {"shape": "sphere", "pos": [28, 0, 20], "radius": 5, "op": "subtract"},
        ], smooth=6, resolution=40)
        dt = __import__("time").perf_counter() - t0
        self._assert_closed_positive(mesh, "smooth_fuse")
        self.assertLess(dt, 10.0, "smooth_fuse too slow for interactive agent use: %.2fs" % dt)
        self.assertTrue(info["watertight"])

    def test_smooth_fuse_non_watertight_free_torus_blend(self):
        mesh, _ = smooth_fuse([
            {"shape": "torus", "pos": [0, 0, 0], "radius": 25, "tube": 8},
            {"shape": "sphere", "pos": [25, 0, 4], "radius": 9},
        ], smooth=7, resolution=36)
        self._assert_closed_positive(mesh, "smooth_fuse_torus")


class TestMaterialsAndGLB(unittest.TestCase):
    def test_png_roundtrip_decode(self):
        png = encode_png_rgb(16, 16, bytes(range(256)) * 3)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        # Locate IDAT and verify zlib stream is valid.
        pos = 8
        idat = b""
        while pos < len(png):
            (ln,) = struct.unpack(">I", png[pos:pos + 4])
            tag = png[pos + 4:pos + 8]
            data = png[pos + 8:pos + 8 + ln]
            if tag == b"IDAT":
                idat += data
            pos += 12 + ln
        raw = zlib.decompress(idat)
        self.assertEqual(len(raw), 16 * (16 * 3 + 1))

    def test_strict_validation_negative_cases(self):
        # Typo field rejected under strict
        d1 = _make_doc([{"id": "a", "type": "sweep", "path": [[0, 0, 0], [1, 1, 1]], "raduis": 5}])
        self.assertFalse(d1.ok)
        self.assertTrue(any(e["code"] == "OBJ.FIELD_UNKNOWN" for e in d1.report.errors))
        # Unknown material id rejected
        d2 = _make_doc([{"id": "a", "type": "sphere", "radius": 5, "material": "nope"}])
        self.assertFalse(d2.ok)
        self.assertTrue(any(e["code"] == "MAT.REF_UNKNOWN" for e in d2.report.errors))
        # Bad hex color rejected
        d3 = _make_doc([{"id": "a", "type": "sphere", "radius": 5, "material": "m"}],
                       materials={"m": {"color": "redish"}})
        self.assertFalse(d3.ok)
        self.assertTrue(any(e["code"] == "MAT.COLOR_INVALID" for e in d3.report.errors))
        # Subdivide reference cycle rejected
        d4 = _make_doc([
            {"id": "s1", "type": "subdivide", "target": "s2"},
            {"id": "s2", "type": "subdivide", "target": "s1"},
        ])
        validate(d4)
        self.assertFalse(d4.ok)

    def test_material_inheritance_and_schema(self):
        doc = _make_doc([
            {"id": "b1", "type": "box", "size": [10, 10, 10], "material": "jade"},
            {"id": "b2", "type": "sphere", "radius": 5, "material": "gold"},
            {"id": "u", "type": "union", "parts": ["b1", "b2"]},
            {"id": "sd", "type": "subdivide", "target": "u", "iterations": 1},
            {"id": "tr", "type": "transform", "target": "sd", "translate": [20, 0, 0]},
        ], materials={"jade": {"color": "#3B7A6A"}, "gold": {"color": "#D4A53A", "metallic": 0.8}})
        self.assertTrue(doc.ok, doc.report.errors)
        mesh = mesh_of(doc, "tr")
        self.assertIsNotNone(mesh)
        self.assertIsNotNone(mesh.face_materials)
        self.assertEqual(set(mesh.face_materials), {"jade", "gold"})
        self.assertTrue(json.dumps(model.document_schema(strict=True)))
        desc = model.describe()
        self.assertIn("smooth_fuse", desc["kinds"]["solid"])
        self.assertIn("glb", desc["outputs"]["solid"])
        self.assertIn("materials", desc)

    def test_glb_binary_structure_and_png_embed(self):
        with tempfile.TemporaryDirectory() as td:
            doc = _make_doc([
                {"id": "vase", "type": "revolve", "segments": 48,
                 "profile": [[0, 0], [18, 0], [24, 20], [16, 50], [8, 70], [11, 78], [0, 78]],
                 "material": "celadon"},
            ], materials={"celadon": {"color": "#5B8C85", "roughness": 0.25, "metallic": 0.1,
                                      "texture": {"kind": "bands", "scale": 4, "size": 32}}})
            rep = build_doc(doc, out_dir=td, formats=("glb", "obj"))
            self.assertTrue(rep.ok, rep.errors)
            self.assertTrue(rep.delivery_ready, rep.warnings)
            glb_path = os.path.join(td, "vase.glb")
            self.assertTrue(os.path.exists(glb_path))
            with open(glb_path, "rb") as fh:
                data = fh.read()
            magic, version, total_len = struct.unpack("<4sII", data[:12])
            self.assertEqual(magic, b"glTF")
            self.assertEqual(version, 2)
            self.assertEqual(total_len, len(data))
            (jlen, jtype) = struct.unpack("<I4s", data[12:20])
            self.assertEqual(jtype, b"JSON")
            gltf = json.loads(data[20:20 + jlen].decode("utf-8"))
            boff = 20 + jlen
            (blen, btype) = struct.unpack("<I4s", data[boff:boff + 8])
            self.assertEqual(btype, b"BIN\x00")
            bin_data = data[boff + 8:boff + 8 + blen]

            self.assertEqual(len(gltf["materials"]), 1)
            self.assertIn("baseColorTexture", gltf["materials"][0]["pbrMetallicRoughness"])
            img_bv = gltf["bufferViews"][gltf["images"][0]["bufferView"]]
            off = img_bv.get("byteOffset", 0)
            png_bytes = bin_data[off:off + img_bv["byteLength"]]
            self.assertTrue(png_bytes.startswith(b"\x89PNG\r\n\x1a\n"))

            from k1cad.domains.solid import mesh_of as _mesh_of
            src_mesh = _mesh_of(doc, "vase")
            expected_tris = set()
            for (ia, ib, ic) in src_mesh.tris:
                pts = []
                for ii in (ia, ib, ic):
                    vx, vy, vz = src_mesh.verts[ii]
                    pts.append((round(vx * 0.001, 4), round(vz * 0.001, 4), round(-vy * 0.001, 4)))
                expected_tris.add(tuple(sorted(pts)))

            checked_tris = 0
            for mesh in gltf["meshes"]:
                for prim in mesh["primitives"]:
                    pos_acc = gltf["accessors"][prim["attributes"]["POSITION"]]
                    self.assertIn("min", pos_acc)
                    self.assertIn("max", pos_acc)
                    self.assertEqual(pos_acc["min"] and len(pos_acc["min"]), 3)
                    bv = gltf["bufferViews"][pos_acc["bufferView"]]
                    o = bv.get("byteOffset", 0)
                    floats = array("f")
                    floats.frombytes(bin_data[o:o + pos_acc["count"] * 12])
                    verts_p = [(floats[3 * k], floats[3 * k + 1], floats[3 * k + 2])
                               for k in range(pos_acc["count"])]
                    for axis in range(3):
                        vals = floats[axis::3]
                        self.assertAlmostEqual(min(vals), pos_acc["min"][axis], places=4)
                        self.assertAlmostEqual(max(vals), pos_acc["max"][axis], places=4)
                    n_acc = gltf["accessors"][prim["attributes"]["NORMAL"]]
                    nbv = gltf["bufferViews"][n_acc["bufferView"]]
                    no = nbv.get("byteOffset", 0)
                    nfloats = array("f")
                    nfloats.frombytes(bin_data[no:no + n_acc["count"] * 12])
                    for k in range(n_acc["count"]):
                        nx, ny, nz = nfloats[3 * k], nfloats[3 * k + 1], nfloats[3 * k + 2]
                        self.assertAlmostEqual(math.sqrt(nx * nx + ny * ny + nz * nz), 1.0, places=3)
                    # Verify indices stay in range and rebuild exact source triangles
                    i_acc = gltf["accessors"][prim["indices"]]
                    ibv = gltf["bufferViews"][i_acc["bufferView"]]
                    io = ibv.get("byteOffset", 0)
                    n_bytes = i_acc["count"] * (2 if i_acc["componentType"] == 5123 else 4)
                    iarr = array("H" if i_acc["componentType"] == 5123 else "I")
                    iarr.frombytes(bin_data[io:io + n_bytes])
                    self.assertEqual(len(iarr), i_acc["count"])
                    self.assertGreater(max(iarr), 0)
                    self.assertLess(max(iarr), pos_acc["count"])
                    for t in range(0, len(iarr), 3):
                        tri_pts = tuple(sorted(
                            (round(verts_p[iarr[t + j]][0], 4),
                             round(verts_p[iarr[t + j]][1], 4),
                             round(verts_p[iarr[t + j]][2], 4)) for j in range(3)))
                        self.assertIn(tri_pts, expected_tris, "GLB triangle does not match source mesh")
                        checked_tris += 1
            self.assertEqual(checked_tris, len(src_mesh.tris))

    def test_cli_strict_default_formats_produce_glb(self):
        with tempfile.TemporaryDirectory() as td:
            jpath = os.path.join(td, "part.json")
            raw = {"schema": "agentcad/1", "kind": "solid", "name": "cli_t", "units": "mm",
                   "materials": {"jade": {"color": "#4A8C7E", "roughness": 0.3}},
                   "objects": [{"id": "sw", "type": "sweep",
                                "path": [[0, 0, 0], [10, 20, 30], [25, 5, 50]],
                                "radius": 4, "taper": [1, 0], "material": "jade"}]}
            with open(jpath, "w", encoding="utf-8") as fh:
                json.dump(raw, fh)
            out_dir = os.path.join(td, "out")
            env = dict(os.environ, PYTHONPATH=ROOT)
            proc = subprocess.run(
                [sys.executable, "-m", "k1cad.cli", "build", jpath, "-o", out_dir, "--strict"],
                capture_output=True, text=True, env=env, cwd=ROOT)
            self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
            self.assertTrue(os.path.exists(os.path.join(out_dir, "sw.glb")))
            payload = json.loads(proc.stdout)
            self.assertTrue(payload["ok"])
            self.assertTrue(payload["delivery_ready"])


if __name__ == "__main__":
    unittest.main()
