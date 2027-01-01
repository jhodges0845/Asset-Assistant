# Shared anatomy and animation: alpha plan

**Current target scope:** Godot-first alpha (GLB and separate glTF); native
Unity/Unreal certification deferred to Beta while existing FBX export remains
experimental. Imported FBX artist workflows, Cura/STL print review, static LOD
and other existing manual gates remain open. The [roadmap](roadmap.md#current-alpha-scope)
and [alpha acceptance](alpha-acceptance.md) now summarize the current target scope.

## Scope decision (2026-11-12)

Skinned LOD completion and acceptance move to the alpha phase by user decision.
They are no longer pre-alpha blockers or part of the November 30 static-LOD
completion target. Existing skinned paths remain experimental and unaccepted;
this is a scope change, not a quality sign-off. Preserve their regression coverage.
Full-detail character generation, rigs, clips and export remain in pre-alpha.
Static LOD quality, ownership, persistence/export/import, engine selection and
live UI/undo acceptance remain required. Do not silently alter artist UVs or bake
textures. Resume skinned UV/deformation/baking investigations during alpha.


Status: in progress, October 19, 2026. Human and Quadruped use shared anatomy
contracts. Canine recipe 16 retains the stylized anatomy finishing pass:
connected facial relief, matching toe/pad/claw forms, fuller hind paws and limb
transitions. Contact-driven Walk/Run include bounded vertical body compression and a
three-cycle review generator. Four-paw swing articulation and bounded stance toe-off are implemented;
compensated lateral Walk sway is implemented. Complete visual playback review and
destination visual acceptance remain open. Source-grid Godot import passes
skeletal parity with 94.1% fewer keys than the diagnostic baseline; four-view
Godot renders are available, and sampled skin-contact checks pass on all three
canonical shapes. Shipping integration/performance remain unvalidated. Default GLB source/reimport surface parity
now passes through gait/Idle switches; the short-wide stress shape is not
visually accepted. Avian recipe 17 completes the current bird implementation pass with a 72-case
base motion matrix plus 144 edited-chest action cases. Four edited Godot fixtures
pass rest, skeletal, posed-skin and saved-scene checks; three-cycle videos are
available. These sampled proofs do not close artistic acceptance. See
[cross-provider acceptance](cross-provider-acceptance.md). Artistic review,
cross-provider acceptance and release hardening remain; see [Avian review](avian-review.md). See the
[implementation checkpoint](shared-anatomy-implementation.md) for evidence.
Recipe 16 extends the rig to 19 bones for independent forepaw landing, building
on recipe 15 distal sole weighting. Old rigs require explicit rebuilding.

## Alpha promise

Human, Quadruped and Avian should feel like one coherent character system. Each should produce a recognizable, appealing neutral model, visibly useful anatomy variations, and believable looping motion through the same Generate -> Modify -> Rig -> Animate -> Export workflow. The wow factor comes from silhouette, deformation and motion together, not only increased polygon counts.

This milestone precedes release hardening. Existing production-readiness checklists remain evidence inventories; they do not require every future production feature for alpha.

## Starting point (historical, September 21, 2026)

Human composes a mathematical surface builder and surface-aligned rig. Quadruped and Avian currently have separate geometry, rigging and animation modules behind the same provider interface. Human and Avian have executable semantic geometry operations; Quadruped semantic declarations do not yet provide equivalent execution. Existing animation identity, preview/apply, ownership and export contracts remain the integration boundary.

Read `human-workflow.md`, `object_core/providers/quadruped.py`, `object_core/providers/avian.py` and `animation-architecture.md` before implementation. The milestone-1 extraction seam is defined in [Shared anatomy recipe contract](anatomy-recipe-contract.md).

## Shared construction with anatomy recipes

Target flow (implemented for Human, Quadruped and Avian through anatomy, surface, rig and Modify; provider motion uses shared review/contact tools where applicable, with final quality gates still open):

`provider controls -> validated anatomy recipe -> resolved anatomy -> surface + rig + region metadata -> weights / semantic Modify -> provider motion recipe -> existing Blender workflow`

The resolved anatomy is the common source for surface landmarks, bone placement, semantic regions and skinning membership. Avoid independently guessed rig locations or spatial filters that accidentally include nearby unrelated body parts.

A recipe describes proportions, anatomical regions and connections, local coordinate frames, symmetry, joint chains and bend directions, attachment boundaries, region membership, semantic controls and supported motion roles. Parameter presets select values within a recipe; a preset is not a new construction implementation.

Shared machinery owns parameter validation, deterministic construction orchestration, coordinate transforms, region/landmark reporting, topology audits and reusable skinning constraints. Anatomy-specific surface constructors remain explicit: a wing is not a stretched Human arm and a quadruped hind limb is not a Human leg with renamed bones. Connected-body joins and separate appendage surfaces must declare their topology expectations.

Start with typed Python contracts in a focused host-independent anatomy package; do not invent an external recipe language or plugin registry before two cross-body-plan proofs justify the anatomy seam. This anatomy work sits beneath the broader Asset Recipe direction: the eventual scalable catalog can discover recipes such as Rock, Human or Canine, while each recipe composes only the construction capabilities it needs. Static/rigid recipes do not need anatomy. Providers remain the current tested compatibility/workflow boundary during this milestone rather than becoming a one-class-per-recipe content catalog. Blender continues to consume existing mesh/skeleton/animation contracts.

## Current sequencing update (2026-10-11)

The user moved Avian work ahead of final canine artistic sign-off. Avian recipe 17 now completes the documented bird implementation pass; the reference review and acceptance bounds are in `avian-review.md`. Human review feedback remains deferred. This changes work order, not the final quality gates below.

## Milestones and acceptance gates

### 1. Record the baseline and prove the shared seam

- Capture reproducible neutral clay, silhouette and wireframe views, bend poses, clips, mesh counts and generation timings for all three current providers.
- Establish a small named parameter sample set: default, contrasting proportions and supported boundary cases. Record commit and parameters with each review.
- Extract the minimum anatomy result contracts and prove them first with a tiny Human shoulder/arm chain and one Quadruped torso/front-limb construction slice before generalizing further.
- Review the shared types after those two proofs; reject provider-specific conditionals or a second registry/provider system in the anatomy layer.
- Only after that review, route full Human anatomy through the contract without a visible quality regression. Preserve current Human controls, semantic edits, component attachment and plugin behavior.
- Gate: deterministic results; existing workflow tests pass; geometry and rig derive from the same resolved anatomy; visual baseline accepted. No new public Human option.

### 2. Quadruped anatomy recipe

- Deliver one strong canine-like reference body first: ribcage, scapular/shoulder transition, pelvis, neck, muzzle, ears, paws and tail.
- Model front and hind joint chains explicitly, including digitigrade stance and correct hock versus knee behavior.
- Implement useful independent chest, waist, limb, head and tail shaping through the shared semantic contract, rather than merely advertising targets.
- Gate: convincing front/side/three-quarter silhouettes, at least two meaningful proportion variants, connected intended body surfaces, localized weights and readable shoulder/hip/knee/hock poses.
- Broad species coverage and multiple foot-stance families remain later work.

### 3. Avian anatomy recipe

- Deliver one strong bird reference first: breast, back, neck/head, beak, pelvis, legs/feet, wing roots, articulated wings and tail fan.
- Share construction and anatomical metadata machinery while retaining bird-specific surface and joint rules.
- Keep a clear distinction between skeletal wing structure and feather/plumage representation. Use an inexpensive authored surface treatment for alpha; dense individual feathers and simulation are optional later work.
- Gate: recognizable perched silhouette and extended-wing silhouette, at least two useful proportion variants, credible wing folding, and correct leg/ankle bend behavior. Existing Avian semantic operations remain useful.

### 4. Cross-provider anatomy and Modify acceptance

External-file operator proofs now pass for all three providers, including cancellation, rig/identity preservation and manual-edit blocking. Parameter/semantic integration, rigid-component preservation and fresh-process persistence now have automated proofs; artistic acceptance remains open; see [acceptance status](cross-provider-acceptance.md).

- Refine Human where shared work reveals actual silhouette or deformation weaknesses.
- For each provider, perform one external Model JSON -> preview -> apply proof that produces an intentional visible character variation without arbitrary vertex authoring.
- Exercise a representative attached component, parameter regeneration, manual artist edits, save/reopen and validation.
- Gate: all three providers use the shared construction contract; no duplicate full construction pipeline survives migration; artist ownership remains intact; visual reviews are accepted, not inferred from manifold tests.

### 5. Animation quality pass

Begin final motion tuning after each provider's anatomy and rest rig are accepted. Simple diagnostic poses accompany every earlier milestone.

- Shared motion tools: cycle phase, timing, contact intervals, stance/swing trajectories, loop continuity and review metrics. Recipes supply limb roles, gait phase relationships, bend planes, body response and joint limits.
- Human: Idle / Walk / Run, with foot contact, reduced sliding, weight shift, pelvis/torso counter-motion and natural arm swing.
- Quadruped: Idle / Walk / Run, with deliberate footfall patterns, coordinated fore/hind support, body bounce and restrained head/tail follow-through. Choose and document one run gait for alpha.
- Avian: Idle / Walk / Flight, with planted steps, balance/head response, coordinated wing strokes and folding, and tail response. Takeoff/landing and Avian Run are outside this milestone.
- Match in-place foot motion to a declared reference travel speed for review; do not claim zero world-space foot velocity for an in-place cycle. Root-motion generation is optional and requires a separate explicit contract if added.
- Gate: inspect at least three cycles from front/side/three-quarter views on default and contrasting proportions. No reversed joints, obvious ground penetration, loop pops, detached regions or severe collapse. Record contact drift, loop discontinuity and runtime; set numerical thresholds from the baseline before final acceptance.
- Preserve generated clip identity, artist-owned Actions/NLA, preview/apply, animation tuning and export naming. Verify exported clips in destination, not only Blender playback.

### 6. Alpha candidate and release hardening

- Run full core, Blender, packaged-install and save/reopen checks on the candidate commit.
- Repeat representative Godot destination checks after the anatomy/animation changes: mesh, scale, materials and clips. Keep Cura/STL slicing as a separate pending print gate. Repeat native Unity/Unreal certification during Beta.
- Test clean install, disable/re-enable and uninstall; record exact ZIP/commit for manual results.
- Reconcile stale release audits, supported Blender version, public docs and known limitations. Publish comparison images and short clips showing the actual candidate.
- Choose consistent version metadata and explicitly configure a GitHub prerelease. Tag/publish only with user approval.


### Required workflow release gates (2026-10-24)

These are required before release, not optional post-release polish. Evidence and
remaining limitations live in [workflow acceptance](workflow-acceptance-audit.md).
A gate stays open until the candidate commit and results are recorded.

- [ ] **Generated-model modification:** Human/Canine/Avian external JSON preview,
  cancel/apply, manual-edit protection, component/rig preservation, checkpoint
  reopening, and edited-model export/reimport with accepted silhouettes.
- [ ] **Animation modification:** all nine generated clip families through actual
  operators, manual-key and NLA preservation, save/reopen, and destination
  playback. Operator and arranged-Idle persistence proofs pass; destination and
  broader artist-arrangement checks remain open.
- [ ] **Imports and exports:** static and animated .blend/GLB/GLTF, Unity FBX and
  Unreal FBX through inspect/adopt, supported Modify, components, checkpoint and
  re-export. Verify scale, orientation, materials, rig/skin, clip names/timing and
  failure cleanup. Record actual Godot playback and separate Cura slicing; native Unity/Unreal
  certification is deferred to Beta, not imported FBX artist workflows.
  Importer success alone does not close this gate.
- [ ] **Static LOD pre-alpha acceptance:** verify triangle budgets, silhouette,
  UV/material fidelity, explicit preview/apply/discard, source ownership,
  persistence, export/import, engine level selection and live undo on supported
  generated and imported rigid assets. See [LOD workflow](lod-workflow.md).
- [ ] **Alpha follow-up: skinned LODs (not a pre-alpha blocker):** resolve Human
  atlas mixing and thigh/knee deformation; validate representative Human, Canine,
  Avian and imported rigs, animated switching, precision policy and final package
  behavior. Existing implementation and passing playback probes are experimental
  evidence, not visual acceptance. Optional baking remains research, not shipped.
- [ ] **Live UI/UX:** exercise installed Create/Animate/Components/Export at 280,
  360 and 480 pixel sidebar widths, including no-asset, imported/generated,
  manually edited, blocked and successful states. Check keyboard navigation,
  long names/paths, cancellation, errors, undo and saved-file reopening. Record
  screenshots, candidate build and resolved defects; draw tests are insufficient.
- [ ] **Integration and candidate:** merge regular PRs only after passing checks,
  then verify the combined candidate package, clean install/disable/re-enable/
  uninstall and documented limitations. Release/tag approval remains separate.

Execution order: integrate validated fixes; finish modified/animated exchange
matrices; accept static LODs; complete live UI and final candidate/destination review.

## Delivery discipline

Use reviewable PRs for the shared contract, Human migration, Quadruped anatomy, Avian anatomy, semantic integration, motion tools, each provider's animation tuning, and release hardening. Split further when needed. Each anatomy PR includes reproducible visual evidence and relevant regression checks; avoid one all-provider rewrite.

Keep one active implementation per migrated provider. Pre-alpha cleanup does not require compatibility aliases for retired generated identities, but must never silently regenerate saved artist work. If a topology or rig change invalidates saved managed data, report the limitation and require explicit regeneration.

Track generation, skinning, playback, export and CI timing against the baseline. Cache by full recipe/version/parameter identity. Keep render reviews parallel to functional CI and never bypass validation for speed.

## Explicitly deferred

Photoreal anatomy, facial performance rigs, detailed finger animation, exhaustive species recipes, procedural fur/feather simulation, cloth physics, universal retargeting, new provider families and broad Blender architecture rewrites. Revisit only when a demonstrated alpha workflow blocker requires them.
