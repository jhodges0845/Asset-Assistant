# SPDX-License-Identifier: GPL-3.0-or-later
"""Build paired clean .blend and JSON files from the packaged add-on in factory Blender."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import bpy


def build(folder, key, targets, profile):
    scene = bpy.data.scenes.new(key.title())
    bpy.context.window.scene = scene
    scene.unit_settings.system = 'METRIC'
    settings = scene.humanoid_settings
    settings.object_type = key
    if key == 'box':
        settings.box_width_cm = 150
        settings.box_height_cm = 60
    assert bpy.ops.humanoid.generate_blockout() == {'FINISHED'}
    root = settings.target
    if targets:
        assert bpy.ops.humanoid.add_basic_rig() == {'FINISHED'}
    settings.asset_assistant_create_view = 'MODIFY'
    path = folder / (key + '.json')
    assert bpy.ops.asset_assistant.modify_export_inspection(filepath=str(path)) == {'FINISHED'}
    request = json.loads(path.read_text(encoding='utf8'))['request_template']
    request['semantic_operations'] = [
        dict(operation='shape', target=t, arguments=dict(profile=profile, amount=1.)) for t in targets]
    if not targets:
        request['parameter_changes'] = {'rock_shape': .9}
    path.write_text(json.dumps(request, indent=2), encoding='utf8')
    blend = folder / (key + '.blend')
    bpy.data.libraries.write(str(blend), {scene}, compress=True)
    assert bpy.ops.asset_assistant.modify_import_request(filepath=str(path)) == {'FINISHED'}
    assert bpy.ops.asset_assistant.model_preview_imported() == {'FINISHED'}
    assert bpy.ops.asset_assistant.model_cancel_preview() == {'FINISHED'}
    assert settings.target == root


if __name__ == '__main__':
    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError('Use a fresh factory background process')
    output = Path(sys.argv[sys.argv.index('--')+1]).resolve()
    output.mkdir()
    with TemporaryDirectory() as stage:
        with ZipFile(Path(__file__).resolve().parents[1] / 'dist' / 'asset_assistant.zip') as archive:
            archive.extractall(stage)
        sys.path.insert(0, stage)
        import humanoid_blender
        humanoid_blender.register()
        try:
            build(output, 'box', (), None)
            build(output, 'avian', ('wing.left', 'wing.right'), 'soaring')
            build(output, 'quadruped', ('muzzle',), 'long')
            build(output, 'human', ('head',), 'oval')
            # Convert the isolated scene libraries to ordinary documents with a workspace.
            for blend in output.glob('*.blend'):
                bpy.ops.wm.open_mainfile(filepath=str(blend), load_ui=False)
                assert bpy.context.scene.humanoid_settings.target['object_type'] == blend.stem
                bpy.context.preferences.filepaths.save_version = 0
                bpy.ops.wm.save_as_mainfile(filepath=str(blend), compress=True)
                bpy.ops.wm.open_mainfile(filepath=str(blend), load_ui=False)
                assert bpy.ops.asset_assistant.modify_import_request(
                    filepath=str(blend.with_suffix('.json'))) == {'FINISHED'}
                assert bpy.ops.asset_assistant.model_preview_imported() == {'FINISHED'}
                assert bpy.ops.asset_assistant.model_apply_previewed() == {'FINISHED'}
        finally:
            humanoid_blender.unregister()
