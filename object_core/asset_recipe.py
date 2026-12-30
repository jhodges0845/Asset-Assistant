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
CANINE_REVISED_PREVIEW_KEY = 'quadruped_v18_preview'
CANINE_REVISED_PREVIEW_ASSET_IDENTITY = 'canine/18/rig-18'
_PREVIEW_IDENTITIES = {CANINE_PREVIEW_KEY: CANINE_PREVIEW_ASSET_IDENTITY,
                       CANINE_REVISED_PREVIEW_KEY: CANINE_REVISED_PREVIEW_ASSET_IDENTITY}


def preview_recipe_identity(provider_key):
    # Exact registered preview identity, or None; no aliases between revisions.
    return _PREVIEW_IDENTITIES.get(canonical_provider_key(provider_key))


def is_canine_preview_provider(provider_key):
    return preview_recipe_identity(provider_key) is not None


def is_canine_preview_identity(identity):
    return identity in _PREVIEW_IDENTITIES.values()


def effective_recipe_identity(provider_key, declared=None):
    """Resolve only a registered identity. None denotes omitted legacy metadata."""
    preview = preview_recipe_identity(provider_key)
    if preview is not None:
        if declared != preview:
            raise ValueError('The quadruped preview requires its explicit recipe/rig identity')
        return preview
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
