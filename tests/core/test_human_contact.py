# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from object_core.providers.human_gait import contact_schedule
from object_core.objects import get_provider

class HumanContactTests(unittest.TestCase):
    def test_walk_support_and_run_flight_schedules(self):
        for running in (False,True):
            schedules=contact_schedule(1.,1.,180,running)
            counts=[sum(c.target(i/128).in_stance for c in schedules.values()) for i in range(128)]
            self.assertEqual(min(counts),0 if running else 1)
            self.assertEqual(max(counts),1 if running else 2)

    def test_parameter_aware_motion_is_closed_and_keeps_knees_backward(self):
        p=get_provider('human')
        for name,duration in (('locomotion',1.2),('run',.72)):
            clip=getattr(p,name)(duration,1.)
            for track in clip.tracks:
                self.assertEqual(track.keys[0][1],track.keys[-1][1])
                if track.bone.startswith('lower_leg.'):
                    self.assertTrue(all(angle<0 for _,angle in track.keys))
            self.assertEqual(clip.translations[0].keys[0][1],clip.translations[0].keys[-1][1])

    def test_idle_explicitly_resets_contact_root_translation(self):
        clip = get_provider('human').idle(4., 1.)
        self.assertEqual([(t.bone,t.keys) for t in clip.translations],
                         [('root',((0.,(0.,0.,0.)),(4.,(0.,0.,0.))))])

    def test_walk_accepts_weight_then_extends_stance_leg_without_flattening_swing(self):
        from math import degrees
        clip = get_provider('human').locomotion(1.2, 1.)
        for side, offset in (('left', 0.), ('right', .5)):
            track = next(t for t in clip.tracks if t.bone == 'lower_leg.' + side)
            bends = {round((t / clip.duration - offset) % 1., 8): -degrees(a)
                     for t, a in track.keys}
            contact, loading, stance = (bends[key] for key in (0., .125, .3125))
            self.assertLess(contact, 18)
            self.assertLess(stance, 18)
            self.assertGreater(loading, max(contact, stance) + 5)
            self.assertGreater(max(v for k, v in bends.items() if .65 < k < 1.), 43)

    def test_run_and_exaggerated_walk_preserve_the_existing_compression_and_lift(self):
        from math import cos, pi
        from object_core.providers.human_gait import body_crouch
        for running, strength in ((True, .7), (True, 1.4), (False, 2.)):
            for phase in (0., .12, .25, .31, .5, .81, 1.):
                expected = 180*min(strength, 1.)*((.045 if running else .020)
                    + .008*(.5+.5*cos(4*pi*phase)))
                self.assertAlmostEqual(body_crouch(180, strength, running, phase), expected)
            schedule = contact_schedule(1., strength, 180, running)['left']
            self.assertAlmostEqual(schedule.swing_height_cm, 180*(.05 if running else .025)*min(strength, 1.))
