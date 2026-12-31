# Private exact Avian UI-source-grid qualification; not a stock importer.
extends SceneTree
func _initialize():
    call_deferred("prepare")
func fail(message):
    push_error(message)
    quit(1)
func prepare():
    if FileAccess.file_exists("res://canine-source-grid.scn"):
        fail("Refuse existing destination")
        return
    var metadata = JSON.parse_string(FileAccess.get_file_as_string("res://grid-metadata.json"))
    if not metadata is Dictionary or metadata.get("schema") != "asset-assistant/private-avian-ui-grid-witness/v1":
        fail("Missing exact parent-verified metadata")
        return
    if metadata.get("glb_sha256") != FileAccess.get_sha256("res://canine.glb") or metadata.get("profile") not in ["default", "lean-torso"]:
        fail("Source GLB/profile differs")
        return
    var expected = {"Walk":128,"Idle":16,"Flight":64}
    var clips = metadata.get("clips",{})
    if not clips is Dictionary or clips.size() != 3:
        fail("Exact metadata clip inventory")
        return
    for label in expected:
        var clip = clips.get(label,{})
        var duration = clip.get("duration",0.0)
        var rate = clip.get("import_bake_fps",0.0)
        if clip.get("intervals") != expected[label] or not is_finite(duration) or duration <= 0 or not is_finite(rate) or abs(rate - expected[label]/duration) > 0.0000001 or not clip.get("loop",false):
            fail("Source-grid metadata differs")
            return
    var asset = load("res://canine_import.gd").load_asset(metadata,true)
    if asset == null:
        fail("Source-grid import failed")
        return
    var players = asset.find_children("*","AnimationPlayer",true,false)
    if players.size() != 1:
        asset.free()
        fail("Missing single AnimationPlayer")
        return
    var player = players[0]
    for name in player.get_animation_list():
        if name != "RESET" and not expected.has(name):
            asset.free()
            fail("Unexpected animation")
            return
    for label in expected:
        if not player.has_animation(label):
            asset.free()
            fail("Missing authored clip")
            return
        var animation=player.get_animation(label)
        if abs(animation.length-clips[label].duration)>0.00001 or animation.get_track_count()!=17:
            asset.free()
            fail("Imported length or track inventory mismatch")
            return
        # Deliberate destination loop policy, not a GLB loop guarantee.
        animation.loop_mode=Animation.LOOP_LINEAR
    var packed=PackedScene.new()
    var rc=packed.pack(asset)
    if rc==OK:
        rc=ResourceSaver.save(packed,"res://canine-source-grid.scn")
    asset.free()
    if rc!=OK:
        fail("Cannot save standalone scene")
        return
    print("PRIVATE_AVIAN_UI_GRID_PREPARED")
    quit(0)