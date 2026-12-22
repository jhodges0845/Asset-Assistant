# Workflow and asset readiness

The Asset Assistant sidebar has four workspaces. Generation, rigging, animation
and validation are explicit actions on the current asset.

| Workspace | Current behavior |
| --- | --- |
| Create | Generate Human, Quadruped, Avian or Box; inspect or Modify an asset. |
| Animate | Add a rig through Rig & Pose, then generate/select supported clips. |
| Components | Add, adopt and manage attached components. |
| Export | Prepare, validate for the selected destination, then export. |

For a Human, follow [Human workflow and code map](human-workflow.md).

Check **Current Asset** before making changes. Generation sets the target
automatically. Use the **Asset** field to switch to a different generated root.
Changing inputs in Generate affects the next generation. Rigging and animation
use the selected asset's saved parameters.

Rigging preserves mesh objects and existing edits where the automatic workflow remains valid. Automatic rigging refuses to overwrite an existing rig, conflicting bone groups, missing/renamed generated parts, or incompatible edited per-part transforms. Moving the common generated parent is supported.

## What an asset needs

A static prop does not need bones or animation. A poseable deforming asset needs a skeleton and skin weights. An animated asset also needs animation clips. All need suitable geometry, scale, appearance, and a tested export for the intended destination. No single checklist guarantees quality across every engine.

A material defines surface appearance. Image textures supply details such as color or roughness; UV maps place those images on the surface. A simple flat-color material can be sufficient for a stylized model, so image textures are optional. Blender procedural materials may need baking for portable export.

Add Missing Materials creates conservative Principled materials only for missing assignments. Existing artist materials are preserved. Providers with generated material intent may supply their own editable base material/texture foundation. Cura STL does not require materials, UVs, rigs or animation.

## Validation options and scope

Choose Static Asset, Rigged Asset, or Animated Asset. Enable Image Textures Expected only when the intended appearance requires image maps.

- Geometry checks mesh presence, finite coordinates, nonzero face area, and important target-specific topology requirements. It does not detect every self-intersection, shading problem, or artistic topology issue.
- Rigging checks armature/bone presence, enabled armature modifiers, and deform-weight coverage. It does not certify anatomy or final deformation quality.
- Animation checks changing unmuted curves, missing targets, non-finite values, Rest Position and zero action influence. It does not certify final motion quality, arbitrary constraint/NLA combinations, or destination playback.
- Materials checks required assignments and portable shader limitations.
- Textures checks image references and missing/external data where applicable.
- UVs checks active finite UV data when textures require it; it does not judge overlap, seams, or texel density.
- Transforms flags target-relevant transform conditions for review.

Validation results in Export are explicit snapshots. Redrawing the UI consumes the latest snapshot rather than repeatedly running expensive inspection. Export execution always performs a fresh safety preflight, so a stale green snapshot cannot authorize an invalid current scene.

## Provider behavior

Human and Quadruped support Idle, Walk and Run. Avian supports Idle, Walk
and Flight. Box skips rigging and animation. See [clip selection](animation.md)
for how to switch actions without losing edits.

Human now uses the provider key `human`. Pre-alpha files using the retired Human identifiers must be regenerated; no Human identity migration is supplied.

[Export workflow](https://github.com/jhodges0845/Asset-Assistant/blob/main/docs/targets.md) explains formats and destination preparation. [Roadmap](https://github.com/jhodges0845/Asset-Assistant/blob/main/docs/roadmap.md) is the source of truth for active milestone work.
