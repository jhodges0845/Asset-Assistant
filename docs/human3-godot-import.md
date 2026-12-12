# Human GLB import into Godot

A self-contained Human GLB was copied into a clean test project and loaded in Godot 4.7.2 .NET. A 60-frame headless startup completed and reported one mesh with Idle, Walk, and Run clips. The viewer uses looped clips for review. This confirms import/startup for that sample, not visual or motion acceptance.

## Repeat the test

1. Export an embedded GLB from Blender and keep the source export unchanged.
2. Run the [reusable Godot review launcher](godot-model-test-launcher.md) to create an isolated project. Use the installed Godot 4.7.2 .NET executable.
3. Select the model in Godot, preview each clip, and check transitions, posture, scale, deformation, and timing. Use matched camera views for comparisons.

Imported animation resources can be immutable. Set playback behavior in the viewer or on an explicitly duplicated/local resource; keep the original export unchanged. Clip switching in the viewer does not prove game-specific runtime behavior. The live Project Deck chooser, further models, and visual motion acceptance still require review.
