# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in canine preview providers for the three stock body presets.

The original preview is neutral/manual-rig only. The revised preview also
supports a managed Run; neither preview provides managed export or legacy gaits.
"""
from functools import lru_cache
from dataclasses import dataclass
from math import isfinite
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


@dataclass(frozen=True)
class EditableCanineRun:
    """Editable pose-channel clip, evaluated at the host's requested frame rate."""
    preset: str
    duration: float = .55

    def channels(self, frame_start, fps):
        from ..animation.canine_gallop.graph import editable_graph
        return editable_graph(self.preset, frame_start, self.duration * fps)


class QuadrupedRevisedPreviewProvider(QuadrupedPreviewProvider):
    # Authored only on a fresh explicit v18 rig. Legacy canine, generic import,
    # other gaits and managed export keep their separate capability gates.
    supports_run = True
    fixed_run_parameters = (.55, 1.0)

    animation_uses_parameters = True

    def run(self, duration=.55, strength=1., values=None):
        if not (isfinite(duration) and abs(duration - .55) <= 1.e-6 and
                isfinite(strength) and abs(strength - 1.) <= 1.e-6):
            raise ValueError('The revised canine gallop requires 0.55 seconds and full strength.')
        if values is None:
            values = {'body_preset': 'standard'}
        if set(values) != {'body_preset'} or values['body_preset'] not in PREVIEW_PRESETS:
            raise ValueError('Choose Standard, Tall or Compact for this gallop.')
        return EditableCanineRun(values['body_preset'])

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
