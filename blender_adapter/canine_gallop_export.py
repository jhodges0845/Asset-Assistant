# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only preflight for one tightly bounded stock Godot GLB workflow.

This module does not attach, replace, normalize, or write any source Action.
Other destinations and detached exports keep their previous recipe restrictions.
"""
from functools import lru_cache
from math import isclose
from .core import ValidationIssue


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def eligibility_issues(root, context, asset_use, *, path=None):
    from .canine_identity import asset_recipe_identity, provider_for_asset
    try:
        _require(asset_recipe_identity(root) == "canine/18/rig-18",
                 "Choose regular GLB for other models; revised Run export needs its original quadruped.")
        provider = provider_for_asset(root)
        _require(provider.key=="quadruped_v18_preview" and root.get("body_preset") in ("standard", "tall", "compact"),
                 "This managed GLB path only accepts the original revised Standard, Tall or Compact Run.")
        _require(asset_use=="ANIMATED" and (path is None or path.suffix.lower()==".glb"),
                 "Use Godot, Animated, and a GLB file for this revised Run.")
        _require(root.get("asset_assistant_asset_id") and not root.get("asset_assistant_components")
                 and not root.get("asset_assistant_semantic_operations")
                 and len(root.children)==2,
                 "Use an original quadruped with no attached assets or modifiers.")
        rigs=[ob for ob in root.children if ob.type=="ARMATURE"]
        meshes=[ob for ob in root.children if ob.type=="MESH"]
        _require(len(rigs)==len(meshes)==1, "Expected one original body and one original armature.")
        rig,body=rigs[0],meshes[0]
        from .animation import generated_actions
        from .animation_records import inspect_animation_record
        generated=generated_actions(root)
        _require(len(generated)==1 and generated[0].get("asset_assistant_clip")=="Run",
                 "Only the single owned Run is supported. Other clips were preserved.")
        action=generated[0];data=rig.animation_data
        _require(data is not None and data.action==action and not data.drivers and not data.nla_tracks and
                 rig.data.pose_position=="POSE", "Select the generated Run without artist tracks or drivers.")
        _require(len(action.slots)==1 and data.action_slot==action.slots[0] and
                 len(action.layers)==1 and len(action.layers[0].strips)==1 and
                 len(action.layers[0].strips[0].channelbags)==1, "The original Action binding has changed.")
        rec=inspect_animation_record(root,action)
        _require(rec.source.value=="generated" and rec.root_motion.value=="in_place" and rec.owns_curves and
                 rec.looping and rec.provider_key==provider.key and rec.source_reference==provider.key+":run" and
                 rec.capability=="run" and rec.export_name=="Run" and rec.display_name=="Run",
                 "The stored animation is not the original managed in-place Run.")
        fps=context.scene.render.fps/context.scene.render.fps_base
        _require(rec.fps==fps==24 and rec.frame_start==1 and isclose(rec.frame_end,14.2,abs_tol=1e-5)
                 and isclose(float(root.get("coordinate_scale",0.)),.01,abs_tol=1e-9),
                 "Use the original 24 fps, 0.55-second Run and generated scale.")
        if path is not None:
            _validate_exact(root,body,rig,action,provider,rec)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, RuntimeError, ZeroDivisionError) as exc:
        return (ValidationIssue("export_recipe_identity", "ERROR", str(exc)),)
    return ()


@lru_cache(maxsize=3)
def _canonical_graph(preset, frame_start, fps):
    # Cache expected controls only. Current Blender keys/weights are always re-read.
    from .core import provider_for_recipe
    provider=provider_for_recipe("quadruped_v18_preview","canine/18/rig-18")
    data=provider.run(.55,1.,values={"body_preset":preset}).channels(frame_start,fps)
    for array in data[1:]:
        array.setflags(write=False)
    return data


def _validate_exact(root,body,rig,action,provider,record):
    import numpy as np
    from .animation import action_curves
    from .modification import _geometry_owned, _identity_matrix
    from .quadruped_preview_ownership import _preview_geometry_exact, _preview_rig_exact
    from .canine_gallop_curves import convert_graph, curve_points
    values={"body_preset":root["body_preset"]}
    _require(_identity_matrix(root.matrix_world) and _geometry_owned(root,provider,values,(),[])
             and _preview_geometry_exact(root,provider,values,permit_material=True)
             and _preview_rig_exact(root,provider,values,owned_action=action),
             "Geometry, skin, or rig differs from the original. Existing changes were preserved.")
    _require(len(body.data.materials)==1 and body.data.materials[0] is not None and
             all(p.material_index==0 for p in body.data.polygons),
             "Use Add Missing Materials to prepare one body material; artist material sets were preserved.")
    _require(not any(b.rotation_mode!="QUATERNION" for b in rig.pose.bones),
             "Bone rotation modes no longer match this managed Run.")
    names,source,connected,frames,controls=_canonical_graph(values["body_preset"],record.frame_start,record.fps)
    native=np.array([np.asarray(rig.data.bones[n].matrix_local,dtype="f8") for n in names])
    frames,controls=convert_graph(names,source,native,frames,controls,connected,float(root["coordinate_scale"]))
    curves=action_curves(action,rig.animation_data.action_slot)
    lookup={(c.data_path,c.array_index):c for c in curves}
    _require(len(curves)==len(lookup)==7*len(names),"Changed Run channel layout.")
    for j,name in enumerate(names):
        bone=rig.pose.bones[name]
        for i in range(7):
            prop="location" if i<3 else "rotation_quaternion"
            c=lookup[(bone.path_from_id(prop),i if i<3 else i-3)]
            _require(not c.mute and not c.sampled_points and c.is_valid and len(c.modifiers)==1 and
                     c.modifiers[0].type=="CYCLES" and not c.modifiers[0].mute and
                     not c.modifiers[0].use_restricted_range and not c.modifiers[0].use_influence and
                     c.modifiers[0].mode_before=="REPEAT" and c.modifiers[0].mode_after=="REPEAT" and
                     c.modifiers[0].cycles_before==c.modifiers[0].cycles_after==0,
                     "Edited Run channels or modifiers are not qualified; your Action is unchanged.")
            keys=c.keyframe_points
            _require(len(keys)==len(frames)+1 and all(k.interpolation=="BEZIER" and
                     k.handle_left_type=="FREE" and k.handle_right_type=="FREE" for k in keys),
                     "The original cubic keys or handle modes have changed; no export was written.")
            for field,expected in zip(("co","handle_left","handle_right"),curve_points(frames,controls[:,:,j,i])):
                actual=np.empty(expected.size,dtype="f4");keys.foreach_get(field,actual)
                _require(np.array_equal(actual,expected.ravel()),
                         "Edited Run controls are preserved. Export an untouched generated Run instead.")
