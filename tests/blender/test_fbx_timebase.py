# SPDX-License-Identifier: GPL-3.0-or-later
import pytest
import bpy
from humanoid_blender.fbx_timebase import staged_timebase, timebase_scale
from humanoid_blender.animation import action_curves


def test_bounded_grid():
    assert timebase_scale([(1, 29.799999237), (1, 18.280000686)], 24) == 25
    assert timebase_scale([(1, 97)], 24) == 1
    with pytest.raises(ValueError):
        timebase_scale([(1, 29.8)], 10000)


@pytest.mark.parametrize('fail', [False, True])
def test_copy_staging_preserves_source_and_restores_scene(fail):
    scene = bpy.context.scene
    obj = bpy.data.objects.new('TimingProbe', None)
    scene.collection.objects.link(obj)
    for frame, value in [(1, 0), (15.4, 1), (29.8, 0)]:
        obj.location.x = value
        obj.keyframe_insert(data_path='location', frame=frame)
    source = obj.animation_data.action
    slot = getattr(obj.animation_data, 'action_slot', None)
    def snapshot():
        return tuple((tuple(k.co), tuple(k.handle_left), tuple(k.handle_right))
                     for c in action_curves(source, slot) for k in c.keyframe_points)
    before = snapshot()
    count = len(bpy.data.actions)
    timing = (scene.render.fps, scene.frame_start, scene.frame_end, scene.frame_current, scene.frame_subframe)
    try:
        try:
            with staged_timebase(scene, [source]) as (copies, scale):
                assert scale == 5
                assert copies[0] != source
                assert snapshot() == before
                assert scene.render.fps == timing[0] * scale
                assert abs(copies[0].frame_range[1] - 149) < 1e-4
                if fail:
                    raise RuntimeError('injected export failure')
        except RuntimeError:
            assert fail
        assert snapshot() == before
        assert obj.animation_data.action == source
        assert len(bpy.data.actions) == count
        assert (scene.render.fps, scene.frame_start, scene.frame_end, scene.frame_current, scene.frame_subframe) == timing
    finally:
        bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.actions.remove(source)


def test_time_dependent_modifier_rejected_without_leaking_copies():
    obj = bpy.data.objects.new('ModifierTimingProbe', None)
    bpy.context.scene.collection.objects.link(obj)
    obj.keyframe_insert(data_path='location', frame=1)
    obj.location.x = 1
    obj.keyframe_insert(data_path='location', frame=29.8)
    source = obj.animation_data.action
    slot = obj.animation_data.action_slot
    curves = tuple(action_curves(source, slot))
    modifier = curves[0].modifiers.new('NOISE')
    before = len(bpy.data.actions)
    fps = bpy.context.scene.render.fps
    try:
        with pytest.raises(ValueError, match='modifiers'):
            with staged_timebase(bpy.context.scene, [source]):
                pytest.fail('Noise must not be reinterpreted at a different timebase')
        assert len(bpy.data.actions) == before
        assert bpy.context.scene.render.fps == fps
        assert obj.animation_data.action == source
        assert curves[0].modifiers[0] == modifier
    finally:
        bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.actions.remove(source)
