# SPDX-License-Identifier: GPL-3.0-or-later
"""Actual Create/Rig/Modify/reopen and conservative preservation."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import bpy

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import blender_adapter
from blender_adapter.canine_identity import CANINE_IDENTITY_KEY,asset_recipe_identity
from blender_adapter.modification import inspect_generated_asset,apply_parameter_modification
from blender_adapter.targets import recipe_export_issues
from blender_adapter.animation import add_idle,add_run
from blender_adapter.animation_json_ui import validate_animation_payload,_ANIMATION_SCHEMA
from object_core.asset_recipe import CANINE_PREVIEW_KEY,CANINE_PREVIEW_ASSET_IDENTITY,CANINE_V16_ASSET_IDENTITY
from object_core.objects import get_provider
from object_core.modification import plan_modification
from object_core.modify_exchange import inspection_document,request_from_document


def rejects(fn):
    try:fn()
    except (ValueError,RuntimeError):return
    raise AssertionError('Expected rejection')


def blocks(op):
    try:result=op()
    except RuntimeError:return
    assert result=={'CANCELLED'},result


def child(root,kind):
    return next(o for o in root.children if o.type==kind)


def check(root,preset):
    snap=inspect_generated_asset(root);assert snap.owns_geometry and snap.owns_rig,snap.warnings
    assert snap.recipe_identity==CANINE_PREVIEW_ASSET_IDENTITY
    body=child(root,'MESH');rig=child(root,'ARMATURE');p=get_provider(CANINE_PREVIEW_KEY)
    assert len(rig.data.bones)==52 and len(body.data.vertices)==p.mesh({'body_preset':preset}).vertex_count
    assert rig[CANINE_IDENTITY_KEY]==root[CANINE_IDENTITY_KEY]==CANINE_PREVIEW_ASSET_IDENTITY
    assert all(1<=len(v.groups)<=4 and abs(sum(g.weight for g in v.groups)-1)<1e-6 for v in body.data.vertices)
    bpy.context.view_layer.update();ev=body.evaluated_get(bpy.context.evaluated_depsgraph_get())
    assert max((a.co-b.co).length/root['coordinate_scale'] for a,b in zip(body.data.vertices,ev.data.vertices))<.001
    return snap,rig,body


blender_adapter.register()
try:
    s=bpy.context.scene.humanoid_settings
    s.object_type='quadruped';assert bpy.ops.humanoid.generate_blockout()=={'FINISHED'}
    legacy=s.target;assert bpy.ops.humanoid.add_basic_rig()=={'FINISHED'}
    oldrig=child(legacy,'ARMATURE');assert len(oldrig.data.bones)==19
    assert asset_recipe_identity(legacy)==CANINE_V16_ASSET_IDENTITY
    legacy_name=legacy.name;legacy_mesh=child(legacy,'MESH').data
    s.object_type=CANINE_PREVIEW_KEY
    blocks(bpy.ops.asset_assistant.generate_replace_current)
    assert bpy.data.objects.get(legacy_name)==legacy
    assert bpy.ops.humanoid.generate_blockout()=={'FINISHED'}
    root=s.target;rootid=root['asset_assistant_asset_id'];assert root!=legacy
    assert bpy.ops.humanoid.add_basic_rig()=={'FINISHED'}
    for preset in ('standard','tall','compact'):
        if root['body_preset']!=preset:
            setattr(s,CANINE_PREVIEW_KEY+'_body_preset',preset)
            assert bpy.ops.asset_assistant.modify_preview()=={'FINISHED'}
            assert bpy.ops.asset_assistant.modify_apply()=={'FINISHED'}
        snap,rig,body=check(root,preset)
        assert root['asset_assistant_asset_id']==rootid and child(legacy,'MESH').data==legacy_mesh
    del rig[CANINE_IDENTITY_KEY];rejects(lambda:asset_recipe_identity(root))
    rig[CANINE_IDENTITY_KEY]=CANINE_PREVIEW_ASSET_IDENTITY
    del root[CANINE_IDENTITY_KEY];rejects(lambda:asset_recipe_identity(root))
    root[CANINE_IDENTITY_KEY]=CANINE_PREVIEW_ASSET_IDENTITY
    snap,rig,body=check(root,'compact')
    assert recipe_export_issues(root) and recipe_export_issues(root)[0].status=='ERROR'
    rejects(lambda:add_idle(root,bpy.context.scene));rejects(lambda:add_run(root,bpy.context.scene))
    rejects(lambda:validate_animation_payload({'schema':_ANIMATION_SCHEMA,'target':{}},rig))
    doc=inspection_document(snap)['request_template']
    req=request_from_document(dict(doc,parameter_changes={'body_preset':'standard'}),snap)
    plan=plan_modification(snap,req);assert plan.safe_to_apply
    missing=dict(doc);missing.pop('recipe_identity');rejects(lambda:request_from_document(missing,snap))
    material=bpy.data.materials.new('Artist preview material');body.data.materials.append(material)
    assert not inspect_generated_asset(root).owns_geometry
    rejects(lambda:apply_parameter_modification(root,plan));assert body.data.materials[0]==material
    body.data.materials.clear()
    v=body.data.vertices[150];group=body.vertex_groups[v.groups[0].group];old=v.groups[0].weight
    group.add([150],old*.8,'REPLACE');assert not inspect_generated_asset(root).owns_rig
    rejects(lambda:apply_parameter_modification(root,plan));group.add([150],old,'REPLACE')
    # New neck/head/tail are real artist controls; only their appended skin moves.
    from object_core.providers.quadruped_preview_geometry import build_complete
    from object_core.providers.quadruped_preview import PREVIEW_PRESETS
    keys=build_complete(PREVIEW_PRESETS['compact'])['keys']
    retained=[i for i,k in enumerate(keys[:1986]) if k[0] not in ('head_tip','tail_tip')]
    def evaluated_coordinates():
        bpy.context.view_layer.update()
        return [v.co.copy() for v in body.evaluated_get(bpy.context.evaluated_depsgraph_get()).data.vertices]
    neutral=evaluated_coordinates()
    for bone_name in ('neck','head','tail.3'):
        bone=rig.pose.bones[bone_name];bone.rotation_mode='XYZ';bone.rotation_euler.x=.1
        assert not inspect_generated_asset(root).owns_rig
        rejects(lambda:apply_parameter_modification(root,plan))
        posed=evaluated_coordinates()
        scale=root['coordinate_scale']
        assert max((a-b).length/scale for a,b in zip(neutral,posed))>.001
        assert max((neutral[i]-posed[i]).length/scale for i in retained)<.001
        bone.rotation_euler.x=0
    reset=evaluated_coordinates()
    assert max((a-b).length/root['coordinate_scale'] for a,b in zip(neutral,reset))<.001
    uv=body.data.uv_layers[0].data[0];old_uv=uv.uv.copy();uv.uv.x+=.01
    assert not inspect_generated_asset(root).owns_geometry
    rejects(lambda:apply_parameter_modification(root,plan));uv.uv=old_uv
    body.data.polygons[0].use_smooth=True
    assert not inspect_generated_asset(root).owns_geometry
    rejects(lambda:apply_parameter_modification(root,plan));assert body.data.polygons[0].use_smooth
    body.data.polygons[0].use_smooth=False
    attr=body.data.attributes.new('artist_mask','FLOAT','POINT')
    assert not inspect_generated_asset(root).owns_geometry
    rejects(lambda:apply_parameter_modification(root,plan));assert body.data.attributes.get('artist_mask')==attr
    body.data.attributes.remove(attr)
    collection=bpy.data.collections.new('Artist secondary collection');bpy.context.scene.collection.children.link(collection)
    collection.objects.link(body)
    assert not inspect_generated_asset(root).owns_geometry
    rejects(lambda:apply_parameter_modification(root,plan));assert body.name in collection.objects
    collection.objects.unlink(body)
    artist_action=bpy.data.actions.new('Artist manual pose');rig.animation_data_create().action=artist_action
    assert not inspect_generated_asset(root).owns_rig
    rejects(lambda:apply_parameter_modification(root,plan));assert rig.animation_data.action==artist_action
    rig.animation_data_clear()
    rig.animation_data_create().nla_tracks.new()
    assert not inspect_generated_asset(root).owns_rig
    rejects(lambda:apply_parameter_modification(root,plan));assert len(rig.animation_data.nla_tracks)==1
    rig.animation_data_clear()
    check(root,'compact')
    s.object_type='quadruped';blocks(bpy.ops.asset_assistant.generate_replace_current)
    assert bpy.data.objects.get(root.name)==root
    s.object_type=CANINE_PREVIEW_KEY
    with TemporaryDirectory() as directory:
        path=str(Path(directory)/'preview.blend')
        bpy.ops.wm.save_as_mainfile(filepath=path);bpy.ops.wm.open_mainfile(filepath=path)
        root=bpy.context.scene.humanoid_settings.target
        assert root['asset_assistant_asset_id']==rootid
        check(root,'compact')
        assert asset_recipe_identity(bpy.data.objects[legacy_name])==CANINE_V16_ASSET_IDENTITY
    print('CANINE_PREVIEW_REOPEN_OK')
finally:
    blender_adapter.unregister()
