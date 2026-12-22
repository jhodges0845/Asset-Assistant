# Asset Assistant

Asset Assistant is an open-source Blender add-on for generating editable models,
rigging characters, creating animation clips and exporting assets to game engines
or Cura. It uses a standalone Python core and a Blender adapter.

**Pre-alpha · Blender 5.2.1.** Work on a copy of your scene. Model quality,
motion and destination playback are still under review.
See the [roadmap](docs/roadmap.md) and [acceptance checklist](docs/alpha-acceptance.md).

## Install from source

Clone or download the repository. From its root, run the following command.

```sh
python -m scripts.build_blender_addon
```

1. In Blender, open **Edit > Preferences > Add-ons > Install from Disk**.
2. Choose `dist/asset_assistant.zip` and enable **Asset Assistant**.
3. In Object Mode, press **N** in the 3D Viewport. Open **Asset Assistant**.

For an existing installation, follow the [update instructions](docs/blender.md#update-from-an-earlier-version).

## Make your first asset

In **Create > Generate**, choose **Human** and generate the model. If you see
**Replace**, check which asset is selected before continuing. In **Animate >
Rig & Pose**, choose **Add Basic Rig**, then generate **Walk** and play it.

| Model | Generated clips | What to try |
| --- | --- | --- |
| Human | Idle, Walk, Run | Adjust proportions and inspect joint bends. |
| Quadruped | Idle, Walk, Run | Change the muzzle and check paw contact. |
| Avian | Idle, Walk, Flight | Compare folded wings with the flight cycle. |
| Box | Static | Increase Rock Shape and preview lower levels of detail. |

Use **Create > Modify** to preview edits and **Components** to manage attachments.
Older assets retain their existing geometry. Generate a new asset to see updated
defaults. See the [workflow guide](docs/workflow.md), [Human walkthrough](docs/human-workflow.md)
and [animation guide](docs/animation.md).

## Export

Choose a destination in **Export**. Click **Run Validation**, resolve warnings
and errors, then choose **Export Asset**. Check the result in the destination app.

| Destination | Output |
| --- | --- |
| Godot | GLB by default, or separate glTF with its companion files |
| Unity | FBX with supported materials and animation stacks |
| Unreal Engine | Model FBX plus one FBX per generated clip for animated assets |
| Cura | STL of the evaluated current pose in millimetres |

See [export instructions](docs/targets.md) and [target verification](docs/target-verification.md).
Static LOD bundles need engine-side switching rules. [Skinned LOD](docs/lod-workflow.md)
is experimental.

## Develop

Start with the [contributor guide](CONTRIBUTING.md) for test commands and the
[architecture overview](docs/architecture.md) for module boundaries.

| Directory | Responsibility |
| --- | --- |
| [object_core](object_core/) | Portable geometry, skeletons, animation and validation |
| [object_core/providers](object_core/providers/) | Model-specific parameters, recipes and capabilities |
| [blender_adapter](blender_adapter/) | Blender data, sidebar, operators and export |
| [tests](tests/) | Core and Blender regression tests |
| [scripts](scripts/) | Packaging, integration tests and review tools |

The installed module retains the `humanoid_blender` identifier for compatibility
with existing files and scripts. See [providers](docs/providers.md) for the model interface.

## License

[GPL-3.0-or-later](LICENSE) · [Notices](NOTICE). Generated models do not need
to use the GPL merely because they were created with this program.
