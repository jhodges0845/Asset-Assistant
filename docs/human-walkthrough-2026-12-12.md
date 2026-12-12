# Human walkthrough — December 12, 2026

User review checkpoint and local issue register. These are reported observations,
requested UX changes, and follow-up investigations, not implemented fixes.
Local issue IDs below are not GitHub issue numbers. No remote issues were created.

## Outcome and scope

- **Generation:** works; the user considers the base Human “not a bad model for alpha.”
  This is positive baseline feedback, not acceptance of every shape or the release.
- **Motion:** Walk and Run look unnatural. Run reads as a faster Walk rather than
  convincing running. Human motion artistic acceptance remains open despite
  previous numerical contact, closure, and export checks.
- **Workflow:** Components readiness, operation feedback, LOD relevance/order,
  validation discoverability, and repeated validation are the main UX concerns.
- **Performance:** the user observed approximately 93% GPU utilization, principally
  the 3D engine, on an older AMD Radeon R7. Pausing animation helped. Generation
  and adding a rig also felt slow. No timings or profiler capture were supplied.
- **Godot:** the user reports import succeeded. Remembering the procedure was a
  friction point; the reusable Project Deck action now addresses repeatability.
- **External Modify:** the user asked Astra to change the exported model JSON
  toward Maxine and supplied model and Run before/after comparisons below.
  Character likeness and motion quality have not been signed off.
- **Other models:** walkthroughs remain pending; do not infer their acceptance
  from the Human review or earlier automated probes.

Repository HEAD when recorded: `ee8e336`, with local documentation/viewer changes.
This does **not** identify the installed add-on build or recipe used in the
screenshots. Earlier session tools used Blender 5.2.1 and Godot 4.7.2 .NET;
the exact walkthrough asset, installed ZIP revision, rig/clip age, parameters,
viewport settings, and animation playback rate still need recording.

## Evidence: Astra / Maxine comparison

User-supplied screenshots copied unchanged from the chat attachments into the
repository. In both composites, **After LLM Modify is left; Before is right**.

![Model before/after Astra modification](reviews/2026-12-12-human/astra-model-before-after.png)

The model comparison shows a changed silhouette and visible surface banding or
segmentation in the modified view. Camera framing, scale, and pose are not matched;
rig overlays obscure parts of the surface. This is a visual investigation lead,
not proof of broken topology, skinning, or a particular operation causing damage.
No Maxine reference, input/output JSON pair, or saved Blender scene accompanied it.

![Run before/after Astra modification](reviews/2026-12-12-human/astra-run-before-after.png)

The Run comparison preserves two posed views with visible arm/posture differences.
A still cannot establish cadence, contact timing, flight, foot sliding, or whether
Run is merely time-scaled Walk. Use continuous matched playback for that decision.

## Local issues

Priorities are proposed triage order: P1 affects the current walkthrough directly;
P2 needs scope/acceptance work. All entries are open unless explicitly marked otherwise.

### HW-01 — Human Walk and Run lack natural motion (P1)

**Report:** both clips look unnatural; Run looks like faster walking.

**Investigate:** reproduce the user's saved asset and also fresh generated clips;
record recipe/build, body parameters, strength, FPS, and playback mode. Compare
matched front/side/three-quarter videos over several cycles. Assess stance/flight,
stride, cadence, pelvis/torso response and arm swing. Separate low-frame-rate
playback from authored motion quality; do not assume an old clip or GPU load is
the sole cause. Existing sampled checks do not override this artistic feedback.

**Acceptance:** user approves continuously played Walk and visibly distinct Run on
the baseline and modified Human; applicable contact, closure, deformation and
GLB switching regressions still pass. Preserve artist Actions and require explicit
regeneration when adopting generator changes.

**Start:** `object_core/providers/human_gait.py`, `scripts/review_human_motion.py`,
`tests/blender/test_human_locomotion.py`, `tests/blender/test_human_contact.py`,
`tests/blender/test_human_glb_playback.py`, [Human review notes](human-review-notes.md).

### HW-02 — Components readiness is unclear (P2)

**Request:** if Components is not ready, show **Coming Soon** instead of its current
content. This is conditional; do not label all components unimplemented without
auditing supported generation/adoption/persistence behavior.

**Acceptance:** audit each exposed capability, retain genuinely supported workflows,
and replace unavailable portions with a clear Coming Soon state. No dead-end or
misleading controls. Preserve existing artist components and ownership contracts.

**Start:** `blender_adapter/workflow_ui.py`, `components.py`, `hair_component_ui.py`,
`clothing_component_ui.py`, `component_adoption_ui.py` (all under `blender_adapter/`),
[component architecture](component-architecture.md).

### HW-03 — Animation playback / viewport GPU saturation (P1 investigation)

**Report:** Radeon R7 3D load around 93%; animation/app lag; pausing helps.
High utilization is an observation, not a measured root cause or proof of an
add-on regression. The session also involved Blender and Godot viewers; capture
per-process usage and whether other 3D windows are running.

**Acceptance:** capture repeatable frame-time/FPS and CPU/GPU baselines with playback
on/off, fixed viewport settings, mesh counts, and only the necessary 3D app open.
Compare viewport rendering, rig/deformation evaluation and UI overhead. Document
an actionable low-end-hardware setup or measured improvement without changing
asset fidelity silently or bypassing the canonical workflow in a fastpath.

**Start:** `blender_adapter/ui_fastpath.py`, [test performance](test-performance.md),
the Human motion review scripts. Headless test speed alone is not viewport evidence.

### HW-04 — Generation and rig creation need visible progress (P1)

**Report/request:** model generation and adding a rig lag; show progress/loading.

**Acceptance:** benchmark the actual operations separately from GPU playback;
provide prompt busy feedback, useful operation/stage text, completion and error
feedback. Use progress where measurable rather than fabricated percentages.
Verify feedback actually paints during work in Blender's UI, prevent repeated
activation, and leave failure/cancellation recoverable where supported.

**Start:** Create/Rig operators reached through `blender_adapter/workflow_ui.py`
and `workspace_panel_host.py`. Preserve existing mutation/ownership boundaries.

### HW-05 — Show only applicable Static or Skinned LOD controls (P1 UX)

**Request:** static controls only for static objects; skinned controls only for
skinned objects. Resolve actual asset/skin eligibility, not provider name alone.

**Acceptance:** static and skinned selections expose the applicable controls;
mixed, unsupported, or ambiguous selections explain eligibility instead of
offering the wrong operation. Selection changes refresh correctly. Keep skinned
LOD's experimental/alpha scope explicit; visibility is not quality acceptance.

**Start:** `blender_adapter/lod_ui.py`, `tests/blender/test_static_lod.py`,
`tests/blender/test_lod_skin.py`, [LOD workflow](lod-workflow.md).

### HW-06 — LOD belongs before final validation (P2 design)

**Request:** put LOD above Validation, or move Validation to its own top navigation
button so final checks follow the work. These are alternatives, not two mandates.

**Acceptance:** agree a clear prepare/LOD -> validate -> export sequence and verify
it in the live UI. Do not introduce a broad navigation rewrite without deciding
which alternative solves the walkthrough. Edits after validation must still trigger
appropriate freshness checks.

**Start:** `blender_adapter/workflow_ui.py`, `lod_ui.py`, `presentation_registry.py`,
`tests/blender/test_export_workflow_ui.py`.

### HW-07 — Export prerequisite is not discoverable (P1 UX)

**Report:** the user did not realize Validation was required before export.

**Acceptance:** Export states why it is blocked and presents the next validation
action beside that explanation; distinguish never validated, failed, and stale.
Show successful readiness and relevant blockers clearly. Validate the journey
from a fresh asset. Do not remove validation gating to make export appear easier.

**Start:** `blender_adapter/workflow_ui.py`, `validation.py`, `targets.py`,
`tests/blender/test_export_workflow_ui.py`, `tests/blender/test_export_workflow.py`.

### HW-08 — Validation apparently resets without a clear reason (P1 investigation)

**Report:** after a little time the user must re-run validation before exporting
again. No exact interval or intervening actions supplied; a time-based expiry
has not been established.

**Investigate:** log validation state and invalidation reason across waiting idle,
animation playback/frame changes, selection/navigation changes, repeat export,
and actual model/rig/clip/material/LOD/target edits. Establish which changes alter
the validated scope before changing invalidation policy.

**Acceptance:** unchanged relevant asset/export state stays ready across idle time
and repeat export; meaningful changes invalidate with a visible reason. Harmless
navigation must not unnecessarily discard readiness. Add a regression for the
reproduced trigger, retaining the fresh-validation export requirement.

**Start:** `blender_adapter/workflow_ui.py`, `ui_fastpath.py`, `validation.py`,
`targets.py`, export workflow tests. Trace the canonical validation owner before
modifying cache behavior; no independent validation logic in fastpaths.

### HW-09 — Reproduce and assess Astra's Maxine model/Run changes (P2)

**Evidence:** the two screenshots above; user requested Maxine-oriented JSON edits.
No explicit user verdict on likeness or the modified Run was supplied.

**Acceptance:** retain original inspection and returned change JSON, prompts/reference
if available, and saved before/after assets; confirm preview/apply results and
unsupported-operation messages. Compare matched neutral views and continuous Run,
inspect visible surface transitions, and obtain the user's likeness/motion verdict.
Preserve artist meshes, rigs, clips, and explicit preview/apply. Do not rerun an
older Maxine experiment based only on these stills.

**Start:** [Model JSON round trip](model-json-roundtrip.md),
[cross-provider acceptance](cross-provider-acceptance.md), Human review notes.

### HW-10 — Repeatable Godot import testing (addressed locally)

**Report:** import succeeded but the steps were hard to remember.

**Delivered in this session:** a clean Human Import Test project and a reusable
viewer/template; Project Deck Asset Assistant slot 9 is **Test GLB in Godot**.
It chooses an embedded GLB, copies it to a separate test project, imports/checks
startup, and opens Godot 4.7.2 .NET. Animated and animation-free startup checks
passed, including Windows PowerShell 5.1. Live use of the installed Deck chooser
and walkthroughs of other exported models still need user confirmation.

**Evidence/instructions:** [Human import](human3-godot-import.md),
[reusable model test](godot-model-test-launcher.md). Successful import does not
close motion quality, visual fidelity, performance, or engine LOD acceptance.

### HW-11 — Complete other model walkthroughs (pending)

Repeat the same generate -> Modify -> rig/animate where applicable -> components
readiness -> LOD -> validate -> export -> Godot sequence for Canine/Quadruped,
Avian, and the applicable static assets. Record build, parameters, timings,
screenshots/videos, supported/unsupported controls, and remaining blockers.
Do not mark this complete from Human results or automated provider tests.

## Next handoff

First capture reproducible evidence for HW-01, HW-03, and HW-08. UX work can start
with the concrete requirements in HW-04/05/07; HW-02 and HW-06 require readiness
or layout decisions. Preserve the baseline alpha-positive feedback while keeping
motion acceptance open. Update issue status here as work lands; avoid duplicating
this entire register into context indexes. This turn changes documentation and
evidence only, not add-on behavior or release status.
