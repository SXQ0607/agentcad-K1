import math
import unittest

from k1cad import model, build
from k1cad.domains.solid import mesh_of
from k1cad import geom


def mesh_volume(m):
    vol = 0.0
    for (a, b, c) in m.tris:
        pa, pb, pc = m.verts[a], m.verts[b], m.verts[c]
        cx = pb[1] * pc[2] - pb[2] * pc[1]
        cy = pb[2] * pc[0] - pb[0] * pc[2]
        cz = pb[0] * pc[1] - pb[1] * pc[0]
        vol += (pa[0] * cx + pa[1] * cy + pa[2] * cz) / 6.0
    return vol


class SculptPrimitivesTest(unittest.TestCase):
    def _build_one(self, obj):
        doc = model.Document({"schema": "agentcad/1", "kind": "solid", "units": "mm", "objects": [obj]}, strict=True)
        rep = build.build(doc, None) if False else None
        m = mesh_of(doc, obj["id"])
        self.assertIsNotNone(m, "mesh build failed for %s" % obj["id"])
        self.assertTrue(m.is_watertight(), "mesh %s is not watertight" % obj["id"])
        return doc, m

    def test_blade_profiles_watertight_and_outward(self):
        for prof in ("lens", "diamond", "round", "flat"):
            obj = {
                "id": "b_" + prof, "type": "blade",
                "path": [[0, 0, 0], [2, 0, 8], [6, 0, 14]],
                "width": 8.0, "thickness": 1.4, "normal": [0, 1, 0], "profile": prof,
                "width_keys": [[0.0, 8.0], [0.5, 5.5], [1.0, 0.0]],
                "thickness_keys": [[0.0, 1.4], [1.0, 0.2]],
                "cup": 0.6, "sides": 16, "steps": 6,
            }
            doc = model.Document({"schema": "agentcad/1", "kind": "solid", "units": "mm", "objects": [obj]}, strict=True)
            self.assertEqual([e for e in doc.report.errors], [], "strict validation errors: %s" % doc.report.errors)
            m = mesh_of(doc, obj["id"])
            self.assertIsNotNone(m)
            self.assertTrue(m.is_watertight(), "%s not watertight" % prof)
            self.assertGreater(mesh_volume(m), 10.0, "%s volume should be positive" % prof)

    def test_sweep_ellipse_keys_and_engraved_scales(self):
        obj = {
            "id": "sw", "type": "sweep",
            "path": [[0, 0, 0], [15, 0, 0], [28, 0, 12], [34, 0, 28]],
            "radius": 6.0, "sides": 96, "steps": 14,
            "radius_keys": [[0, 1.0], [0.35, 1.15], [0.6, 0.62], [1.0, 0.55]],
            "ellipse_keys": [[0, 0.62, 1.0], [0.45, 0.62, 1.0], [0.7, 0.95, 1.0], [1.0, 0.95, 1.0]],
            "scales": {"rows": 36, "cols": 24, "height": 0.35, "engraved": True,
                       "groove_width": 0.12, "belly_half_deg": 42.0, "belly_rings": 2.0},
        }
        doc = model.Document({"schema": "agentcad/1", "kind": "solid", "units": "mm", "objects": [obj]}, strict=True)
        self.assertEqual([e for e in doc.report.errors], [])
        m = mesh_of(doc, "sw")
        self.assertIsNotNone(m)
        self.assertTrue(m.is_watertight(), "engraved scale sweep must be watertight")

    def test_halfspace_planar_cut(self):
        # 20mm cube via smooth_fuse, then cut top at z=4 (normal +Z removes z>4)
        elems_base = [{"shape": "box", "pos": [0, 0, 0], "size": [20, 20, 20], "round": 0.5}]
        doc0 = model.Document({"schema": "agentcad/1", "kind": "solid", "units": "mm",
                               "objects": [{"id": "f0", "type": "smooth_fuse", "elements": elems_base,
                                            "smooth": 0.5, "resolution": 40}]}, strict=True)
        m0 = mesh_of(doc0, "f0")
        v0 = mesh_volume(m0)
        elems_cut = elems_base + [{"shape": "halfspace", "op": "subtract", "pos": [0, 0, 4.0], "normal": [0, 0, 1]}]
        doc1 = model.Document({"schema": "agentcad/1", "kind": "solid", "units": "mm",
                               "objects": [{"id": "f1", "type": "smooth_fuse", "elements": elems_cut,
                                            "smooth": 0.5, "resolution": 40}]}, strict=True)
        self.assertEqual([e for e in doc1.report.errors], [])
        m1 = mesh_of(doc1, "f1")
        self.assertIsNotNone(m1)
        self.assertTrue(m1.is_watertight())
        v1 = mesh_volume(m1)
        self.assertLess(v1, v0 * 0.85, "halfspace cut must remove top volume")
        # Top vertices must lie near z=4 plane (flat cut, not rounded blob)
        top_z = [m1.verts[i][2] for (a, b, c) in m1.tris for i in (a, b, c) if m1.verts[i][2] > 1.5]
        self.assertTrue(top_z)
        self.assertLess(max(top_z), 4.4)


if __name__ == "__main__":
    unittest.main()
