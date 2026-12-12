# Provider walkthrough follow-up — December 12, 2026

Continuation of [Human walkthrough and local issues](human-walkthrough-2026-12-12.md), merged in #398. Evidence is owner-reported live testing and screenshot observations, not independently reproduced acceptance. Repository baseline for this documentation is main `c4c40fb`; the exact installed ZIP/commit, saved fixtures and destination playback evidence still need recording. The exported Avian model context identifies add-on 0.9.0; do not assume all samples use the same build.

## Reported outcomes

| Provider | Model / external Modify | Animation | Workflow / destination |
| --- | --- | --- | --- |
| Human | Base acceptable as an alpha starting point; owner reports limited meaningful Modify expressiveness. | Existing HW-01 / HW-09 motion acceptance remains open. | Godot import reported in earlier walkthrough. |
| Quadruped | LLM model changes visibly useful, but a ring/ridge around the modified muzzle was observed. | Baseline motion usable; LLM refinement worked well in owner review. | Remaining workflow and Godot import reported successful. |
| Avian | Low-poly appearance; eagle-oriented parameter changes altered proportions without producing a convincing eagle. | Procedural Flight works; LLM flight refinement works but subtle; custom Alert and Threat Display works well. | Remaining workflow and Godot import reported successful. |
| Box / static | Testing started; Box-to-rock proof not yet reported. | Not applicable for ordinary static assets. | Static LOD preview blocked by selection error (#399); export/LOD switching acceptance pending. |

The three deforming-provider walkthroughs have new evidence; HW-11 remains open for static proof and unrecorded acceptance criteria. Successful import is not proof of destination playback of every clip, all targets, or LOD switching.

## Follow-up register

### PW-01 — Static LOD preview mesh selection (P1, pre-alpha)

Tracked in [#399](https://github.com/jhodges0845/Asset-Assistant/issues/399); related HW-05, HW-06 and #220.

**Reproduction:** during Box walkthrough, open static LOD preview, select a level, confirm OK. Error asks user to choose one static mesh. Owner could not identify a way to select it in the workflow. Exact selection and workaround remain unverified.

**Investigate/accept:** resolve the active asset's eligible source mesh; make explicit source choice available when ambiguous; retain selection through dialog confirmation and revalidate. Keep explicit multi-mesh grouping, preview copies, apply/discard, ownership and eligibility boundaries. Add regression coverage for generated and imported static assets, root/mesh selection and invalid selections. Retest live Blender, validation, export, Godot import and actual LOD switching; use sufficiently detailed geometry for reduction tests. Do not claim reduction itself is broken without reproduction.

Start: `blender_adapter/lod_ui.py`, `tests/blender/test_static_lod.py`, [LOD workflow](lod-workflow.md).

### PW-02 — Human/Avian model expressiveness and Avian geometry (proposed Beta quality track)

Related #236 and HW-09. Human and Avian need richer geometry and supported controls, not merely larger numerical changes. Avian inspection v3 exposes five global parameters, shape/scale region targets without detailed argument schemas, and non-executable plumage operations. The eagle request conservatively changed only supported proportions. Owner found the result insufficiently distinctive.

Investigate higher-quality editable Avian geometry, head/beak curvature, neck/chest, wing shape/feather detail, feet/talons, and Human anatomy/facial/hand/foot controls. Publish supported arguments, enums/ranges and meaningful model-state measurements as capabilities actually become executable. Test recognizable requested silhouettes, predictable previews, and preservation of unrelated artist-owned data. Do not invent unsupported operations or equate successful JSON import with visual success.

### PW-03 — Quadruped muzzle ridge (quality defect, triage before alpha)

Related #236. Owner noticed a ring around the modified muzzle. Screenshots are unmatched; abrupt regional displacement, falloff, normals and smoothing are hypotheses, not established causes.

Capture original/modified fixture and matched views, inspect topology and deformation across the affected boundary; add regression evidence. Prefer localized, preservation-aware corrections, not blanket smoothing of intentional features. If purely cosmetic and explicitly accepted for alpha, schedule broader quality work for Beta; investigate any recurring corruption or rig/weight damage before release.

### PW-04 — New custom animation is a validated use case (UX follow-up)

Related #231. Owner reported that the Avian Alert and Threat Display worked well: standing/scan, raised/spread wings, threat stance and recovery. It was authored from the flight context against the same exported 16-bone rig, rather than just changing flight timing. Eagle Flight Loop worked but differences were subtle. This is positive live evidence that LLM-authored new behavior is useful even with a simple base model.

Proposed Beta UX: clearly distinguish **Refine existing animation** from **Create custom animation**, potentially sharing the same JSON round-trip. Preserve original Actions, exact rig compatibility, new-clip defaults and validation. Retain generic input/output fixtures and matched continuous playback for regression/showcase; independently verify destination clip playback. No UI implementation or final quality acceptance is claimed here.

## Release scope

Record model-quality expansion as a proposed Beta track, not a silent change to the current roadmap's visual gates. The owner must explicitly accept or defer any remaining baseline quality limitation; Human Walk/Run, static LOD, remaining destination/matrix/artist-control tests, CI, independent review and explicit release approval stay open as applicable. This document does not authorize a release or assert any defect is fixed.

## Next

Resolve #399 alongside HW-05/HW-06, finish the Box/static walkthrough, collect reproducible artifacts and update #220, #231 and #236 with actual acceptance results. See [acceptance audit](workflow-acceptance-audit.md) and [production readiness checklist](production-readiness-checklist.md).
