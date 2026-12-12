# Documentation context index

## Human walkthrough checkpoint (2026-12-12)

[Walkthrough and local issues](human-walkthrough-2026-12-12.md). Current user feedback, preserved Astra model/Run comparison images, and local issues HW-01 through HW-11. Human motion, performance and validation/export UX remain open; other model walkthroughs are pending. Godot import succeeded and the reusable Deck launcher is documented.

Use this file to find the right source-of-truth document without loading the entire `docs/` tree.

Last structural rescan: 2026-09-15

Read `human-workflow.md` for the user workflow and code ownership map.

## LOD implementation (2026-10-24)

Static LOD budgets and a separate-copy preview/apply/cancel backend are implemented. Saved-preview recovery, explicit multi-mesh groups and Export workspace controls are implemented; experimental skinned preview/apply is implemented, with static GLB bundle export and a Godot direct-import probe implemented. Live UI/undo, skinned quality/export acceptance and engine LOD switching remain open. See [lod-workflow.md](lod-workflow.md).

Enabled-addon small-weight preservation resolves the default playback failures; all nine provider/clip pairs pass. Remaining shape coverage and visual/engine gates are tracked in [lod-workflow.md](lod-workflow.md#supported-small-weight-preservation-2026-11-03).

Contrasting Human Run, Canine Run and Avian Flight also pass both levels; structural GLB UV/material checks pass, while visual/corner fidelity remains open. See [contrasting review](lod-workflow.md#contrasting-shape-playback-and-surface-inventory-2026-11-03).

Paired imported LOD clay/checker/silhouette review tooling and sampled findings: [visual review](lod-workflow.md#paired-imported-lod-visual-review-2026-11-03). Artistic fidelity acceptance remains open.

Human per-face atlas reduction measurements and reproducible diagnostic: [atlas review](lod-workflow.md#human-atlas-reduction-measurements-2026-11-05). The two source projection collapses are repaired for fresh Human generation; reduction cell mixing and shading remain open.

## Test runtime

See [test-performance.md](test-performance.md) for CI timing evidence, coverage instrumentation and slow-test reporting.

## Current workflow and UI audit (2026-10-23)

See [workflow-acceptance-audit.md](workflow-acceptance-audit.md) for model/animation Modify, LOD, import/export and UI acceptance evidence. Human rig/clip work is merged; workflow and UX validation are active. LOD support and live UI review remain open. Required release gates are listed in shared-anatomy-alpha-plan.md (Required workflow release gates). Blender tests use pytest so function-based UI tests run alongside unittest classes.

## Active pre-alpha direction (2026-09-21)

Plan: [shared-anatomy-alpha-plan.md](shared-anatomy-alpha-plan.md). Shared anatomy construction with Human, Quadruped and Avian recipes, then a cross-provider animation quality pass, precedes alpha release hardening. Human, Quadruped and Avian now use shared resolved-anatomy contracts; canine contact gait and Godot playback checks are integrated, with final canine visual acceptance open and the documented Avian reference implementation complete. The plan supersedes older Human-only milestone sequencing.

## Shared anatomy implementation

- `anatomy-recipe-contract.md` — recipe seam and staged proof requirements.
- `shared-anatomy-implementation.md` — current shared-anatomy behavior and contact-driven gait integration, Blender upgrade steps, checkpoint commits, validation/review commands and remaining work.

## Current Human V2 integration (2026-09-20)

Create > Human is the single Human UI path. `HumanProvider` uses key `human` and
composes the mathematical surface builder, rig and shared body-control mapping.
The former static study option and experimental provider identity are removed.
See `human-workflow.md` for the workflow and code ownership map.

## Architecture and maintainability

- `architecture.md` — current architecture overview.
- `architecture-maintainability-review-2026-09-13.md` — stabilization review, risks, and architecture-freeze rationale.
- `component-architecture.md` — component model and ownership boundaries.
- `animation-architecture.md` — animation architecture.

Architecture remains frozen during Human V2 unless implementation exposes a concrete boundary problem.

## Current Human quality milestone

- `human-review-notes.md` � current user feedback: glute fullness, flat/long feet, and reported neck-to-glute deformation coupling.

- `human-v2-topology-plan.md` — Human V2 quality gates, semantic-control requirements and historical construction sequencing.
- `deformation-quality.md` — deformation quality expectations; deeper rig/weight work follows topology evidence.
- `human-1.0-closeout-audit.md` — prior Human milestone closeout; historical context, not current target state.

Current Human uses the mathematical surface and surface-aligned rig.
`visual-testing-integration.md` is the current implementation checkpoint; the
standalone pelvis and coarse-mesh refinement notes record earlier experiments.

## Model/LLM round-trip and Modify

- `cross-provider-acceptance.md` - Human/Canine/Avian operator, parameter, component-preservation and fresh-process persistence proofs; artistic acceptance remains open.
- `model-json-roundtrip.md` — model inspection and safe modification round trip.
- `semantic-modify.md` — semantic modification behavior.
- `artist-control-contract.md` — artist-control/ownership expectations.
- `editable-asset-workflow.md` — editable asset workflow.

Human V2 must preserve these workflows. Base topology supplies credible neutral anatomy; semantic Modify and JSON round trips supply character identity. Do not interpret anatomy-oriented construction as permission to bypass or reduce Modify.

## Product and release state

- `roadmap.md` — roadmap and sequencing.
- `production-readiness-checklist.md` — production readiness criteria.
- `pre-release-scope-checkpoint.md` — pre-release scope checkpoint.
- `publish-readiness-audit.md` — publish-readiness audit.

## Export/engine behavior

- `godot-model-test-launcher.md` - reusable GLB viewer template and Project Deck button; model selection, isolated projects, import/startup logs.

- `human3-godot-import.md` - December 12 export transfer into TestGame2, successful import/load probe, and manual visual testing steps.

- `targets.md` — destination behavior.
- `target-verification.md` — target verification evidence.
- `production-character-roundtrip.md` — production character round-trip expectations.

## UI/UX

- `ui-ux.md` — UI/UX direction.
- `post-modify-ui-audit.md` — UI audit after modification workflow.
- `ui-overhaul.md` and `ui-ux-create-components.md` — narrower historical UI work.

Final UI/UX polish remains behind the current Human quality gate unless a concrete workflow blocker requires otherwise.

## Reading rule

Prefer the current plan/audit over older milestone notes when they conflict. Historical docs remain useful for rationale, but should not silently override current implementation or tests.
