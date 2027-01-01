# SPDX-License-Identifier: GPL-3.0-or-later
"""Artist-facing controls for animation clip names and lifecycle."""

import math
import bpy
from bpy.props import EnumProperty, StringProperty

from .animation import add_flight, add_idle, add_locomotion, add_run, clip_export_name, generated_action, set_clip_export_name
from .animation_lifecycle import exportable_actions, register_animation_action, remove_animation
from .animation_records import (animation_record, has_animation_record, animation_loop_intent,
                                _LOOP_INTENT_UNKNOWN_KEY)
from .asset_structure import asset_rigs
from .core import AnimationSource, RootMotionIntent
from .workflow import find_character, provider_for
from .canine_identity import asset_recipe_identity


def _character(context):
    settings = getattr(context.scene, 'humanoid_settings', None) if context.scene else None
    root = settings.target if settings and settings.target else find_character(context.object)
    return root if root and context.scene.objects.get(root.name) == root else None


def _clip_label(action):
    if has_animation_record(action):
        try:
            record = animation_record(action)
            return record.display_name or record.export_name or action.name
        except ValueError:
            pass
    return str(action.get('asset_assistant_clip') or action.name)


def _clip_source(action):
    if has_animation_record(action):
        try:
            return animation_record(action).source.value.replace('_', ' ').title()
        except ValueError:
            return 'Managed'
    return 'Generated (Legacy)' if action.get('asset_assistant_generated') else 'Unmanaged'


def _remove_button_text(action):
    return 'Delete Clip'


def _rig(root):
    rigs = asset_rigs(root)
    if len(rigs) != 1:
        raise ValueError('Animation editing requires exactly one base rig.')
    return rigs[0]


def _two_owner_fbx_bindings(root, action=None):
    """Validate the same enrolled FBX root/rig slots used by qualified export."""
    if (root.get('asset_assistant_source') != 'IMPORTED'
            or root.get('asset_assistant_import_source') != 'FBX'):
        return None
    from .import_normalization import _fbx_slot_owners, _fbx_slot_signature
    library = tuple(exportable_actions(root))
    rig = _rig(root)
    active = rig.animation_data.action if rig.animation_data else None
    if not any(len(a.slots) > 1 for a in library) and not (active and len(active.slots) > 1):
        return None
    bindings = _fbx_slot_owners(root, rig)
    if len(bindings) != 2:
        raise ValueError('Recovered FBX clip requires its original two bound owner slots; prepare it manually.')
    if any(not has_animation_record(a) or animation_record(a).source != AnimationSource.IMPORTED
           or animation_record(a).source_reference != 'FBX' for a in library):
        raise ValueError('Mixed recovered FBX and other clips must be edited manually.')
    if action is not None and action not in library:
        raise ValueError('Choose an enrolled FBX clip with both owner slots; unrelated Actions are preserved.')
    if any(owner.animation_data.action not in library for owner, _ in bindings):
        raise ValueError('Recovered FBX clip has an unrelated active owner; prepare it manually.')
    signatures = [_fbx_slot_signature(a, bindings) for a in library]
    if not signatures or signatures[0] is None or any(sig != signatures[0] for sig in signatures):
        raise ValueError('Recovered FBX clip slot, channel or owner identity changed; prepare it manually.')
    return bindings


def _two_owner_import_bindings(root, action=None):
    """Resolve qualified shared FBX or unchanged glTF importer-stash owners."""
    if root.get('asset_assistant_source') != 'IMPORTED':
        return None
    source = root.get('asset_assistant_import_source')
    if source == 'FBX':
        return _two_owner_fbx_bindings(root, action)
    if source not in ('GLB', 'GLTF', 'BLEND'):
        return None
    from .gltf_import_stash import verified_two_owner_bindings
    library = tuple(exportable_actions(root))
    rig = _rig(root)
    active = rig.animation_data.action if rig.animation_data else None
    if not any(len(getattr(a, 'slots', ())) > 1 for a in library) and not (
            active and len(getattr(active, 'slots', ())) > 1):
        return None
    if source == 'BLEND':
        raise ValueError('Native .blend shared Action slots require manual Blender editing; existing owner bindings are preserved.')
    if (not library or any(not has_animation_record(a) or animation_record(a).source != AnimationSource.IMPORTED
                           or animation_record(a).source_reference != source for a in library)
            or (action is not None and action not in library)):
        raise ValueError('Choose an enrolled multi-owner glTF clip; unrelated clips require manual editing.')
    bindings = verified_two_owner_bindings(root, rig, library, action)
    if bindings is None:
        raise ValueError('Multi-owner glTF clip requires unchanged, unambiguous importer NLA stashes; prepare it manually.')
    return bindings


def _set_clip_frame(scene, action):
    start, end = action.frame_range
    scene.frame_start = int(math.floor(start))
    scene.frame_end = max(scene.frame_start, int(math.ceil(end)))
    scene.frame_set(scene.frame_start)


def _activate_action(root, action, scene):
    asset_recipe_identity(root)
    rig = _rig(root)
    bindings = _two_owner_import_bindings(root, action)
    if bindings is None:
        rig.animation_data_create()
        rig.animation_data.action = action
        _set_clip_frame(scene, action)
        return rig

    settings = ('use_nla', 'action_blend_type', 'action_extrapolation', 'action_influence')
    previous = [(obj.animation_data, obj.animation_data.action, obj.animation_data.action_slot,
                 {key: getattr(obj.animation_data, key) for key in settings}) for obj, _ in bindings]
    owners = (*(obj for obj, _ in bindings), *rig.pose.bones)
    channels = [(owner, owner.rotation_mode, owner.location.copy(), owner.scale.copy(),
                 owner.rotation_quaternion.copy(), owner.rotation_euler.copy(), tuple(owner.rotation_axis_angle))
                for owner in owners]
    frame = (scene.frame_start, scene.frame_end, scene.frame_current, scene.frame_subframe)
    try:
        for obj, identifier in bindings:
            slot, = [slot for slot in action.slots if slot.identifier == identifier]
            data = obj.animation_data
            data.action = action
            data.action_slot = slot
        if root.get('asset_assistant_import_source') in ('GLB', 'GLTF'):
            from .gltf_import_stash import has_unchanged_import_stash
            if not all(has_unchanged_import_stash(obj) for obj, _ in bindings):
                raise RuntimeError('Imported glTF NLA provenance changed during activation.')
        _set_clip_frame(scene, action)
    except Exception:
        for data, prior_action, prior_slot, prior_settings in previous:
            data.action = prior_action
            if prior_action is not None and prior_slot is not None:
                data.action_slot = prior_slot
            for key, value in prior_settings.items():
                setattr(data, key, value)
        scene.frame_start, scene.frame_end = frame[:2]
        try:
            scene.frame_set(frame[2], subframe=frame[3])
        finally:
            for owner, mode, location, scale, quaternion, euler, axis_angle in channels:
                owner.rotation_mode = mode
                owner.location = location
                owner.scale = scale
                owner.rotation_quaternion = quaternion
                owner.rotation_euler = euler
                owner.rotation_axis_angle = axis_angle
        raise
    return rig


def _is_active_action(root, action):
    try:
        rig = _rig(root)
        bindings = _two_owner_import_bindings(root, action)
        if bindings is not None:
            return all(o.animation_data.action == action and o.animation_data.action_slot is not None
                       and o.animation_data.action_slot.identifier == identifier for o, identifier in bindings)
    except (ValueError, RuntimeError, AttributeError):
        return False
    return rig.animation_data is not None and rig.animation_data.action == action


def _is_playing_action(root, action, context):
    screen = getattr(context, 'screen', None)
    return bool(screen and getattr(screen, 'is_animation_playing', False) and _is_active_action(root, action))


def _stop_playback(context):
    screen = getattr(context, 'screen', None)
    if screen and getattr(screen, 'is_animation_playing', False):
        bpy.ops.screen.animation_cancel(restore_frame=False)


def _prepare_action_edit(root, action, context):
    asset_recipe_identity(root)
    _two_owner_import_bindings(root, action)  # validate before stopping existing playback
    _stop_playback(context)
    rig = _activate_action(root, action, context.scene)
    if context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.object.select_all(action='DESELECT')
    rig.select_set(True)
    context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='POSE')
    try:
        from . import animation_artist_ui
        animation_artist_ui.configure_animation_workspace(context)
    except (ImportError, AttributeError):
        pass
    return rig


def _remove_action(root, action, animation_id=''):
    if root is None or action is None:
        raise ValueError('Choose a valid asset and animation clip first.')
    asset_recipe_identity(root)
    if _two_owner_import_bindings(root, action) is not None:
        raise ValueError('Two-owner imported Actions are preserved; manage or delete them manually in Blender.')
    if has_animation_record(action):
        record = animation_record(action)
        if animation_id and record.animation_id != animation_id:
            raise ValueError('Animation identity changed; refresh the clip library before deleting it.')
        removed = remove_animation(root, record.animation_id)
        return 'Deleted animation from Blender: ' + removed.display_name
    if not action.get('asset_assistant_generated') or action not in exportable_actions(root):
        raise ValueError('Only managed or Asset Assistant-owned animations can be deleted here.')
    rigs = asset_rigs(root)
    if len(rigs) == 1 and rigs[0].animation_data is not None and rigs[0].animation_data.action == action:
        rigs[0].animation_data.action = None
    name = action.name
    bpy.data.actions.remove(action)
    return 'Deleted animation from Blender: ' + name


def _duplicate_action(root, action, scene):
    if root is None or action is None:
        raise ValueError('Choose a valid asset and animation clip first.')
    asset_recipe_identity(root)
    if _two_owner_import_bindings(root, action) is not None:
        raise ValueError('Two-owner imported Action duplication requires manual Blender editing.')
    source_record = animation_record(action) if has_animation_record(action) else None
    looping = animation_loop_intent(action)
    duplicate = action.copy()
    duplicate.name = action.name + ' Copy'
    for key in tuple(duplicate.keys()):
        if str(key).startswith('asset_assistant_'):
            del duplicate[key]
    register_animation_action(
        root,
        duplicate,
        source=AnimationSource.ARTIST,
        display_name=duplicate.name,
        export_name=duplicate.name,
        fps=(source_record.fps if source_record is not None
             else scene.render.fps / max(scene.render.fps_base, 0.0001)),
        looping=looping if looping is not None else False,
        root_motion=source_record.root_motion if source_record is not None else RootMotionIntent.NONE,
        source_reference=source_record.source_reference if source_record is not None else None,
    )
    # The portable record uses a boolean default, but a legacy source may
    # have no authoritative loop intent. Keep that distinction in this copy.
    if looping is None:
        duplicate[_LOOP_INTENT_UNKNOWN_KEY] = True
    duplicate.use_fake_user = True
    _activate_action(root, duplicate, scene)
    return duplicate


class ASSET_ASSISTANT_OT_rename_animation_clip(bpy.types.Operator):
    bl_idname = 'asset_assistant.rename_animation_clip'
    bl_label = 'Rename Animation Clip'
    bl_description = 'Change the animation name used when this generated clip is exported'
    bl_options = {'REGISTER', 'UNDO'}
    clip_name: StringProperty(options={'HIDDEN'})
    export_name: StringProperty(name='Export Name')

    def invoke(self, context, event):
        root = _character(context)
        action = generated_action(root, self.clip_name) if root else None
        if action is None:
            self.report({'ERROR'}, 'Generate this clip before renaming it.')
            return {'CANCELLED'}
        self.export_name = clip_export_name(action)
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        try:
            action = set_clip_export_name(_character(context), self.clip_name, self.export_name)
        except ValueError as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        context.scene.humanoid_settings.validation_results.clear()
        self.report({'INFO'}, self.clip_name + ' will export as ' + clip_export_name(action) + '.')
        return {'FINISHED'}


class ASSET_ASSISTANT_OT_preview_animation_clip(bpy.types.Operator):
    bl_idname = 'asset_assistant.preview_animation_clip'
    bl_label = 'Play / Pause Clip'
    bl_description = 'Play this animation on the current rig, or pause it when it is already playing'
    action_name: StringProperty(options={'HIDDEN'})

    def execute(self, context):
        root = _character(context)
        action = bpy.data.actions.get(self.action_name)
        if root is None or action is None:
            self.report({'ERROR'}, 'The asset or animation Action no longer exists.')
            return {'CANCELLED'}
        if _is_playing_action(root, action, context):
            _stop_playback(context)
            return {'FINISHED'}
        try:
            _two_owner_import_bindings(root, action)  # refuse before changing playback state
            _stop_playback(context)
            _activate_action(root, action, context.scene)
            bpy.ops.screen.animation_play()
        except (ValueError, RuntimeError, AttributeError, TypeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class ASSET_ASSISTANT_OT_edit_animation_clip(bpy.types.Operator):
    bl_idname = 'asset_assistant.edit_animation_clip'
    bl_label = 'Edit Animation'
    bl_description = 'Activate this clip, select its rig, enter Pose Mode, and show bone keyframes in Blender Action Editor when a Timeline is visible'
    action_name: StringProperty(options={'HIDDEN'})

    def execute(self, context):
        root = _character(context)
        action = bpy.data.actions.get(self.action_name)
        if root is None or action is None:
            self.report({'ERROR'}, 'The asset or animation Action no longer exists.')
            return {'CANCELLED'}
        try:
            _prepare_action_edit(root, action, context)
        except (ValueError, RuntimeError, AttributeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


class ASSET_ASSISTANT_OT_duplicate_animation_clip(bpy.types.Operator):
    bl_idname = 'asset_assistant.duplicate_animation_clip'
    bl_label = 'Duplicate Animation'
    bl_description = 'Create an independent copy of this Action and its keyframes so edits do not overwrite the original'
    bl_options = {'REGISTER', 'UNDO'}
    action_name: StringProperty(options={'HIDDEN'})

    def execute(self, context):
        root = _character(context)
        action = bpy.data.actions.get(self.action_name)
        try:
            duplicate = _duplicate_action(root, action, context.scene)
            _prepare_action_edit(root, duplicate, context)
        except (ValueError, RuntimeError, AttributeError, TypeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        context.scene.humanoid_settings.validation_results.clear()
        self.report({'INFO'}, 'Duplicated ' + _clip_label(action) + ' as ' + duplicate.name + '.')
        return {'FINISHED'}


class ASSET_ASSISTANT_OT_toggle_animation_autokey(bpy.types.Operator):
    bl_idname = 'asset_assistant.toggle_animation_autokey'
    bl_label = 'Toggle Auto Key'
    bl_description = 'Toggle Blender Auto Key so pose changes are automatically keyed at the current frame'

    def execute(self, context):
        context.scene.tool_settings.use_keyframe_insert_auto = not context.scene.tool_settings.use_keyframe_insert_auto
        return {'FINISHED'}


class ASSET_ASSISTANT_OT_new_animation_clip(bpy.types.Operator):
    bl_idname = 'asset_assistant.new_animation_clip'
    bl_label = 'Create Animation'
    bl_description = 'Start with an empty Action or a supported procedural motion preset, then open it for editing'
    bl_options = {'REGISTER', 'UNDO'}
    template: EnumProperty(name='Start From', items=[
        ('EMPTY', 'Empty', 'Start from scratch'),
        ('IDLE', 'Idle', 'Generate provider idle'),
        ('WALK', 'Walk', 'Generate provider locomotion'),
        ('RUN', 'Run', 'Generate provider run'),
        ('FLY', 'Fly', 'Generate provider flight'),
    ], default='EMPTY')
    name: StringProperty(name='Name', default='New Animation')

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        root = _character(context)
        if root is None:
            return {'CANCELLED'}
        try:
            if _two_owner_import_bindings(root) is not None:
                raise ValueError('Creating additional clips on two-owner imported assets requires manual Blender editing.')
            if self.template == 'IDLE':
                action, _ = add_idle(root, context.scene)
            elif self.template == 'WALK':
                action, _ = add_locomotion(root, context.scene)
            elif self.template == 'RUN':
                action, _ = add_run(root, context.scene)
            elif self.template == 'FLY':
                action, _ = add_flight(root, context.scene)
            else:
                name = self.name.strip()
                if not name:
                    raise ValueError('Animation name cannot be empty.')
                asset_recipe_identity(root)
                action = bpy.data.actions.new(name)
                _activate_action(root, action, context.scene)
                register_animation_action(
                    root,
                    action,
                    source=AnimationSource.ARTIST,
                    display_name=action.name,
                    export_name=action.name,
                    fps=context.scene.render.fps / max(context.scene.render.fps_base, 0.0001),
                )
            _prepare_action_edit(root, action, context)
        except (ValueError, RuntimeError, AttributeError, TypeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        context.scene.humanoid_settings.validation_results.clear()
        self.report({'INFO'}, 'Created ' + _clip_label(action) + ' and opened it for editing.')
        return {'FINISHED'}


class ASSET_ASSISTANT_OT_remove_animation_clip(bpy.types.Operator):
    bl_idname = 'asset_assistant.remove_animation_clip'
    bl_label = 'Delete Animation Clip'
    bl_description = 'Permanently delete this Action from the current Blender file; the original imported source file is not changed'
    bl_options = {'REGISTER', 'UNDO'}
    action_name: StringProperty(options={'HIDDEN'})
    animation_id: StringProperty(options={'HIDDEN'})

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event) if bpy.data.actions.get(self.action_name) else {'CANCELLED'}

    def execute(self, context):
        try:
            message = _remove_action(_character(context), bpy.data.actions.get(self.action_name), self.animation_id)
        except (ValueError, RuntimeError, AttributeError) as error:
            self.report({'ERROR'}, str(error))
            return {'CANCELLED'}
        context.scene.humanoid_settings.validation_results.clear()
        self.report({'INFO'}, message)
        return {'FINISHED'}


class ASSET_ASSISTANT_PT_animation_names(bpy.types.Panel):
    bl_label = 'Clip Library'
    bl_idname = 'ASSET_ASSISTANT_PT_animation_names'
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Animations'
    bl_parent_id = 'HUMANOID_PT_animations'

    @classmethod
    def poll(cls, context):
        root = _character(context) if context.scene else None
        return root is not None and len(asset_rigs(root)) == 1

    def draw(self, context):
        layout = self.layout
        root = _character(context)
        actions = sorted(exportable_actions(root), key=lambda action: _clip_label(action).lower())
        intro = layout.box()
        intro.label(text='Animation Clips', icon='ACTION')
        intro.label(text='Create from Empty or a supported motion preset.')
        row = intro.row(align=True)
        row.operator('asset_assistant.new_animation_clip', text='Create Animation', icon='ADD')
        row.operator('asset_assistant.toggle_animation_autokey', text='Auto Key: On' if context.scene.tool_settings.use_keyframe_insert_auto else 'Auto Key: Off', icon='REC')
        try:
            provider = provider_for(root)
            supported = []
            if getattr(provider, 'supports_idle', False): supported.append('Idle')
            if getattr(provider, 'supports_locomotion', False): supported.append(getattr(provider, 'locomotion_label', 'Walk'))
            if getattr(provider, 'supports_run', False): supported.append('Run')
            if getattr(provider, 'supports_flight', False): supported.append('Fly')
            if supported:
                intro.label(text='Generated presets: ' + ', '.join(supported))
        except (ValueError, TypeError, AttributeError):
            intro.label(text='Imported rigs: Empty is available; presets require a mapped provider rig.', icon='INFO')

        for action in actions:
            box = layout.box()
            title = box.row(align=True)
            title.label(text=_clip_label(action), icon='ACTION')
            title.label(text=_clip_source(action))
            box.label(text='Export Name: ' + clip_export_name(action))
            controls = box.row(align=True)
            playing = _is_playing_action(root, action, context)
            play = controls.operator('asset_assistant.preview_animation_clip', text='Pause' if playing else 'Play', icon='PAUSE' if playing else 'PLAY')
            play.action_name = action.name
            edit = controls.operator('asset_assistant.edit_animation_clip', text='Edit', icon='POSE_HLT')
            edit.action_name = action.name
            duplicate = controls.operator('asset_assistant.duplicate_animation_clip', text='Duplicate', icon='DUPLICATE')
            duplicate.action_name = action.name
            remove = controls.operator('asset_assistant.remove_animation_clip', text='Delete', icon='TRASH')
            remove.action_name = action.name
            if has_animation_record(action):
                try:
                    remove.animation_id = animation_record(action).animation_id
                except ValueError:
                    remove.animation_id = ''

        try:
            from . import animation_artist_ui
            animation_artist_ui.draw_edit_helpers(layout, context, root)
        except (ImportError, AttributeError):
            pass
        layout.label(text='Delete removes the Action from this Blender file. The original import is unchanged.')


_CLASSES = (
    ASSET_ASSISTANT_OT_rename_animation_clip,
    ASSET_ASSISTANT_OT_preview_animation_clip,
    ASSET_ASSISTANT_OT_edit_animation_clip,
    ASSET_ASSISTANT_OT_duplicate_animation_clip,
    ASSET_ASSISTANT_OT_toggle_animation_autokey,
    ASSET_ASSISTANT_OT_new_animation_clip,
    ASSET_ASSISTANT_OT_remove_animation_clip,
    ASSET_ASSISTANT_PT_animation_names,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
