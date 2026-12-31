# Read-only exact Godot 4.8 PackedScene stored-resource graph witness.
extends SceneTree
var failure = ""
var resources = []
var resource_indices = {}
var count = 0
func _initialize():
    call_deferred("observe")
func fail(message):
    push_error(message)
    quit(1)
func invalid(message):
    if failure.is_empty():
        failure=message
    return {}
func value(v,depth=0):
    count+=1
    if depth>64 or count>200000:
        return invalid("Canonical graph bounds")
    if not failure.is_empty():
        return {}
    var t=typeof(v)
    if t==TYPE_OBJECT:
        # A missing typed Resource slot is a null Object Variant, not TYPE_NIL.
        # Preserve this exact typed absence at its original owning property path.
        # All non-null unexpected objects (including scripts/scenes) remain refused.
        if v==null and not is_instance_valid(v):
            return {"type":TYPE_OBJECT,"null":true}
        if not v is Resource or v is Script or v is PackedScene:
            return invalid("Unexpected non-data, script or nested scene resource")
        var instance=v.get_instance_id()
        if resource_indices.has(instance):
            return {"resource":resource_indices[instance]}
        var idx=resources.size()
        if idx>=256:
            return invalid("Resource count bound")
        resource_indices[instance]=idx
        resources.append({})
        var props=storage_properties(v,depth+1)
        resources[idx]={"class":v.get_class(),"properties":props}
        return {"resource":idx}
    if t==TYPE_ARRAY:
        if v.get_typed_script()!=null or v.size()>100000:
            return invalid("Scripted or oversized array")
        var rows=[]
        for item in v:
            rows.append(value(item,depth+1))
        return {"type":t,"typed":v.is_typed(),"builtin":v.get_typed_builtin(),"class":str(v.get_typed_class_name()),"readonly":v.is_read_only(),"rows":rows}
    if t==TYPE_DICTIONARY:
        if v.get_typed_key_script()!=null or v.get_typed_value_script()!=null or v.size()>10000:
            return invalid("Scripted or oversized dictionary")
        var encoded_keys={}
        for key in v:
            if typeof(key) not in [TYPE_STRING,TYPE_STRING_NAME,TYPE_INT,TYPE_BOOL,TYPE_NODE_PATH]:
                return invalid("Unexpected dictionary key type")
            var encoded=Marshalls.raw_to_base64(var_to_bytes(key))
            if encoded_keys.has(encoded):
                return invalid("Duplicate canonical encoded dictionary key")
            encoded_keys[encoded]=key
        var order=encoded_keys.keys()
        order.sort()
        var rows=[]
        for encoded in order:
            rows.append([encoded,value(v[encoded_keys[encoded]],depth+1)])
        return {"type":t,"typed_key":v.is_typed_key(),"typed_value":v.is_typed_value(),"key_builtin":v.get_typed_key_builtin(),"value_builtin":v.get_typed_value_builtin(),
                "key_class":str(v.get_typed_key_class_name()),"value_class":str(v.get_typed_value_class_name()),"readonly":v.is_read_only(),"rows":rows}
    if t in [TYPE_RID,TYPE_CALLABLE,TYPE_SIGNAL]:
        return invalid("Unsupported runtime-only Variant")
    var bytes=var_to_bytes(v)
    if bytes.is_empty() or bytes.size()>16*1024*1024:
        return invalid("Unexpected binary leaf")
    # Preserve exact leaf type and actual Variant binary, never rounded JSON floats.
    return {"type":t,"bytes":Marshalls.raw_to_base64(bytes)}
func storage_properties(resource,depth):
    var names=[]
    for info in resource.get_property_list():
        if info.usage & PROPERTY_USAGE_STORAGE:
            if info.name in names:
                return invalid("Duplicate stored property")
            names.append(info.name)
    names.sort()
    var props=[]
    for name in names:
        props.append([name,value(resource.get(name),depth+1)])
    return props
func observe():
    var path="res://canine-source-grid.scn"
    for forbidden in ["res://canine.glb","res://expected.json","res://grid-metadata.json","res://canine_import.gd"]:
        if FileAccess.file_exists(forbidden):
            fail("Not a clean standalone semantic consumer")
            return
    if not ResourceLoader.get_dependencies(path).is_empty():
        fail("Unexpected dependencies")
        return
    var packed=load(path)
    if not packed is PackedScene:
        fail("Expected PackedScene")
        return
    var state=packed.get_state()
    # Exact Godot build source declares _bundled as stored internal property.
    # Read only; never set, save, patch or rewrite this scene.
    var bundle=packed.get("_bundled")
    var expected=["conn_count","conns","editable_instances","id_paths","names","node_count","node_ids","node_paths","nodes","variants","version"]
    var keys=bundle.keys()
    keys.sort()
    expected.sort()
    if keys!=expected or bundle.version!=3 or bundle.node_count!=6 or state.get_node_count()!=6 or not bundle.node_ids is PackedInt32Array or bundle.node_ids.size()!=6 or bundle.conn_count!=0 or state.get_connection_count()!=0 or not bundle.editable_instances.is_empty() or state.get_base_scene_state()!=null:
        fail("Unexpected exact PackedScene graph shape")
        return
    for ids in bundle.id_paths:
        if not ids is PackedInt32Array or not ids.is_empty():
            fail("Scene ID recovery references exist; IDs are not safely independent in this scope")
            return
    var seen={}
    for id in bundle.node_ids:
        if id<=0 or seen.has(id):
            fail("Invalid unique scene node ID")
            return
        seen[id]=true
    # Complete stored root property projection, excluding only six separately captured node_ids.
    var root_props=[]
    var prop_names=[]
    for info in packed.get_property_list():
        if info.usage & PROPERTY_USAGE_STORAGE:
            if info.name in prop_names:
                fail("Duplicate PackedScene storage property")
                return
            prop_names.append(info.name)
    prop_names.sort()
    if "_bundled" not in prop_names:
        fail("Missing actual stored bundled property")
        return
    for name in prop_names:
        if name=="_bundled":
            var projection={}
            for key in keys:
                if key!="node_ids":
                    projection[key]=bundle[key]
            root_props.append([name,value(projection)])
        else:
            root_props.append([name,value(packed.get(name))])
    var nodes=[]
    var paths={}
    var instance=packed.instantiate()
    if instance==null:
        fail("Standalone instantiation failed")
        return
    for i in state.get_node_count():
        var path_i=state.get_node_path(i)
        var path_text=str(path_i)
        var node=instance.get_node_or_null(path_i)
        var owner_path=str(state.get_node_owner_path(i))
        var parent_path="" if i==0 else str(state.get_node_path(i,true))
        if node==null or paths.has(path_text) or node.get_script()!=null or state.get_node_instance(i)!=null or state.is_node_instance_placeholder(i) or not state.get_node_instance_placeholder(i).is_empty() or node.get_class()!=str(state.get_node_type(i)) or str(node.name)!=str(state.get_node_name(i)):
            instance.free()
            fail("Actual node graph/path/type/ownership mismatch")
            return
        paths[path_text]=true
        if i>0 and (node.owner==null or instance.get_node_or_null(state.get_node_owner_path(i))!=node.owner or node.get_parent()==null or instance.get_node_or_null(state.get_node_path(i,true))!=node.get_parent()):
            instance.free()
            fail("Actual node parent/owner relationship differs")
            return
        var properties=[]
        for j in state.get_node_property_count(i):
            properties.append([str(state.get_node_property_name(i,j)),value(state.get_node_property_value(i,j))])
        nodes.append({"path":path_text,"name":str(node.name),"class":node.get_class(),"owner":owner_path,"parent":parent_path,"sibling":state.get_node_index(i),"groups":value(state.get_node_groups(i)),"properties":properties})
    var children=instance.find_children("*","Node",true,false)
    if children.size()!=5 or paths.size()!=6:
        instance.free()
        fail("Actual complete instantiated graph differs")
        return
    var meshes=instance.find_children("*","MeshInstance3D",true,false)
    var players=instance.find_children("*","AnimationPlayer",true,false)
    var rigs=instance.find_children("*","Skeleton3D",true,false)
    if meshes.size()!=1 or players.size()!=1 or rigs.size()!=1 or meshes[0].mesh==null or meshes[0].skin==null or rigs[0].get_bone_count()!=16 or meshes[0].get_node_or_null(meshes[0].skeleton)!=rigs[0]:
        instance.free()
        fail("Actual skin/skeleton/player relationships differ")
        return
    # Independent explicit actual geometry, skin, rig and every track key value.
    var mesh=meshes[0].mesh
    var geometry=[]
    for i in mesh.get_surface_count():
        geometry.append({"arrays":value(mesh.surface_get_arrays(i)),"format":mesh.surface_get_format(i),"primitive":mesh.surface_get_primitive_type(i),"material":value(mesh.surface_get_material(i))})
    var skin=meshes[0].skin
    var binds=[]
    for i in skin.get_bind_count():
        binds.append({"bone":skin.get_bind_bone(i),"name":str(skin.get_bind_name(i)),"pose":value(skin.get_bind_pose(i))})
    var rig=rigs[0];var bones=[]
    for i in rig.get_bone_count():
        bones.append({"name":rig.get_bone_name(i),"parent":rig.get_bone_parent(i),"rest":value(rig.get_bone_rest(i))})
    var player=players[0];var animations=[]
    var anim_names=player.get_animation_list()
    anim_names.sort()
    for name in anim_names:
        var anim=player.get_animation(name)
        var tracks=[]
        for t in anim.get_track_count():
            var key_rows=[]
            for k in anim.track_get_key_count(t):
                key_rows.append([value(anim.track_get_key_time(t,k)),value(anim.track_get_key_value(t,k)),value(anim.track_get_key_transition(t,k))])
            tracks.append({"path":str(anim.track_get_path(t)),"type":anim.track_get_type(t),"interpolation":anim.track_get_interpolation_type(t),"enabled":anim.track_is_enabled(t),"keys":key_rows})
        animations.append({"name":str(name),"length":value(anim.length),"loop":anim.loop_mode,"tracks":tracks})
    instance.free()
    if not failure.is_empty() or geometry.is_empty() or binds.is_empty() or bones.size()!=16 or animations.size()<3:
        fail("Incomplete exact graph: "+failure)
        return
    var result={"schema":"asset-assistant/private-avian-packed-semantic-witness/v1","godot":Engine.get_version_info(),"scene_sha256":FileAccess.get_sha256(path),
       "node_ids":Array(bundle.node_ids),"id_paths_count":bundle.id_paths.size(),"nonempty_id_paths":0,"dependencies":[],
       "graph":{"packed_root_storage":root_props,"resources":resources,"node_relationships":nodes,"geometry":geometry,"skin_binds":binds,"skeleton":bones,"animations":animations}}
    var output=FileAccess.open("res://semantic-witness.json",FileAccess.WRITE)
    if output==null:
        fail("Semantic witness output missing")
        return
    output.store_string(JSON.stringify(result))
    output.close()
    print("PRIVATE_AVIAN_STORED_RESOURCE_GRAPH_OBSERVED")
    quit(0)