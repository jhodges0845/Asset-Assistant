# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only, exact-source *observation*, not eligibility, profile selection or export.

Isolated normal generated Avian 17 only. Actual bytes and linkage are measured;
the later independent build-owned registry must compare exact digests. No worker,
new backend, asset mutation, source-law authority, or registry is installed here.
"""
from dataclasses import dataclass
import hashlib
import json
import math

import struct


class AvianObservationError(ValueError):
    pass


def _need(ok, msg):
    if not ok:
        raise AvianObservationError(msg)


# Host-independent byte primitives mirror the existing neutral observer.
# Actual installed observation verifies parity with the original helpers;
# the only difference is the domain-specific error for invalid nonfinite input.
def _canonical(document):
    return json.dumps(document, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=True, allow_nan=False).encode('ascii')


def _float(value):
    value=float(value)
    _need(math.isfinite(value),'Nonfinite generated content')
    return value.hex()


def _f32(value):
    return struct.pack('<f',float(value))


@dataclass(frozen=True)
class AvianSourceObservation:
    recipe: bytes
    content: bytes
    ownership: bytes
    source: bytes
    instance_audit: bytes

    @property
    def recipe_sha256(self): return hashlib.sha256(self.recipe).hexdigest()
    @property
    def content_sha256(self): return hashlib.sha256(self.content).hexdigest()
    @property
    def ownership_sha256(self): return hashlib.sha256(self.ownership).hexdigest()
    @property
    def source_sha256(self): return hashlib.sha256(self.source).hexdigest()


_PROFILES = {
    'default': (42,16,20,90,22),
    'lean-torso': (42,14,18,90,22),
}
_DIMENSIONS = ('body_length_cm','body_width_cm','body_height_cm','wingspan_cm','tail_length_cm')
# tuple is capability, interval count, intended duration numerator/denominator
_CLIPS = {'Walk': ('locomotion',128,6,5), 'Idle': ('idle',16,4,1), 'Flight': ('flight',64,6,5)}


def _skin_flags(mod):
    """Read actual normal-generated armature settings, including mask."""
    flags={'show_viewport':bool(mod.show_viewport),'show_render':bool(mod.show_render),
           'use_vertex_groups':bool(mod.use_vertex_groups),'use_bone_envelopes':bool(mod.use_bone_envelopes),
           'use_deform_preserve_volume':bool(mod.use_deform_preserve_volume),
           'vertex_group':mod.vertex_group,'invert_vertex_group':bool(mod.invert_vertex_group)}
    _need(flags=={'show_viewport':True,'show_render':True,'use_vertex_groups':True,
                 'use_bone_envelopes':False,'use_deform_preserve_volume':False,
                 'vertex_group':'','invert_vertex_group':False},'Unexpected Avian skinning settings or modifier mask')
    return flags


def _animation_data_flags(data):
    """Read actual AnimData controls; no NLA tracks does not prove defaults."""
    flags={'action_blend_type':data.action_blend_type,'action_influence':_float(data.action_influence),
           'use_nla':bool(data.use_nla),'action_extrapolation':data.action_extrapolation,
           'use_tweak_mode':bool(data.use_tweak_mode)}
    _need(flags=={'action_blend_type':'REPLACE','action_influence':_float(1.),
                 'use_nla':True,'action_extrapolation':'HOLD','use_tweak_mode':False},
          'Unexpected rig AnimData evaluation controls')
    return flags


def _exact_mesh(body, part, weights, scale):
    mesh = body.data
    _need(len(mesh.vertices)==len(part.vertices)==312 and len(mesh.polygons)==len(part.faces)==326,
          'Unexpected Avian geometry counts')
    _need(all(_f32(v.co[i])==_f32(p[i]*scale) for v,p in zip(mesh.vertices,part.vertices) for i in range(3)),
          'Avian stored coordinates differ from generated recipe')
    _need(all(tuple(f.vertices)==tuple(p) for f,p in zip(mesh.polygons,part.faces)), 'Avian topology differs')
    _need(len(mesh.uv_layers)==1 and mesh.uv_layers[0].name=='UVMap', 'Unexpected UV layers')
    uv=mesh.uv_layers[0].data
    _need(len(uv)==sum(len(p) for p in part.uvs) and len(part.uvs)==len(mesh.polygons), 'UV coverage differs')
    _need(all(f.loop_total==len(p) and all(_f32(uv[i].uv[a])==_f32(q[a])
          for i,q in zip(f.loop_indices,p) for a in range(2)) for f,p in zip(mesh.polygons,part.uvs)),
          'Avian stored UV values differ')
    _need(len(weights)==len(mesh.vertices) and not any(g.lock_weight for g in body.vertex_groups),
          'Unexpected Avian vertex groups')
    names={item.bone_name for row in weights for item in row}
    _need(set(body.vertex_groups.keys())==names,'Unexpected vertex group names')
    _need(all({body.vertex_groups[g.group].name:_f32(g.weight) for g in v.groups}
          =={g.bone_name:_f32(g.weight) for g in row} for v,row in zip(mesh.vertices,weights)),
          'Avian stored weights differ')


# Independently reviewed actual default-equivalent host construction diagnostic
# on *lean-torso only*, exact provider recipe17 / Blender5.2.1 LTS build
# 9e2066aef7ef. The captured separate reference armature's all16 raw
# head/tail/local/relative/parent/deform rows matched the ordinary generated
# lean rig byte-for-byte. Actual diagnostic OBSERVED sha42690c37..., receipt
# adc0f4e1... . Static expected fingerprint is trusted reviewed source data,
# never accepted from scene metadata or caller. This is host identity only:
# anti-parallel tails' observed non-orthogonality is not numerical ideality
# or deformation qualification. Native/Godot actual UI-source regression
# must be established independently.
_LEAN_HOST_REST_SHA256='709afb529cb6027ed98ac1b7102ec5bff2b3cc12ce17a097002cd60354808442'


def _lean_rest_rows(rig):
    def vector(value):return [_float(x)for x in value]
    def matrix(value):return [vector(row)for row in value]
    return [{'name':b.name,'parent':b.parent.name if b.parent else None,
             'use_connect':b.use_connect,'use_deform':b.use_deform,
             'head_local':vector(b.head_local),'tail_local':vector(b.tail_local),
             'matrix_local':matrix(b.matrix_local),'matrix_relative':matrix(b.matrix)}
            for b in rig.data.bones]


def _require_lean_host_rest(rig,skeleton):
    expected={b.name for b in skeleton.bones}
    _need(len(expected)==len(rig.data.bones)==16 and {b.name for b in rig.data.bones}==expected,
          'Lean host-generated rest bone inventory differs')
    rows=_lean_rest_rows(rig)
    _need(len(rows)==16 and all(len(x['head_local'])==len(x['tail_local'])==3 and len(x['matrix_local'])==4
          and all(len(y)==4 for y in x['matrix_local']) and len(x['matrix_relative'])==3
          and all(len(y)==3 for y in x['matrix_relative']) for x in rows),
          'Lean host-generated rest matrix shape differs')
    digest=hashlib.sha256(_canonical(rows)).hexdigest()
    _need(digest==_LEAN_HOST_REST_SHA256,'Lean host-generated rest fingerprint differs')
    return digest


def _check_rest(rig, skeleton, scale):
    # Blender edit-bone -> rest matrices have floating roundoff. This is only
    # a generated plausibility check. Exact observed rest bytes are still
    # retained in content; only the later independent digest can qualify them.
    import bpy
    from mathutils import Vector
    expected={b.name:b for b in skeleton.bones}
    _need(len(expected)==len(rig.data.bones)==16 and set(rig.data.bones.keys())==set(expected),
          'Avian bone inventory differs')
    for name,b in expected.items():
        actual=rig.data.bones[name]
        _need((actual.parent.name if actual.parent else None)==b.parent and actual.use_deform,
              'Avian bone parent or deform flag differs')
        parent=expected.get(b.parent)
        connected=bool(parent and Vector(tuple((x-y)*scale for x,y in zip(b.head,parent.tail))).length<1e-8)
        _need(actual.use_connect==connected, 'Avian bone connection differs')
        _need(all(abs(actual_co[i]-co[i]*scale)<=1e-6 for actual_co,co in
            ((actual.head_local,b.head),(actual.tail_local,b.tail)) for i in range(3)), 'Avian rest point differs')
        matrix=bpy.types.Bone.MatrixFromAxisRoll(Vector(tuple((t-h)*scale for h,t in zip(b.head,b.tail))),0.)
        observed=actual.matrix_local.to_3x3()
        _need(all(abs(observed[i][j]-matrix[i][j])<=1e-5 for i in range(3) for j in range(3)),
              'Avian rest orientation differs')


def _expected_curves(rig, clip, scale, start, fps):
    """Independently project provider motion into the generated local bone channels."""
    from mathutils import Vector, Quaternion
    rows={}
    rotations={t.bone:t for t in clip.tracks}
    for bone in rig.pose.bones:
        t=rotations.get(bone.name)
        if t is None:
            samples=[(start,Quaternion((1.,0.,0.,0.))),(start+clip.duration*fps,Quaternion((1.,0.,0.,0.)))]
        else:
            axis=Vector(t.axis)
            space=getattr(t,'space','ARMATURE')
            _need(space in ('ARMATURE','BONE_LOCAL'),'Unsupported authored rotation space')
            if space=='ARMATURE': axis=bone.bone.matrix_local.to_3x3().inverted() @ axis
            samples=[(start+sec*fps,Quaternion(axis,angle)) for sec,angle in t.keys]
        for k in range(4):
            rows[(bone.path_from_id('rotation_quaternion'),k)]=[(x,y[k]) for x,y in samples]
    for t in getattr(clip,'translations',()):
        bone=rig.pose.bones[t.bone]
        inverse=bone.bone.matrix_local.to_3x3().inverted()
        samples=[(start+sec*fps,inverse @ (Vector(offset)*scale)) for sec,offset in t.keys]
        for k in range(3):
            rows[(bone.path_from_id('location'),k)]=[(x,y[k]) for x,y in samples]
    return rows


def _curve_rows(action, rig, expected):
    # Normal Blender 5.2.1 generated Actions are a single OBJECT slot and
    # one keyframe layer/strip/channelbag; no legacy/foreign channels.
    from .animation import action_curves
    _need(action.is_action_layered and len(action.slots)==1 and len(action.layers)==1,
          'Unsupported generated Action layer/slot arrangement')
    slot=action.slots[0]
    layer=action.layers[0]
    _need(slot.target_id_type=='OBJECT' and len(layer.strips)==1 and layer.strips[0].type=='KEYFRAME',
          'Unexpected Action slot type or strip')
    strip=layer.strips[0]
    bag=strip.channelbag(slot)
    _need(bag is not None and len(strip.channelbags)==1, 'Unexpected Action channelbag')
    curves=action_curves(action,slot)
    _need(len(curves)==len(expected) and len(curves)==len(bag.fcurves), 'Unexpected Action channel count')
    seen=set(); rows=[]
    for curve in curves:
        ident=(curve.data_path,curve.array_index)
        _need(ident in expected and ident not in seen,'Unexpected or duplicate curve')
        seen.add(ident)
        points=tuple(curve.keyframe_points); desired=expected[ident]
        _need(len(points)==len(desired) and 2<=len(points)<=129 and len(curve.sampled_points)==0,
              'Unexpected Action key count or sampled curve')
        _need(not curve.mute and not curve.lock and curve.extrapolation=='CONSTANT' and len(curve.modifiers)==1,
              'Unexpected Action curve mode')
        mod=curve.modifiers[0]
        _need(mod.type=='CYCLES' and not mod.mute and not mod.use_restricted_range and not mod.use_influence
              and mod.mode_before=='REPEAT' and mod.mode_after=='REPEAT'
              and mod.cycles_before==0 and mod.cycles_after==0,'Unexpected cycle modifier')
        keys=[]
        for key,(x,y) in zip(points,desired):
            _need(key.interpolation=='LINEAR' and _f32(key.co[0])==_f32(x) and _f32(key.co[1])==_f32(y),
                  'Actual generated Action key time/value/interpolation differs')
            keys.append({'co':[_float(v) for v in key.co],
                         'left':[_float(v) for v in key.handle_left],
                         'right':[_float(v) for v in key.handle_right],
                         'left_type':key.handle_left_type,'right_type':key.handle_right_type,
                         'interpolation':key.interpolation,'easing':key.easing,
                         'amplitude':_float(key.amplitude),'back':_float(key.back),'period':_float(key.period)})
        rows.append({'path':ident[0],'array_index':ident[1],'group':curve.group.name if curve.group else None,
                     'extrapolation':curve.extrapolation,'modifier':{'type':'CYCLES','before':mod.mode_before,'after':mod.mode_after,
                     'before_count':mod.cycles_before,'after_count':mod.cycles_after},'keys':keys})
    _need(seen==set(expected),'Missing authored Action channel')
    return slot, {'slot_identifier':slot.identifier,'slot_handle':slot.handle,
                  'slot_type':slot.target_id_type,'layer_name':layer.name,'strip_type':strip.type,'curves':rows}


def observe_avian_source(root, scene):
    """Observe only a clean isolated generated Avian asset, without changing state.

    Stable bytes exclude random per-instance IDs and current evaluated pose;
    instance_audit captures those verbatim after checking all linkage. UUID
    linkage is provisional bookkeeping, not cryptographic authentication. This is
    not a trusted FixtureIdentity and contains no verified engine or GLB hash.
    """
    import bpy
    from .animation import generated_actions, clip_export_name
    from .animation_records import inspect_animation_record
    from .core import (AnimationSource, RootMotionIntent, AVIAN_WALK_REVISION_PROPERTY,
                       AVIAN_WALK_V2, generate_versioned_avian_walk)
    from .canine_identity import provider_for_asset
    from .modification import inspect_generated_asset
    from .precision_neutral_observer import _content, _identity
    from .core_gateway import _core_name
    from importlib import import_module
    avian_edges=import_module(_core_name+'.precision_avian_edges')
    _need(bpy.app.version[:3]==(5,2,1) and bpy.app.version_string=='5.2.1 LTS' and bpy.app.build_hash.decode()=='9e2066aef7ef',
          'Observer requires exact reviewed Blender 5.2.1 LTS build')
    _need(root is not None and scene==bpy.context.scene and bpy.context.mode=='OBJECT'
          and root.type=='EMPTY' and root.parent is None and root.get('object_type')=='avian',
          'Expected isolated generated Avian root in Object mode')
    children=tuple(root.children)
    body=[o for o in children if o.type=='MESH'];rig=[o for o in children if o.type=='ARMATURE']
    _need(len(children)==2 and len(body)==len(rig)==1,'Expected single generated body and rig')
    body,rig=body[0],rig[0]
    # Single assigned slot only; actual material graph is not authority.
    _need(len(body.material_slots)==1 and body.material_slots[0].material is not None,
          'Expected exactly one assigned Avian material slot')
    _need(set(scene.objects)=={root,body,rig} and not body.children and not rig.children
          and len(root.users_collection)==1 and all(tuple(o.users_collection)==tuple(root.users_collection) for o in children),
          'Extra scene objects or collection ownership')
    _need(not any(o.library or o.override_library or o.constraints for o in (root,body,rig))
          and not body.data.library and not rig.data.library and body.data.users==rig.data.users==1
          and not root.animation_data and not body.animation_data and not rig.data.animation_data
          and not body.data.shape_keys and not body.data.color_attributes and not body.data.has_custom_normals,
          'Linked/evaluated artist channels or geometry unsupported')
    _need(all(_identity(o.matrix_basis) and _identity(o.matrix_parent_inverse) and _identity(o.matrix_world)
              for o in (root,body,rig)), 'Non-identity generated transforms')
    _need(not any(b.constraints or b.custom_shape or b.keys() or b.rotation_mode!='QUATERNION' for b in rig.pose.bones)
          and not any(b.keys() for b in rig.data.bones), 'Extra pose data or constraints')
    _need(len(body.modifiers)==1 and body.modifiers[0].type=='ARMATURE' and body.modifiers[0].object==rig,
          'Unexpected Avian deform modifier')
    mod=body.modifiers[0]
    skin_flags=_skin_flags(mod)
    scale=root.get('coordinate_scale')
    _need(type(scale) in (int,float) and scale==.01 and scene.unit_settings.scale_length==1.
          and scene.render.fps==24 and scene.render.fps_base==1. and scene.frame_start==1,
          'Unexpected source scale or timebase')
    snapshot=inspect_generated_asset(root);provider=provider_for_asset(root)
    _need(provider.key==snapshot.provider_key=='avian' and snapshot.recipe_identity is None and
          snapshot.owns_geometry and snapshot.owns_rig and snapshot.owns_animations and
          snapshot.has_animations and snapshot.has_rig and not snapshot.semantic_operations and not snapshot.warnings,
          'Generated ownership does not match')
    values=dict(snapshot.parameters)
    _need(set(values)==set(_DIMENSIONS),'Unsupported Avian recipe dimensions')
    profile=next((p for p,v in _PROFILES.items() if tuple(values[k] for k in _DIMENSIONS)==v),None)
    _need(profile is not None,'Unqualified Avian profile')
    # Recipe revision comes from trusted provider output, not scene marker.
    anatomy=provider.anatomy(values)
    _need(anatomy.recipe_id=='avian' and anatomy.recipe_version=='17','Unexpected provider recipe revision')
    mesh=provider.mesh(values);part,=mesh.parts;weights,=provider.skin_weights(mesh,values)
    _exact_mesh(body,part,weights.vertices,scale)
    skeleton=provider.skeleton(values)
    # Default remains its prior derived-orientation check with unchanged gate.
    # Lean permits only this exact host-observed fingerprint, no fallback or
    # tolerance widening. The additional hash binds all raw relative matrices.
    lean_rest_sha=None
    if profile=='lean-torso':lean_rest_sha=_require_lean_host_rest(rig,skeleton)
    else:_check_rest(rig,skeleton,scale)
    data=rig.animation_data
    _need(data is not None and not data.nla_tracks and not data.drivers and rig.data.pose_position=='POSE',
          'Unexpected rig animation channels')
    animation_flags=_animation_data_flags(data)
    actions=tuple(generated_actions(root))
    _need(len(actions)==3 and set(bpy.data.actions)==set(actions) and data.action in actions,
          'Expected isolated exact three generated Actions, no extra Actions')
    by_name={clip_export_name(a):a for a in actions}
    _need(set(by_name)==set(_CLIPS), 'Unexpected generated clip names')
    rig_id=rig.get('asset_assistant_rig_id');asset_id=snapshot.asset_id
    _need(isinstance(rig_id,str) and bool(rig_id) and isinstance(asset_id,str) and not asset_id.startswith('legacy:'),
          'Missing generated asset/rig identity')
    observed=[];audit_actions=[];ids=set()
    for name,(cap,intervals,num,den) in _CLIPS.items():
        action=by_name[name]
        revision=None
        if AVIAN_WALK_REVISION_PROPERTY in action:
            revision=action[AVIAN_WALK_REVISION_PROPERTY]
            _need(name=='Walk' and type(revision) is str and revision==AVIAN_WALK_V2,
                  'Unsupported or misplaced generated Avian Walk revision')
        _need(not action.library and not action.override_library and action.use_fake_user
              and action.get('asset_assistant_rig_id')==rig_id and action.get('asset_assistant_rig')==rig.name and
              action.get('asset_assistant_clip')==name and action.get('asset_assistant_export_name')==name and
              action.get('asset_assistant_generated') and action.get('asset_assistant_animation_strength')==1.,
              'Generated Action ownership metadata differs')
        record=inspect_animation_record(root,action)
        _need(record.source==AnimationSource.GENERATED and record.root_motion==RootMotionIntent.IN_PLACE
              and record.owns_curves and record.looping and record.provider_key=='avian' and record.capability==cap
              and record.source_reference=='avian:'+cap and record.export_name==record.display_name==name
              and record.fps==24 and record.frame_start==1 and record.animation_id not in ids,
              'Generated Action record does not match live source')
        ids.add(record.animation_id)
        duration=(record.frame_end-record.frame_start)/record.fps
        _need(math.isfinite(duration) and abs(duration-num/den)<=1e-6,'Unexpected intended clip duration')
        # FloatProperty UI storage may differ from fixture literal 1.2. Capture
        # actual exact bytes, never round them into the old reviewed identity.
        # Reconstruct provider with observed duration; exact float32 key values
        # and times must match. The nominal rational is explicitly not authority.
        try:
            clip=(generate_versioned_avian_walk(duration,1.,values,revision) if cap=='locomotion'
                  else provider.idle(duration,1.) if cap=='idle' else provider.flight(duration,1.))
        except (TypeError,ValueError) as err:
            raise AvianObservationError('Generated Avian Walk revision or controls differ') from err
        expected=_expected_curves(rig,clip,scale,record.frame_start,record.fps)
        _need(max(len(row)-1 for row in expected.values())==intervals,'Unexpected generated authored intervals')
        slot,row=_curve_rows(action,rig,expected)
        _need(_f32(action.frame_range[0])==_f32(record.frame_start) and _f32(action.frame_range[1])==_f32(record.frame_end),
              'Stored frame range differs')
        if data.action==action:
            _need(data.action_slot==slot,'Active Action slot does not match')
        row.update({'name':name,'capability':cap,'duration_observed_hex':_float(duration),
                    'nominal_rational_duration':[num,den], 'intervals':intervals,
                    'frame_start':_float(record.frame_start),'frame_end':_float(record.frame_end),
                    'fps':_float(record.fps),'loop':True,'root_motion':'IN_PLACE'})
        if revision is not None:
            row['avian_walk_revision']=revision
        observed.append(row);audit_actions.append({'name':name,'action_name':action.name,'animation_id':record.animation_id,
                                                    'rig_id':action.get('asset_assistant_rig_id')})
    # Avian has its own verified generated shading attributes. Do not call
    # the canine v2 edge policy, weaken it, or silently fall back. Reuse the
    # established v1 raw non-edge content fields only after the distinct
    # Avian policy proves the actual full edge/corner and attribute mapping.
    try:edge_content,edge_audit=avian_edges.observe_avian_edges(body.data)
    except avian_edges.AvianEdgeObservationError as err:raise AvianObservationError(str(err)) from err
    raw_content=json.loads(_content(root,body,rig,version=1))
    _need(raw_content['edges']==[[*e.vertices,e.use_seam,e.use_edge_sharp]for e in body.data.edges],
          'Avian raw edge identity mismatch before canonical replacement')
    raw_content['edges']=edge_content
    pose=[{'name':row['name'],'pose_basis':row.pop('pose_basis')} for row in raw_content['bones']]
    raw_content['schema']='asset-assistant/avian-source-content/v3' if lean_rest_sha is None else 'asset-assistant/avian-source-content/v4-lean-host'
    if lean_rest_sha is not None:raw_content['lean_host_rest_fingerprint_sha256']=lean_rest_sha
    raw_content['modifier_flags']=skin_flags
    raw_content['animation_data_flags']=animation_flags
    raw_content['rotation_modes']=[(b.name,b.rotation_mode) for b in rig.pose.bones]
    raw_content['material_slots']=[slot.material.name if slot.material else None for slot in body.material_slots]
    recipe=_canonical({'schema':'asset-assistant/avian-source-recipe/v1','provider':'avian','recipe_version':'17',
                       'profile':profile,'parameters':{k:_float(values[k]) for k in _DIMENSIONS},
                       'coordinate_scale':_float(scale),'fps':24})
    content=_canonical(raw_content)
    source=_canonical({'schema':'asset-assistant/avian-generated-action-source/v1','clips':observed,
                       'nominal_rational_requires_separate_glb_verification':True})
    ownership=_canonical({'schema':'asset-assistant/avian-source-ownership/v3' if lean_rest_sha is None else 'asset-assistant/avian-source-ownership/v4-lean-host','provider':'avian',
                          'ordered_roles':[root.name,body.name,rig.name],'linked_exactly_three_actions':True,
                          'recipe_sha256':hashlib.sha256(recipe).hexdigest(),
                          'content_sha256':hashlib.sha256(content).hexdigest(),
                          'source_sha256':hashlib.sha256(source).hexdigest()})
    audit=_canonical({'schema':'asset-assistant/avian-source-instance-audit/v1','asset_id':asset_id,'rig_id':rig_id,
                      'actions':audit_actions,'active_action':clip_export_name(data.action),'active_slot':data.action_slot.identifier,
                      'frame':scene.frame_current,'subframe':_float(scene.frame_subframe),'pose':pose,'edge_selection_audit':edge_audit})
    return AvianSourceObservation(recipe,content,ownership,source,audit)

