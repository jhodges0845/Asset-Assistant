# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender output adapters; metadata and options are usable without bpy."""

from contextlib import contextmanager
from dataclasses import dataclass, replace
from math import isfinite
from pathlib import Path
from typing import Tuple

from .core import ValidationIssue, get_target, validate_for_target
from .validation import inspect_objects


_GENERATED_TEXTURE_MARKER = 'asset_assistant_generated_texture'

def recipe_export_issues(root):
    from .canine_identity import asset_recipe_identity
    try:
        from .core import is_canine_preview_identity
        if is_canine_preview_identity(asset_recipe_identity(root)):
            return (ValidationIssue('export_recipe_identity', 'ERROR',
                                    'Experimental quadruped preview has no qualified managed export yet.'),)
    except ValueError as error:
        return (ValidationIssue('export_recipe_identity', 'ERROR', str(error)),)
    return ()



@dataclass(frozen=True)
class ExportResult:
    success: bool
    filepath: str
    issues: Tuple[ValidationIssue, ...] = ()


def asset_objects(root):
    """Return the complete normalized asset boundary used for validation/export."""
    if root is None:
        return ()
    from .asset_structure import asset_members
    return asset_members(root)


def base_asset_rig(root):
    """Return the one normalized base armature without component-owned rigs."""
    if root is None:
        return None
    from .asset_structure import asset_rigs
    rigs = asset_rigs(root)
    if len(rigs) != 1:
        return None
    return rigs[0]


def _is_generated_texture(image):
    """Recognize owned generated images without depending on Blender source state."""
    return image.source == 'GENERATED' or bool(image.get(_GENERATED_TEXTURE_MARKER, False))


@contextmanager
def _stage_generated_animation_tracks(root, *, zero_start=False, actions=None, bindings=None):
    """Temporarily stash generated clips as one NLA track each for engine export.

    Blender keeps one action active for editing/preview. Engine files need a clip
    library, so generated actions are associated with the rig through temporary
    single-strip NLA tracks only while the exporter runs. Existing artist NLA or
    drivers remain a preservation boundary and are never modified.
    """
    from .animation import action_curves, clip_export_name, generated_actions
    import bpy

    rig = base_asset_rig(root)
    if rig is None:
        yield False
        return
    actions = generated_actions(root) if actions is None else actions
    if not actions:
        yield False
        return

    owners = tuple(bindings) if bindings else ((rig, None),)
    data_owners = [(owner.animation_data_create(), identifier) for owner, identifier in owners]
    if any(data.nla_tracks or data.drivers for data, _ in data_owners):
        raise RuntimeError('Existing NLA tracks or drivers are preserved; prepare them manually before multi-clip export.')
    previous = [(data, data.action, getattr(data, 'action_slot', None)) for data, _ in data_owners]
    tracks = []
    copies = []
    try:
        for data, _ in data_owners:
            data.action = None
        for action in actions:
            clip_name = clip_export_name(action)
            if zero_start:
                # The source clip ID is stable even if the user renames its export.
                exact_run = (root.get('object_type') == 'human'
                             and root.get('asset_assistant_source') == 'GENERATED'
                             and action.get('asset_assistant_generated') is True
                             and action.get('asset_assistant_clip') == 'Run'
                             and not bindings)
                action = action.copy()
                copies.append(action)
                offset = action.frame_range[0]
                slots = tuple(action.slots) if hasattr(action, 'slots') else (None,)
                from .gltf_animation import densify_linear_quaternions, finish_generated_curve
                for slot in slots:
                    curves = action_curves(action, slot)
                    for curve in curves:
                        for key in curve.keyframe_points:
                            key.co.x -= offset
                            key.handle_left.x -= offset
                            key.handle_right.x -= offset
                        finish_generated_curve(curve, exact_run=exact_run)
                    densify_linear_quaternions(curves, exact_run=exact_run)
                if action.use_frame_range:
                    action.frame_start -= offset
                    action.frame_end -= offset
            for data, identifier in data_owners:
                track = data.nla_tracks.new()
                tracks.append((data, track))
                track.name = clip_name
                strip = track.strips.new(clip_name, int(round(action.frame_range[0])), action)
                if identifier is not None:
                    slots = tuple(slot for slot in action.slots if slot.identifier == identifier)
                    if len(slots) != 1:
                        raise RuntimeError('Recovered FBX Action slot identity changed.')
                    strip.action_slot = slots[0]
        yield True
    finally:
        for data, track in reversed(tracks):
            data.nla_tracks.remove(track)
        for data, previous_action, previous_slot in previous:
            data.action = previous_action
            if previous_action is not None and previous_slot is not None and hasattr(data, 'action_slot'):
                data.action_slot = previous_slot
        for action in copies:
            bpy.data.actions.remove(action)


def _check_fractional_fbx_dependencies(root, scene, actions):
    """Do not reinterpret artist-owned time dependencies when resampling clips."""
    from .fbx_timebase import timebase_scale
    if timebase_scale([tuple(action.frame_range) for action in actions], scene.render.fps) == 1:
        return
    rig = base_asset_rig(root)
    for obj in asset_objects(root):
        animation = obj.animation_data
        if (obj.constraints or (animation and (animation.drivers or animation.nla_tracks))
                or (obj != rig and animation and animation.action)
                or (obj.type == 'ARMATURE' and any(b.constraints for b in obj.pose.bones))
                or any(mod.type != 'ARMATURE' for mod in obj.modifiers)
                or (obj.data and getattr(obj.data, 'animation_data', None))
                or (obj.type == 'MESH' and obj.data.shape_keys)):
            raise RuntimeError('Fractional FBX timing requires plain generated rig animation; '
                               'existing constraints, modifiers and other animation are preserved.')


def _registered_godot_library(root, *, can_author):
    """Stage only explicitly registered, same-rig artist Actions on generated assets.

    Existing imported stashes and generated-only export behavior remain unchanged.
    A mixed library must satisfy the qualified isolated authored-key path; never
    silently discard an unsupported registered clip or broadcast unrelated Actions.
    """
    generated_root = root.get("asset_assistant_source") == "GENERATED"
    fbx_root = (root.get("asset_assistant_source") == "IMPORTED"
                and root.get("asset_assistant_import_source") == "FBX")
    if not generated_root and not fbx_root:
        return None
    rig = base_asset_rig(root)
    if rig is None:
        return None
    import bpy
    from .animation import action_curves, clip_export_name
    from .animation_lifecycle import exportable_actions, _require_exclusive_rig_use
    from .animation_records import has_animation_record, animation_record
    from .core import AnimationSource

    library = exportable_actions(root)
    if fbx_root:
        from .import_normalization import _FBX_FRESH_ACTION_KEY
        if not any(action.get(_FBX_FRESH_ACTION_KEY) for action in library):
            return None
        if any(not has_animation_record(action) or
               animation_record(action).source != AnimationSource.IMPORTED or
               animation_record(action).source_reference != "FBX" for action in library):
            raise RuntimeError("Mixed recovered FBX and other artist clips require manual export preparation.")
        artist = library
    else:
        artist = tuple(a for a in library if has_animation_record(a)
                       and animation_record(a).source == AnimationSource.ARTIST)
        if not artist:
            return None
    if not can_author:
        raise RuntimeError("Registered artist clips require isolated authored-key glTF export; constraints or drivers must be handled manually.")
    if rig.animation_data and (rig.animation_data.nla_tracks or rig.animation_data.drivers):
        raise RuntimeError("Existing NLA tracks or drivers are preserved; prepare them manually before multi-clip export.")
    if any(not a.get("asset_assistant_generated") and a not in artist for a in library):
        raise RuntimeError("Mixed imported and registered artist clips require manual export preparation.")
    names = [clip_export_name(a) for a in library]
    if len(set(names)) != len(names):
        raise RuntimeError("Animation export names must be unique for this character.")
    fps = bpy.context.scene.render.fps / bpy.context.scene.render.fps_base
    channels = (("location", 3), ("scale", 3), ("rotation_euler", 3),
                ("rotation_quaternion", 4), ("rotation_axis_angle", 4))
    allowed = {bone.path_from_id(channel): width for bone in rig.pose.bones
               for channel, width in channels}
    if fbx_root:
        # FBX carries keyed object transforms alongside bone transforms.
        # These are allowed only for the qualified sole imported rig.
        allowed.update(channels)
    bindings = None
    if fbx_root:
        from .import_normalization import _fbx_slot_owners, _fbx_slot_signature
        bindings = _fbx_slot_owners(root, rig)
        if not bindings or any(owner.animation_data.action not in library for owner, _ in bindings):
            raise RuntimeError("Recovered FBX clips require their original active rig and optional ancestor slots.")
        signatures = [_fbx_slot_signature(action, bindings) for action in artist]
        if not signatures or signatures[0] is None or any(sig != signatures[0] for sig in signatures):
            raise RuntimeError("Recovered FBX clip slots, channels or ownership changed; prepare them manually.")
    for action in artist:
        if not fbx_root:
            _require_exclusive_rig_use(root, action)
        record = animation_record(action)
        if abs(float(record.fps) - fps) > 1e-6:
            raise RuntimeError("Registered artist clip FPS differs from scene FPS; select a matching timebase before export.")
        if fbx_root:
            continue  # exact same-import slot/curve validation above
        slots = tuple(action.slots) if hasattr(action, "slots") else ()
        if len(slots) != 1 or slots[0].target_id_type != "OBJECT":
            raise RuntimeError("Registered artist export requires one unambiguous object Action slot.")
        curves = action_curves(action, slots[0])
        if not curves or not any(curve.keyframe_points for curve in curves):
            raise RuntimeError("Registered artist export requires a keyed pose Action.")
        for curve in curves:
            if (curve.data_path not in allowed
                    or not 0 <= curve.array_index < allowed[curve.data_path]
                    or any(modifier.type != "CYCLES" for modifier in curve.modifiers)
                    or any(not isfinite(value) for key in curve.keyframe_points
                           for point in (key.co, key.handle_left, key.handle_right) for value in point)):
                raise RuntimeError("Registered artist export supports bone transform keyframes and cycle modifiers only.")
    data = rig.animation_data
    if data and data.action is not None and data.action not in library:
        raise RuntimeError("Unregistered active artist Action preserved; register it or select a managed clip before export.")
    return library


def _export_gltf(options, root):
    import bpy
    options = dict(options)
    properties = bpy.ops.export_scene.gltf.get_rna_type().properties
    if 'use_active_scene' not in properties:
        options.pop('use_active_scene', None)
    # Pure keyed generated clips retain dense keys and fractional endpoints.
    # Blender's unsampled exporter does not apply its slide-to-zero option,
    # so stage zero-based copies without touching the editable source Actions.
    explicit_merge = 'export_merge_animation' in properties
    # Blender 4.3.2 merges single-strip Actions by NLA track name implicitly.
    # Require the controls that preserve key times and isolate the selected rig.
    implicit_merge = bpy.app.version == (4, 3, 2) and all(
        key in properties for key in ('export_force_sampling', 'export_anim_single_armature'))
    can_author = 'export_animation_mode' in properties and (explicit_merge or implicit_merge) and not any(
        obj.constraints or (obj.animation_data and obj.animation_data.drivers)
        or (obj.type == 'ARMATURE' and any(b.constraints for b in obj.pose.bones))
        for obj in asset_objects(root))
    from .gltf_import_stash import has_unchanged_import_stash
    animated = [obj for obj in asset_objects(root) if obj.animation_data and
                (obj.animation_data.action or obj.animation_data.nla_tracks)]
    # Integer-frame baking truncates fractional imported clip endpoints.
    # Keep keys only for verified importer stashes without constraints/drivers.
    imported_keys = explicit_merge and can_author and bool(animated) and all(
        has_unchanged_import_stash(obj) for obj in animated)
    library = _registered_godot_library(root, can_author=can_author)
    bindings = None
    if (library is not None and root.get("asset_assistant_source") == "IMPORTED"
            and root.get("asset_assistant_import_source") == "FBX"):
        from .import_normalization import _fbx_slot_owners
        bindings = _fbx_slot_owners(root, base_asset_rig(root))
    # Sparse artist clips do not key every bone. The exporter evaluates other
    # clips in the staged library, and merely restoring the active Action can
    # leave unrelated unkeyed pose channels changed. Capture raw channel values
    # instead of decomposing matrices so the editable pose survives exactly.
    pose = ()
    if library is not None:
        rig = base_asset_rig(root)
        owners = tuple(rig.pose.bones)
        if (root.get("asset_assistant_source") == "IMPORTED"
                and root.get("asset_assistant_import_source") == "FBX"):
            owners = (*(owner for owner, _ in bindings), *owners)
        pose = tuple((owner, owner.rotation_mode, owner.location.copy(), owner.scale.copy(),
                      owner.rotation_quaternion.copy(), owner.rotation_euler.copy(),
                      tuple(owner.rotation_axis_angle)) for owner in owners)
    try:
        with _stage_generated_animation_tracks(root, zero_start=can_author, actions=library, bindings=bindings) as staged:
            if 'export_animation_mode' in properties:
                authored = staged and can_author
                options['export_animation_mode'] = 'ACTIONS' if authored or not staged else 'NLA_TRACKS'
                # Restrict both generated and imported exports to Actions actually
                # associated with the selected rig, even in a one-armature scene.
                if 'export_anim_single_armature' in properties:
                    options['export_anim_single_armature'] = False
                if authored or imported_keys:
                    options['export_force_sampling'] = False
                    if explicit_merge:
                        options['export_merge_animation'] = 'NLA_TRACK'
            return bpy.ops.export_scene.gltf(**options)
    finally:
        for bone, mode, location, scale, quaternion, euler, axis_angle in pose:
            bone.rotation_mode = mode
            bone.location = location
            bone.scale = scale
            bone.rotation_quaternion = quaternion
            bone.rotation_euler = euler
            bone.rotation_axis_angle = axis_angle


def is_ready(issues):
    """Only completed checks with no unresolved problems can enable Export."""
    return bool(issues) and not any(issue.status in ('ERROR', 'WARN') for issue in issues)


class BlenderOutputAdapter:
    target_key = None
    extensions = ()
    operator_name = None

    def __init__(self, *, asset_use=None, require_textures=False):
        self.profile = get_target(self.target_key)
        self.profile = replace(self.profile, require_textures=require_textures) if require_textures else self.profile
        if not self.profile.supports_rig:
            asset_use = "STATIC"
        if asset_use is not None:
            if asset_use not in ("STATIC", "RIGGED", "ANIMATED"):
                raise ValueError("asset_use must be STATIC, RIGGED, or ANIMATED")
            self.profile = replace(self.profile, asset_use=asset_use,
                                   require_rig=asset_use != "STATIC",
                                   require_animation=asset_use == "ANIMATED")

    def prepare(self, root, context):
        """Read-only checks; scene edits use explicit undoable UI operators."""
        return self.validate(root, context)

    def output_path(self, filepath):
        path = Path(filepath)
        if not path.suffix:
            path = path.with_suffix(self.default_extension)
        if path.suffix.lower() not in self.extensions:
            raise ValueError(self.profile.display_name + " export requires " + " or ".join(self.extensions))
        return path.with_suffix(path.suffix.lower()).resolve()

    def export_options(self, filepath):
        raise NotImplementedError

    def write(self, options, root, context):
        raise NotImplementedError

    def inspect(self, objects, context):
        return inspect_objects(objects, require_manifold_geometry=self.profile.require_manifold_geometry)

    def _recipe_issues(self, root, context):
        return recipe_export_issues(root)

    def validate(self, root, context):
        identity_issues = self._recipe_issues(root, context)
        if identity_issues:
            return identity_issues
        context.view_layer.update()
        objects = asset_objects(root)
        issues = []

        def add(code, status, message):
            issues.append(ValidationIssue(code, status, message))

        verified_rigid_meshes = []
        if root.get("asset_assistant_components"):
            from .components import component_records, inspect_component
            from .core import AttachmentMode, RigBinding
            imported_boundary = bool(root.get("asset_assistant_import_group"))
            try:
                for record in component_records(root):
                    rigid = (record.attachment_mode == AttachmentMode.RIGID
                             and record.rig_binding == RigBinding.NONE and not record.owns_rig)
                    if not imported_boundary and not rigid:
                        continue
                    inspect_component(root, record.component_id)
                    component_roots = [obj for obj in objects
                                       if obj.get("asset_assistant_component_id") == record.component_id
                                       and obj.get("asset_assistant_component_record") is not None]
                    if len(component_roots) != 1:
                        add("export_scope", "ERROR", "Registered component attachment is missing or ambiguous; preserve and repair its ownership before export.")
                    elif rigid:
                        for obj in objects:
                            if obj.type == "MESH" and obj.get("asset_assistant_component_id") == record.component_id:
                                if any(modifier.type == "ARMATURE" for modifier in obj.modifiers):
                                    add("export_scope", "ERROR", obj.name + ": rigid component has an unexpected armature modifier; preserve and repair its ownership before export.")
                                else:
                                    verified_rigid_meshes.append(obj)
            except (ValueError, TypeError, AttributeError) as error:
                add("export_scope", "ERROR", "Registered component attachment is invalid: " + str(error))

        if context.mode != "OBJECT":
            add("blender_mode", "ERROR", "Switch to Object Mode before export.")
        for obj in objects:
            if obj.type not in ("EMPTY", "MESH", "ARMATURE"):
                add("export_type", "ERROR", obj.name + ": unsupported export object type " + obj.type)
            if obj.name not in context.view_layer.objects or not obj.visible_get() or obj.hide_select:
                add("export_scope", "ERROR", obj.name + ": must be visible and selectable in the active view layer.")
            matrix = obj.matrix_world
            if any(not isfinite(v) for row in matrix for v in row) or abs(matrix.determinant()) < 1e-12:
                add("export_transform", "ERROR", obj.name + ": non-finite or singular transform; repair before export.")
            elif matrix.determinant() < 0:
                add("export_transform", "WARN", obj.name + ": mirrored transform; review normals and skinning.")
            if self.target_key == "CURA":
                continue
            for modifier in obj.modifiers:
                if modifier.type != 'ARMATURE' and modifier.show_viewport:
                    add('export_modifier', 'ERROR', obj.name + ': apply non-armature modifiers on an export copy before export.')
                if modifier.type == "ARMATURE" and modifier.object and modifier.object not in objects:
                    add("export_scope", "ERROR", obj.name + ": armature is outside the asset hierarchy.")
            animation = obj.animation_data
            if animation:
                from .gltf_import_stash import has_import_stash_record, has_unchanged_import_stash
                imported_stash = self.target_key == 'GODOT' and has_unchanged_import_stash(obj)
                if self.target_key == 'GODOT' and has_import_stash_record(obj) and not imported_stash:
                    add('export_nla', 'ERROR', obj.name + ': imported NLA arrangement changed; prepare an export copy before export.')
                for track in animation.nla_tracks:
                    strips = [strip for strip in track.strips if strip.action]
                    if (track.mute and not imported_stash) or track.is_solo or len(strips) > 1 or any(strip.mute for strip in strips):
                        add("export_nla", "ERROR", obj.name + ": muted tracks/strips, solo tracks, or multi-strip NLA tracks require manual preparation for export.")
                    if self.target_key == 'GODOT' and not imported_stash and any(
                        strip.scale != 1.0 or strip.repeat != 1.0 or strip.influence != 1.0
                        or strip.use_reverse or strip.use_animated_time
                        or strip.use_animated_influence or strip.blend_type != 'REPLACE'
                        for strip in strips
                    ):
                        add('export_nla', 'ERROR', obj.name + ': glTF Action export does not preserve NLA strip retiming or blending; prepare an export copy before export.')
            if obj.constraints:
                add("export_constraints", "WARN", obj.name + ": constraints need exported playback review.")
        if self.target_key == "GODOT" and context.scene.unit_settings.scale_length != 1.0:
            add("export_units", "ERROR", "Export currently requires scene unit scale 1.0; review asset dimensions before changing units. No automatic rescaling is performed.")
        try:
            snapshot = (inspect_objects(objects, require_manifold_geometry=self.profile.require_manifold_geometry,
                                        verified_rigid_meshes=verified_rigid_meshes,
                                        allow_untextured_rigid_without_uv=not self.profile.require_textures)
                        if verified_rigid_meshes and self.target_key != "CURA"
                        else self.inspect(objects, context))
            issues[:0] = validate_for_target(snapshot, self.profile)
        except (AttributeError, ValueError, RuntimeError) as exc:
            add("export_inspection", "ERROR", "Could not inspect this Blender asset: " + str(exc))
        if self.target_key != 'CURA':
            from .materials import material_issues
            issues.extend(material_issues(objects, allow_vertex_colors=self.target_key == 'GODOT'))
        if self.operator_name:
            import bpy
            try:
                getattr(bpy.ops.export_scene, self.operator_name).get_rna_type()
            except (AttributeError, RuntimeError):
                add("exporter", "ERROR", "Enable Blender's " + self.operator_name + " exporter add-on.")
        return tuple(issues)

    def export(self, root, context, filepath):
        try:
            options = self.export_options(filepath)
        except (ValueError, TypeError, OSError) as exc:
            return ExportResult(False, str(filepath), (ValidationIssue("export_path", "ERROR", str(exc)),))
        path = Path(options["filepath"])
        issues = self.prepare(root, context)
        if not is_ready(issues):
            return ExportResult(False, str(path), issues)
        if not path.parent.is_dir() or path.exists():
            return ExportResult(False, str(path), issues + (ValidationIssue(
                "export_path", "ERROR", "Choose a new output path in an existing directory."),))
        if path.suffix.lower() == ".gltf" and any(path.parent.iterdir()):
            return ExportResult(False, str(path), issues + (ValidationIssue(
                "export_path", "ERROR", "Use an empty directory for glTF and its texture/binary sidecars."),))
        selected = tuple(context.selected_objects)
        active = context.view_layer.objects.active
        frame, subframe = context.scene.frame_current, context.scene.frame_subframe
        success = False
        try:
            for obj in selected:
                obj.select_set(False)
            for obj in asset_objects(root):
                obj.select_set(True)
            context.view_layer.objects.active = root
            status = self.write(options, root, context)
            success = "FINISHED" in status and path.is_file() and path.stat().st_size > 0
            if not success:
                issues += (ValidationIssue("export_failed", "ERROR", "Export did not produce a completed file."),)
        except Exception as exc:
            issues += (ValidationIssue("export_failed", "ERROR", str(exc) + "; check for partial output files before retrying."),)
        finally:
            for obj in context.selected_objects:
                obj.select_set(False)
            for obj in selected:
                obj.select_set(True)
            context.view_layer.objects.active = active
            context.scene.frame_set(frame, subframe=subframe)
        return ExportResult(success, str(path), issues)


class GodotAdapter(BlenderOutputAdapter):
    revised_gallop_glb = False
    target_key = "GODOT"
    default_extension = ".glb"
    extensions = (".glb", ".gltf")
    operator_name = "gltf"

    def export_options(self, filepath):
        path = self.output_path(filepath)
        return dict(filepath=str(path), check_existing=False,
                    export_format="GLB" if path.suffix == ".glb" else "GLTF_SEPARATE",
                    use_selection=True, use_active_scene=True, export_yup=True, export_apply=False,
                    export_skins=True, export_animations=True, export_materials="EXPORT",
                    export_frame_range=False, export_force_sampling=True,
                    export_nla_strips=True, export_texcoords=True, export_normals=True)

    def _recipe_issues(self, root, context):
        ordinary = recipe_export_issues(root)
        if not self.revised_gallop_glb:
            return ordinary
        from .canine_gallop_export import eligibility_issues
        return eligibility_issues(root, context, self.profile.asset_use)

    def write(self, options, root, context):
        ordinary = recipe_export_issues(root)
        if not self.revised_gallop_glb:
            if ordinary:
                raise ValueError("; ".join(issue.message for issue in ordinary))
            return _export_gltf(options, root)
        from .canine_gallop_export import eligibility_issues
        issues = eligibility_issues(root, context, self.profile.asset_use,
                                   path=Path(options["filepath"]))
        if issues:
            raise ValueError("; ".join(issue.message for issue in issues))
        from .canine_stock_glb import write_owned_gallop_glb
        return write_owned_gallop_glb(options, root, context, _export_gltf)


class FBXAdapter(BlenderOutputAdapter):
    default_extension = ".fbx"
    extensions = (".fbx",)
    operator_name = "fbx"
    axis_forward = '-Z'
    axis_up = 'Y'

    def export_options(self, filepath):
        return dict(filepath=str(self.output_path(filepath)), check_existing=False,
                    use_selection=True, object_types={'EMPTY', 'MESH', 'ARMATURE'},
                    axis_forward=self.axis_forward, axis_up=self.axis_up,
                    apply_unit_scale=True, apply_scale_options='FBX_SCALE_UNITS',
                    use_mesh_modifiers=False, add_leaf_bones=False,
                    bake_anim=True, bake_anim_use_all_actions=False,
                    bake_anim_use_nla_strips=False, bake_anim_use_all_bones=True,
                    bake_anim_simplify_factor=0.0, path_mode='COPY', embed_textures=True)

    def _texture_images(self, root):
        from .validation import _image_nodes, active_material_tree
        seen = set()
        for obj in asset_objects(root):
            for slot in obj.material_slots:
                material = slot.material
                if material is None:
                    continue
                for node in _image_nodes(active_material_tree(material)):
                    image = node.image
                    if image is None or image.as_pointer() in seen:
                        continue
                    seen.add(image.as_pointer())
                    yield image

    def _stage_generated_textures(self, root, directory):
        """Give owned in-memory images temporary PNG paths for Blender's FBX writer."""
        staged = []
        for index, image in enumerate(self._texture_images(root)):
            if not _is_generated_texture(image):
                continue
            original_path = image.filepath_raw
            original_format = image.file_format
            path = Path(directory) / ('asset_assistant_texture_%03d.png' % index)
            try:
                image.filepath_raw = str(path)
                image.file_format = 'PNG'
                image.save_render(str(path))
                if not path.is_file() or path.stat().st_size <= 0:
                    raise RuntimeError('temporary PNG was not written')
            except Exception:
                image.filepath_raw = original_path
                image.file_format = original_format
                for previous, previous_path, previous_format in staged:
                    previous.filepath_raw = previous_path
                    previous.file_format = previous_format
                raise
            staged.append((image, original_path, original_format))
        return staged

    def validate(self, root, context):
        issues = list(super().validate(root, context))
        import bpy
        for obj in asset_objects(root):
            animation = obj.animation_data
            if animation and animation.action:
                start, end = animation.action.frame_range
                if end < context.scene.frame_start or start > context.scene.frame_end:
                    issues.append(ValidationIssue('fbx_animation_range', 'ERROR', obj.name +
                        ': active action is outside the playback range. Set the range to the clip before export.'))
        for image in self._texture_images(root):
            path = (Path(bpy.path.abspath(image.filepath, library=image.library))
                    if image.filepath else None)
            if path is not None and path.is_file():
                continue
            if _is_generated_texture(image):
                issues.append(ValidationIssue('fbx_texture', 'INFO', image.name +
                    ': generated texture will be staged automatically as PNG during FBX export.'))
            else:
                issues.append(ValidationIssue('fbx_texture', 'ERROR', image.name +
                    ': save this texture as a PNG/JPEG file before FBX export.'))
        return tuple(issues)

    def export(self, root, context, filepath):
        identity_issues = recipe_export_issues(root)
        if identity_issues:
            return ExportResult(False, str(filepath), identity_issues)
        from tempfile import TemporaryDirectory
        staged = []
        try:
            with TemporaryDirectory(prefix='asset-assistant-fbx-') as directory:
                staged = self._stage_generated_textures(root, directory)
                try:
                    return super().export(root, context, filepath)
                finally:
                    for image, original_path, original_format in staged:
                        image.filepath_raw = original_path
                        image.file_format = original_format
        except Exception as exc:
            try:
                path = str(self.output_path(filepath))
            except (ValueError, TypeError, OSError):
                path = str(filepath)
            return ExportResult(False, path, (ValidationIssue('fbx_texture', 'ERROR',
                'Could not stage generated texture for FBX export: ' + str(exc)),))

    def write(self, options, root, context):
        import bpy
        from .animation import generated_actions
        from .fbx_timebase import staged_timebase, restore_fbx_playback_rate
        actions = tuple(generated_actions(root))
        _check_fractional_fbx_dependencies(root, context.scene, actions)
        playback_fps = context.scene.render.fps / context.scene.render.fps_base
        with staged_timebase(context.scene, actions) as (copies, scale):
            with _stage_generated_animation_tracks(root, actions=copies) as staged:
                if staged:
                    options = dict(options)
                    options['bake_anim_use_nla_strips'] = True
                result = bpy.ops.export_scene.fbx(**options)
                if scale != 1 and result == {'FINISHED'}:
                    restore_fbx_playback_rate(options['filepath'], playback_fps)
                return result


class UnityAdapter(FBXAdapter):
    target_key = 'UNITY'


class UnrealAdapter(FBXAdapter):
    target_key = 'UNREAL'
    axis_forward = '-Y'
    axis_up = 'Z'

    def export_options(self, filepath):
        """Favor a conventional skeletal FBX hierarchy for Unreal Interchange."""
        options = super().export_options(filepath)
        options['object_types'] = {'MESH', 'ARMATURE'}
        options['use_mesh_modifiers'] = True
        options['use_armature_deform_only'] = True
        options['mesh_smooth_type'] = 'FACE'
        return options

    @staticmethod
    def _clip_path(path, clip_name):
        safe_name = ''.join(character if character.isalnum() or character in ('-', '_') else '_'
                            for character in str(clip_name)).strip('_') or 'Animation'
        return path.with_name(path.stem + '_' + safe_name + path.suffix)

    def write(self, options, root, context):
        import bpy
        mode = getattr(self, '_unreal_export_mode', None)
        if mode == 'model':
            options = dict(options)
            options['bake_anim'] = False
            return bpy.ops.export_scene.fbx(**options)
        if mode == 'clip':
            objects = [obj for obj in asset_objects(root) if obj.type in ('MESH', 'ARMATURE')]
            rig = base_asset_rig(root)
            if rig is None:
                raise RuntimeError('Unreal animation export requires exactly one base asset armature.')
            for obj in tuple(context.selected_objects):
                obj.select_set(False)
            for obj in objects:
                obj.select_set(True)
            context.view_layer.objects.active = rig
            options = dict(options)
            options['object_types'] = {'MESH', 'ARMATURE'}
            # Clip files include meshes/materials, so their staged textures
            # must survive temporary staging cleanup just like the model FBX.
            options['path_mode'] = 'COPY'
            options['embed_textures'] = True
            from .fbx_timebase import staged_timebase, restore_fbx_playback_rate
            data = rig.animation_data
            original = data.action
            slot = getattr(data, 'action_slot', None)
            _check_fractional_fbx_dependencies(root, context.scene, [original])
            playback_fps = context.scene.render.fps / context.scene.render.fps_base
            with staged_timebase(context.scene, [original]) as (copies, scale):
                try:
                    data.action = copies[0]
                    if hasattr(data, 'action_slot') and len(copies[0].slots):
                        data.action_slot = copies[0].slots[0]
                    context.scene.frame_start = round(copies[0].frame_range[0])
                    context.scene.frame_end = round(copies[0].frame_range[1])
                    result = bpy.ops.export_scene.fbx(**options)
                    if scale != 1 and result == {'FINISHED'}:
                        restore_fbx_playback_rate(options['filepath'], playback_fps)
                    return result
                finally:
                    data.action = original
                    if slot is not None:
                        data.action_slot = slot
        return super().write(options, root, context)

    def export(self, root, context, filepath):
        """Write an Unreal skeletal mesh FBX plus one FBX per generated clip."""
        from .animation import clip_export_name, generated_actions

        identity_issues = recipe_export_issues(root)
        if identity_issues:
            return ExportResult(False, str(filepath), identity_issues)
        actions = tuple(sorted(generated_actions(root), key=clip_export_name))
        if self.profile.asset_use != 'ANIMATED' or len(actions) <= 1:
            return super().export(root, context, filepath)

        try:
            model_path = self.output_path(filepath)
        except (ValueError, TypeError, OSError) as exc:
            return ExportResult(False, str(filepath), (ValidationIssue('export_path', 'ERROR', str(exc)),))
        clip_paths = tuple((action, self._clip_path(model_path, clip_export_name(action))) for action in actions)
        conflicts = [path for _, path in clip_paths if path.exists()]
        if model_path.exists():
            conflicts.insert(0, model_path)
        if conflicts:
            return ExportResult(False, str(model_path), (ValidationIssue(
                'export_path', 'ERROR', 'Choose a new Unreal output name; model or animation bundle files already exist.'),))

        rig = base_asset_rig(root)
        if rig is None:
            return super().export(root, context, filepath)
        data = rig.animation_data_create()
        previous_action = data.action
        previous_slot = getattr(data, 'action_slot', None)
        previous_start, previous_end = context.scene.frame_start, context.scene.frame_end
        previous_frame = (context.scene.frame_current, context.scene.frame_subframe)
        created = []
        issues = ()
        try:
            self._unreal_export_mode = 'model'
            result = super().export(root, context, model_path)
            issues = result.issues
            if not result.success:
                return result
            created.append(model_path)

            for action, clip_path in clip_paths:
                data.action = action
                if hasattr(action, 'slots') and len(action.slots) and hasattr(data, 'action_slot'):
                    data.action_slot = action.slots[0]
                context.scene.frame_start = int(round(action.frame_range[0]))
                context.scene.frame_end = int(round(action.frame_range[1]))
                context.scene.frame_set(context.scene.frame_start)
                self._unreal_export_mode = 'clip'
                result = super().export(root, context, clip_path)
                issues = result.issues
                if not result.success:
                    for created_path in created:
                        if created_path.exists():
                            created_path.unlink()
                    return ExportResult(False, str(model_path), issues + (ValidationIssue(
                        'unreal_animation_bundle', 'ERROR',
                        'Unreal animation bundle was not completed; partial files were removed.'),))
                created.append(clip_path)

            names = ', '.join(path.name for _, path in clip_paths)
            return ExportResult(True, str(model_path), issues + (ValidationIssue(
                'unreal_animation_bundle', 'INFO',
                'Created Unreal model plus Interchange-compatible animation FBX files: ' + names),))
        finally:
            self._unreal_export_mode = None
            data.action = previous_action
            if previous_action is not None and previous_slot is not None and hasattr(data, 'action_slot'):
                data.action_slot = previous_slot
            context.scene.frame_start = previous_start
            context.scene.frame_end = previous_end
            context.scene.frame_set(previous_frame[0], subframe=previous_frame[1])


class CuraAdapter(BlenderOutputAdapter):
    target_key = 'CURA'
    default_extension = '.stl'
    extensions = ('.stl',)

    def export_options(self, filepath):
        return dict(filepath=str(self.output_path(filepath)))

    def inspect(self, objects, context):
        from .printing import print_geometry
        snapshot, _, _ = print_geometry(objects, context)
        return snapshot

    def validate(self, root, context):
        from .printing import print_geometry
        issues = list(super().validate(root, context))
        _, components, _ = print_geometry(asset_objects(root), context)
        if components > 1:
            issues.append(ValidationIssue('cura_solid', 'INFO',
                'STL contains ' + str(components) + ' separate closed shells. Cura can slice separate printable shells; review placement, clearances, supports, and whether the parts are intended to print together.'))
        else:
            issues.append(ValidationIssue('cura_pose', 'INFO',
                'STL uses the evaluated current pose in millimetres; materials, rigs and animation are not needed. Check printer fit, wall thickness and supports in Cura.'))
        return tuple(issues)

    def write(self, options, root, context):
        from .printing import print_geometry, write_stl
        _, _, triangles = print_geometry(asset_objects(root), context)
        return write_stl(options['filepath'], triangles, context.scene.unit_settings.scale_length)


ADAPTERS = {'GODOT': GodotAdapter, 'UNITY': UnityAdapter, 'UNREAL': UnrealAdapter, 'CURA': CuraAdapter}


def get_adapter(target_key, **options):
    target = get_target(target_key)
    if target.key not in ADAPTERS:
        raise ValueError("Blender adapter not implemented for target: " + target.key)
    return ADAPTERS[target.key](**options)