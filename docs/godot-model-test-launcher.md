# Reusable Godot model test

Project Deck's Asset Assistant button 9, **Test GLB in Godot**, opens a file
chooser for a self-contained Asset Assistant `.glb` export. Export the model
from Blender first, then select that export in the chooser.

The launcher copies it into a new project under
`Documents\Asset Assistant Godot Tests\<model>-<timestamp>-<unique-id>`.
It imports with Godot 4.7.2 .NET, checks viewer startup, and opens both the
editor and the running viewer. Existing exports and test projects are preserved.
Closing the chooser cancels without creating a project.

The viewer frames the model automatically and discovers clips from the first
imported AnimationPlayer. It supports animation-free models too. Use the clip
buttons, Pause / Resume, left/right arrows to orbit, and the mouse wheel to zoom.
Clips loop for review. Press F5 in the generated project's editor to reopen it.

Each project includes `README.md`, `source.json` with the original filename and
SHA-256, plus import and startup logs. A Deck success status means the separate
launcher/chooser started; it does not mean the model passed import. Import/startup
failures display a dialog and retain the logs in the generated project.

## Files and maintenance

- `scripts/open_godot_asset_test.ps1`: file selection, GLB checks, copying,
  hash verification, engine version check, import/startup checks, and launch.
- `scripts/godot_asset_viewer/`: reusable project, scene, and viewer script.
- Project Deck `Actions/TestGodotAsset.ps1`: starts the chooser in an STA
  PowerShell process with its console hidden.
- Project Deck `tools.json`: existing `godotExecutable` setting.

The Deck action runs the script from the selected Asset Assistant repository.
Keep the script and template together. Restart Project Deck after the button
configuration is updated. Future template edits affect newly created projects;
previously generated projects are independent copies.

Direct use from the repository root:

```powershell
.\scripts\open_godot_asset_test.ps1 -AssetPath 'C:\exports\Bird.glb' -GodotExecutable 'C:\path\Godot_v4.7.2-stable_mono_win64.exe'
```

Omit `-AssetPath` for the chooser (use `powershell.exe -STA`). `-OutputRoot`
changes the destination. `-NoLaunch` performs import/startup validation without
opening the editor/viewer.

## Scope

This is a local review harness, not an Asset Assistant add-on feature or a
production game importer. It accepts embedded GLB files only; external buffer
and image references are rejected. Animation controls use the first
AnimationPlayer. Godot's default mesh/animation import settings are retained;
see `human3-godot-import.md` for the immutable-track/clip-switching caveat.
Runtime loops do not modify the source export. Import and startup success do
not establish visual quality, animation fidelity, collision, or LOD acceptance.

## Validation (December 12, 2026)

Godot 4.7.2 .NET imported and started both the user's Human 3 export (Idle, Run,
Walk) and a derived fixture with its animation declarations removed (no clips).
The launcher also passed the complete animated import/startup flow under Windows
PowerShell 5.1, matching Deck's worker runtime. Script parsing and the installed
Deck helper's ValidateOnly check passed. The ninth-slot configuration was read
back and verified. The file chooser itself has not been exercised through a
live Deck button in this session.

The Deck configuration was backed up before installation as
`config.json.before-godot-test-20261212-094918.bak` in the Deck folder.
