# Avian recipe 17 review

Status: bird implementation pass completed on 2026-10-17 for the documented
stylized reference family. This is not a claim of arbitrary-species coverage or
final alpha release acceptance. Human feedback remains deferred.

## Delivered behavior

- Connected raised torso, clawed three-forward/one-rear toes, articulated wing
  chains, height-aware shoulders and torso-anchored collars.
- A broad, thin tail fan and tapered beak; torso, neck and head retain their
  established profiles. Recipe 17 retains 312 vertices, 326 faces and 16 bones.
- Folded Idle/Walk wings. Walk has alternating weighted-surface contact,
  support-timed body compression, head counter-motion and tail follow-through.
- Swing lift saturates at strength 1 (3.5% body height) to avoid folding the ankle
  into the shin. Strength still increases stride within the canonical reach bound.
- Flight has symmetric articulated wing strokes, body/neck/tail response, bounded
  wing excursion and 64 intervals per cycle. Strength above 1 increases body/tail
  response without doubling the wing excursion into self-intersection.
- Idle, Walk and Flight remain separate editable actions with preserved ownership,
  export naming and explicit regeneration. No takeoff, landing or Avian Run.

## Reviewing the revised Walk (#415)

On a freshly generated recipe-17 bird, the Walk selector was playing the correct
action: at default strength each foot traveled only 1.07 cm fore/aft. Newly
generated Walk actions now cover 2.68 cm on the default bird in the same 1.2 s.
They retain the half-cycle offset and 65% stance duty factor, with small
support-timed fore/aft and vertical body movement. The shin-clearance and reach
bounds can limit strong steps on particular proportions. Foot clearance is not
artificially increased to exaggerate the impression of travel. Idle, Flight,
geometry and saved actions are unchanged; use a fresh bird or explicitly
regenerate the generated Walk, not an artist-edited action.

The alternating support and short double-support intervals are informed by
[observed quail walking](https://doi.org/10.1016/j.zool.2011.07.002), not copied
animation or a species-specific timing target. At 24 and 30 fps in Blender
5.2.1 both feet alternated, reached about 0.72 cm at swing apex and closed the
loop. In all 24 documented shape/strength Walk cases (127 intervals) there
were no detected non-adjacent crossings. The supported foot's reference-travel
compensated displacement stayed below 0.001 cm. These are sampled engineering
checks, not artistic acceptance. Compare front and side playback before alpha.

## Evidence and acceptance bounds

The earlier recipe-17 baseline matrix covered default, contrasting, compact-wide, tall-narrow,
long-low, short-wing, long-wing and small shapes. Idle/Walk/Flight at strengths
0.1/1/2 all pass 127-interval checks: 72 cases, no detected non-adjacent crossings,
zero sampled loop closure error. Across Walk cases, minimum foot height is
0.019602 cm and maximum reference stance drift is 0.000652 cm. Idle soles stay
stationary. The former tall-narrow strong-Walk leg defect is resolved.

All eight shapes also pass 17 diagnostic compact-fold positions. Eased quaternion
blends between actual Idle phase 0 and Flight phase 0.25 pass 64-interval checks
at three strengths, with matching endpoint geometry. Reversing this same pose
path gives the corresponding return blend. This is a tested transition path,
not an automatic state machine or a guarantee for arbitrary source/target phases.
`scripts/review_avian_transition.py` creates isolated diagnostics without changing
artist actions or NLA. Takeoff/landing remain outside the milestone.

Three-cycle four-view MP4s and editable scenes exist for both reference shapes
and all three clips. Rendered phase sheets and closer neutral/folded views were
inspected. The result is intentionally a coarse stylized bird with a readable
beak, breast, folded/extended wing distinction, tail fan and grounded feet;
individual feathers, eyes/facial detail and species-specific art direction are
not represented by these quality checks. Flight is an airborne in-place cycle;
place the character above terrain when playing it in a scene.

Godot 4.7.2 source-grid playback passes Walk/Idle/Flight/Idle switching over three
cycles on default and contrasting shapes. Maximum bone-head error versus Blender
is 0.000030 cm / 0.000057 cm, below the unchanged 0.002 cm gate. Imported clips
require explicit destination looping and retained reset tracks. This proves
skeletal playback, not destination rendered-skin parity or Unity runtime playback.
GLB/FBX structural exports pass. Shared canine Godot harness playback is also
regression-checked.

Automated validation: 47 Avian core tests, 27 Avian Blender tests and 5 architecture
tests. Portable semantic Modify, topology, weights, action switching and export
contracts are retained. Cross-provider external JSON/preview/apply acceptance,
shipping performance and release hardening remain their own milestones.

## Regeneration

For an existing recipe-16 bird, explicitly regenerate geometry for the beak/tail
fan, rebuild generated weights and regenerate Walk/Flight. Rest joint locations
and bone names are unchanged from recipe 16; no automatic artist-data replacement
is performed. Older assets still need the applicable earlier geometry/rig rebuilds.

## Reproduce

Run these scripts in Blender background mode with `--python-exit-code 1`, passing
script arguments after `--`:

- `scripts/review_avian_matrix.py --output REPORT.json`: complete 72-case matrix.
- `scripts/review_avian_gait.py --sample contrasting --intervals 127 --output REPORT.json`:
  schema 8 actual Idle/Walk/Flight report; `--clips` selects a subset.
- `scripts/review_avian_transition.py --sample contrasting --output REPORT.json`:
  canonical folded-to-Flight blend.
- `scripts/create_avian_motion_review.py --gait flight --sample contrasting --output REVIEW.blend --render --stills`:
  three-cycle scene, MP4 and four phase sheets. Also supports idle/walk.
- `scripts/export_avian_godot_review.py --sample contrasting --output FRESH_DIRECTORY`:
  shared destination fixture. Run Godot headless against that directory with
  `--script review.gd -- --source-aligned`. The shared harness retains historical
  canine fixture filenames; its oracle identifies the Avian provider and clips.

Local ignored evidence is under `artifacts/shared-anatomy/`: `avian17-matrix.json`,
`avian17-final-tests.log`, `avian17-{default,contrasting}-{idle,walk,flight}.blend`
and adjacent MP4/phase sheets, plus `avian17-godot-dense-{default,contrasting}`.
Numerical checks sample time and detect surface crossings; they do not establish
continuous collision freedom, containment clearance or arbitrary edited weights.

## Semantic chest motion review

The repaired powerful-chest profile has a separate action-sampling matrix. Use
`review_avian_matrix.py --output REPORT.json --chest-amounts 0.6 1.5` for all eight
canonical shapes, or add `--samples default contrasting`. The sampler applies the
edit through the existing planner before generating Actions, preserving weights.
See `cross-provider-acceptance.md` for results and limitations. The export helper
now accepts `--chest-amount` for four edited default/contrasting fixtures; Godot
rest vertex-cloud parity and skeletal playback pass. Four edited fixtures also pass sampled posed-skin parity with `--posed-surface`
and the renderer-backed `skin.gd` probe; final visual destination acceptance
remains open.

The destination gallery now includes 12 three-cycle MP4s alongside the phase
sheets. Encode existing Godot captures with `scripts/encode_godot_review.py`
inside Blender, then rebuild with `scripts/build_avian_godot_gallery.py --root
artifacts/shared-anatomy --require-videos`. Media verification is complete;
browser playback and final artistic acceptance remain open.

Edited Avian saved scenes also pass the skin probe with `--packed-scene`; the
existing `prepare_scene.gd` creates the scene once and refuses overwrites.
Default/0.6 also passes without the original GLB or importer. See the acceptance
document for reports and scope; final artistic approval is still separate.

### Lean torso comparison (#415)

Compare `default` with `lean-torso` at the same gait phase. The candidate
changes width from 16 to 14 cm and height from 20 to 18 cm. Length, span
and tail inputs stay fixed. Height also affects the support chain, so review
feet and folded wings alongside the torso. This is a review sample only.

Run each command in a fresh background Blender process after `--python`,
repeating the render for `--view top` and `--sample default`.

- `scripts/render_avian_review.py -- --sample lean-torso --pose walk --phase 0.325 --view side --output lean-side.png` (use `--no-denoise` on builds without a denoiser).
- `scripts/review_avian_matrix.py -- --samples default lean-torso --output matrix.json`
- `scripts/create_avian_motion_review.py -- --sample lean-torso --gait flight --output lean-flight.blend`
- `scripts/export_avian_godot_review.py -- --sample lean-torso --posed-surface --output lean-godot`

### Godot 4.8 editor playback (December 30)

The original Blender 4.3.2 bake ended Walk at 1.20833 s. Staging the
generated Action keys at zero preserves its 1.2 s endpoint. The legacy
exporter uses the NLA track name implicitly. Imported stashes retain their
previous export policy. Blender 5.2.1 remains the release test target.

Run the commands below on the **fresh fixture directory** from the export
above. Use a separate directory for each bird. The historical filename
`canine.glb` also applies to Avian fixtures.

```sh
godot --headless --path lean-godot --import
godot --headless --path lean-godot --script review.gd -- --project-import
```

The second command loads the actual imported scene and writes
`godot-report.json`. Save each result before rerunning. In the editor set
animation FPS to 320, disable Remove Immutable Tracks, then in Advanced
Import Settings select AnimationPlayer and disable its optimizer. Reimport
and repeat the second command. This is a high-density diagnostic setting.
It keeps 384 intervals for a 1.2 s Walk or Flight, divisible by both
the 128 Walk and 64 Flight intervals. It increases memory use.

Maximum sampled bone-head error in cm against Blender 4.3.2, rounded up.
The existing pass threshold is 0.002 cm.

| Godot 4.8 import | Default | Lean torso |
| --- | ---: | ---: |
| Editor defaults, 30 FPS | 0.166112 | 0.170984 |
| 320 FPS, reset tracks retained, optimizer on | 0.077942 | 0.086532 |
| Same settings, optimizer off | 0.000019 | 0.000064 |
| Per-clip source grid | 0.000028 | 0.000061 |
| Reopened source-grid PackedScene | 0.000027 | 0.000061 |

The probe sampled Walk → Idle → Flight → Idle, three cycles each and 34
poses per cycle with explicit looping. Both birds passed neutral vertex
comparison. This covers skeletal transforms only. Rendered deformation,
artist acceptance and a memory-efficient shipping preset remain open.

### Explicit revised default Walk (experimental candidate)

Ordinary **Walk** remains the original V17 generation law. Existing generated or artist-authored Actions are preserved. The optional revised Walk is a distinct explicit action for the exact default Avian preset (42 cm body length, 16 cm width, 20 cm height, 90 cm wingspan, 22 cm tail length), a 1.2-second cycle and strength 1. A fresh Walk is required. It is available only in the verified prepared-scene session; selecting it does not replace an existing Walk and merely enabling the session does not change the model.

The revised law changes swing clearance while preserving the established six leg-track timing, stance law and loop endpoint. V17 default and lean source-grid identities remain separate; the V2 lean prepared route is not qualified or advertised. The exact sampled experimental default V2 profile is checked against build-owned deterministic source, clip, scene and graph digests. No downloaded binary, private proof archive, model file or scene file is shipped by the add-on.

This is not stock Godot 30 FPS certification. Ordinary GLB and separate glTF remain separate from the optional prepared SCN route. Review actual motion and materials in the destination; a successful export is not final artistic approval or alpha release certification. The latest package's native acceptance remains a separate qualification gate.
