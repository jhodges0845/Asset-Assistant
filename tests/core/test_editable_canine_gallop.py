# SPDX-License-Identifier: GPL-3.0-or-later
"""Small, independent procedural gait contracts; no fixture files or reference images."""
import math
import unittest

try:
    import numpy as np
except ModuleNotFoundError:
    np = None

@unittest.skipIf(np is None, 'Numerical checks use Blender-bundled NumPy.')
class CanineRunTests(unittest.TestCase):
    def test_muscle_correction_rejects_infeasible_data(self):
        from object_core.animation.canine_gallop.projection import minimum_norm
        for a, b in (([[0]], [-1]), ([[1], [-1]], [0, -1]), ([[float('nan')]], [0])):
            with self.assertRaises(ValueError):
                minimum_norm(a, b)
        result, _, _ = minimum_norm([[1.,0.],[0.,1.]], [-1.,-2.])
        np.testing.assert_allclose(result, [-1.,-2.])

    def test_unit_rotations_include_half_turns(self):
        from object_core.animation.canine_gallop.rotations import quaternions, matrices
        q = np.eye(4).tolist() + [[1.,-2.,3.,4.], [-.15, .81, .55, .02]]
        R = matrices(np.array(q))
        np.testing.assert_allclose(matrices(quaternions(R)), R, rtol=0., atol=1.e-14)
        with self.assertRaises(ValueError):
            matrices(np.zeros((1,4)))

    def test_gallop_has_separate_fore_hind_and_suspension(self):
        from object_core.animation.canine_gallop.rig import make_rig
        from object_core.animation.canine_gallop.guides import motion
        for preset in ('standard', 'tall', 'compact'):
            r = make_rig(preset)
            self.assertEqual(len(r['names']), 52)
            for phase, supporting in ((.12, {'fore.left','fore.right'}), (.40, set()),
                                      (.62, {'hind.left','hind.right'}), (.90, set())):
                world, info, _ = motion(r, phase)
                self.assertEqual({k for k in r['cycles'] if info[k]['stance']}, supporting)
                for (role, side), limb in r['limbs'].items():
                    ring = limb['rings'][-1]; rest = r['R'][ring]
                    w = r['weights'][ring]
                    actual = np.einsum('vb,bij,vj->vi', w, world[:,:3,:3], rest) + w @ world[:,:3,3]
                    foot = info[role+'.'+side]
                    delta = np.array((0.,foot['forward_cm'],foot['world_lift_cm']))
                    self.assertLess(np.linalg.norm(actual[4]-rest[4]-delta), .001)
                    self.assertLess(abs(actual[:,2]-(.02+delta[2])).max(), .001)

    def test_editable_graph_has_periodic_cubic_subframe_contact(self):
        from object_core.animation.canine_gallop.graph import editable_graph, PhaseContext
        names, _, connected, frames, controls = editable_graph('standard')
        self.assertEqual(len(names), 52)
        self.assertEqual(controls.shape, (len(frames), 4, 52, 7))
        self.assertTrue(np.all(np.diff(frames, axis=1) > 0))
        np.testing.assert_array_equal(frames[:-1, 3], frames[1:, 0])
        np.testing.assert_array_equal(controls[-1, 3], controls[0, 0])
        self.assertFalse(np.any(controls[:, :, connected, :3]))
        self.assertTrue(np.isfinite(controls).all())
        model = PhaseContext('standard', 1., 13.2)
        # Independently evaluate cubic controls between arbitrary neighboring keys.
        for j in range(0, len(frames), 7):
            u = .37
            coeff = np.array([(1-u)**3, 3*(1-u)**2*u, 3*(1-u)*u*u, u**3])
            frame = coeff @ frames[j].astype(float)
            phase = (frame-1.) / 13.2
            pose = np.tensordot(coeff, controls[j], axes=(0,0))
            result = model.recover(pose[:, :3], pose[:, 3:])
            self.assertLess(max(model.feet(phase, result)), .001)
