# SPDX-License-Identifier: GPL-3.0-or-later
"""Separate session opt-in for exact prepared Avian scenes; stock untouched."""
import bpy
from bpy.app.handlers import persistent
from bpy_extras.io_utils import ExportHelper, ImportHelper
from bpy.props import StringProperty
from . import precision_avian_grid_host as host
from .ui import _character


def _avian_context(context):
    root=_character(context) if context.scene is not None else None
    return bool(context.mode=="OBJECT" and root is not None and root.get("object_type")=="avian" and context.scene.humanoid_settings.output_target=="GODOT")


class HUMANOID_OT_enable_avian_prepared_scene(bpy.types.Operator,ImportHelper):
    bl_idname="humanoid.enable_avian_prepared_scene"
    bl_label="Enable Prepared Avian Scene for Session"
    bl_description="Select the exact official local Godot 4.8 Windows executable. No engine launches until an explicit prepared export"
    filename_ext=".exe"
    filter_glob:StringProperty(default="*.exe",options={"HIDDEN"})

    @classmethod
    def poll(cls,context):
        return _avian_context(context) and host.can_enable()

    def execute(self,context):
        if not self.poll(context):
            self.report({"ERROR"},"Prepared Avian requires supported Windows Blender and an explicit session enable")
            return {"CANCELLED"}
        try:
            # Do not resolve or expand a candidate path from UI/scene input;
            # the installed verifier binds exact local physical bytes.
            host.enable_session(self.filepath)
        except (ValueError,TypeError,RuntimeError,OSError) as exc:
            self.report({"ERROR"},str(exc));return {"CANCELLED"}
        self.report({"INFO"},"Prepared Avian enabled for this session; no engine started")
        return {"FINISHED"}


class HUMANOID_OT_disable_avian_prepared_scene(bpy.types.Operator):
    bl_idname="humanoid.disable_avian_prepared_scene"
    bl_label="Disable Prepared Avian Scene"
    bl_description="Clear this session's optional precision companion; ordinary exports are unchanged"

    @classmethod
    def poll(cls,context):
        return host.available()

    def execute(self,context):
        if not self.poll(context):
            return {"CANCELLED"}
        host.disable_session()
        return {"FINISHED"}


class HUMANOID_OT_generate_revised_avian_walk(bpy.types.Operator):
    bl_idname="humanoid.generate_revised_avian_walk"
    bl_label="Generate Revised Avian Walk (Experimental)"
    bl_description="Create the revised Walk only on the exact default Avian preset with no existing Walk. Existing actions remain untouched."
    bl_options={"REGISTER","UNDO"}

    @classmethod
    def poll(cls,context):
        if not _avian_context(context) or not host.revised_default_available():
            return False
        from .animation import can_generate_revised_avian_walk
        settings=context.scene.humanoid_settings
        return can_generate_revised_avian_walk(_character(context),settings.walk_duration,settings.walk_strength)

    def execute(self,context):
        if not self.poll(context):
            self.report({"ERROR"},"Revised Walk requires the enabled exact default preset and a fresh Walk")
            return {"CANCELLED"}
        from .animation import add_locomotion
        from .core import AVIAN_WALK_V2
        settings=context.scene.humanoid_settings
        try:
            _,end=add_locomotion(_character(context),context.scene,settings.walk_duration,settings.walk_strength,
                                 avian_walk_revision=AVIAN_WALK_V2)
        except (ValueError,TypeError,RuntimeError,OSError) as exc:
            self.report({"ERROR"},str(exc));return {"CANCELLED"}
        if settings.idle_set_range:
            context.scene.frame_end=end
            context.scene.use_preview_range=False
        context.scene.frame_set(context.scene.frame_start)
        settings.validation_results.clear()
        self.report({"INFO"},"Revised default Avian Walk created. Ordinary Walk generation is unchanged.")
        return {"FINISHED"}


class HUMANOID_OT_export_avian_prepared_scene(bpy.types.Operator,ExportHelper):
    bl_idname="humanoid.export_avian_prepared_scene"
    bl_label="Export Prepared Avian Scene (Experimental)"
    bl_description="Explicit verified current generated Avian scene, independent of ordinary GLB. Existing files are never replaced."
    filename_ext=".scn"
    filter_glob:StringProperty(default="*.scn",options={"HIDDEN"})

    @classmethod
    def poll(cls,context):
        return _avian_context(context) and host.available()

    def execute(self,context):
        if not self.poll(context):
            self.report({"ERROR"},"Prepared Avian precision companion is unavailable")
            return {"CANCELLED"}
        try:
            result=host.export_prepared_avian(_character(context),context,bpy.path.abspath(self.filepath))
        except (ValueError,TypeError,RuntimeError,OSError) as exc:
            self.report({"ERROR"},str(exc));return {"CANCELLED"}
        self.report({"INFO"},"Saved prepared Godot scene: "+result.name)
        return {"FINISHED"}


def draw(layout,context):
    if not _avian_context(context):return
    box=layout.box();box.label(text="PREPARED AVIAN SCENE (EXPERIMENTAL)")
    box.label(text="Stock Godot 30 FPS import did not meet precision checks.")
    box.label(text="Exact original or optional lean preset: Walk, Idle, Flight.")
    box.label(text="Windows Blender 5.2.1 / Godot 4.8 standard only.")
    if host.available():
        if HUMANOID_OT_generate_revised_avian_walk.poll(context):
            box.operator(HUMANOID_OT_generate_revised_avian_walk.bl_idname)
        box.operator(HUMANOID_OT_export_avian_prepared_scene.bl_idname,text="Export Prepared Scene (.scn)",icon="EXPORT")
        box.operator(HUMANOID_OT_disable_avian_prepared_scene.bl_idname)
    else:
        row=box.row();row.enabled=host.can_enable()
        row.operator(HUMANOID_OT_enable_avian_prepared_scene.bl_idname,text="Select Godot and Enable for Session",icon="FILE_FOLDER")
        box.label(text="No runtime is enabled; ordinary export is unchanged.")


@persistent
def _clear_on_load(_dummy):
    host.disable_session()


_CLASSES=(HUMANOID_OT_enable_avian_prepared_scene,HUMANOID_OT_disable_avian_prepared_scene,HUMANOID_OT_generate_revised_avian_walk,HUMANOID_OT_export_avian_prepared_scene)


def register():
    # Never activate on register or load. Registration also clears stale state.
    host.disable_session()
    registered=[]
    try:
        for cls in _CLASSES:
            bpy.utils.register_class(cls)
            registered.append(cls)
        if _clear_on_load not in bpy.app.handlers.load_pre:
            bpy.app.handlers.load_pre.append(_clear_on_load)
    except BaseException:
        for cls in reversed(registered):
            bpy.utils.unregister_class(cls)
        raise


def unregister():
    host.disable_session()
    if _clear_on_load in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_clear_on_load)
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)