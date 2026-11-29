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


@pytest.mark.parametrize('version', [7400, 7500])
def test_playback_metadata_preserves_other_fbx_bytes(tmp_path, version):
    from io_scene_fbx import encode_bin, parse_fbx
    from humanoid_blender.fbx_timebase import restore_fbx_playback_rate
    root = encode_bin.FBXElem(b'')
    def child(parent, name):
        element = encode_bin.FBXElem(name)
        parent.elems.append(element)
        return element
    child(root, b'FileId').add_bytes(b'0' * 16)
    child(root, b'CreationTime').add_string(b'2000-01-01 00:00:00:000')
    props = child(child(root, b'GlobalSettings'), b'Properties70')
    for name, kind, value in [(b'TimeMode', 'int', 14), (b'CustomFrameRate', 'double', 600.)]:
        prop = child(props, b'P')
        for field in (name, kind.encode(), b'', b''):
            prop.add_string(field)
        (prop.add_int32 if kind == 'int' else prop.add_float64)(value)
    child(root, b'UnrelatedPayload').add_bytes(b'preserve all compressed data and offsets')
    path = tmp_path / 'timing.fbx'
    encode_bin.write(str(path), root, version)
    before = path.read_bytes()
    restore_fbx_playback_rate(path, 24.)
    after = path.read_bytes()
    assert len(before) == len(after)
    assert sum(a != b for a, b in zip(before, after)) <= 12
    tree, actual_version = parse_fbx.parse(str(path))
    assert actual_version == version
    settings = next(e for e in tree.elems if e.id == b'GlobalSettings')
    values = {e.props[0]: e.props[-1] for e in settings.elems[0].elems}
    assert values[b'CustomFrameRate'] == 24.
    assert values[b'TimeMode'] == 14
    assert next(e for e in tree.elems if e.id == b'UnrelatedPayload').props[0] == b'preserve all compressed data and offsets'
    assert not list(tmp_path.glob('*.tmp'))


def test_invalid_fbx_metadata_is_not_modified(tmp_path):
    from humanoid_blender.fbx_timebase import restore_fbx_playback_rate
    path = tmp_path / 'invalid.fbx'
    original = b'not an FBX file'
    path.write_bytes(original)
    with pytest.raises(ValueError):
        restore_fbx_playback_rate(path, 24.)
    assert path.read_bytes() == original
