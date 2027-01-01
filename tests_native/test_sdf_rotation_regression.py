import math
import unittest

from k1cad.organic import _compile_sdf, smooth_fuse
from k1cad import geom


def components_count(mesh):
    parent = list(range(len(mesh.verts)))
    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for (a, b, c) in mesh.tris:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
    return len({find(i) for i in range(len(mesh.verts))})


class SDFRotationRegressionTest(unittest.TestCase):
    def test_rotated_capsule_and_ellipsoid_axis_stay_inside(self):
        for rot in ([0, 35, 40], [25, -60, 70], [-40, 110, -35], [0, 55, 90]):
            for shape in ("capsule", "ellipsoid"):
                if shape == "capsule":
                    elem = {"shape": "capsule", "pos": [10, -5, 20], "rotate": rot, "radius": 3.0, "length": 20.0}
                else:
                    elem = {"shape": "ellipsoid", "pos": [10, -5, 20], "rotate": rot, "radii": [2.5, 3.0, 12.0]}
                ev, _, pos = _compile_sdf(elem)
                # Points along rotated local Z axis must be negative (inside)
                for z_local in (-8.0, 0.0, 8.0):
                    w = geom.mat_apply(geom.mat_rotate(*rot), (0.0, 0.0, z_local))
                    d = ev(pos[0] + w[0], pos[1] + w[1], pos[2] + w[2])
                    self.assertLess(d, -1.5, "SDF not inside at local z=%s for %s rot=%s (d=%.3f)" % (z_local, shape, rot, d))

    def test_diagonal_capsule_chain_fuses_into_one_island(self):
        # Build 4 slanted overlapping capsules forming a bent limb segment
        pts = [(0, 0, 0), (4, 2, -10), (10, 1, -18), (16, 0, -26)]
        elems = []
        for a, b in zip(pts[:-1], pts[1:]):
            mid = [(a[i] + b[i]) * 0.5 for i in range(3)]
            d = [b[i] - a[i] for i in range(3)]
            ln = math.sqrt(sum(v * v for v in d))
            un = [v / ln for v in d]
            ry = math.degrees(math.acos(max(-1.0, min(1.0, un[2]))))
            rz = math.degrees(math.atan2(un[1], un[0])) if math.hypot(un[0], un[1]) > 1e-9 else 0.0
            elems.append({"shape": "capsule", "pos": mid, "rotate": [0, ry, rz], "radius": 2.6, "length": round(ln, 3)})
        m, _ = smooth_fuse(elems, smooth=1.2, resolution=64, max_axis_cells=160)
        self.assertTrue(m.is_watertight())
        self.assertEqual(components_count(m), 1, "slanted limb chain must fuse into ONE connected piece")

    def test_bounded_halfspace_does_not_cut_outside_its_size_box(self):
        # Tall block from z=0..30, cut top-front region only in X in [0..6] with local halfspace size [6, 20, 10]
        base = [{"shape": "box", "pos": [0, 0, 15], "size": [20, 12, 30], "round": 0.2}]
        cut = base + [{
            "shape": "halfspace", "op": "subtract",
            "pos": [3.0, 0.0, 26.0],  # removes local z>0 inside size box -> z>26 only for x in [0..6]
            "normal": [0, 0, 1], "size": [6.0, 20.0, 10.0], "blend": 0.1,
        }]
        m, _ = smooth_fuse(cut, smooth=0.3, resolution=64, max_axis_cells=160)
        self.assertTrue(m.is_watertight())
        # Vertices with x < -1 (far from cutter) should still reach z ~ 30 (untouched!)
        far_max_z = max(v[2] for v in m.verts if v[0] < -2.0)
        near_max_z = max(v[2] for v in m.verts if 0.5 < v[0] < 5.5)
        self.assertGreater(far_max_z, 29.0, "unbounded halfspace cut area outside clip box!")
        self.assertLess(near_max_z, 26.6, "bounded halfspace failed to cut inside target box")


if __name__ == "__main__":
    unittest.main()
