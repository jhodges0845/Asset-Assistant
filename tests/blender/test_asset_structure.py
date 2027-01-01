from types import SimpleNamespace
from blender_adapter import asset_structure


class _Object:
    def __init__(self, name, type="EMPTY", parent=None, **metadata):
        self.name = name
        self.type = type
        self.parent = parent
        self.children = []
        self.modifiers = []
        self.animation_data = None
        self._metadata = metadata
        if parent is not None:
            parent.children.append(self)

    def get(self, key, default=None):
        return self._metadata.get(key, default)


class _Modifier:
    type = "ARMATURE"

    def __init__(self, obj):
        self.object = obj


class _AnimationData:
    def __init__(self, action=None, tracks=()):
        self.action = action
        self.nla_tracks = tuple(SimpleNamespace(strips=(SimpleNamespace(action=action),)) for action in tracks)


def test_generated_hierarchy_uses_complete_tree_not_only_direct_children():
    root = _Object("Generated")
    wrapper = _Object("Wrapper", parent=root)
    mesh = _Object("Body", type="MESH", parent=wrapper)
    rig = _Object("Rig", type="ARMATURE", parent=root)
    rig.animation_data = _AnimationData(action=object(), tracks=(object(),))

    structure = asset_structure.logical_asset(root, objects=(root, wrapper, mesh, rig))

    assert structure["root"] is root
    assert structure["meshes"] == (mesh,)
    assert structure["rigs"] == (rig,)
    assert structure["animation_count"] == 2


def test_import_group_unifies_sibling_mesh_and_rig_under_marked_root():
    group = "glb-123"
    root = _Object("ImportedRoot", asset_assistant_import_group=group, asset_assistant_import_root=True)
    mesh = _Object("Body", type="MESH", asset_assistant_import_group=group)
    rig = _Object("Rig", type="ARMATURE", asset_assistant_import_group=group)
    rig.animation_data = _AnimationData(action=object(), tracks=(object(), object()))
    mesh.modifiers.append(_Modifier(rig))
    unrelated = _Object("Camera")

    structure = asset_structure.logical_asset(mesh, objects=(root, mesh, rig, unrelated))

    assert structure["root"] is root
    assert structure["objects"] == (root, mesh, rig)
    assert structure["meshes"] == (mesh,)
    assert structure["rigs"] == (rig,)
    assert structure["animation_count"] == 3


def test_modifier_referenced_rig_is_part_of_logical_rig_set_without_double_counting():
    root = _Object("ArtistRoot")
    mesh = _Object("Body", type="MESH", parent=root)
    rig = _Object("ExternalRig", type="ARMATURE")
    rig.animation_data = _AnimationData(action=object())
    mesh.modifiers.append(_Modifier(rig))

    rigs = asset_structure.asset_rigs(root, objects=(root, mesh, rig))
    count = asset_structure.asset_animation_count(root, objects=(root, mesh, rig))

    assert rigs == (rig,)
    assert count == 1


def test_component_owned_rig_does_not_create_false_multi_rig_base_asset():
    root = _Object("Generated")
    body = _Object("Body", type="MESH", parent=root)
    base_rig = _Object("Rig", type="ARMATURE", parent=root)
    base_rig.animation_data = _AnimationData(action=object())

    component_root = _Object(
        "Gauntlet",
        parent=root,
        asset_assistant_component_id="component-gauntlet",
    )
    component_mesh = _Object(
        "GauntletMesh",
        type="MESH",
        parent=component_root,
        asset_assistant_component_id="component-gauntlet",
    )
    component_rig = _Object(
        "GauntletRig",
        type="ARMATURE",
        parent=component_root,
        asset_assistant_component_id="component-gauntlet",
        asset_assistant_component_rig=True,
    )
    component_rig.animation_data = _AnimationData(action=object())
    component_mesh.modifiers.append(_Modifier(component_rig))

    structure = asset_structure.logical_asset(
        root,
        objects=(root, body, base_rig, component_root, component_mesh, component_rig),
    )

    assert structure["objects"] == (root, body, base_rig, component_root, component_mesh, component_rig)
    assert structure["base_objects"] == (root, body, base_rig)
    assert structure["meshes"] == (body,)
    assert structure["rigs"] == (base_rig,)
    assert structure["animation_count"] == 1


def test_imported_component_boundary_requires_registered_attached_subtree_and_excludes_foreign_markers():
    import json
    group = "current-import"
    doc = {"component_id": "ring", "attachment_target": "asset_root"}
    root = _Object("ImportedRoot", asset_assistant_import_group=group, asset_assistant_import_root=True,
                   asset_assistant_components=json.dumps([doc]))
    body = _Object("Body", type="MESH", parent=root, asset_assistant_import_group=group)
    rig = _Object("Rig", type="ARMATURE", parent=root, asset_assistant_import_group=group)
    component = _Object("Ring", parent=root, asset_assistant_component_id="ring",
                        asset_assistant_component_record=json.dumps(doc))
    ring_mesh = _Object("Ring mesh", type="MESH", parent=component, asset_assistant_component_id="ring")
    nested_mesh = _Object("Ring nested", type="MESH", parent=ring_mesh, asset_assistant_component_id="ring")
    unowned = _Object("Unowned nested mesh", type="MESH", parent=component)
    foreign_child = _Object("Foreign marked mesh", type="MESH", parent=component,
                            asset_assistant_component_id="ring", asset_assistant_import_group="foreign")
    false_marker = _Object("Marker only", type="MESH", parent=root, asset_assistant_component_id="ring")
    other = {"component_id":"unregistered","attachment_target":"asset_root"}
    unregistered = _Object("Unregistered component", parent=root, asset_assistant_component_id="unregistered",
                           asset_assistant_component_record=json.dumps(other))
    arbitrary = _Object("Arbitrary parented object", parent=root)
    conflicting_nested = _Object("Conflicting nested record", parent=ring_mesh,
                                 asset_assistant_component_id="ring",
                                 asset_assistant_component_record=json.dumps(dict(doc,attachment_target="bone:wrong")))
    universe = (root,body,rig,component,ring_mesh,nested_mesh,unowned,foreign_child,false_marker,unregistered,arbitrary,conflicting_nested)
    expected = (root,body,rig,component,ring_mesh,nested_mesh)
    for selected in expected:
        scope = asset_structure.logical_asset(selected, objects=universe)
        assert scope["root"] is root and scope["objects"] == expected
        assert scope["meshes"] == (body,) and scope["rigs"] == (rig,)
    for selected in (unowned,false_marker,unregistered,arbitrary,conflicting_nested):
        assert asset_structure.logical_asset(selected, objects=universe)["root"] is selected
    assert foreign_child not in asset_structure.asset_members(root, objects=universe)


def test_imported_component_boundary_rejects_ambiguous_root_and_mismatched_bone_attachment():
    import json
    group = "current-import"
    doc = {"component_id":"ring","attachment_target":"bone:head"}
    root = _Object("ImportedRoot", asset_assistant_import_group=group, asset_assistant_import_root=True,
                   asset_assistant_components=json.dumps([doc]))
    rig = _Object("Rig", type="ARMATURE", parent=root, asset_assistant_import_group=group)
    ring = _Object("Ring", parent=rig, asset_assistant_component_id="ring",
                   asset_assistant_component_record=json.dumps(doc))
    ring.parent_type="BONE"; ring.parent_bone="head"
    mesh = _Object("Ring mesh", type="MESH", parent=ring, asset_assistant_component_id="ring")
    universe=(root,rig,ring,mesh)
    assert asset_structure.asset_members(root,objects=universe)==universe
    ring.parent_bone="wrong"
    assert asset_structure.asset_members(root,objects=universe)==(root,rig)
    ring.parent_bone="head"
    duplicate = _Object("Duplicate", parent=rig, asset_assistant_component_id="ring",
                        asset_assistant_component_record=json.dumps(doc))
    duplicate.parent_type="BONE";duplicate.parent_bone="head"
    assert asset_structure.asset_members(root,objects=(*universe,duplicate))==(root,rig)
    # Registry duplicates are also ambiguous even without duplicate objects.
    root._metadata["asset_assistant_components"]=json.dumps([doc,doc])
    assert asset_structure.asset_members(root,objects=universe)==(root,rig)
