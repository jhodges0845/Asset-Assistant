# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only resolution of generated canine root/rig metadata."""
from .core import (CANINE_V16_ASSET_IDENTITY, canonical_provider_key, preview_recipe_identity, is_canine_preview_identity,
                   effective_recipe_identity, provider_for_recipe)

CANINE_IDENTITY_KEY = 'asset_assistant_canine_recipe_identity'


def asset_recipe_identity(root):
    """Resolve legacy or explicit canine metadata, rejecting mixed root/rig pairs."""
    if root is None or root.get('generator') not in ('humanoid_blockout', 'object_generator'):
        return None
    provider_key = canonical_provider_key(root.get('object_type', 'humanoid'))
    explicit = CANINE_IDENTITY_KEY in root
    declared = root.get(CANINE_IDENTITY_KEY) if explicit else None
    if explicit and (not isinstance(declared, str) or not declared):
        raise ValueError('Invalid canine recipe/rig identity on the asset')
    identity = effective_recipe_identity(provider_key, declared)
    rigs = tuple(obj for obj in root.children if obj.type == 'ARMATURE'
                 and not obj.get('asset_assistant_component_id')
                 and not obj.get('asset_assistant_component_rig'))
    for rig in rigs:
        rig_explicit = CANINE_IDENTITY_KEY in rig
        if rig_explicit != explicit or (rig_explicit and rig[CANINE_IDENTITY_KEY] != declared):
            if identity is not None or rig_explicit:
                raise ValueError('Canine asset and rig recipe identities do not match; preserve the existing asset')
    if identity is not None:
        # Check only known generated actions attached to this rig, not artist
        # actions or unrelated/imported clip libraries.
        from types import SimpleNamespace
        from .animation import generated_actions
        actions = tuple(action for rig in rigs
                        for action in generated_actions(SimpleNamespace(children=(rig,))))
        for action in actions:
            if (CANINE_IDENTITY_KEY in action) != explicit or (
                    explicit and action[CANINE_IDENTITY_KEY] != declared):
                raise ValueError('Canine generated action recipe identity does not match the asset/rig')
    return identity


def provider_for_asset(root):
    identity = asset_recipe_identity(root)
    return provider_for_recipe(root.get('object_type', 'humanoid'), identity)


def mark_new_canine_asset(root):
    """Stamp only newly generated roots, not legacy reads or existing assets."""
    key = canonical_provider_key(root.get('object_type', 'humanoid'))
    if key == 'quadruped':
        root[CANINE_IDENTITY_KEY] = CANINE_V16_ASSET_IDENTITY
    elif preview_recipe_identity(key) is not None:
        root[CANINE_IDENTITY_KEY] = preview_recipe_identity(key)


def preserve_recipe_on_staged_asset(source, staged):
    """Carry explicit identity across a replacement; wholly unmarked stays legacy."""
    source_identity = asset_recipe_identity(source)
    staged_preview = preview_recipe_identity(staged.get("object_type"))
    if is_canine_preview_identity(source_identity) or staged_preview is not None:
        if source_identity != staged_preview:
            raise ValueError("Preview revisions cannot be migrated in place; create a new asset.")
    if CANINE_IDENTITY_KEY in source:
        staged[CANINE_IDENTITY_KEY] = source[CANINE_IDENTITY_KEY]
        for rig in (obj for obj in staged.children if obj.type == 'ARMATURE'):
            rig[CANINE_IDENTITY_KEY] = source[CANINE_IDENTITY_KEY]


def bind_new_rig_to_recipe(root, rig):
    if CANINE_IDENTITY_KEY in root:
        rig[CANINE_IDENTITY_KEY] = root[CANINE_IDENTITY_KEY]


def bind_new_action_to_recipe(root, action):
    if CANINE_IDENTITY_KEY in root:
        action[CANINE_IDENTITY_KEY] = root[CANINE_IDENTITY_KEY]



def validate_recipe_ancestors(objects):
    """Validate generated source roots before a detached export/transfer scope."""
    seen = set()
    for obj in objects:
        while obj is not None and obj not in seen:
            seen.add(obj)
            if is_canine_preview_identity(asset_recipe_identity(obj)):
                raise ValueError('Experimental quadruped preview has no qualified managed export yet.')
            obj = obj.parent
