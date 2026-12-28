# SPDX-License-Identifier: GPL-3.0-or-later
"""Strict preview ownership: an identity token alone never owns artist edits."""


# Only Blender's generated topology/selection/UV attributes are owned.
_BASE_ATTRIBUTES = {'.select_vert', 'position', '.corner_vert', '.corner_edge',
                    '.select_poly', 'sharp_face', '.edge_verts', '.select_edge', 'UVMap'}


def _original_collection(root, obj):
    return bool(root.users_collection and tuple(obj.users_collection)==(root.users_collection[0],))


def preview_geometry_exact(root, provider, values):
    meshes=[o for o in root.children if o.type=='MESH']
    if len(meshes)!=1:return False
    ob=meshes[0]
    if ob.data.shape_keys or ob.animation_data or ob.constraints or ob.data.materials:return False
    if ob.data.color_attributes or ob.children or ob.data.users!=1:return False
    if not _original_collection(root,ob):return False
    if set(ob.keys())-{'part_name','body_part'} or ob.data.keys():return False
    if set(a.name for a in ob.data.attributes)-_BASE_ATTRIBUTES:return False
    if ob.data.has_custom_normals or any(p.use_smooth or p.material_index for p in ob.data.polygons):return False
    if any(e.use_edge_sharp or e.use_seam for e in ob.data.edges):return False
    rigs=[o for o in root.children if o.type=='ARMATURE']
    if not rigs and (ob.vertex_groups or ob.modifiers):return False
    if any(m.type!='ARMATURE' for m in ob.modifiers):return False
    if any(c.type not in ('MESH','ARMATURE') for c in root.children):return False
    if root.animation_data or root.constraints:return False
    part=provider.mesh(dict(values)).parts[0]
    if not ob.data.uv_layers or len(ob.data.uv_layers)!=1 or ob.data.uv_layers[0].name!="UVMap":return False
    uv=ob.data.uv_layers[0].data
    if len(uv)!=sum(map(len,part.faces)):return False
    return all(
        abs(uv[i].uv[axis]-val[axis])<=1e-7
        for poly,face_uv in zip(ob.data.polygons,part.uvs)
        for i,val in zip(poly.loop_indices,face_uv)
        for axis in range(2)
    )


def preview_rig_exact(root,provider,values):
    rigs=[o for o in root.children if o.type=='ARMATURE']
    meshes=[o for o in root.children if o.type=='MESH']
    if len(rigs)!=1 or len(meshes)!=1:return False
    rig,ob=rigs[0],meshes[0]
    if rig.animation_data or rig.constraints or rig.children or rig.data.users!=1:return False
    if not _original_collection(root,rig):return False
    if set(rig.keys())-{'asset_assistant_rig_id','asset_assistant_canine_recipe_identity'} or rig.data.keys():return False
    if rig.data.animation_data or rig.data.collections:return False
    if any(b.constraints or b.custom_shape or b.keys() for b in rig.pose.bones):return False
    if any(b.keys() for b in rig.data.bones):return False
    if any(g.lock_weight for g in ob.vertex_groups):return False
    if any(abs(b.matrix_basis[i][j]-float(i==j))>1e-7 for b in rig.pose.bones for i in range(4) for j in range(4)):return False
    if any(abs(rig.matrix_basis[i][j]-float(i==j))>1e-7 for i in range(4) for j in range(4)):return False
    expected=provider.skeleton(dict(values));scale=root.get('coordinate_scale')
    if not isinstance(scale,(int,float)) or scale<=0:return False
    if set(rig.data.bones.keys())!={b.name for b in expected.bones}:return False
    for b in expected.bones:
        actual=rig.data.bones[b.name]
        if (actual.parent.name if actual.parent else None)!=b.parent:return False
        if not actual.use_deform:return False
        from mathutils import Vector
        import bpy
        axis=Vector(tuple((t-h)*scale for h,t in zip(b.head,b.tail)))
        expected_matrix=bpy.types.Bone.MatrixFromAxisRoll(axis,0.)
        current_matrix=actual.matrix_local.to_3x3()
        if any(abs(current_matrix[i][j]-expected_matrix[i][j])>1e-5 for i in range(3) for j in range(3)):return False
        parent=next((p for p in expected.bones if p.name==b.parent),None)
        connected=bool(parent and Vector(tuple((a-c)*scale for a,c in zip(b.head,parent.tail))).length<1e-8)
        if actual.use_connect!=connected:return False
        for actual_co,co in ((actual.head_local,b.head),(actual.tail_local,b.tail)):
            if any(abs(actual_co[i]-co[i]*scale)>1e-6 for i in range(3)):return False
    if len(ob.modifiers)!=1 or ob.modifiers[0].type!='ARMATURE' or ob.modifiers[0].object!=rig:return False
    mod=ob.modifiers[0]
    if mod.use_deform_preserve_volume or not mod.use_vertex_groups or mod.use_bone_envelopes:return False
    mesh=provider.mesh(dict(values));rows=provider.skin_weights(mesh,dict(values))[0].vertices
    expected_names={w.bone_name for row in rows for w in row}
    if set(ob.vertex_groups.keys())!=expected_names or len(ob.data.vertices)!=len(rows):return False
    for v,row in zip(ob.data.vertices,rows):
        actual={ob.vertex_groups[g.group].name:g.weight for g in v.groups}
        desired={w.bone_name:w.weight for w in row}
        if actual.keys()!=desired.keys() or any(abs(actual[k]-desired[k])>1e-7 for k in desired):return False
    return True
