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

**This was a sampled structural checkpoint, not continuous animation
acceptance.** By itself it does not establish interpolated movement, native Action
playback or velocity/acceleration bounds, Blender export/import, Godot
playback, visual quality, or arbitrary-size coverage. Prior experimental
transport checks identified precision and resampling failures; those gates
remain open. Managed animation and engine/LOD export for the v17 preview
remain disabled. The existing v16 workflow is unchanged. Track remaining
work in [#413](https://github.com/jhodges0845/Asset-Assistant/issues/413).

## Standard Walk playback checkpoint (2026-12-28)

One private Standard Walk Action at 24 fps has now passed the following
engineering checks on the standard v17 preset. These Walk results do not
qualify any other body/gait combination by inference. The separately tested
Standard Trot is recorded below.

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
  and the loop (maximum observed skin error 0.000183 cm). This was a sampled
  diagnostic only; the default import is still unqualified.

The private engineering Action is not available from Generate/Animate in the
preview. Managed animation and engine/LOD export remain deliberately disabled;
remaining gait playback, supported target import, and consolidated visual
acceptance must still pass before alpha. No change to the v16 workflow.

## Standard Walk private scalar transport checkpoint (2026-12-28)

A separate private engineering operator reproduced the exact Standard Walk
Action on a freshly generated and rigged v17 standard preset. Guarded
selection, save/reopen, neutral detachment and reselection passed; unsupported
recipes, edited geometry/keys and artist-owned Actions were refused. The
normal preview animation and export operators remain disabled.

A fresh stock Blender GLB export from the saved/reopened private Action,
using a temporary export copy with zero time origin, produced byte-identical
raw fixture data: all 99 accessors and 88 cubic-spline motion channels.
Deterministic balanced 16-bit normalized weights recomputed from those new
bytes also reproduced the previously qualified transport fixture exactly:
all 14,032 exported vertex weight rows retained their influence IDs and summed
to 65,535 in integer representation. The original Blender mesh and Action were
not modified.

An explicit private Godot 4.8 scalar companion evaluates the source timeline
without stock key resampling and performs skin position calculations in binary64,
with a final binary32 position conversion. For this exact standard Walk fixture:

- All 37 exact-law and 517 native phase-aligned actual renderer skin comparisons
  passed; largest observed native comparison error was below 0.000022 cm.
  The start/end mesh and repeated loop matched exactly.
- Directed continuous positional proof covered all 13,036 endpoints and 13,035
  intervals for one period. The transport upper bound is 0.000105 cm (below the
  frozen 0.0002 cm allowance); combined with the previously certified law and
  lookup bounds it is below 0.000873 cm, within the unchanged 0.001 cm gate.
- The freshly exported byte-identical fixture passed an actual renderer smoke at
  the prior near-end lookup failure phase and the loop. Positions, source
  topology, UVs, influence rows, materials and the encoded normal/tangent
  representation were verified; continuous appearance/normal quality is not
  established by the positional proof.

This qualifies the exact private Standard Walk engineering fixture, not
ordinary stock GLB playback, a supported managed export option, arbitrary
shapes or other gait/preset combinations. The scalar renderer
companion is not the stock Godot AnimationPlayer workflow. Managed v17 animation
and export remain disabled, and owner visual acceptance and issue #413 remain
open. No change to existing v16 assets.

## Standard Trot private playback and scalar transport checkpoint (2026-12-29)

A second exact engineering fixture, Standard Trot on the same v17 standard
preset, completed native playback and private scalar-companion transport
independently of the Walk qualification. The 24 fps Action runs for 0.72 s,
with 308 free-handle Bézier curves and 246,631 scalar keys preserved exactly
on save/reopen. All 515 native phase samples and independent surface audits
passed, with exact evaluated mesh/transform loop-end parity, no folds or
unwanted contacts, and maximum stance-sole position error below 0.00002 cm.
All 10,616 dense native numerical samples, 3,199 physical corrective-motion
derivative intervals and four contact events passed the existing gates.
The maximum dense native skin error was below 0.000021 cm (allowance 0.0002 cm).
The derivative enclosures cover the defined corrective quantities, not exact
C1/C2 equality of every stored bone channel.

Fresh stock Blender GLB export from the reopened Action preserved the 88
cubic-spline channels and exact normalized time-origin shift; static geometry,
indices, UVs, joint identities and bind data matched the Standard Walk fixture.
The same deterministic balanced 16-bit weight representation was recomputed
from the newly exported data. Actual Godot 4.8 direct-source-time scalar-companion
renderer verification passed 35 representative, 515 structural and 10,616
dense sampled poses, including actual encoded normal/tangent readback; the
maximum dense transport error was below 0.000021 cm. Directed proof covered
8,953 endpoints and 8,952 intervals. The continuous transport upper bound is
0.000092 cm, within the unchanged 0.0002 cm numerical allowance; combined
positional error is below 0.000888 cm, within the unchanged 0.001 cm gate.

Loop semantics were checked separately: the exact stored raw endpoint
(approximately 0.720000029 s) and actual wrap at the nominal 0.72 s duration
and second loop match the start bones, mesh, normals and tangents bitwise.
Non-looping evaluation at nominal 0.72 s differs by about 0.000003072 cm,
well below the existing 0.001 cm seam gate; it is not an exact stored endpoint
and is not claimed to be bitwise identical. Neither duration nor gate changed.

These two Standard fixtures do not qualify other presets. Subsequent
independent Compact and Tall evidence is recorded below.

## Compact Trot private playback and scalar transport checkpoint (2026-12-29)

The exact Compact Trot fixture passed native playback on the compact v17
preset independently of Standard Trot. The 24 fps, 0.72 s Action retained
308 free-handle Bézier curves and 246,631 scalar keys exactly on save/reopen.
All 515 native phase samples and independent surface audits, 9,643 unique
dense native samples, 3,199 corrective-motion derivative intervals, and four
contact events passed the original gates. The evaluated loop is exact and
the surface audits found no folds or unwanted contacts.

Fresh raw GLB export preserved the 88 cubic channels, static geometry,
joint identities and bind data; balanced weights were independently
recomputed for all 13,900 exported vertex rows. In this fixture two
constant raw pelvis rotation channels are optimized away by the ordinary
importer. The private scalar companion instead retains all raw channels.
Actual Godot 4.8 renderer comparisons passed 35 representative, 515
structural and all 9,643 dense poses, including the sampled encoded
normal/tangent checks. The dense renderer positional error was below
0.000019 cm. Directed transport proof covered 8,630 endpoints and 8,629
intervals, with upper bound below 0.000093 cm (allowance 0.0002 cm);
the combined bound is below 0.000890 cm (gate 0.001 cm). The full numerical
allowance is preserved.

The stored raw endpoint and the nominal 0.72 s wrap and second loop are
bitwise exact for bones, mesh, normals and tangents. Non-looping evaluation
at nominal 0.72 s differs by less than 0.000003 cm, within the existing
seam gate rather than bitwise exact. These results qualify the exact private
fixture, not normal stock Godot playback.

## Compact Walk native playback checkpoint (2026-12-29)

The compact Walk Action at 24 fps (1.2 s) retained 308 free-handle Bézier
curves and 260,183 scalar keys exactly on save/reopen. All 517 native phases
and independent evaluated-surface audits, 12,308 unique dense native samples,
3,375 corrective-motion derivative intervals and eight contact events
passed. Loop evaluated mesh/transform endpoints are bitwise exact; the
surface audits found zero folds and unwanted contacts. The maximum dense
native numerical skin error is below 0.000019 cm. Directed curve and actual
time-lookup bounds plus the full unchanged 0.0002 cm numerical allowance
are below the 0.001 cm positional gate. Export and scalar-companion transport
of this fixture are a separate qualification still in progress.

## Tall Walk alternate deterministic source-phase checkpoint (2026-12-29)

Ordinary interpolated Action playback for the Tall Walk fixture remains
unqualified: the corrective acceleration limit failed on the stock path.
An alternate private source-law companion evaluates the same frozen
motion directly instead of relying on those stored curves. It is not
ordinary Blender Action playback or stock GLB import.

In the alternate path, all 549 historical evaluated poses and 2,148
specified physical windows passed actual and independent directed checks
in Blender and Godot. Godot also passed all 16 binary64 threshold-neighbor
witnesses and a regular witness (566 samples total), with exact raw loop
and final mesh cast. Directed historical corrective angular acceleration
is below the unchanged 750 limit for all four limbs. A separate continuous
value-graph proof covered the complete phase domain, including 15 internal
chart boundaries and eight threshold-root unions. The fixed-build
deterministic binary64 source-phase transfer proof bounds graph and cast
error below 0.000035 cm (allowance 0.0002 cm). The private Godot companion
also passed 121 renderer-backed integer-tick frames on a clean saved scene
reopen, with exact loop and phase endpoint parity.

These are exact source-phase numerical and historical physical proofs for
one private Tall Walk fixture. They do not establish derivatives across
threshold jumps, arbitrary wall-time mapping, real-time performance,
ordinary Action or stock GLB transport, or a supported product entry point.

## Remaining qualification

Three exact private native/GLB scalar-companion fixtures are qualified:
Standard Walk, Standard Trot and Compact Trot. Compact Walk native playback
has passed; its export/transport remains open. Tall Walk's alternate
private source-phase companion has separately passed its scoped numerical
and historical physical/renderer checks, while ordinary Action playback
remains unqualified. Tall Trot requires independent qualification.
Supported managed animation/export, target-engine and other-asset regression,
continuous visual/normal quality, and consolidated owner visual acceptance
remain open. Managed v17 animation/export remain disabled, v16 assets are
unchanged, [#413](https://github.com/jhodges0845/Asset-Assistant/issues/413)
remains open, and no alpha release is approved.
