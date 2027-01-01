# Alpha acceptance: one owner review

**Pending.** This is the consolidated review of a frozen candidate, not proof of acceptance. Record the exact build/commit, Blender and destination versions, Pass / Fail / Untested, and the first failing step with a screenshot or frame. Use copies; preserve artist originals. Automated tests and specialist review come first. The owner decides whether the installed product is ready.

Godot is the alpha game-engine target (GLB and separate glTF). Existing Unity/Unreal FBX paths remain experimental, with native certification deferred to Beta. Cura/STL slicing remains a separate pending print gate. Skinned LOD is experimental and not part of static-LOD sign-off.

## Review the installed candidate

Follow [Your first asset](workflow.md). Use the specific examples below and [detailed workflow cases](production-walkthrough.md) when needed; no need to re-run automated tests by hand.

- [ ] **Install and UI:** clean install of the packaged add-on in Blender 5.2.1; enable, disable/re-enable and inspect the sidebar, normal/narrow layout, responsiveness, errors, cancellation and recovery.
- [ ] **Generate and model:** representative new Human, Quadruped, Avian and Box-to-rock. Inspect proportions, head/neck/shoulders, body/leg joins, surfaces and silhouette. Test supported manual and model JSON changes, cancel and apply; ensure original/artist-edited geometry, rig, keys, materials and components survive or the operation is explicitly blocked. Review [model JSON](model-json-roundtrip.md).
- [ ] **Import and adoption:** applicable `.blend`, GLB, separate glTF and FBX inputs through inspect/choose/import, stable Current Asset, supported Modify, rig and animation access, components, validation, checkpoint/reopen and re-export to the applicable alpha target. Preserve artist data; verify supported/reduced/blocked adoption. Native Unity/Unreal editor certification waits for Beta; imported FBX artist workflows remain in scope.
- [ ] **Components and animation editing:** exercise supported Hair, Shirt, Ring / Bracelet and independently rigged accessory, safe adoption, clip generation/selection, export name and artist Action registration. Review animation JSON where applicable and check that artist Actions/NLA, components and material ownership are preserved. See [editable workflow](editable-asset-workflow.md) and [animation JSON](animation-llm-json.md).
- [ ] **Human motion:** Idle, Walk, Run. Check shoulders, hips, heels, stance/contact, arm swing, weight transfer, joint bends and loop transitions. Run should have a distinct brief airborne phase. [#412](https://github.com/jhodges0845/Asset-Assistant/issues/412).
- [ ] **Quadruped motion:** Idle, Walk, Run. Walk should show separate footfalls; Run must be a genuine rotary gallop with forelimb reach, hindlimb gathering/push-off and suspension, not a diagonal trot. Inspect raised head, stable paws, hocks and muscular shoulder/hip joins. [#413](https://github.com/jhodges0845/Asset-Assistant/issues/413).
- [ ] **Avian motion:** Idle, Walk, Flight. Check folded wings in Idle/Walk, extension and recovery in Flight, smooth surfaces and defined creases. Flight is airborne motion without takeoff or landing. [#415](https://github.com/jhodges0845/Asset-Assistant/issues/415).
- [ ] **Static rock and LOD:** minimal Box refusal preserves source; for a richer rock, preview 0.5 / 0.25 triangle ratios, inspect silhouette/UV/materials, discard and repeat, apply, preserve source, save/reopen, export bundle to a new directory and test visible Godot level selection. [#399](https://github.com/jhodges0845/Asset-Assistant/issues/399). Skinned LOD excluded.
- [ ] **Checkpoint/validation:** save an editable copy, reopen, verify current asset, mesh, components, artist edits, rig and clips. Confirm validation snapshots are refreshed after edits and appropriate warnings/errors block export.
- [ ] **Godot:** export/import GLB and separate glTF, check scale, materials, skinning, clip names, playback, loop ends, component attachments and visible LOD switching. Verify each intended provider and static assets. No missing geometry or stuck pose on clip changes.
- [ ] **Cura/STL:** export representative Human current pose and static prop; inspect physical dimensions, orientation, connected/closed geometry, layer warnings and supports in Cura. A physical print is not required by the slicing review.

## Decision

A successful file write, still pose, software projection or headless playback is not owner visual approval. Mark individual issues only against the candidate's actual acceptance criteria. A material change invalidates the affected review. Do not tag or publish without explicit release approval.

See [roadmap](roadmap.md) for open work and [production readiness details](production-readiness-checklist.md) for the full manual matrix.

<details>
<summary>Historical December review-folder instructions (not the current frozen candidate)</summary>

The following instructions refer to the earlier packaged review folder and specific fixtures. They remain useful for reproducing that evidence, not as a claim that those files represent current main.

Use a copy of the extracted review folder. Leave all original artist files closed. Record Pass, Fail or Untested against each box with the first failing step and a screenshot or frame number. No need to repeat automated checks.

### 1. Watch the older review candidate

- [ ] Import Godot/project.godot with Godot 4.8, open the project and press F5. The 12 views advance every five seconds. Space pauses playback. Left and Right select a view. While paused, Up advances an animated pose by 1/60 second and Down steps back. Changing views while paused starts the next clip at zero. Expect one visible asset, no missing geometry and no stuck pose at transitions. Compare the actual cadence here. The three GIFs compare matching phases at equal speed and omit Idle.
- [ ] Human views 1–3. Check shoulders, hips and heels. Walk should maintain support and Run should show a brief airborne interval. Watch for stiff arms, collapsing joints and foot drift relative to the in-place stride.
- [ ] Quadruped views 4–6. In Walk, look for four separate footfalls. In Run, verify a rotary gallop: the leading foreleg and hind leg are on opposite sides. Paired diagonal contacts indicate a trot, not a passing Run. Look for forelimb reach, hindlimb gathering and push-off, and suspension. Check paw stability and smooth hock bends in both clips.
- [ ] Avian views 7–9. Check folded wings in Idle and Walk, then symmetrical extension and recovery in Flight. This is airborne motion with no takeoff or landing. Check smooth surfaces and defined creases on a newly generated bird. Older files may retain flat shading.
- [ ] Rock views 10–12. Check the silhouette against Reduction.png. Expect exactly one rock at each distance, no holes or disappearance. The label shows the expected level. This project adds 4 m and 8 m visibility thresholds to the separate GLBs. The raw bundle alone has no automatic switching.

### 2. Inspect and edit in Blender 5.2.1

- [ ] Install the inner asset_assistant.zip intact via Edit > Preferences > Add-ons > Install from Disk. Enable Asset Assistant. Press N in the 3D Viewport. Check the sidebar in a narrow window. From a clean file, choose Create > Generate, pick Human, generate once and add a rig under Animate > Rig & Pose. Check the wait cursor and return to normal input. Pause playback before comparing responsiveness.
- [ ] Open each file in Blender/ using File > Open. Use Home to frame the scene. Each file has its own matching JSON. In Create > Modify choose Import Model Change JSON, select the same stem, then preview. Cancel once, preview again and apply. Expect the original to return on cancel and the applied result to match the preview. Compare Profiles.png and Silhouettes.png. Use fresh copies for retries.
- [ ] human.blend should show a subtle oval head with no neck step. quadruped.blend should extend the muzzle without a raised ring. avian.blend should broaden and sweep both wings without moving the body. Inspect from above and the side. In Animate, choose Walk and Generate Walk, then Run or Flight. Play with Space. Check deformation on the modified models. The packaged Godot clips use default geometry.
- [ ] In Create > Generate, select Avian. Check that the low-poly Alpha notice is visible before generating and goes away when you select another provider. Generate an Avian in Blender 5.2.1. Compare shading before, during and after a wing shape preview. Cancel once, then repeat and apply. Check the same sequence on a legacy bird if available. Each should retain its original smooth or flat faces and sharp edges.
- [ ] On a disposable Human copy, add a shirt under Components. Save and reopen. Change a material color, edit a vertex and a weight, adjust a pose, and move an Action key in the Dope Sheet. Try another model change. Expect protection of edited geometry or an explicit block. Verify the rig, key, weight, shirt and material remain intact after cancel and reopen. Never approve a destructive replacement to complete this check.
- [ ] On a new unmodified Box, confirm the default reduced LOD request refuses with an explanation that its six flat faces require at least 12 triangles. Confirm no new preview is left, the source is unchanged, and original static GLB export still works. Do not expect reduced LOD files for an already minimal cube.
- [ ] box.blend should become a rock. Alternatively choose Box in Create, set dimensions to 150 × 100 × 60 cm and Rock Shape to 0.9 in Advanced Options. With the asset root current, open Export > Preview Static LODs in Object Mode. Confirm the source, two levels and 0.5 / 0.25 ratios. Expect 768 → 384 → 192 triangles. Discard, check the original, repeat and Apply. Use Export Static LOD Bundle into a new directory. Check LOD0 through LOD2 and the manifest. Skinned LOD remains experimental and is excluded from sign-off.
- [ ] Choose Godot and Static on the rock. Add Missing Materials if needed, then Run Validation. Switch workspaces and return. The unchanged report should remain. Changes to asset or destination can clear it. Resolve warnings before exporting. Select GLB under File Format and export. Switch to Separate glTF and export to an empty folder without typing an extension. Keep binary and texture sidecars together.

### 3. Destination checks

- [ ] Open Static/rock.stl in Cura with automatic scaling declined. Original bounds are 1500 × 1000 × 600 mm. Use uniform 10% for 150 × 100 × 60 mm. Check layer preview for gaps, unsupported islands and first-layer contact. Orient or support the irregular base as appropriate. No physical print is required.
- [ ] If Unity and Unreal are available, export the animated Human once per FBX preset to separate empty folders. Import into a clean project in each editor with animation enabled. Check size, upright axes, skin binding, material slots, clip names, loop ends and switching. Record unavailable editors as Untested.

### Limits and decision

Blender reimport cannot establish native Unity, Unreal or Cura acceptance. Headless Godot checks do not inspect pixels. The GIFs and PNGs are software projections of evaluated meshes, with diagnostic colors. Previous long-muzzle and oval edits may fail the procedural ownership check after this update. Keep originals and regenerate only on separate copies. Existing artist Actions retain their previous motion. No manual gate or release is approved by this document.

</details>
