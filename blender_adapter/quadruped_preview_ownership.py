# SPDX-License-Identifier: GPL-3.0-or-later
"""Strict preview ownership: an identity token alone never owns artist edits."""


# Only Blender's generated topology/selection/UV attributes are owned.
_BASE_ATTRIBUTES = {'.select_vert', 'position', '.corner_vert', '.corner_edge',
                    '.select_poly', 'sharp_face', '.edge_verts', '.select_edge', 'UVMap'}


def _original_collection(root, obj):
    return bool(root.users_collection and tuple(obj.users_collection)==(root.users_collection[0],))


def preview_geometry_exact(root, provider, values):
    """Destructive Modify still accepts only a completely untouched neutral mesh."""
    return _preview_geometry_exact(root, provider, values, permit_material=False)



def _stock_gallop_material_signature(material, shader, output):
    """Check the supported 5.2.1 surface without creating or editing datablocks.

    The digest describes factory socket defaults, not an ID property on the
    source. Node layout, labels and datablock names are not appearance.
    """
    import hashlib
    import json
    import math
    import struct

    def value(v):
        if v is None or isinstance(v, (str, bool, int)):
            return v
        if isinstance(v, float):
            if not math.isfinite(v):
                raise ValueError("Non-finite material value")
            return struct.pack(">f", v).hex()
        if hasattr(v, "bl_rna") or not hasattr(v, "__len__") or len(v) > 16:
            raise ValueError("Unsupported material socket")
        return [value(x) for x in v]

    try:
        tree = material.node_tree
        if (material.override_library or tree.library or tree.override_library
                or shader.parent is not None or output.parent is not None
                or not all(link.is_valid and not link.is_muted for link in tree.links)):
            return None
        nodes = (shader, output)
        render = ("surface_render_method", "use_transparency_overlap",
                  "use_screen_refraction", "show_transparent_back", "displacement_method",
                  "use_backface_culling_shadow", "use_backface_culling_lightprobe_volume")
        row = {
            "shader": [[n.bl_idname, [[s.identifier, s.bl_idname, bool(s.enabled),
                        bool(s.is_linked), value(getattr(s, "default_value", None))]
                       for s in n.inputs]] for n in nodes],
            "node_properties": [shader.distribution, shader.subsurface_method, output.target],
            "viewport": [value(tuple(material.diffuse_color)), value(material.roughness),
                         value(material.metallic), bool(material.use_backface_culling)],
            "render_settings": {k: value(getattr(material, k)) for k in render
                                if hasattr(material, k)},
        }
        encoded = json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        return hashlib.sha256(encoded).hexdigest()
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return None


# The supported, texture-free Add Missing Materials surface in Blender 5.2.1.
_STOCK_GALLOP_MATERIAL = "57de2d77964b8016365016301f87d8912d9e447e5b98291c2d7ddaee2c549b66"


def _ordinary_empty_material_indices(ob):
    """Accept only the default single-slot assignment written by Add Missing Materials."""
    data = ob.data
    if len(data.materials) != 1 or data.materials[0] is None or len(ob.material_slots) != 1:
        return False
    slot = ob.material_slots[0]
    if slot.link != "DATA" or slot.material != data.materials[0]:
        return False
    material = data.materials[0]
    tree = material.node_tree
    if (material.library or material.animation_data or tree is None or tree.animation_data
            or len(tree.nodes) != 2 or len(tree.links) != 1):
        return False
    shader = next((n for n in tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    output = next((n for n in tree.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if shader is None or output is None or shader.mute or output.mute or not output.is_active_output:
        return False
    link = tree.links[0]
    if (link.from_node != shader or link.to_node != output or link.from_socket.name != "BSDF"
            or link.to_socket.name != "Surface" or any(i.is_linked for i in shader.inputs)):
        return False
    if _stock_gallop_material_signature(material, shader, output) != _STOCK_GALLOP_MATERIAL:
        return False
    attribute = data.attributes.get("material_index")
    return (attribute is not None and attribute.domain == "FACE"
            and attribute.data_type == "INT" and len(attribute.data) == len(data.polygons)
            and all(row.value == 0 for row in attribute.data)
            and all(face.material_index == 0 for face in data.polygons))


def _preview_geometry_exact(root, provider, values, *, permit_material):
    meshes=[o for o in root.children if o.type=='MESH']
    if len(meshes)!=1:return False
    ob=meshes[0]
    if ob.data.shape_keys or ob.animation_data or ob.constraints or (ob.data.materials and not permit_material):return False
    if ob.data.color_attributes or ob.children or ob.data.users!=1:return False
    if not _original_collection(root,ob):return False
    if set(ob.keys())-{'part_name','body_part'} or ob.data.keys():return False
    extra = {a.name for a in ob.data.attributes} - _BASE_ATTRIBUTES
    if permit_material:
        if extra != {"material_index"} or not _ordinary_empty_material_indices(ob):
            return False
    elif extra:
        return False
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
    """Destructive Modify still accepts only the exact neutral/unanimated rig."""
    return _preview_rig_exact(root, provider, values, owned_action=None)


def _preview_rig_exact(root,provider,values,*,owned_action):
    rigs=[o for o in root.children if o.type=='ARMATURE']
    meshes=[o for o in root.children if o.type=='MESH']
    if len(rigs)!=1 or len(meshes)!=1:return False
    rig,ob=rigs[0],meshes[0]
    data = rig.animation_data
    if owned_action is None and data is not None:return False
    if owned_action is not None and (data is None or data.action!=owned_action or data.nla_tracks or data.drivers):return False
    if rig.constraints or rig.children or rig.data.users!=1:return False
    if not _original_collection(root,rig):return False
    if set(rig.keys())-{'asset_assistant_rig_id','asset_assistant_canine_recipe_identity'} or rig.data.keys():return False
    if rig.data.animation_data or rig.data.collections:return False
    if any(b.constraints or b.custom_shape or b.keys() for b in rig.pose.bones):return False
    if any(b.keys() for b in rig.data.bones):return False
    if any(g.lock_weight for g in ob.vertex_groups):return False
    if owned_action is None and any(abs(b.matrix_basis[i][j]-float(i==j))>1e-7 for b in rig.pose.bones for i in range(4) for j in range(4)):return False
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
