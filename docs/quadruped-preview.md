# Experimental Quadruped Preview

This is a separately versioned, opt-in **neutral and manual rig preview**, not a replacement for the existing Quadruped. In Create, choose Experimental Quadruped Preview and one of the three qualified body presets (standard 70 × 55 × 24 cm, tall 76 × 72 × 17 cm, compact 64 × 46 × 31 cm). Head/tail lengths are fixed at 24/35 cm. Generate creates a new asset; it never replaces your current asset. Rig adds 52 ordinary bones and normalized, at-most-four vertex influences. You can pose the editable rig manually. Save/reopen in the version that created it. Earlier add-on versions cannot interpret the preview's recipe as the legacy quadruped.

Modify can switch between the same three presets while the generated mesh and rig remain untouched. Preview rejects unowned or edited inputs rather than overwriting an artist's work; keep a separate generated copy when customizing. Semantic shape profiles, generated Idle/Walk/Run, managed animation JSON, managed engine/LOD export, and arbitrary dimensions are not qualified for this experimental preview. The original Quadruped and all existing assets retain their existing workflow and v16 recipe. Issue #413 remains open for animation, transport and visual acceptance.

## Structural gait checkpoint (2026-12-28)

The experimental v17 rig passed direct-pose engineering checks on the three
supported presets, using the full connected character, 52 ordinary bones and
unchanged neutral geometry. The proposed Walk is a four-beat cycle (1.2 s,
65% stance); Run is a diagonal trot (0.72 s, 40% stance). The requested
stride is 25% of body height for Walk and 40% for Trot. These are engineering
fixtures, not generated animation features in the current preview.

| Preset | Walk poses | Trot poses | Minimum proximal stretch ratio (Walk / Trot) | Maximum proximal stretch ratio (Walk / Trot) |
| --- | ---: | ---: | --- | --- |
| Standard | 517 | 515 | 0.8324 / 0.7748 | 1.1919 / 1.2031 |
| Tall | 517 | 515 | 0.8058 / 0.7615 | 1.1894 / 1.2018 |
| Compact | 517 | 515 | 0.8290 / 0.7706 | 1.1918 / 1.2031 |

All 3,096 sampled poses passed both the native Blender 5.2.1 mesh/rig checks
and an independent evaluated-surface audit. Each cycle includes the 513
uniform phase samples and additional non-grid contact-event phases. At each
pose, gates included retained and static geometry, actual bone lengths,
paw target and stance support, unchanged UV/topology/material assignment,
both legal quad triangulations, positive area, proximal material stretch
0.75–1.30, global stretch 0.55–1.55, tangential/normal corrective motion
within 2%/1% of body height, no nonadjacent contacts or folds, and certified
cross-region clearance of at least 0.02 cm. Across all six cycles the
largest reported direct-pose paw target error was below 0.00002 cm. First
and last evaluated meshes and transforms matched exactly for each cycle.

**This is a sampled structural checkpoint, not continuous animation
acceptance.** It does not establish interpolated movement, native Action
playback or velocity/acceleration bounds, Blender export/import, Godot
playback, visual quality, or arbitrary-size coverage. Prior experimental
transport checks identified precision and resampling failures; those gates
remain open. Managed animation and engine/LOD export for the v17 preview
remain disabled. The existing v16 workflow is unchanged. Track remaining
work in [#413](https://github.com/jhodges0845/Asset-Assistant/issues/413).

## Standard Walk playback checkpoint (2026-12-28)

One private Standard Walk Action at 24 fps has now passed the following
engineering checks on the standard v17 preset. These results do not qualify
the other five body/gait combinations for interpolated playback.

- The saved and reopened Action retained 308 free-handle Bézier curves and
  313,621 scalar keys exactly. Its 517 frozen phase samples passed the native
  capture checks and independent evaluated-surface audit, with exact loop-end
  mesh/transform parity, zero mesh folds or unwanted contacts, and maximum
  stance-sole position error below 0.00002 cm.
- The adaptive curves passed the continuous approximation enclosure and
  15,419 independent dense native numerical samples. The maximum sampled
  native-to-certified-curve skin error was 0.000021 cm, below the 0.0002 cm
  numerical allowance. All 4,069 continuous physical corrective-motion
  speed/acceleration interval checks and eight contact events passed. This is
  a bound on the specified corrective quantities, not an assertion of exact
  C1/C2 continuity for every stored bone channel.
- Private stock GLB export of the same Action with its time origin normalized
  to zero preserved the 88 cubic-spline translation/rotation channels and
  passed the 517 phase-aligned raw skin comparisons. Godot 4.8's default 30 Hz
  import resampled the tracks and failed the 0.001 cm skin gate. One explicit
  3200 Hz diagnostic passed all 517 sampled renderer-backed skin comparisons
  and the loop (maximum observed skin error 0.000183 cm). Continuous
  transport/renderer error qualification is still open; this is not a supported
  shipping import profile or a completed export gate.

The private engineering Action is not available from Generate/Animate in the
preview. Managed animation and engine/LOD export remain deliberately disabled;
remaining gait playback, supported target import, and consolidated visual
acceptance must still pass before alpha. No change to the v16 workflow.
