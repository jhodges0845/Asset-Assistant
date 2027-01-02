# Revised quadruped Run

Choose **Quadruped (Revised Experimental Preview)** and select Standard, Tall, or Compact. Generate the model and add its rig. In **Animate**, choose **Run** and click **Generate Run**. This creates an editable, 0.55-second in-place gallop. Selecting Run again reuses the Action without overwriting keys.

## Export the original gallop as a source GLB

1. Keep the generated model, rig, and Run unchanged. Use the original 24 fps timing and only the generated Run Action.
2. Use **Add Missing Materials** on the generated body. In the export settings, choose **Godot**, **Animated Asset**, and **Revised Quadruped Run (.glb)**.
3. Run validation after choosing the format. Export to a **new** `.glb` filename on a local filesystem that supports hard links. The exporter refuses to overwrite an existing file.

This single file contains the mesh, skin, material, and the original cubic Run motion. It is **not a ready-to-play Godot scene**: the default Godot importer can simplify or resample the curves and leave looping off. The regular GLB and separate glTF options still work as before; they do not opt into revised Run export.

The revised export checks the mesh, rig, material, and Action against the generated originals. If you've edited them or added clips, keep your work and use a separate, unmodified generated asset for this export. Idle, Walk, and Trot aren't supported on the revised preview; use the stable quadruped workflow for those clips.
