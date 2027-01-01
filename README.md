# Asset Assistant

Asset Assistant is an open-source Blender add-on for building editable 3D assets, rigging and animating characters, and exporting to game engines or Cura.

**Pre-alpha · Blender 5.2.1 · Godot-first.** Work on a copy of your scene. Model quality, motion and destination playback still need final acceptance. This is not a released alpha.

<a id="get-started"></a>

## Install from source

Clone or download the repository. From its root, run:

```sh
python -m scripts.build_blender_addon
```

1. In Blender, open **Edit > Preferences > Add-ons > Install from Disk**.
2. Choose `dist/asset_assistant.zip` and enable **Asset Assistant**.
3. In Object Mode, press **N** in the 3D Viewport and open **Asset Assistant**.
4. Follow the [first asset walkthrough](docs/workflow.md) to create or import a model, preview changes, add a rig and clips if needed, save an editable checkpoint and export.

For existing installations, see the [update and uninstall instructions](docs/blender.md).

<a id="make-your-first-asset"></a>

| Starting model | Available generated clips | Example |
| --- | --- | --- |
| Human | Idle, Walk, Run | Adjust proportions; inspect joint bends. |
| Quadruped | Idle, Walk, Run | Inspect muzzle and paw contact. |
| Avian | Idle, Walk, Flight | Review folded wings and flight. |
| Box | None (static) | Increase Rock Shape and preview static LODs. |

Available clips are not a promise of final motion quality. The separate experimental quadruped previews have narrower capabilities; see [known limits](docs/workflow.md#known-limits).

## Export

Godot is the first game-engine acceptance target. Use **GLB** for a single portable file, or choose **Separate glTF** and keep its companion files together. Validate in Blender and check the import and playback in Godot. Keep a separate editable `.blend` checkpoint.

Unity and Unreal FBX options remain available as experimental engine paths; native certification of the current candidate is deferred to Beta. Cura STL remains a separate print workflow requiring its own validation and slicing review. Static LOD bundles require engine-side switching; skinned LOD is experimental.

See [export instructions](docs/targets.md) and the [alpha acceptance checklist](docs/alpha-acceptance.md).

## More help

- [First asset walkthrough](docs/workflow.md)
- [Animation and clip selection](docs/animation.md), [components and editable checkpoints](docs/editable-asset-workflow.md), [artist-control rules](docs/artist-control-contract.md)
- [Model JSON](docs/model-json-roundtrip.md), [animation JSON](docs/animation-llm-json.md), [static and experimental skinned LOD](docs/lod-workflow.md)
- [Known issues and development roadmap](docs/roadmap.md) · [Report a bug](https://github.com/jhodges0845/Asset-Assistant/issues/new?template=bug_report.yml)

## Develop

See [CONTRIBUTING.md](CONTRIBUTING.md) for test commands and [architecture](docs/architecture.md) for module boundaries. The standalone `object_core` owns portable geometry, skeletons and animation; `blender_adapter` owns Blender UI and export. `tests` and `scripts` cover testing and packaging.

The installed module retains the `humanoid_blender` identifier for compatibility with existing files and scripts. See [providers](docs/providers.md) for the model interface.

## License

[GPL-3.0-or-later](LICENSE) · [Notices](NOTICE). Generated models do not need to use the GPL merely because they were created with this program.
