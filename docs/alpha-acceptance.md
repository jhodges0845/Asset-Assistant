# Asset Assistant | One acceptance session

Use a copy of the extracted review folder. Leave all original artist files closed. Record Pass, Fail or Untested against each box with the first failing step and a screenshot or frame number. No need to repeat automated checks.

## 1. Watch the candidate

- [ ] Import Godot/project.godot with Godot 4.8, open the project and press F5. The 12 views advance every five seconds. Space pauses playback. Left and Right select a view. While paused, Up advances an animated pose by 1/60 second and Down steps back. Changing views while paused starts the next clip at zero. Expect one visible asset, no missing geometry and no stuck pose at transitions. Compare the actual cadence here. The three GIFs compare matching phases at equal speed and omit Idle.
- [ ] Human views 1–3. Check shoulders, hips and heels. Walk should maintain support and Run should show a brief airborne interval. Watch for stiff arms, collapsing joints and foot drift relative to the in-place stride.
- [ ] Quadruped views 4–6. Look for separate four-beat walking steps, paired diagonal Run contacts, stable paws and smooth hock bends.
- [ ] Avian views 7–9. Check folded wings in Idle and Walk, then symmetrical extension and recovery in Flight. This is airborne motion with no takeoff or landing. Check smooth surfaces and defined creases on a newly generated bird. Older files may retain flat shading.
- [ ] Rock views 10–12. Check the silhouette against Reduction.png. Expect exactly one rock at each distance, no holes or disappearance. The label shows the expected level. This project adds 4 m and 8 m visibility thresholds to the separate GLBs. The raw bundle alone has no automatic switching.

## 2. Inspect and edit in Blender 5.2.1

- [ ] Install the inner asset_assistant.zip intact via Edit > Preferences > Add-ons > Install from Disk. Enable Asset Assistant. Press N in the 3D Viewport. Check the sidebar in a narrow window. From a clean file, choose Create > Generate, pick Human, generate once and add a rig under Animate > Rig & Pose. Check the wait cursor and return to normal input. Pause playback before comparing responsiveness.
- [ ] Open each file in Blender/ using File > Open. Use Home to frame the scene. Each file has its own matching JSON. In Create > Modify choose Import Model Change JSON, select the same stem, then preview. Cancel once, preview again and apply. Expect the original to return on cancel and the applied result to match the preview. Compare Profiles.png and Silhouettes.png. Use fresh copies for retries.
- [ ] human.blend should show a subtle oval head with no neck step. quadruped.blend should extend the muzzle without a raised ring. avian.blend should broaden and sweep both wings without moving the body. Inspect from above and the side. In Animate, choose Walk and Generate Walk, then Run or Flight. Play with Space. Check deformation on the modified models. The packaged Godot clips use default geometry.
- [ ] In Create > Generate, select Avian. Check that the low-poly Alpha notice is visible before generating and goes away when you select another provider. Generate an Avian in Blender 5.2.1. Compare shading before, during and after a wing shape preview. Cancel once, then repeat and apply. Check the same sequence on a legacy bird if available. Each should retain its original smooth or flat faces and sharp edges.
- [ ] On a disposable Human copy, add a shirt under Components. Save and reopen. Change a material color, edit a vertex and a weight, adjust a pose, and move an Action key in the Dope Sheet. Try another model change. Expect protection of edited geometry or an explicit block. Verify the rig, key, weight, shirt and material remain intact after cancel and reopen. Never approve a destructive replacement to complete this check.
- [ ] box.blend should become a rock. Alternatively choose Box in Create, set dimensions to 150 × 100 × 60 cm and Rock Shape to 0.9 in Advanced Options. With the asset root current, open Export > Preview Static LODs in Object Mode. Confirm the source, two levels and 0.5 / 0.25 ratios. Expect 768 → 384 → 192 triangles. Discard, check the original, repeat and Apply. Use Export Static LOD Bundle into a new directory. Check LOD0 through LOD2 and the manifest. Skinned LOD remains experimental and is excluded from sign-off.
- [ ] Choose Godot and Static on the rock. Add Missing Materials if needed, then Run Validation. Switch workspaces and return. The unchanged report should remain. Changes to asset or destination can clear it. Resolve warnings before exporting. Select GLB under File Format and export. Switch to Separate glTF and export to an empty folder without typing an extension. Keep binary and texture sidecars together.

## 3. Destination checks

- [ ] Open Static/rock.stl in Cura with automatic scaling declined. Original bounds are 1500 × 1000 × 600 mm. Use uniform 10% for 150 × 100 × 60 mm. Check layer preview for gaps, unsupported islands and first-layer contact. Orient or support the irregular base as appropriate. No physical print is required.
- [ ] If Unity and Unreal are available, export the animated Human once per FBX preset to separate empty folders. Import into a clean project in each editor with animation enabled. Check size, upright axes, skin binding, material slots, clip names, loop ends and switching. Record unavailable editors as Untested.

## Limits and decision

Blender reimport cannot establish native Unity, Unreal or Cura acceptance. Headless Godot checks do not inspect pixels. The GIFs and PNGs are software projections of evaluated meshes, with diagnostic colors. Previous long-muzzle and oval edits may fail the procedural ownership check after this update. Keep originals and regenerate only on separate copies. Existing artist Actions retain their previous motion. No manual gate or release is approved by this document.
