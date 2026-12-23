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
