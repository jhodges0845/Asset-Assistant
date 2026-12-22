# Provider implementation contract

Concrete providers live under `object_core/providers`; `object_core/objects.py` owns declaration validation, registry construction, and lookup. Providers must not import Blender APIs. Add a provider instance to `OBJECT_TYPES` before the Blender UI is registered. The registry is currently built in, not a dynamic third-party plugin API.

Call `validate_provider(provider)` before adding a new instance. Built-in providers are validated at registry construction, and `get_provider()` rechecks declarations and registry-key agreement before an operation can use them. Validation checks nonempty identity, boolean capability flags, required callable methods, and unique parameter keys. It does not invoke generation or certify returned geometry/materials.

## Required members

- Unique string `key` and user-facing `label`.
- `parameters`: a tuple of `Parameter` definitions used to build the input UI.
- `mesh(values)`: return an immutable `ObjectMesh` with named `MeshPart` entries. Validate input values in the provider. Geometry coordinates are centimetres; the Blender adapter converts them using scene unit scale.

## Capabilities and methods

Declare `supports_rig`, `supports_idle` and `uses_skin_weights` as booleans
on every provider. Other flags default to false. A static provider can set
all three required flags to false and implement only `mesh(values)`.

| Enabled flag | Required method | Result |
| --- | --- | --- |
| `supports_rig` | `skeleton(values)` | Rest skeleton |
| `uses_skin_weights` | `skin_weights(mesh, values)` | Deformation weights |
| `supports_idle` | `idle(duration, strength)` | Resting cycle |
| `supports_locomotion` | `locomotion(duration, strength)` | Walk by default |
| `supports_flight` | `flight(duration, strength)` | Flight cycle |
| `supports_run` | `run(duration, strength)` | Run cycle |
| `supports_materials` | `materials(values)` | Portable material specifications |

Skin weights and all animation capabilities require rig support. The generated
root stores the parameters used to build the asset. Use these values for
rigging even if the artist has changed the inputs in **Create > Generate**.

Animation tracks use rest-armature-space axes, seconds and radians. Providers
may set a nonempty `locomotion_label`. Avian uses Walk for locomotion and
declares Flight separately, so both clips can coexist on the same rig.

When `supports_materials` is true, implement `materials(values)` returning portable `MaterialSpec` entries. Each spec identifies the mesh part or parts it owns and supplies conservative base-color/metallic/roughness PBR intent. A material may also carry an `ImageTextureSpec` for generated RGBA base-color image data. The texture contract contains only a name, dimensions, and normalized pixels, so it remains host-independent and has no filesystem dependency.

The Blender adapter translates that intent into ordinary editable Principled materials and, when present, an editable Blender Image Texture node connected directly to Base Color. Existing artist assignments remain authoritative. Generated image data is intentionally simple foundation data; it is not destination certification or finished artwork.

## Blender workflow and compatibility

Mesh objects use `part_name` for shared binding/material assignment; `body_part` remains a fallback for older saved assets. Existing root tags, package names, and operator IDs are retained for saved-file/script compatibility, including the historical humanoid fallback when no `object_type` is stored. New generated assets must store their actual canonical provider key.

**Create > Generate** exposes Human, Quadruped, Avian and Box. The registry
also contains the internal Humanoid fixture. The legacy key `dog` resolves
to `quadruped` through `canonical_provider_key()`.

Rigging requires an asset without an armature. Animation requires exactly one
rig. Operator polls read the selected asset's capabilities, so changing the
generation dropdown cannot enable animation on a static asset.

Generated clips are separate editable Blender actions. Selecting an existing generated clip activates it rather than overwriting its keys. Artist actions, NLA tracks, drivers, constraints, and manual pose work remain authoritative and are not silently replaced by generated animation.

Material preparation is explicit and undoable. If a provider declares generated materials and the relevant mesh is completely unsurfaced, the preparation step uses that provider's portable material/texture spec. Existing artist assignments are preserved. Providers without generated material support continue to receive the conservative neutral fallback only when material slots are missing.

Provider capabilities do not certify current asset state. UVs, materials, textures, rigging, animation, connected geometry, and destination-specific readiness are all validated from the generated/edited asset itself.

## Minimum verification

1. Test deterministic valid mesh generation and invalid inputs in ordinary Python.
2. Test each declared capability contract without requiring unrelated operations.
3. For generated surfacing, test `MaterialSpec`/`ImageTextureSpec` data plus actual Blender Principled/Image Texture translation and preservation of artist assignments.
4. For animated providers, test portable clip generation, actual evaluated Blender motion, generated-clip preservation/switching, validation, and scoped export.
5. Confirm unsupported operations remain unavailable and legacy saved assets still work.

`tests/blender/test_workflow.py` includes a test-only non-humanoid rotor that exercises shared rigid rig/animation behavior. Human separately exercises weighted deformation, UV, generated-material, generated-image-texture, Idle/Walk/Run selection, and active-clip export paths. Quadruped exercises a distinct four-legged geometry/rigging/animation implementation through the same shared Blender workflow. Avian exercises a winged body plan, Flight naming, wing/tail deformation, surfacing, and representative Godot/Unity animation export through the same provider-neutral target adapters. These tests protect shared architecture boundaries without claiming arbitrary providers are automatically production-ready.
