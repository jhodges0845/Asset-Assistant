# SPDX-License-Identifier: GPL-3.0-or-later
"""Actual installed normal UI path; run only in separately authorized isolated Blender.

Fresh owned process/sandbox for each profile/repeat, no export or renderer.
Negative mutations affect only this disposable generated test asset.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

import bpy

def need(ok, text):
    if not ok: raise RuntimeError(text)

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()

def canonical(x):
    def convert(value):
        if hasattr(value,'to_dict'):return value.to_dict()
        if hasattr(value,'to_list'):return value.to_list()
        raise TypeError(type(value).__name__)
    return json.dumps(x,sort_keys=True,separators=(',',':'),allow_nan=False,default=convert)

def raw_state(root, scene):
    """Independent before/after state to detect observer-side edits."""
    from humanoid_blender.animation import generated_actions, action_curves
    body=next(x for x in root.children if x.type=='MESH')
    rig=next(x for x in root.children if x.type=='ARMATURE')
    def mat(m):return [list(row) for row in m]
    rows=[]
    for a in generated_actions(root):
        row={'name':a.name,'meta':dict(a.items()),'fake_user':a.use_fake_user,'slots':[(s.identifier,s.handle)for s in a.slots]}
        curves=action_curves(a,a.slots[0]);row['curves']=[{'path':c.data_path,'index':c.array_index,
            'keys':[(list(k.co),list(k.handle_left),list(k.handle_right),k.interpolation,k.handle_left_type,k.handle_right_type)for k in c.keyframe_points],
            'modifiers':[(m.type,m.mute)for m in c.modifiers]}for c in curves];rows.append(row)
    return canonical({'meta':[dict(o.items())for o in (root,body,rig)],'matrices':[mat(o.matrix_world)for o in (root,body,rig)],
        'vertices':[list(v.co)for v in body.data.vertices],
        'faces':[(list(f.vertices),list(f.loop_indices),f.use_smooth,f.material_index)for f in body.data.polygons],
        'edges':[(list(e.vertices),e.use_seam,e.use_edge_sharp,e.select)for e in body.data.edges],
        'loops':[(l.vertex_index,l.edge_index)for l in body.data.loops],
        'attribute_schema':[(a.name,a.domain,a.data_type,len(a.data))for a in body.data.attributes],
        'material_slots':[slot.material.name if slot.material else None for slot in body.material_slots],
        'groups':[[(g.group,g.weight)for g in v.groups]for v in body.data.vertices],
        'uv':[[list(x.uv)for x in l.data]for l in body.data.uv_layers],
        'rest':[(b.name,mat(b.matrix_local),b.parent.name if b.parent else None)for b in rig.data.bones],
        'pose':[(b.name,mat(b.matrix_basis),b.rotation_mode)for b in rig.pose.bones],
        'actions':rows,'all_action_names':sorted(a.name for a in bpy.data.actions),
        'modifier_mask':(body.modifiers[0].vertex_group,body.modifiers[0].invert_vertex_group),
        'animdata_flags':(rig.animation_data.action_blend_type,rig.animation_data.action_influence,
                          rig.animation_data.use_nla,rig.animation_data.action_extrapolation,rig.animation_data.use_tweak_mode),
        'active':rig.animation_data.action.name,'slot':rig.animation_data.action_slot.identifier,
        'frame':scene.frame_current,'subframe':scene.frame_subframe,'fps':scene.render.fps,
        'selection':sorted(o.name for o in bpy.context.selected_objects),'active_object':bpy.context.view_layer.objects.active.name})

def main():
    import addon_utils
    p=argparse.ArgumentParser()
    p.add_argument('--archive',type=Path,required=True);p.add_argument('--archive-sha',required=True)
    p.add_argument('--sandbox',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--profile',choices=('default','lean-torso'),required=True);p.add_argument('--negative',action='store_true')
    a=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    sandbox=a.sandbox.resolve(strict=True);output=a.output.resolve()
    need(output.parent==sandbox and not output.exists(),'Output must be fresh in exact sandbox')
    need(a.archive.resolve(strict=True).is_file() and sha(a.archive)==a.archive_sha,'Reviewed package mismatch')
    scripts=Path(bpy.utils.user_resource('SCRIPTS',create=True)).resolve()
    config=Path(bpy.utils.user_resource('CONFIG',create=True)).resolve()
    need(scripts.is_relative_to(sandbox) and config.is_relative_to(sandbox),'Non-isolated install path')
    installed=scripts/'addons'/'humanoid_blender'
    need(not installed.exists() and 'humanoid_blender' not in sys.modules and 'object_core' not in sys.modules,'Unexpected existing package')
    need(bpy.ops.preferences.addon_install(filepath=str(a.archive.resolve()),overwrite=False)=={'FINISHED'},'Normal package install failed')
    need(bpy.ops.preferences.addon_enable(module='humanoid_blender')=={'FINISHED'},'Normal package enable failed')
    need(addon_utils.check('humanoid_blender')==(True,True),'Package not enabled')
    import humanoid_blender
    from humanoid_blender import precision_avian_source_observer as observer
    from humanoid_blender import precision_neutral_observer as prior_helpers
    from humanoid_blender.animation import generated_action,action_curves
    # Independently confirm exact finite canonical/hex/float32 semantics
    # against existing installed helper before measuring any source identity.
    vector=[0.,-0.,1.,-1.,1.2,1.2000000476837158,1e-7,3.141592653589793,65536.]
    need(all(observer._float(x)==prior_helpers._float(x) and
             observer._f32(x)==prior_helpers._f32(x) for x in vector),'Pure helper byte parity failed')
    document={'z':[True,None,1,1.2,'é'],'a':{'b':-0.,'a':0.}}
    need(observer._canonical(document)==prior_helpers._canonical(document),'Pure canonical helper parity failed')
    for mod in (humanoid_blender,observer):
        need(Path(mod.__file__).resolve().is_relative_to(installed.resolve()),'Module did not load from installed package')
    scene=bpy.data.scenes.new('Avian installed observer')
    bpy.context.window.scene=scene
    scene.render.fps=24;scene.render.fps_base=1.;scene.frame_start=1
    settings=scene.humanoid_settings;settings.object_type='avian'
    settings.avian_body_length_cm=42;settings.avian_body_width_cm=16 if a.profile=='default' else 14
    settings.avian_body_height_cm=20 if a.profile=='default' else 18
    settings.avian_wingspan_cm=90;settings.avian_tail_length_cm=22
    need(bpy.ops.humanoid.generate_blockout()=={'FINISHED'},'Normal generation failed')
    root=settings.target
    need(bpy.ops.humanoid.add_basic_rig()=={'FINISHED'},'Normal rigging failed')
    settings.idle_duration=4.;settings.idle_strength=1.;settings.walk_duration=1.2;settings.walk_strength=1.
    for label in ('IDLE','WALK','FLIGHT'):
        settings.animation_clip=label
        need(bpy.ops.humanoid.select_animation_clip()=={'FINISHED'},'Normal clip generation failed: '+label)
    need(bpy.ops.humanoid.prepare_materials()=={'FINISHED'},'Normal material preparation failed')
    before=raw_state(root,scene)
    result=observer.observe_avian_source(root,scene)
    need(before==raw_state(root,scene),'Observer mutated source')
    repeat=observer.observe_avian_source(root,scene)
    need(result==repeat and before==raw_state(root,scene),'Same-state observation not exact')
    recipe=json.loads(result.recipe);source=json.loads(result.source)
    need(recipe['profile']==a.profile and [(c['name'],c['intervals']) for c in source['clips']]==[('Walk',128),('Idle',16),('Flight',64)],'Observed profile/grid differs')
    # Switch actual active pose through normal UI; stable structural/source bytes
    # should remain exact, instance audit should reflect changed active state.
    settings.animation_clip='IDLE'
    need(bpy.ops.humanoid.select_animation_clip()=={'FINISHED'},'Normal clip selection failed')
    prior=raw_state(root,scene);other=observer.observe_avian_source(root,scene)
    need(prior==raw_state(root,scene) and result.recipe==other.recipe and result.content==other.content and
         result.ownership==other.ownership and result.source==other.source and result.instance_audit!=other.instance_audit,
         'Active pose leaked to stable digest or observation mutated source')
    # UI selection is deliberately separate from content identity; check
    # actual generated edge selection toggling in the owned fixture only.
    body=next(x for x in root.children if x.type=='MESH');edge=body.data.edges[0]
    selected=edge.select
    try:
        edge.select=not selected
        selection_changed=observer.observe_avian_source(root,scene)
        need(other.content==selection_changed.content and other.source==selection_changed.source and
             other.ownership==selection_changed.ownership and other.instance_audit!=selection_changed.instance_audit,
             'Actual UI edge selection incorrectly changed structure identity or audit did not change')
    finally:edge.select=selected
    restored_selection=observer.observe_avian_source(root,scene)
    need(restored_selection.content==other.content and restored_selection.source==other.source and
         restored_selection.ownership==other.ownership and restored_selection.instance_audit==other.instance_audit,
         'Actual mesh edge selection restore changed observation')
    negatives=[]
    if a.negative:
        rig=next(x for x in root.children if x.type=='ARMATURE')
        body=next(x for x in root.children if x.type=='MESH')
        def refused(label,expected_error=None):
            before_negative=raw_state(root,scene)
            try: observer.observe_avian_source(root,scene)
            except observer.AvianObservationError as err:
                need(expected_error is None or expected_error in str(err),'Wrong refusal reason: '+label)
                need(before_negative==raw_state(root,scene),'Observer mutated refused source: '+label)
                negatives.append({'name':label,'held':True,'error':str(err)})
            else:raise RuntimeError('Expected refusal: '+label)
        def flag_refused(label,target,field,value,error):
            old=getattr(target,field)
            prior=observer.observe_avian_source(root,scene)
            need(prior.content==other.content and prior.source==other.source and prior.ownership==other.ownership,
                 'Pre-negative source not restored')
            try:
                setattr(target,field,value)
                need(getattr(target,field)==value,'Negative flag mutation not applied: '+label)
                refused(label,error)
            finally:setattr(target,field,old)
            restored=observer.observe_avian_source(root,scene)
            need(restored.content==prior.content and restored.source==prior.source and restored.ownership==prior.ownership,
                 'Flag restoration did not preserve source')
        mod=body.modifiers[0];data=rig.animation_data
        flag_refused('armature modifier vertex group mask',mod,'vertex_group',body.vertex_groups[0].name,'modifier mask')
        flag_refused('armature modifier invert mask',mod,'invert_vertex_group',True,'modifier mask')
        flag_refused('AnimData blend type',data,'action_blend_type','ADD','AnimData evaluation controls')
        flag_refused('AnimData influence',data,'action_influence',.5,'AnimData evaluation controls')
        flag_refused('AnimData use NLA',data,'use_nla',False,'AnimData evaluation controls')
        flag_refused('AnimData extrapolation',data,'action_extrapolation','NOTHING','AnimData evaluation controls')
        edge=body.data.edges[0]
        flag_refused('generated Avian sharp edge mutation',edge,'use_edge_sharp',not edge.use_edge_sharp,'Avian edge shading')
        extra_attr=body.data.attributes.new('artist_extra_edge','FLOAT','EDGE')
        try:refused('extra artist edge attribute','Unsupported Avian mesh attributes')
        finally:body.data.attributes.remove(extra_attr)
        restored_attr=observer.observe_avian_source(root,scene)
        need(restored_attr.content==other.content and restored_attr.source==other.source and restored_attr.ownership==other.ownership,
             'Extra attribute restoration changed source')
        need(len(body.material_slots)==1 and body.material_slots[0].material is not None,'Pre-negative single material slot missing')
        body.data.materials.append(body.material_slots[0].material)
        try:
            need(len(body.material_slots)==2,'Extra material slot mutation not applied')
            refused('extra material slot','Expected exactly one assigned Avian material slot')
        finally:body.data.materials.pop(index=1)
        restored_material=observer.observe_avian_source(root,scene)
        need(restored_material.content==other.content and restored_material.source==other.source and restored_material.ownership==other.ownership,
             'Extra material slot restoration changed source')
        # Separate scratch negative fixtures; no user files touched.
        extra=bpy.data.actions.new('Foreign')
        try:refused('extra action')
        finally:bpy.data.actions.remove(extra)
        constraint=rig.pose.bones[0].constraints.new('COPY_LOCATION')
        try:refused('pose constraint')
        finally:rig.pose.bones[0].constraints.remove(constraint)
        track=rig.animation_data.nla_tracks.new()
        try:refused('NLA track')
        finally:rig.animation_data.nla_tracks.remove(track)
        old=body.data.vertices[0].co.x;body.data.vertices[0].co.x=old+.00001
        try:refused('edited stored vertex')
        finally:body.data.vertices[0].co.x=old
        layer=body.data.uv_layers[0].data;old=layer[0].uv.x;layer[0].uv.x=old+.001
        try:refused('edited UV')
        finally:layer[0].uv.x=old
        walk=generated_action(root,'Walk')
        c=action_curves(walk,walk.slots[0])[0];k=c.keyframe_points[1];old=k.co.y;k.co.y=old+.001
        try:refused('edited key value with ownership marker preserved')
        finally:k.co.y=old
        old=k.interpolation;k.interpolation='BEZIER'
        try:refused('edited interpolation')
        finally:k.interpolation=old
        old=walk['asset_assistant_rig_id'];walk['asset_assistant_rig_id']='foreign'
        try:refused('foreign linkage')
        finally:walk['asset_assistant_rig_id']=old
        root['body_width_cm']=19
        try:refused('unqualified profile marker')
        finally:root['body_width_cm']=16 if a.profile=='default' else 14
        if a.profile=='lean-torso':
            # Last negative in the private scratch asset only. No edit on
            # the user's rig and no claim that an edit-mode roundtrip restores
            # the near-antiparallel matrix exactly. Positive proof was already
            # captured; the disposable negative clone is not persisted.
            clean=observer.observe_avian_source(root,scene)
            need(clean.content==other.content and clean.source==other.source and clean.ownership==other.ownership,
                 'Pre-rest-negative structural identity not restored')
            bpy.context.view_layer.objects.active=rig
            rig.select_set(True)
            need(bpy.ops.object.mode_set(mode='EDIT')=={'FINISHED'},'Scratch rest edit failed')
            try:
                tail=rig.data.edit_bones['tail.1'];tail.roll+=.01
            finally:
                need(bpy.ops.object.mode_set(mode='OBJECT')=={'FINISHED'},'Scratch rest object-mode restore failed')
            refused('edited lean host rest orientation','Lean host-generated rest fingerprint differs')
    full={'status':'ACTUAL_OBSERVED_ONLY_NOT_QUALIFIED','profile':a.profile,'blender_version':bpy.app.version_string,
          'build_hash':bpy.app.build_hash.decode(),'source_sha256':result.source_sha256,'recipe_sha256':result.recipe_sha256,
          'content_sha256':result.content_sha256,'ownership_sha256':result.ownership_sha256,'negative_cases':negatives,
          'observed_ui_walk_duration_hex':float(settings.walk_duration).hex(),
          'recipe':recipe,'content':json.loads(result.content),'ownership':json.loads(result.ownership),'source':source,
          'instance_audit':json.loads(result.instance_audit),'changed_active_pose_audit':json.loads(other.instance_audit),
          'ordinary_export_executed':False,'registry_selection_or_enablement':False,'existing_installed_helper_byte_parity':True,'actual_edge_selection_policy_verified':True}
    with output.open('x',encoding='utf8')as f:json.dump(full,f,sort_keys=True,allow_nan=False)
    print('AVIAN_NORMAL_INSTALLED_SOURCE_OBSERVED_ONLY',a.profile,result.source_sha256,flush=True)

if __name__=='__main__':main()

