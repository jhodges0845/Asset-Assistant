# Human: create, rig and animate

**Human** is the single Human option in the plugin. It uses the mathematical
surface and supports rigging, animation, materials and semantic Modify.

## In Blender

1. In Create > Generate, choose Human and adjust height, weight and body type.
2. Generate the asset. If the button says Replace, it targets the current asset;
   preserve artist work before replacing it.
3. Select the generated Human and open Animate > Rig & Pose > Add Basic Rig.
4. Generate an animation clip, then preview it. An existing rig is preserved;
   Add Basic Rig is disabled once the asset already has a rig.
5. Use Components and Export as needed; refresh validation before export.

Rigging requires Object Mode and the generated asset in the active scene.
Animation requires its rig. Model capabilities come from the selected generated
asset, not from changing the Create dropdown.

## Reading the code

| Step | Owner | What it does |
| --- | --- | --- |
| Choose model | `blender_adapter/workspace_create_ui.py` | Shows provider labels, controls and workflow guidance. |
| Generate | `blender_adapter/ui.py` | Resolves the provider and creates the scene asset through the adapter. |
| Build Human | `object_core/providers/human.py` | Composes validated surface, body controls, rig, skinning and animation capabilities. |
| Build neutral surface | `object_core/geometry/surface_human_builder.py` | Calls the geometry generator, audits topology and retains authored limb indices. |
| Construct geometry | `object_core/geometry/surface_human.py` | Builds the mathematical surface; owns vertex ordering and arm/leg membership. |
| Resolve anatomy | `object_core/providers/human_anatomy.py` | Resolves validated Human controls, landmarks, chains and authored limb ownership. |
| Shape surface | `object_core/geometry/human_shaping.py` | Applies the recipe body-control mapping to the audited neutral mesh. |
| Construct rig | `object_core/rigging/surface_human.py` | Converts resolved chains and landmarks into portable bones. |
| Attach rig | `blender_adapter/workflow.py` | Reads saved asset parameters and attaches the provider skeleton/weights. |
| Calculate weights | `object_core/rigging/deforming.py` | Uses shared weighting with Human arm restrictions and attachment-local torso taper. |
| Animate | `blender_adapter/animation.py` and animation modules | Turns provider motion into editable Blender actions. |
| Modify | `object_core/providers/human_semantic.py` | Uses resolved landmarks and authored limb ownership; preview/apply stays explicit in the adapter. |

Within `providers/human.py`, read `_neutral_surface_anatomy_data`, `_human_anatomy`, `_human_mesh`,
`_human_skeleton`, `_surface_skin_weights`, then `HumanProvider`.
The caches share immutable core data keyed by recipe/version and normalized controls. Edited meshes recompute weights; arm
ownership follows topology so wrist movement cannot pull nearby hip vertices.
Human recipe 6 retains lower-body isolation and smooths neck, shoulder, elbow,
wrist, hip, knee and ankle weight transitions. Parameter-aware Walk/Run solve
contact against the canonical weighted leg surface. Saved weights require explicit rebuilding. The
broad shoulder profile uses a smooth displacement-gradient bound; previous
incompatible profile geometry is preserved and blocked from regeneration.

The geometry builder (`HumanSurfaceBuilder`) is an implementation detail, not a
registered asset provider. Standalone investigation scripts can call it directly.

## Identity and pre-alpha cleanup

The registered provider is `HumanProvider`, key `human`. The previous experimental
key and static study entry were removed without aliases or automatic migration.
Regenerate pre-alpha test assets with the current plugin when needed. The low-level
Humanoid blockout remains a separate test fixture, not an alternative Human UI path.

## Validation and limits

Core provider tests protect geometry, controls, cache identity and arm-weight
isolation. Blender tests protect asset lifecycle, rigging, animation and review
projection. The isolated ZIP test exercises the installed plugin workflow.
The surface, joint deformation and provisional UVs remain experimental; a passing
test suite is not anatomical or animation-quality approval.
See [integration evidence](https://github.com/jhodges0845/Asset-Assistant/blob/main/docs/visual-testing-integration.md) for the implementation
checkpoint and [standalone geometry guide](https://github.com/jhodges0845/Asset-Assistant/blob/main/docs/mathematical-human-plugin.md) for study controls.

## Fresh rig and clip library

`scripts/create_human_clip_library.py` creates a new default Human with the
current rig and editable Idle (4 s), Walk (1.2 s), and Run (0.72 s) Actions.
Run Blender in background mode with `--python scripts/create_human_clip_library.py
-- --output artifacts/human-library.blend`. The output must not already exist.
The saved scene opens on Walk with its one-cycle playback range; selecting
another clip uses the normal animation workflow. This helper creates a fresh
review asset and does not migrate or replace existing artist assets.

The three-cycle motion gallery remains separate from this single-character
editable library. Check saved playback in a fresh process with
`blender --background artifacts/human-library.blend --python
scripts/verify_human_clip_library.py`; this does not save changes to the file.
See `human-review-notes.md` for numerical and visual limits.


## Import a separate animation file

With one compatible rig selected, open Animate > Animation File and choose
**Inspect Animation File** (FBX or GLB). Inspection lists clips without adding
Actions to the library. Choose **Import** beside a clip, review its name and
source FPS, then confirm. Existing playback and NLA stay unchanged; play the
new clip from the Clip Library. **Discard File Preview** clears the inspection.
Inspect again to import another clip. Changing the target or file requires a new
inspection. Duplicate export names are rejected rather than replaced.

This transfers matching skeletons; it does not retarget. Differing rest poses,
constraints, root/object-motion channels and procedural animation are rejected.
Separate animation FBX files are useful when character geometry and clips are
exported independently; embedded GLB clips use the same inspection flow. Existing
Blender Action adoption remains a separate local workflow. Live UI/undo and
broader external-file acceptance are still pending.
