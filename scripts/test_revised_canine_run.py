# SPDX-License-Identifier: GPL-3.0-or-later
"""Test the ordinary stock Run button in a disposable Blender process."""
import hashlib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import bpy
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import blender_adapter
from blender_adapter.animation import action_curves, generated_action
from blender_adapter.animation_records import inspect_animation_record
from blender_adapter.targets import recipe_export_issues


def fingerprint(action, slot):
    curves = action_curves(action, slot)
    assert len(curves) == 52 * 7
    result = hashlib.sha256()
    for curve in sorted(curves, key=lambda c: (c.data_path, c.array_index)):
        keys = curve.keyframe_points
        assert len(keys) > 2 and all(k.interpolation == 'BEZIER' for k in keys)
        result.update(curve.data_path.encode())
        result.update(bytes([curve.array_index]))
        values = np.empty(len(keys)*2, dtype='f4')
        for attr in ('co', 'handle_left', 'handle_right'):
            keys.foreach_get(attr, values)
            result.update(values.tobytes())
    return result.hexdigest()


def check():
    settings = bpy.context.scene.humanoid_settings
    settings.object_type = 'quadruped_v18_preview'
    settings.quadruped_v18_preview_body_preset = 'standard'
    assert bpy.ops.humanoid.generate_blockout() == {'FINISHED'}
    assert bpy.ops.humanoid.add_basic_rig() == {'FINISHED'}
    root = settings.target
    rig, = (obj for obj in root.children if obj.type == 'ARMATURE')
    assert len(rig.data.bones) == 52 and not rig.animation_data
    settings.animation_clip = 'RUN'
    assert bpy.ops.humanoid.select_animation_clip() == {'FINISHED'}
    action = generated_action(root, 'Run')
    record = inspect_animation_record(root, action)
    assert record.looping and record.owns_curves and record.capability == 'run'
    before = (record.animation_id, fingerprint(action, rig.animation_data.action_slot))
    assert bpy.ops.humanoid.select_animation_clip() == {'FINISHED'}
    assert generated_action(root, 'Run') == action
    assert recipe_export_issues(root)[0].status == 'ERROR'
    with TemporaryDirectory() as tmp:
        path = str(Path(tmp) / 'stock-run.blend')
        assert bpy.ops.wm.save_as_mainfile(filepath=path, check_existing=False) == {'FINISHED'}
        assert bpy.ops.wm.open_mainfile(filepath=path) == {'FINISHED'}
        root = bpy.context.scene.humanoid_settings.target
        rig, = (obj for obj in root.children if obj.type == 'ARMATURE')
        action = generated_action(root, 'Run')
        assert rig.animation_data.action == action
        assert before == (inspect_animation_record(root,action).animation_id,
                          fingerprint(action,rig.animation_data.action_slot))
    print('Stock revised Standard Run: normal generate, select, save and reopen passed.')


if __name__ == '__main__':
    blender_adapter.register()
    try:
        check()
    finally:
        blender_adapter.unregister()
