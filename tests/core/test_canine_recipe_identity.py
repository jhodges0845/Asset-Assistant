# SPDX-License-Identifier: GPL-3.0-or-later
"""Only the shipping recipe is supported; cache keys must match its identity."""
import unittest
from unittest.mock import patch

from object_core.objects import get_provider
from object_core.providers.quadruped import _construction, _quadruped_construction
from object_core.providers.quadruped_anatomy import CANINE_V16_IDENTITY, CanineRecipe, resolve_canine_recipe
from object_core.providers.quadruped_gait import generate_contact_clip


class CanineRecipeIdentityTests(unittest.TestCase):
    def setUp(self):
        self.values = {p.key: p.default for p in get_provider('quadruped').parameters}

    def test_explicit_v16_reuses_the_correct_cached_construction(self):
        first = _construction(self.values)
        explicit = _construction(self.values, CANINE_V16_IDENTITY)
        self.assertIs(first, explicit)
        self.assertEqual((explicit[1].recipe_id, explicit[1].recipe_version), CANINE_V16_IDENTITY)

    def test_unknown_recipe_never_creates_an_alias_in_the_cache(self):
        original = _construction(self.values)
        bad = (('canine', '17'), ('avian', '16'), ('canine', ''), ('canine', 16))
        before = _quadruped_construction.cache_info().currsize
        clips_before = generate_contact_clip.cache_info().currsize
        for identity in bad:
            with self.subTest(identity=identity):
                with self.assertRaisesRegex(ValueError, 'Unsupported canine recipe'):
                    _construction(self.values, identity)
                with self.assertRaisesRegex(ValueError, 'Unsupported canine recipe'):
                    generate_contact_clip(.72, 1., True, tuple(sorted(self.values.items())), identity)
        self.assertEqual(_quadruped_construction.cache_info().currsize, before)
        self.assertEqual(generate_contact_clip.cache_info().currsize, clips_before)
        self.assertIs(_construction(self.values), original)
        self.assertEqual(resolve_canine_recipe(*CANINE_V16_IDENTITY).recipe_version, '16')

    def test_registration_cannot_silently_alias_a_future_version(self):
        with patch.object(CanineRecipe, 'recipe_version', '17'):
            with self.assertRaisesRegex(ValueError, 'identity does not match'):
                resolve_canine_recipe(*CANINE_V16_IDENTITY)
