# SPDX-License-Identifier: GPL-3.0-or-later
from collections import Counter
import unittest

from object_core.objects import get_provider


class RockTests(unittest.TestCase):
    def test_dimensions_seams_and_replay(self):
        provider = get_provider('box')
        values = dict(width_cm=150, depth_cm=100, height_cm=60)
        self.assertEqual(provider.mesh(values), provider.mesh(dict(values, rock_shape=0)))
        for amount in (.01, .6, 1):
            args = dict(values, rock_shape=amount)
            part = provider.mesh(args).parts[0]
            self.assertEqual(part, provider.mesh(args).parts[0])
            self.assertEqual([(min(c), max(c)) for c in zip(*part.vertices)],
                             [(-75, 75), (-50, 50), (0, 60)])
            edges = Counter((a, b) for f in part.faces for a, b in zip(f, f[1:] + f[:1]))
            self.assertTrue(all(n == edges[b, a] == 1 for (a, b), n in edges.items()))
            self.assertEqual(len(part.vertices) - len(edges)//2 + len(part.faces), 2)
        for bad in (True, -1, 2, float('nan')):
            with self.assertRaises((ValueError, TypeError)):
                provider.mesh(dict(values, rock_shape=bad))
