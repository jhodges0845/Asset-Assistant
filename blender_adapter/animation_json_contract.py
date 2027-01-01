# SPDX-License-Identifier: GPL-3.0-or-later
"""Self-document the portable LLM animation contract exported by Asset Assistant."""

_REPOSITORY = "https://github.com/jhodges0845/Asset-Assistant"
_DOC_PATH = "docs/animation-llm-json.md"
_CONTEXT_SCHEMA = "asset_assistant.animation_context.v1"
_ANIMATION_SCHEMA = "asset_assistant.animation.v1"


def _version_text(version):
    return ".".join(str(part) for part in version)


def enhance_context_payload(payload, addon_version=(0, 9, 0)):
    """Add enough contract guidance for a context-free LLM to author valid motion."""
    rig = payload.get("rig") or {}
    bones = rig.get("bones") or []
    allowed_bones = [str(bone.get("name")) for bone in bones if bone.get("name")]
    signature = str(rig.get("signature") or "")
    scene = payload.get("scene") or {}
    fps = float(scene.get("fps") or 24.0)
    example_bone = allowed_bones[0] if allowed_bones else "REPLACE_WITH_EXPORTED_BONE_NAME"
    asset = payload.get("asset") or {}
    provider = asset.get("type")
    # The generated stock Human, Quadruped and Avian recipes all extend their
    # foot/head anatomy toward +Y. Their authored side labels differ. An
    # imported or unidentified rig has no guaranteed character heading.
    stock = asset.get("source") == "GENERATED" and provider in ("human", "quadruped", "avian")
    forward_axis = "+Y" if stock else "UNKNOWN"
    right_axis = ("-X" if provider == "human" else "+X") if stock else "UNKNOWN"
    axis_context = (
        "Generated asset-local axes before object/root transforms; use the exported rest matrices and named bone sides."
        if stock else
        "Imported or unidentified rig: character heading and side axes are not inferred. Use artist direction and the exported rest/reference data."
    )
    forward_lean = (
        "Tilt the torso/hips toward asset-local +Y using the exported rest matrices/reference poses; do not merely translate the character."
        if stock else
        "Determine the character heading from the artist direction and exported rest/reference data; do not assume a forward axis or merely translate the character."
    )

    payload["asset_assistant"] = {
        "product": "Asset Assistant",
        "addon_version": _version_text(addon_version),
        "repository": _REPOSITORY,
        "documentation": _REPOSITORY + "/blob/main/" + _DOC_PATH,
        "context_schema": _CONTEXT_SCHEMA,
        "return_schema": _ANIMATION_SCHEMA,
    }

    payload["coordinate_conventions"] = {
        "world_up_axis": "+Z",
        "character_forward_axis": forward_axis,
        "character_right_axis": right_axis,
        "character_axis_scope": axis_context,
        "pose_transform_space": "Blender pose-bone local transforms relative to each exported rest pose",
        "location_units": "Blender units using scene.scale_length from this file",
        "euler_units": "radians",
        "quaternion_order": ["w", "x", "y", "z"],
        "axis_angle_order": ["angle_radians", "x", "y", "z"],
        "important": axis_context + " Do not infer forward/backward from the screen, camera, or a bone's raw local axes.",
    }

    if payload.get("authoring_supported") is False:
        payload["asset_assistant"]["return_schema"] = None
        payload["authoring_contract"] = {
            "goal": "Provide read-only rig and reference information for manual Blender editing.",
            "output": "Advisory text only; do not return an importable animation JSON.",
            "rules": [str(payload.get("authoring_restriction") or "Animation authoring is not supported."),
                      "The rig reference samples do not describe all owner-object animation channels.",
                      "Preserve both original Actions and owner slots."],
        }
        instructions = payload.setdefault("instructions", {})
        instructions["return_schema"] = None
        instructions["read_first"] = "Read-only context; no executable return schema is available for this asset."
        payload.pop("return_schema_example", None)
        return payload

    payload["authoring_contract"] = {
        "goal": "Author a polished NEW animation for exactly this exported rig.",
        "output": "Return one JSON object only, using schema asset_assistant.animation.v1.",
        "allowed_bones": allowed_bones,
        "rig_signature": signature,
        "rules": [
            "Do not rename, add, remove, or invent bones.",
            "Do not change the rig hierarchy or rest pose.",
            "Use only finite numeric transforms and exported bone names.",
            "Prefer sparse meaningful keyed poses; Asset Assistant/Blender interpolates between them.",
            "Create a new clip; do not assume the reference clip will be overwritten.",
            "Default to in-place locomotion unless the user's request explicitly asks for root motion.",
            "For looping motions, make the beginning and end compatible and set clip.looping=true.",
            "Use the reference_animation as motion/style guidance when present, not as permission to rename bones.",
        ],
        "movement_semantics": {
            "forward": "toward asset-local +Y" if stock else "use the artist-specified heading",
            "backward": "toward asset-local -Y" if stock else "opposite the artist-specified heading",
            "up": "world +Z; use rest transforms for bone-local channels",
            "right": "toward asset-local " + right_axis + " (authored bone-side labels)" if stock else "use the artist-specified side and named bones",
            "forward_lean": forward_lean,
            "in_place_locomotion": "limbs and body animate while net character/root travel remains near the source position",
        },
        "recommended_user_prompt": "Using this Asset Assistant animation context, create a polished animation matching my artistic description. Return only an importable Asset Assistant animation JSON using the exact exported rig and return schema.",
    }

    payload["return_schema_example"] = {
        "schema": _ANIMATION_SCHEMA,
        "target": {"rig_signature": signature, **({"recipe_identity": rig["recipe_identity"]} if "recipe_identity" in rig else {})},
        "clip": {
            "name": "Polished Animation",
            "fps": fps,
            "looping": False,
        },
        "keyframes": [
            {
                "frame": 1.0,
                "bones": {
                    example_bone: {
                        "rotation_quaternion": [1.0, 0.0, 0.0, 0.0]
                    }
                },
            }
        ],
        "notes": "Describe artistic intent and important choices here.",
    }

    instructions = payload.setdefault("instructions", {})
    instructions["return_schema"] = _ANIMATION_SCHEMA
    instructions["read_first"] = (
        "Before authoring motion, read coordinate_conventions, authoring_contract, rig.bones, "
        "and reference_animation. Return JSON only; do not wrap it in Markdown."
    )
    instructions["root_motion_default"] = "IN_PLACE"
    instructions["looping_default"] = False
    return payload


def install(animation_json_ui, addon_version=(0, 9, 0)):
    """Decorate animation_json_ui.build_context_payload without coupling core JSON code to version metadata."""
    original = animation_json_ui.build_context_payload
    if getattr(original, "_asset_assistant_self_documenting", False):
        return

    def build_self_documenting_context(root, rig, scene):
        return enhance_context_payload(original(root, rig, scene), addon_version=addon_version)

    build_self_documenting_context._asset_assistant_self_documenting = True
    animation_json_ui.build_context_payload = build_self_documenting_context


__all__ = ["enhance_context_payload", "install"]
