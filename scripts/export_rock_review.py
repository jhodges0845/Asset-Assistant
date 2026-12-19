# SPDX-License-Identifier: GPL-3.0-or-later
"""Fresh background Blender only. Pass a new bundle directory after --."""
from pathlib import Path
import sys
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from blender_adapter.adapter import create_character
from blender_adapter.lod import preview_static_lods
from blender_adapter.lod_export import export_static_lod_bundle
from blender_adapter.modification import inspect_generated_asset, apply_parameter_modification
from object_core.modification import ModificationRequest, plan_modification
from object_core.objects import get_provider


def main(destination):
    context = bpy.context
    provider = get_provider('box')
    values = dict(width_cm=150, depth_cm=100, height_cm=60, rock_shape=0)
    root = create_character(provider.mesh(values), name='Rock', scene=context.scene)
    root['object_type'] = provider.key
    for key, value in values.items():
        root[key] = value
    request = ModificationRequest(parameter_changes=(('rock_shape', .9),))
    plan = plan_modification(inspect_generated_asset(root), request)
    apply_parameter_modification(root, plan)
    source = next(o for o in root.children if o.type == 'MESH')
    source.data.materials.append(bpy.data.materials.new('Stone'))
    preview = preview_static_lods(source, context.scene)
    preview.apply()
    export_static_lod_bundle(preview.collection, context, destination)
    (destination / 'project.godot').write_text('config_version=5\n[application]\nconfig/name="Rock review"\n')
    from blender_adapter.targets import get_adapter
    result = get_adapter('CURA').export(root, context, destination / 'rock.stl')
    if not result.success:
        raise RuntimeError(str(result.issues))


if __name__ == '__main__':
    main(Path(sys.argv[sys.argv.index('--') + 1]).resolve())
