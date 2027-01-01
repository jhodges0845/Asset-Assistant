# Your first asset

Start in Blender 5.2.1 with the installed add-on. See [installation](../README.md#get-started). Use a disposable scene or a copy of your working file; pre-alpha functionality is still being qualified.

## 1. Generate or import

In Object Mode, press **N** in the 3D Viewport and open **Asset Assistant**.

- **Create > Generate:** choose Human, Quadruped, Avian or Box, adjust the dimensions, and click **Generate** followed by the model name. **Advanced Options** exposes additional controls. If the button says **Replace Current with**, it will replace the selected managed asset after a successful build. Save your work or use a clean scene first.
- **Import Asset File:** select a supported `.blend`, `.glb`, `.gltf` or `.fbx`, review the inspection, choose a specific asset if asked, then **Import This Asset**. For scene work already selected, use **Inspect Selected**. Imported geometry remains artist-owned; unsupported operations can be blocked.
- To resume an editable Asset Assistant checkpoint, use Blender **File > Open**. Opening a complete `.blend` replaces your current Blender session; save any unsaved work first.

Check **Current Asset** and the **Asset** field before working. Changing Generate inputs does not automatically update existing geometry. Use Modify for intentional changes.

## 2. Modify and add components

In **Create > Modify**, select the asset, choose **Load Current Values**, adjust the available parameters, then **Preview Manual Changes** and **Apply Manual Changes** if the change is suitable. Where a visual preview is offered, examine it before applying.

For optional LLM-assisted editing, **Export Model Context JSON**, **Import Model Change JSON**, **Preview Model Changes**, then **Apply Model Changes** or **Cancel Visual Preview**. Importing or previewing is not applying. Do not share sensitive model information with an external service without permission. See [Model JSON](model-json-roundtrip.md).

**Components** provides Hair, Shirt, Ring / Bracelet and Self-Rigged Accessory where supported, plus **Adopt Selected Mesh**. Adoption explicitly transfers management of the component geometry; removing it later may delete the adopted object. Existing artist materials remain artist-owned. Inspect and back up the mesh before adoption.

You can also model, sculpt, edit weights, rig, materials and Actions directly in Blender. Asset Assistant rechecks ownership and may refuse operations it cannot safely preserve. Never replace or regenerate an artist-edited asset merely to clear a warning. See the [artist-control contract](artist-control-contract.md).

<a id="what-an-asset-needs"></a>
<a id="provider-behavior"></a>

## 3. Rig and animate (characters only)

In **Animate > Rig & Pose**, select **Add Basic Rig**. The rig uses the current asset's saved dimensions. Existing rigs, incompatible transforms, missing parts or conflicting weights may block automatic rigging.

| Model | Clips |
| --- | --- |
| Human | Idle, Walk, Run |
| Quadruped | Idle, Walk, Run |
| Avian | Idle, Walk, Flight |
| Box | No rig or animation |

Choose a **Clip** and **Generate** it. Use **Select** to reactivate an existing clip without overwriting its keys. **Motion Pose** and **Play / Pause** help inspect pose and motion. Check foot contact, joint bending, loop transitions and silhouette; generated clips are typically in-place motion, not a complete game controller.

See [animation](animation.md), [animation JSON](animation-llm-json.md) and [editable asset and component workflows](editable-asset-workflow.md) for working with your own Actions and components.

## 4. Static props and LODs

For a static rock, choose Box, adjust dimensions and increase **Rock Shape** in Advanced Options. Skip rigging and animation. In **Export**, select the static asset (or appropriate static meshes), then **Preview Static LODs**. Choose decreasing triangle ratios, inspect the copies and surface deviation, and **Apply** or **Discard Preview**. A minimal cube may correctly refuse a reduced triangle budget.

When accepted, export the separate levels with **Export Static LOD Bundle** to a new directory. The source is preserved; the bundle is not a complete engine-side switching setup. Implement and visibly check level switching in the destination. See [LOD workflow](lod-workflow.md). Skinned LOD is a separate experimental path, not part of the static workflow.

<a id="validation-options-and-scope"></a>

## 5. Validate, save and reopen

Open **Export**, select the asset and **Export To**, then select **Validate For** (Static Asset, Rigged Asset or Animated Asset) as appropriate. Enable **Image Textures Expected** only if the intended appearance requires image files. Materials can be sufficient without textures.

For game targets, use **Add Missing Materials** if necessary; it fills missing assignments, not existing artist materials. Complex Blender shaders may require baking. Select **Run Validation** and resolve actionable warnings and errors.

Use **Validate + Save Checkpoint** to save an editable `.blend` copy of the complete working state. Reopen that checkpoint with **File > Open** and verify the asset, shape, components, rig, materials and clips are intact before continuing. A destination export is not a substitute for this editable file.

Validation checks geometry, rigging, animation, materials, textures, UVs and transforms as applicable. It does not establish artistic quality, detect every geometry issue or prove destination playback. After edits, rerun validation; export always performs a fresh safety preflight.

## 6. Export to Godot

Select **Godot** and **GLB (.glb)** under **File Format**, run validation, then **Export Asset** to a new filename. Alternatively choose **Separate glTF (.gltf)** and use an empty folder; keep its binary and texture files together.

Copy the export into your Godot project using its ordinary asset workflow. Inspect scale, orientation, surfaces/materials, skinning, clip names, movement and loop ends in the destination. For a static LOD bundle, check that only the intended level is visible at each distance.

See [export instructions](targets.md) for target details, the separate print path, and experimental FBX options.

## Known limits

- Current Human, Quadruped and Avian visual/motion work is open; offered clips are not certified motion. Track [Human #412](https://github.com/jhodges0845/Asset-Assistant/issues/412), [Quadruped #413](https://github.com/jhodges0845/Asset-Assistant/issues/413) and [Avian #415](https://github.com/jhodges0845/Asset-Assistant/issues/415).
- Separate experimental quadruped previews are opt-in neutral/manual-rig paths with no generated clips, Modify or managed export. They do not replace ordinary Quadruped. Experimental prepared Avian scenes have exact supported profiles and runtime requirements; see [Blender reference](blender.md#experimental-prepared-avian-scenes-godot-48-on-windows).
- Static LOD implementation has prior automated evidence; the full live UI and visible switching acceptance remains open [#399](https://github.com/jhodges0845/Asset-Assistant/issues/399). Skinned LOD remains experimental.
- The imported asset workflow, JSON workflows and separate glTF path still require their individual manual acceptance checks. See [roadmap](roadmap.md).
- Human is the current provider key `human`. Retired Human provider identities cannot be migrated automatically; keep originals and regenerate only on a separate copy if appropriate. Older assets otherwise retain their existing geometry; updated defaults appear on newly generated models.
- Godot is the alpha game-engine focus; Unity/Unreal native certification is Beta scope. Cura STL/print review remains separate and pending. Successful export does not certify the destination.

[Alpha acceptance checklist](alpha-acceptance.md) · [Report an issue](https://github.com/jhodges0845/Asset-Assistant/issues/new?template=bug_report.yml)
