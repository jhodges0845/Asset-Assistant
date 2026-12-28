# SPDX-License-Identifier: GPL-3.0-or-later
"""Version identity for recipe-dependent generated canine operations.

The persisted token binds both the anatomical recipe and compatible rig schema.
Missing identity retains the established legacy v16 behavior, not "latest".
"""
from .objects import canonical_provider_key, get_provider
from .providers.quadruped_anatomy import CANINE_V16_IDENTITY, resolve_canine_recipe

CANINE_V16_ASSET_IDENTITY = 'canine/16/rig-16'
CANINE_PREVIEW_KEY = 'quadruped_v17_preview'
CANINE_PREVIEW_ASSET_IDENTITY = 'canine/17/rig-17'


def effective_recipe_identity(provider_key, declared=None):
    """Resolve only a registered identity. None denotes omitted legacy metadata."""
    if canonical_provider_key(provider_key) == CANINE_PREVIEW_KEY:
        if declared != CANINE_PREVIEW_ASSET_IDENTITY:
            raise ValueError('The quadruped preview requires its explicit recipe/rig identity')
        return CANINE_PREVIEW_ASSET_IDENTITY
    if canonical_provider_key(provider_key) != 'quadruped':
        if declared is not None:
            raise ValueError('Canine recipe/rig identity does not match the provider')
        return None
    if declared is not None and declared != CANINE_V16_ASSET_IDENTITY:
        raise ValueError('Unsupported canine recipe/rig identity: ' + repr(declared))
    resolve_canine_recipe(*CANINE_V16_IDENTITY)
    return CANINE_V16_ASSET_IDENTITY


def provider_for_recipe(provider_key, identity=None):
    """Provider for the declared asset identity; preview never resolves as v16."""
    effective_recipe_identity(provider_key, identity)
    return get_provider(provider_key)
