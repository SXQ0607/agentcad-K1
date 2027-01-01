import unittest

from k1cad.model import Document
from k1cad.domains import solid as solid_domain


def _make_doc(extra=None, strict=False):
    obj = {
        "id": "body",
        "type": "sculpt_loft",
        "path": [[0, 0, 0], [10, 0, -1], [20, 0, 0], [30, 0, 2]],
        "sections": [[0.0, 4.0, 3.0], [0.4, 5.0, 3.5], [0.8, 3.0, 2.2], [1.0, 1.2, 1.0]],
        "sides": 48,
        "steps": 8,
        "exp_keys": [[0.0, 2.2, 2.2], [0.5, 2.8, 2.5], [1.0, 2.4, 2.4]],
        "cap_start": "round",
        "cap_end": "pole",
        "material": "m1",
    }
    if extra:
        obj.update(extra)
    doc = {
        "schema": "agentcad/1",
        "kind": "solid",
        "units": "mm",
        "materials": {"m1": {"color": "#C9933B", "metallic": 0.85, "roughness": 0.3}},
        "objects": [obj],
    }
    return Document(doc, strict=strict)


def _signed_volume(m):
    vol = 0.0
    for a, bb, c in m.tris:
        va, vb, vc = m.verts[a], m.verts[bb], m.verts[c]
        vol += (va[0] * (vb[1] * vc[2] - vb[2] * vc[1])
                - va[1] * (vb[0] * vc[2] - vb[2] * vc[0])
                + va[2] * (vb[0] * vc[1] - vb[1] * vc[0])) / 6.0
    return vol


class TestSculptLoft(unittest.TestCase):
    def test_basic_watertight_and_positive_volume(self):
        doc = _make_doc()
        rep = solid_domain.validate(doc)
        self.assertTrue(rep.ok, [str(e) for e in doc.report.errors])
        m = solid_domain.mesh_of(doc, "body")
        self.assertTrue(m.is_watertight(), "loft mesh must be watertight")
        b = m.bounds()
        self.assertGreater(b[1][0], 29.0)
        self.assertLess(b[0][0], 2.0)
        self.assertGreater(_signed_volume(m), 500.0, "signed volume must be positive")

    def test_bumps_displace_geometry(self):
        base = _make_doc({"path": [[0, 0, 0], [10, 0, 0], [20, 0, 0]],
                          "sections": [[0, 5, 5], [1, 5, 5]],
                          "cap_start": "flat", "cap_end": "flat",
                          "exp_keys": None})
        solid_domain.validate(base)
        m0 = solid_domain.mesh_of(base, "body")

        b_obj = _make_doc({"path": [[0, 0, 0], [10, 0, 0], [20, 0, 0]],
                           "sections": [[0, 5, 5], [1, 5, 5]],
                           "cap_start": "flat", "cap_end": "flat",
                           "exp_keys": None,
                           "bumps": [[0.5, 90.0, 1.5, 0.05, 0.25], [0.5, -90.0, -1.5, 0.05, 0.25]]})
        rep2 = solid_domain.validate(b_obj)
        self.assertTrue(rep2.ok, [str(e) for e in b_obj.report.errors])
        m1 = solid_domain.mesh_of(b_obj, "body")
        self.assertTrue(m1.is_watertight())

        zmax0 = max(v[2] for v in m0.verts if 7.0 < v[0] < 13.0)
        zmax1 = max(v[2] for v in m1.verts if 7.0 < v[0] < 13.0)
        # Bottom center vertices (near y~0, x~10): carving a pit moves surface INWARD (+Z, higher z)
        zb0 = min(v[2] for v in m0.verts if abs(v[0] - 10.0) < 0.8 and abs(v[1]) < 0.5)
        zb1 = min(v[2] for v in m1.verts if abs(v[0] - 10.0) < 0.8 and abs(v[1]) < 0.5)
        self.assertGreater(zmax1 - zmax0, 1.0, "bump must raise top ridge")
        self.assertGreater(zb1 - zb0, 1.0, "negative bump must carve bottom pit inward (+Z)")

    def test_ridge_mode_and_watertight(self):
        b_obj = _make_doc({"path": [[0, 0, 0], [20, 0, 0], [40, 0, 0]],
                           "sections": [[0, 4, 4], [1, 4, 4]],
                           "cap_start": "round", "cap_end": "round",
                           "bumps": [[0.2, 0.0, 1.0, 0.05, 0.2, 0.8]]})
        rep = solid_domain.validate(b_obj)
        self.assertTrue(rep.ok, [str(e) for e in b_obj.report.errors])
        m = solid_domain.mesh_of(b_obj, "body")
        self.assertTrue(m.is_watertight())
        self.assertGreater(_signed_volume(m), 300.0)

    def test_strict_unknown_field_rejected(self):
        # Strict Document raises ValueError on unknown field at construction or validate
        raised = False
        try:
            doc = _make_doc({"bogus_field": 123}, strict=True)
            solid_domain.validate(doc)
            raised = len(doc.report.errors) > 0
        except Exception:
            raised = True
        self.assertTrue(raised, "strict=True must reject unknown field bogus_field")

    def test_bad_bumps_sigma_rejected(self):
        doc = _make_doc({"bumps": [[0.5, 90.0, 1.0, 0.0, 0.2]]})
        rep = solid_domain.validate(doc)
        self.assertFalse(rep.ok)


if __name__ == "__main__":
    unittest.main()


class TestSculptLoftStrokes(unittest.TestCase):
    def test_stroke_groove_displaces_surface_and_watertight(self):
        doc0 = _make_doc({"path": [[0, 0, 0], [20, 0, 0]], "sections": [[0, 4, 4], [1, 4, 4]],
                          "sides": 64, "steps": 8, "exp_keys": None,
                          "cap_start": "round", "cap_end": "round"})
        doc1 = _make_doc({"path": [[0, 0, 0], [20, 0, 0]], "sections": [[0, 4, 4], [1, 4, 4]],
                          "sides": 64, "steps": 8, "exp_keys": None,
                          "cap_start": "round", "cap_end": "round",
                          "strokes": [{"pts": [[4.0, 0.0], [16.0, 0.0]], "amp": -1.4, "width": 0.5, "taper": 0.15}]})
        solid_domain.validate(doc0)
        solid_domain.validate(doc1)
        m0 = solid_domain.mesh_of(doc0, "body")
        m1 = solid_domain.mesh_of(doc1, "body")
        y0 = max(v[1] for v in m0.verts if 9.0 <= v[0] <= 11.0 and abs(v[2]) < 0.06 and v[1] > 0)
        y1 = max(v[1] for v in m1.verts if 9.0 <= v[0] <= 11.0 and abs(v[2]) < 0.06 and v[1] > 0)
        self.assertGreater(y0 - y1, 1.0)
        z0_top = max(v[2] for v in m0.verts if 9.5 <= v[0] <= 10.5 and abs(v[1]) < 0.3)
        z1_top = max(v[2] for v in m1.verts if 9.5 <= v[0] <= 10.5 and abs(v[1]) < 0.3)
        self.assertAlmostEqual(z0_top, z1_top, places=2)
        self.assertTrue(m1.is_watertight())
        self.assertGreater(_signed_volume(m1), 800.0)

    def test_strokes_mesh_of_and_validation(self):
        doc = _make_doc({"path": [[0, 0, 0], [20, 0, 0]], "sections": [[0, 4, 4], [1, 4, 4]],
                         "strokes": [{"pts": [[4, 0], [16, 0]], "amp": -1.0, "width": 0.5}]})
        rep = solid_domain.validate(doc)
        self.assertTrue(rep.ok, [str(e) for e in doc.report.errors])
        m = solid_domain.mesh_of(doc, "body")
        self.assertTrue(m.is_watertight())
        bad = _make_doc({"strokes": [{"pts": [[4, 0]], "amp": -1.0, "width": 0.0}]})
        rep_b = solid_domain.validate(bad)
        self.assertFalse(rep_b.ok)
        raised = False
        try:
            d_strict = _make_doc({"bogus_stroke_field": 1}, strict=True)
            solid_domain.validate(d_strict)
            raised = len(d_strict.report.errors) > 0
        except Exception:
            raised = True
        self.assertTrue(raised)
