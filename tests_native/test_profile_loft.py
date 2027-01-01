import unittest

from k1cad.model import Document
from k1cad.domains import solid as solid_domain
from k1cad.organic import profile_loft


def _signed_volume(m):
    vol = 0.0
    for a, bb, c in m.tris:
        va, vb, vc = m.verts[a], m.verts[bb], m.verts[c]
        vol += (va[0] * (vb[1] * vc[2] - vb[2] * vc[1])
                - va[1] * (vb[0] * vc[2] - vb[2] * vc[0])
                + va[2] * (vb[0] * vc[1] - vb[1] * vc[0])) / 6.0
    return vol


def _star_profile(w_top, v_top, w_mid, v_mid, md, w_bot, v_bot):
    # Right half top -> bottom
    right_tb = [
        (0.0, v_top),
        (w_top * 0.7, v_top * 0.98),
        (w_top, v_top * 0.78),
        (w_mid, v_mid + 1.2),
        (w_mid, v_mid),
    ]
    cx = w_mid - md
    cy = 0.5 * (v_mid + v_bot * 0.4) + 0.15 * md
    p5x, p5y = right_tb[-1]
    p6 = (p5x * 0.45 + cx * 0.55, p5y * 0.45 + cy * 0.55)
    p8 = (cx * 0.55 + w_bot * 0.45, cy * 0.55 + (v_bot * 0.4) * 0.45)
    right_tb += [p6, (cx, cy), p8, (w_bot, v_bot * 0.4)]
    right_tb += [
        (w_bot * 0.95, v_bot * 0.82),
        (w_bot * 0.6, v_bot * 0.98),
        (0.0, v_bot),
    ]
    left_td = [[-u, v] for (u, v) in right_tb[1:-1]]
    # CCW: bottom -> right side going up -> top -> left side going down
    ccw = [[u, v] for (u, v) in list(reversed(right_tb))] + left_td
    # Verify len = 2*len(right_tb) - 2
    return ccw


class TestProfileLoft(unittest.TestCase):
    def test_concave_profile_watertight_positive_volume(self):
        path = [[0, 0, 0], [10, 0, 0], [20, 0, 0], [30, 0, 0]]
        profs = [
            _star_profile(4, 6, 4.2, 1.0, 0.0, 4.0, -6.0),
            _star_profile(4.2, 6.5, 4.2, 1.2, 0.5, 4.0, -6.0),
            _star_profile(3.5, 5.0, 3.6, 0.8, 2.2, 3.4, -4.5),
            _star_profile(2.5, 3.0, 2.6, 0.5, 0.4, 2.4, -2.0),
        ]
        m = profile_loft(path, profs, sides=96, steps=12, cap_start="round", cap_end="pole")
        self.assertTrue(m.is_watertight(), "concave profile_loft must be watertight")
        self.assertGreater(_signed_volume(m), 1500.0, "volume must be positive")

    def test_profile_loft_via_document_and_strict(self):
        path = [[0, 0, 0], [20, 0, 0]]
        pr = _star_profile(4, 6, 4, 1.0, 1.5, 3.8, -5.0)
        doc_d = {"schema": "agentcad/1", "kind": "solid", "units": "mm", "materials": {"m1": {"color": "#C9933B", "metallic": 0.8, "roughness": 0.3}},
                 "objects": [{"id": "body", "type": "profile_loft", "path": path, "profiles": [pr, pr], "material": "m1"}]}
        doc = Document(doc_d)
        rep = solid_domain.validate(doc)
        self.assertTrue(rep.ok, [str(e) for e in doc.report.errors])
        m = solid_domain.mesh_of(doc, "body")
        self.assertTrue(m.is_watertight())
        bad_d = dict(doc_d)
        bad_d["objects"] = [{"id": "b2", "type": "profile_loft", "path": [[0,0,0],[20,0,0]], "profiles": [pr]}]
        bad = Document(bad_d)
        rb = solid_domain.validate(bad)
        self.assertFalse(rb.ok)
        raised = False
        try:
            ds = Document({"schema": "agentcad/1", "kind": "solid", "units": "mm",
                           "objects": [{"id": "b3", "type": "profile_loft", "path": path, "profiles": [pr, pr], "bad_field": 1}]}, strict=True)
            solid_domain.validate(ds)
            raised = len(ds.report.errors) > 0
        except Exception:
            raised = True
        self.assertTrue(raised)


    def test_self_intersecting_profile_rejected(self):
        path = [[0, 0, 0], [20, 0, 0]]
        bowtie = [[-4, -4], [4, -4], [-4, 4], [4, 4]]
        with self.assertRaises(ValueError):
            profile_loft(path, [bowtie, bowtie])


if __name__ == "__main__":
    unittest.main()
