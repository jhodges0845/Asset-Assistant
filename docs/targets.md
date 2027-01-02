# Export files from Blender

**Godot-first alpha:** GLB and separate glTF are the primary game-engine paths.
Unity and Unreal FBX remain available but native certification of the current
candidate is deferred to Beta. Cura STL is a separate print workflow whose
manual slicing review remains pending. Historical results below are evidence
for their tested versions, not certification of a new candidate.

In the **Asset Assistant** sidebar, open **Export**. Select the asset and
destination, then use **Run Validation**. For Godot, **File Format** defaults to
**GLB (.glb)** for one portable file. Choose **Separate glTF (.gltf)** for editable
JSON with external binary and texture files; export to an empty folder and keep
the files together. The file picker suggests the selected suffix; an explicitly
typed supported suffix overrides that suggestion. The report shows the results of the
last explicit check. Export runs a fresh preflight before writing the file.

| Destination | Output | Included |
| --- | --- | --- |
| Godot | `.glb` by default; `.gltf` also allowed | Meshes, supported materials/textures, rig and generated animation library |
| Unity (experimental) | `.fbx` | Meshes, basic materials, saved image textures, rig and generated animation stacks |
| Unreal Engine (experimental) | main `.fbx` plus one `.fbx` sidecar per generated clip | Main skeletal model/material data plus destination-specific animation sidecars imported against the model skeleton |
| Cura | `.stl` | Evaluated current-pose printable geometry in millimetres; no rig, animation or materials |

## Blender steps

Follow [the first asset walkthrough](workflow.md) to create or import, modify,
rig/animate when appropriate, validate and save an editable checkpoint.

1. In **Export**, choose the asset, destination and format.
2. Use **Add Missing Materials** for game assets if needed, then **Run Validation**. Resolve actionable warnings and errors.
3. When **Export Asset** enables, choose a new filename in an existing directory.
4. Import using the destination application's normal UI and inspect the result. No special destination connector is required.

Changing target, provider settings, geometry, material, rig, animation, or print-scale controls invalidates the stored readiness snapshot through supported Asset Assistant UI paths. Low-level direct Blender edits can make the snapshot stale, which is why actual export always revalidates current scene state. Existing output files are preserved; use a new filename when iterating. Separate glTF requires an appropriate directory for its binary/texture sidecars. An exporter failure can leave partial files for review.

## What happened to the warnings?

- **Materials** is actionable for game targets until every used face has an exportable material assignment.
- **Blockout** is an informational design note, not a claim of production anatomy quality.
- **Export Review** and destination review are reminders that successful serialization is not destination certification.
- Actual errors and warnings block export. They are never automatically converted to PASS.
- Validation stores a snapshot only when explicit validation runs; redraw-time UI readiness consumes that snapshot instead of performing expensive full inspection repeatedly.

## Target-specific preparation

Godot currently requires the supported scene/unit behavior described by its profile. The exporter does not silently reinterpret artistic dimensions beyond the target adapter's explicit conversion rules. Check physical dimensions in destination when scale matters.

Game export accepts the supported Principled/image-texture subset and preserves source meshes, rigs, animation and scene state where practical. Procedural shader graphs and advanced target-specific PBR behavior may require manual preparation. Existing artist NLA tracks, drivers, constraints and manual poses remain preservation boundaries rather than being silently rewritten.

### Godot

Godot uses GLB by default. Blender exports generated clips together through
glTF Actions mode. For separate glTF, choose an empty folder and keep the
binary and texture files with the scene. Check Skeleton3D, skinning, textures
and clip playback after import.

The optional **Prepared Avian Scene (Experimental)** path is a separate exact-profile, session-only Windows Blender 5.2.1 / Godot 4.8 workflow. Enable it with the required local Godot executable; it does not change ordinary export. For the exact default preset and fresh Walk at 1.2 seconds and strength 1, **Generate Revised Avian Walk (Experimental)** can be selected explicitly. Normal Walk remains legacy V17; existing Actions are preserved. Revised lean or arbitrary edited profiles are not advertised as prepared V2 support. The latest package's native qualification and visual acceptance are separate.

For Avian Walk, Idle and Flight, the Godot 4.8 editor defaults exceeded
the project's pose tolerance. See the [tested import settings and playback
comparison](avian-review.md#godot-48-editor-playback-december-30) before
evaluating motion. The high-density review settings increase memory use.

### Where GLB and separate glTF fit

- **Game engines and sharing:** GLB is convenient for one portable asset file. Godot remains Asset Assistant's first alpha game-engine target.
- **Web/WebGL:** [Three.js GLTFLoader](https://threejs.org/docs/pages/GLTFLoader.html) and [Babylon.js's glTF loader](https://doc.babylonjs.com/features/featuresDeepDive/importers/glTF) support glTF assets. With separate glTF, serve the referenced binary and image files at their expected relative URLs.
- **DCC/interchange:** [Blender's glTF importer/exporter](https://docs.blender.org/manual/en/5.2/addons/scene_gltf2.html) supports separate files for workflows that need to inspect or replace external images. Keep the `.gltf`, `.bin` and images together; retain the editable `.blend` as your working source.

These links describe ecosystem format support, not Asset Assistant certification of those tools. Check materials, skinning, animation and scale in the intended destination.

### Unity

*Experimental until Beta certification.*

Unity uses FBX with a separate animation stack for each generated clip. The exporter stages only the intended generated actions and restores temporary action/NLA state afterward. Verify imported model/rig and clip availability; Humanoid retargeting is a separate certification dimension.

For generated clips with fractional-frame endpoints, turn off **Resample Curves** in Unity's model **Animation** import settings, then Apply. The FBX preserves the original playback FPS and dense timestamp samples; Unity's default resampling can change the last pose even when the displayed duration is correct. In Unity 2020.3.31f1, the default Human Idle/Walk/Run imported at 4/1.2/0.72 seconds with exact first/last baked-skin agreement when resampling was disabled, both with default keyframe reduction and with compression off. Disabling compression alone did not preserve the Walk/Run endpoints. This verifies duration and loop closure, not artistic motion, avatar mapping or all Unity versions.


### Unreal Engine

*Experimental until Beta certification.*

Unreal uses a destination-specific bundle. Exporting `Human_Unreal.fbx` produces the main skeletal model file plus sidecars such as `Human_Unreal_Idle.fbx` and `Human_Unreal_Walk.fbx`.

Unreal Engine 5.8 Interchange did not reliably classify armature-only animation FBXs, so current sidecars retain the recognizable skinned mesh + armature hierarchy with exactly one active generated clip. Sidecars embed their textures so temporary export staging can be cleaned up. Import the main FBX first, then import each sidecar with **Import Only Animations** against the skeleton created by the model import. This workflow has been manually verified with working Idle and Walk playback after generated clip-pose isolation.

### Cura

Cura export evaluates the current pose and runs print-specific preparation/validation before writing STL. Human 1.0 now has an automated print-preparation path rather than requiring artists to manually bridge the generated character solely to pass validation.

Cura print scale is explicit and affects only the STL derivative, not the Blender/game asset. Available presets include 1:1, 1:2, 1:5, 1:10, 1:20, 1:50 and 1:100. For example, a 180 cm Human exported at 1:10 is approximately 180 mm tall in the STL.

Validation checks the prepared printable result for important geometry conditions such as closed/oriented surfaces and print-path requirements. Cura still needs the user's printer, material, supports and slicing settings. Wall thickness, printer fit, support placement, all possible self-intersections and physical-print success are not certified by Asset Assistant.

## Verification scope

CI runs integration tests in Blender 5.2.1 and core tests on Python 3.9 through 3.12. Coverage exercises UI operators, snapshot-based export gating, fresh export preflight, material preparation, scene scoping, FBX/GLB animation packaging, texture behavior, Cura Human preparation/scale behavior and isolated packaged-add-on export paths.

Historical Human 1.0 destination checks for Godot, Unity and Unreal remain documented in [Target verification](target-verification.md). They do not qualify today's anatomy or motion. Cura has earlier Box slicing evidence and Human preparation/scaling automation; representative manual slicing remains pending. See the current [alpha acceptance checklist](alpha-acceptance.md).

A nonempty exported file is not a guarantee of production readiness.

Destination references: [Godot scene import](https://docs.godotengine.org/en/stable/tutorials/assets_pipeline/importing_3d_scenes/index.html), [Unreal FBX pipeline](https://dev.epicgames.com/documentation/en-us/unreal-engine/fbx-content-pipeline), and [Cura model formats](https://ultimaker.com/learn/ultimaker-cura-5-7-stable-release-notes/).
