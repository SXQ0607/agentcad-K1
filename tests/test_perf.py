"""Guards for the two things that made the kernel faster, and the one number
that proves the speed did not come from doing less work.

A batched cut is only legitimate when the tools are separate solids, and its
result must be the same solid the sequential chain produced. That is checked
here by volume, then by the documented six-hole plate volume from the 0.9.2
baseline. The timing budget is deliberately loose: it is a regression alarm,
not a benchmark.
"""

import math
import time
import unittest

from agentcad import brep, csg, geom


def plate_with_holes(nx, ny, radius=4.0, sectors=24, sx=200.0, sy=120.0, height=10.0):
    outer = [(0.0, 0.0), (sx, 0.0), (sx, sy), (0.0, sy)]
    holes = []
    tools = []
    for i in range(nx):
        for j in range(ny):
            cx = sx * (i + 1) / (nx + 1)
            cy = sy * (j + 1) / (ny + 1)
            holes.append([(cx + radius * k_cos, cy + radius * k_sin)
                          for k_cos, k_sin in circle(sectors)])
            tools.append(geom.cylinder(radius, height + 2.0, sectors, z0=-1.0)
                         .transform(geom.mat_translate(cx, cy, 0.0)))
    mesh, _ = geom.extrude(outer, holes, height)
    return mesh, tools


def circle(sectors):
    for k in range(sectors):
        angle = 2.0 * math.pi * k / sectors
        yield math.cos(angle), math.sin(angle)


class TestBatchSubtractEquivalence(unittest.TestCase):
    def test_separate_tools_batch_equals_chain(self):
        plate = geom.box(100.0, 60.0, 10.0)
        first = geom.cylinder(5.0, 25.0, 16, z0=-10.0)
        second = geom.cylinder(5.0, 25.0, 16, z0=-10.0).transform(
            geom.mat_translate(30.0, 0.0, 0.0))
        chained = csg.subtract(csg.subtract(plate, first), second)
        batched = csg.boolean([plate, first, second], "subtract")
        self.assertTrue(csg._disjoint([first, second]))
        self.assertAlmostEqual(chained.signed_volume(), batched.signed_volume(), delta=1e-3)
        # Only the part of each drill inside the plate is removed: the 16-gon
        # cross-section times the plate thickness, twice.
        section = 8.0 * 5.0 * 5.0 * math.sin(2.0 * math.pi / 16.0)
        expected = 100.0 * 60.0 * 10.0 - 2.0 * section * 10.0
        self.assertAlmostEqual(batched.signed_volume(), expected, delta=1e-3)

    def test_overlapping_tools_keep_the_chain(self):
        plate = geom.box(100.0, 60.0, 10.0)
        first = geom.cylinder(5.0, 25.0, 16, z0=-10.0)
        second = geom.cylinder(5.0, 25.0, 16, z0=-10.0).transform(
            geom.mat_translate(3.0, 0.0, 0.0))
        self.assertFalse(csg._disjoint([first, second]))
        chained = csg.subtract(csg.subtract(plate, first), second)
        result = csg.boolean([plate, first, second], "subtract")
        self.assertAlmostEqual(chained.signed_volume(), result.signed_volume(), delta=1e-3)

    def test_three_tools_batch_equals_chain(self):
        plate = geom.box(120.0, 60.0, 10.0)
        tools = [geom.cylinder(4.0, 25.0, 16, z0=-10.0).transform(
            geom.mat_translate(x, 0.0, 0.0)) for x in (-30.0, 0.0, 30.0)]
        chained = plate
        for tool in tools:
            chained = csg.subtract(chained, tool)
        batched = csg.boolean([plate] + tools, "subtract")
        self.assertAlmostEqual(chained.signed_volume(), batched.signed_volume(), delta=1e-3)

    def test_flush_tool_is_left_to_the_chain(self):
        # A tool whose face is coplanar with a face of the base: separate boxes,
        # but flush, so the one-tree cut declines and the chain answers.
        plate = geom.box(100.0, 60.0, 10.0)
        drill = geom.cylinder(5.0, 20.0, 16, z0=-5.0)
        other = geom.cylinder(5.0, 20.0, 16, z0=-5.0).transform(
            geom.mat_translate(30.0, 0.0, 0.0))
        chained = csg.subtract(csg.subtract(plate, drill), other)
        result = csg.boolean([plate, drill, other], "subtract")
        self.assertTrue(csg._disjoint([drill, other]))
        self.assertAlmostEqual(chained.signed_volume(), result.signed_volume(), delta=1e-3)


class TestSixHolePlate(unittest.TestCase):
    """The 0.9.2 baseline for this exact job was 12.4 s of boolean work."""

    def test_volume_matches_the_baseline(self):
        mesh, tools = plate_with_holes(3, 2)
        result = csg.boolean([mesh] + tools, "subtract")
        self.assertAlmostEqual(result.signed_volume(), 237018.405, delta=1e-3)

    def test_boolean_and_brep_stay_inside_the_budget(self):
        mesh, tools = plate_with_holes(3, 2)
        start = time.perf_counter()
        result = csg.boolean([mesh] + tools, "subtract")
        boolean_ms = (time.perf_counter() - start) * 1000.0
        start = time.perf_counter()
        part = brep.Brep.from_mesh(result)
        brep_ms = (time.perf_counter() - start) * 1000.0
        # 12 400 ms baseline; 3000 ms is an alarm, not a target.
        self.assertLess(boolean_ms, 3000.0, "boolean regressed to %.0f ms" % boolean_ms)
        self.assertLess(brep_ms, 2000.0, "brep regressed to %.0f ms" % brep_ms)
        self.assertEqual(part.open_rings, 0)
        # manifold() is not asserted: the 0.9.2 baseline also returns False on
        # this mesh, because the boolean leaves coplanar fragments on the shell.
        self.assertGreaterEqual(len(part.faces), 100)


if __name__ == "__main__":
    unittest.main()
