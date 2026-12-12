# Human 3 import into Godot TestGame2

Completed December 12, 2026 using Godot 4.7.2 stable Mono. The user confirmed that the requested Human 2 export was named Human 3.glb.

## Transfer

Moved from `C:\Users\Jason\OneDrive\Documents\BlenderExports\Human 3.glb` to `C:\Users\Jason\OneDrive\Documents\TestGame2\Assets\Human3\Human 3.glb`.

Godot path: `res://Assets/Human3/Human 3.glb`.

The original is no longer in BlenderExports. The self-contained GLB is 9,943,008 bytes and requires no external buffer or image files. SHA-256 matched before and after moving:
`665C4EAB0901F6051EE6F3CF0DB157C92055C5E00E1B5F39272009C84572A9BA`.

## Repeat the import

1. Export a GLB from Blender.
2. Create an asset folder beneath the Godot project's folder containing project.godot.
3. Copy or move the GLB into that asset folder. Include companion files if using a non-embedded format.
4. Open the project in Godot and wait for its filesystem scan/import to finish.
5. Select the GLB in FileSystem to inspect Import settings. Reimport after changing settings.

For this test, the import was executed from PowerShell:

```powershell
$godot = 'C:\Users\Jason\AppData\Local\Programs\Godot\Godot_v4.7.2-stable_mono_win64\Godot_v4.7.2-stable_mono_win64_console.exe'
$project = 'C:\Users\Jason\OneDrive\Documents\TestGame2'
& $godot --headless --editor --path $project --import
```

Godot created the adjacent `Human 3.glb.import` file and a cached PackedScene under `.godot/imported`. Defaults were retained: animation import on, 30 fps, trimming off, immutable-track removal on, root scale 1.0, and mesh LOD generation on.

## Visual test for the user

1. Open TestGame2. Locate `Assets/Human3/Human 3.glb` in FileSystem.
2. Right-click the GLB and choose **New Inherited Scene**. Save it as `Assets/Human3/human3_test.tscn`.
3. Select the model and press **F** over the 3D viewport to frame it.
4. Select its AnimationPlayer. In the Animation panel, select and play **Idle**, **Run**, and **Walk**. Check shape, skin deformation, scale, orientation, and clip transitions.
5. For **F6** playback, add a Camera3D aimed at the model and a DirectionalLight3D, and enable autoplay on the desired clip.

These visual steps remain for the user. No test scene or gameplay integration was created. TestGame2 uses 2D gameplay; inspect this 3D model in its own 3D scene. Its existing main-scene setting was not edited.

## Observed results

Godot completed Import Scene and saved the imported resource. A separate headless probe loaded the PackedScene, instantiated it, and played/advanced each clip by 0.1 seconds without errors:

```json
{"animations":["Idle","Run","Walk"],"bones":16,"meshes":1,"skeletons":1}
```

The local probe is `artifacts/human3-import/verify.gd` in the Blender Plugin workspace. Repeat with the variables above:

```powershell
& $godot --headless --path $project --script 'C:\Codex Projects\Blender Plugin\artifacts\human3-import\verify.gd'
```

This verifies import and load success, not visual quality or full animation fidelity. Default immutable-track removal was retained for the baseline. The repository's `canine-godot-playback.md` records reset-track loss during clip switching in other fixtures. If switching clips leaves stale poses, disable **Remove Immutable Tracks** in animation import settings, reimport, and compare.

The editor import emitted unrelated project issues: duplicate UIDs for Maxine idle and grass tileset PNG copies; missing `res://Utilities/CharacterManager/selected_character.gd`; and debugger/Mono timer errors during shutdown. The standalone Human probe emitted none of those errors. These project issues were not repaired as part of the transfer.

## Clean standalone project (December 12 follow-up)

At the user's request, created `C:\Users\Jason\OneDrive\Documents\Human Import Test` instead of cleaning or repairing the old 2D game. TestGame2 remains intact. Its dependency error comes from `Utilities/CharacterManager/character_manager.tscn` referring to `Utilities/CharacterManager/selected_character.gd`; the existing script is actually under `Utilities/SceneSelector`.

The new project contains:

- `project.godot`: Human Import Test, Compatibility renderer, main scene configured.
- `Assets/Human 3.glb`: a copy of the confirmed export from TestGame2.
- `human_test.tscn`: imported model instance and viewer script attachment.
- `viewer.gd`: automatic camera framing, light, environment, animation controls.

Open this project with Godot 4.7.2 .NET and press **F5**. Use **Idle**, **Walk**, **Run**, and **Pause / Resume** buttons. Left/right arrows orbit; mouse wheel zooms. Runtime looping is enabled by the viewer. The editor and standalone viewer were launched for review.

The clean project's default GLB import completed with no reported errors. A 60-frame headless startup exited successfully and reported one mesh and Idle, Run, Walk. This is a startup/import check, not full animation-quality acceptance.

To reproduce:

```powershell
$project = 'C:\Users\Jason\OneDrive\Documents\Human Import Test'
& $godot --headless --editor --path $project --import
& $godot --headless --path $project --quit-after 60
& $godot --editor --path $project
```

UI verification: the standalone viewer renders the full Human after camera framing adjustment. The Walk button switches the status to Playing: Walk and displays a posed model. Surface banding is visible; this setup does not establish surface or animation quality acceptance.

For testing subsequent Asset Assistant exports, see [Reusable Godot model test](godot-model-test-launcher.md), including the Project Deck button and reusable template.
