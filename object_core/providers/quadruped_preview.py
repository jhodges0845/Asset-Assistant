# SPDX-License-Identifier: GPL-3.0-or-later
"""Explicitly opt-in, neutral/manual-rig-only canine preview.

Only three complete-neutral specimens are qualified. This intentionally does not
advertise v16 dimensional or semantic transformations, generated clips or export.
"""
from functools import lru_cache
from .base import Parameter
from .quadruped import QUADRUPED_SEMANTIC_TARGETS
from .quadruped_preview_geometry import build_complete
from .quadruped_preview_rig import build_rig
from ..models import MeshPart, ObjectMesh

PREVIEW_KEY = 'quadruped_v17_preview'
REVISED_PREVIEW_KEY = 'quadruped_v18_preview'
PREVIEW_PRESETS = {
    'standard': (70.,55.,24.),
    'tall': (76.,72.,17.),
    'compact': (64.,46.,31.),
}


@lru_cache(maxsize=5)
def _construction(preset, *, revised=False):
    if type(revised) is not bool or (revised and preset not in ('standard','tall','compact')):
        raise ValueError('Revised preview supports exactly Standard, Tall or Compact')
    if preset not in PREVIEW_PRESETS:
        raise ValueError('Unsupported quadruped preview body preset')
    key=REVISED_PREVIEW_KEY if revised else PREVIEW_KEY
    identity='canine/18/rig-18' if revised else 'canine/17/rig-17'
    data=build_complete(PREVIEW_PRESETS[preset], revised=revised)
    mesh=ObjectMesh((MeshPart(key,tuple(data['vertices']),tuple(data['faces']),tuple(data['uv'])),))
    if data['recipe_identity']!=identity:
        raise ValueError('Quadruped preview recipe mismatch')
    skeleton,weights=build_rig(data,key,revised=revised)
    return mesh,skeleton,weights


class QuadrupedPreviewProvider:
    key=PREVIEW_KEY
    label='Quadruped (Experimental Preview)'
    supports_rig=True
    uses_skin_weights=True
    supports_idle=supports_locomotion=supports_run=supports_materials=False
    parameters=(Parameter('body_preset','Qualified Body Preset','standard',0,0,(
        ('standard','Standard (70 × 55 × 24 cm)'),
        ('tall','Tall (76 × 72 × 17 cm)'),
        ('compact','Compact (64 × 46 × 31 cm)'),
    )),)
    # Region names are retained for model context but semantic edits remain disabled.
    semantic_targets=QUADRUPED_SEMANTIC_TARGETS
    semantic_apply_capabilities=()

    def _resolve(self,values):
        if set(values)!={'body_preset'} or not isinstance(values['body_preset'],str):
            raise ValueError('Preview requires exactly one qualified body preset')
        return _construction(values['body_preset'])

    def mesh(self,values):
        return self._resolve(values)[0]

    def skeleton(self,values):
        return self._resolve(values)[1]

    def skin_weights(self,mesh,values):
        expected,_,weights=self._resolve(values)
        if mesh!=expected:
            raise ValueError('Preview rig requires the exact generated neutral mesh')
        return weights


class QuadrupedRevisedPreviewProvider(QuadrupedPreviewProvider):
    key=REVISED_PREVIEW_KEY
    label='Quadruped (Revised Experimental Preview)'
    parameters=(Parameter('body_preset','Qualified Body Preset','standard',0,0,(
        ('standard','Standard (70 x 55 x 24 cm)'),
        ('tall','Tall (76 x 72 x 17 cm)'),
        ('compact','Compact (64 x 46 x 31 cm)'),
    )),)

    def _resolve(self,values):
        if set(values)!={'body_preset'} or not isinstance(values['body_preset'],str) or values['body_preset'] not in ('standard','tall','compact'):
            raise ValueError('Revised preview requires exact Standard, Tall or Compact preset')
        return _construction(values['body_preset'], revised=True)
