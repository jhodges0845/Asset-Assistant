# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender adapter entry point. Importing this package does not require Blender."""

import sys

from . import core_gateway as core

sys.modules[__name__ + ".core"] = core

bl_info = {
    "name": "Asset Assistant", "author": "Asset Assistant contributors", "version": (0, 9, 0),
    "blender": (5, 2, 1), "location": "3D View > Sidebar > Asset Assistant",
    "description": "Generate, modify, rig, animate, validate, and export editable 3D assets", "category": "3D View",
}


def _prepare_workspace():
    """Install renderers and settings before Blender registers their classes."""
    from . import (
        animation_adoption_ui, animation_artist_ui, animation_json_contract, animation_json_ui, animation_modify_exchange,
        animation_names_ui, animation_tuning_ui, asset_file_import_ui, asset_identity_ui, asset_inspection_ui, avian_ui,
        checkpoint_component_repair, clothing_component_ui, component_adoption_ui, component_modify_apply,
        component_modify_exchange, hair_component_ui, import_normalization,
        imported_rig_access, lod_ui, model_json_ui, modification, modify_fastpath, modify_ui,
        normalized_import_workflow_ui, presentation_registry, rig_animate_ui, run_ui, self_rigged_accessory, ui,
        ui_fastpath, workflow_ui, workspace_create_ui, workspace_nav_ui, working_asset_ui,
    )
    presentation = presentation_registry.registry
    presentation.clear()
    lod_ui.install(presentation)
    run_ui.prepare(ui)
    avian_ui.prepare(ui)
    animation_tuning_ui.prepare(ui)
    workspace_nav_ui.install(presentation)
    workspace_create_ui.install(presentation, workflow_ui, ui, asset_inspection_ui, asset_file_import_ui)
    asset_identity_ui.install(presentation)
    normalized_import_workflow_ui.install(presentation, asset_identity_ui)
    rig_animate_ui.install(presentation, workspace_create_ui)
    workflow_ui.prepare(
        presentation, ui, modify_ui, animation_names_ui, working_asset_ui,
        component_adoption_ui, hair_component_ui, clothing_component_ui,
        animation_adoption_ui, self_rigged_accessory,
    )
    model_json_ui.install(presentation, modify_ui, workflow_ui, ui, bl_info["version"])
    animation_json_contract.install(animation_json_ui, bl_info["version"])
    animation_json_ui.install(animation_names_ui, animation_artist_ui)
    asset_inspection_ui.install(ui, presentation)
    import_normalization.install(asset_file_import_ui)
    imported_rig_access.install(ui)
    checkpoint_component_repair.install(working_asset_ui)
    ui_fastpath.install(ui)
    animation_modify_exchange.install(modification, modify_ui)
    modify_fastpath.install(modify_ui)
    component_modify_exchange.install(modify_ui)
    component_modify_apply.install(modify_ui)


def _features():
    """Ordered feature modules and the arguments shared by register and unregister."""
    from . import (
        animation_adoption_ui, animation_artist_ui, animation_json_ui, animation_names_ui,
        animation_tuning_ui, asset_file_import_ui, asset_inspection_ui, clothing_component_ui,
        component_adoption_ui, cura_scale_ui, generation_replace_ui, hair_component_ui,
        imported_rig_access, model_json_preview_ui, modify_ui, precision_avian_grid_ui, run_ui, self_rigged_accessory,
        ui, working_asset_ui,
    )

    settings = ui.HUMANOID_PG_settings
    return (
        (imported_rig_access,),
        (animation_names_ui,),
        (animation_artist_ui,),
        (animation_json_ui,),
        (animation_tuning_ui,),
        (animation_adoption_ui,),
        (generation_replace_ui,),
        (asset_inspection_ui,),
        (asset_file_import_ui,),
        (run_ui, settings),
        (precision_avian_grid_ui,),
        (cura_scale_ui, settings),
        (modify_ui,),
        (model_json_preview_ui,),
        (working_asset_ui,),
        (component_adoption_ui,),
        (hair_component_ui,),
        (clothing_component_ui,),
        (self_rigged_accessory,),
    )


def register():
    from . import lod_ui, ui

    _prepare_workspace()
    ui.register()
    lod_ui.register()
    for feature, *args in _features():
        feature.register(*args)


def unregister():
    from . import lod_ui, presentation_registry, ui

    # Preserve the existing lifecycle. LOD detaches first and scene settings last.
    lod_ui.unregister()
    for feature, *args in reversed(_features()):
        feature.unregister(*args)
    ui.unregister()
    presentation_registry.registry.clear()


def glTF2ExportUserExtension():
    """Lazy factory discovered by Blender glTF when this add-on is enabled."""
    from .lod_weight_export import WeightExportExtension
    return WeightExportExtension()


def glTF2ImportUserExtension():
    """Scoped color precision hook for explicit Asset Assistant imports."""
    from .gltf_color_import import ColorImportExtension
    return ColorImportExtension()
