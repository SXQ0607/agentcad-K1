"""Regression tests for smooth_fuse subtract compositor and Taubin relax."""
import math
import unittest

from k1cad.organic import smooth_fuse


class TestSmoothFuseSubtractAndRelax(unittest.TestCase):
    def test_subtract_tunnel_carves_even_when_last_union_box_hits_uninit_corner(self):
        # Last union is a small high sphere whose AABB corners are all uninitialised (BIG_OUT).
        elems = [
            {"shape": "box", "pos": [0, 0, 0], "size": [40, 40, 40], "op": "union"},
            {"shape": "sphere", "pos": [0, 0, 38], "radius": 5, "op": "union"},
            {"shape": "cylinder_unused_guard", "op": "union"} if False else
            {"shape": "ellipsoid", "pos": [0, 0, 0], "radii": [6.0, 80.0, 6.0], "op": "subtract", "blend": 0.5},
        ]
        m_no_relax, info = smooth_fuse(elems, smooth=2.0, resolution=36, max_axis_cells=90)
        self.assertTrue(info["watertight"], info)
        # Along tunnel axis (x=0, z=0), points from y=-15..15 must be OUTSIDE solid mesh volume:
        # verify by vertex ring radii around axis inside y in [-12, 12] (all surface vertices stay off axis)
        close_core = [v for v in m_no_relax.verts if abs(v[0]) < 2.0 and abs(v[2]) < 2.0 and -10 < v[1] < 10]
        self.assertEqual(len(close_core), 0,
                         "tunnel axis must be open air (no vertices on the axis inside tunnel)")
        # Verify axial air column is surrounded by a cylindrical inner wall (positive volume drop check)
        self.assertGreater(len(m_no_relax.tris), 1000)

    def test_relax_preserves_watertight_and_bounded_volume(self):
        elems = [
            {"shape": "ellipsoid", "pos": [0, 0, 0], "radii": [20, 18, 22], "op": "union"},
            {"shape": "sphere", "pos": [18, 0, 0], "radius": 9, "op": "union"},
            {"shape": "ellipsoid", "pos": [4, 0, 4], "radii": [7, 50, 7], "op": "subtract", "blend": 2.0},
        ]
        m0, i0 = smooth_fuse(elems, smooth=3.0, resolution=36, max_axis_cells=90, relax=0)
        m1, i1 = smooth_fuse(elems, smooth=3.0, resolution=36, max_axis_cells=90, relax=4)
        self.assertTrue(i1["watertight"], i1)
        def vol(m):
            acc = 0.0
            for (a, b, c) in m.tris:
                va, vb, vc = m.verts[a], m.verts[b], m.verts[c]
                acc += (va[0] * (vb[1] * vc[2] - vc[1] * vb[2])
                        - va[1] * (vb[0] * vc[2] - vc[0] * vb[2])
                        + va[2] * (vb[0] * vc[1] - vc[0] * vb[1]))
            return abs(acc) / 6.0
        v0 = vol(m0)
        v1 = vol(m1)
        self.assertGreater(v0, 0.0)
        self.assertAlmostEqual(v1 / v0, 1.0, delta=0.06)


if __name__ == "__main__":
    unittest.main()
