# SPDX-License-Identifier: GPL-3.0-or-later
"""Shape contracts evaluated on actual generated vertices, not on the profile formula."""
import unittest
from object_core.geometry.surface_human_builder import HumanSurfaceBuilder, SurfaceHumanSpec

class HumanOrbitTests(unittest.TestCase):
    def test_both_recesses_are_open_between_distinct_lid_rims(self):
        mesh, report, _ = HumanSurfaceBuilder().build(SurfaceHumanSpec(), include_limb_indices=True)
        self.assertTrue(report["passed"])
        self.assertEqual((report["components"], report["boundary_edges"]), (1, 0))
        points = mesh.parts[0].vertices  # centimeters, standard 175 cm adult
        def depth(x, z):
            return min((p for p in points if p[1] > 0 and abs(p[2]-z)<.14),
                       key=lambda p: abs(p[0]-x))[1]
        for z in (163.2,163.7,164.0,164.45,165.2):
            self.assertAlmostEqual(depth(3.2,z),depth(-3.2,z),places=5)
        for side in (-1,1):
            x=3.2*side
            for z in (163.7,164.0,164.45):
                self.assertGreater(min(depth(x,163.2),depth(x,165.2))-depth(x,z), .65)

    def test_nose_bridge_turn_is_distributed_across_adjacent_columns(self):
        # Measure the transverse turn at each sampled ridge, not a rendering
        # or the smoothness of an isolated analytical expression.
        from math import atan2, degrees
        mesh, report, _ = HumanSurfaceBuilder().build(SurfaceHumanSpec(), include_limb_indices=True)
        self.assertTrue(report["passed"])
        rings = {}
        for x, y, z in mesh.parts[0].vertices:
            if 161 < z < 165 and abs(x) < 2.5 and y > 0:
                rings.setdefault(z, []).append((x, y))
        turns = []
        for z, points in sorted(rings.items()):
            points.sort()
            i = min(range(len(points)), key=lambda j: abs(points[j][0]))
            self.assertGreater(i, 0)
            self.assertLess(i, len(points)-1)
            left, center, right = points[i-1:i+2]
            self.assertAlmostEqual(left[1], right[1], places=5)
            self.assertGreater(center[1], right[1])
            incoming = atan2(center[1]-left[1], center[0]-left[0])
            outgoing = atan2(right[1]-center[1], right[0]-center[0])
            turns.append(abs(degrees(outgoing-incoming)))
        self.assertGreaterEqual(len(turns), 15)
        self.assertLess(max(turns), 65)
        self.assertLess(sum(turns)/len(turns), 55)
        # Preserve the established forward projection at tip and bridge.
        for height, depth in ((160.925,9.688), (162.936,8.410)):
            _, y, _ = min((p for p in mesh.parts[0].vertices
                if abs(p[0]) < .01 and p[1] > 0), key=lambda p:abs(p[2]-height))
            self.assertAlmostEqual(y, depth, places=2)
