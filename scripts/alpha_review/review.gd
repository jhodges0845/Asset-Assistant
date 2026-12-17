# SPDX-License-Identifier: GPL-3.0-or-later
# Temporary review scene. Never edit the source assets or their import presets.
extends Node3D

const NAMES = ["Human", "Quadruped", "Avian", "Rock"]
var assets = []
var camera = Camera3D.new()
var caption = Label.new()
var page = 0
var phase = 0.0
var paused = false
var checking = false

func _ready():
    checking = "--check" in OS.get_cmdline_user_args()
    add_child(camera)
    camera.current = true
    var light = DirectionalLight3D.new()
    light.rotation_degrees = Vector3(-48, -30, 0)
    light.light_energy = 1.6
    add_child(light)
    var fill = DirectionalLight3D.new()
    fill.rotation_degrees = Vector3(-28, 135, 0)
    fill.light_energy = 0.8
    add_child(fill)
    caption.position = Vector2(36, 28)
    caption.add_theme_font_size_override("font_size", 20)
    add_child(caption)
    for name_index in range(3):
        var doc = GLTFDocument.new()
        var state = GLTFState.new()
        if doc.append_from_file("res://" + NAMES[name_index] + ".glb", state) != OK:
            get_tree().quit(1)
            return
        var asset = doc.generate_scene(state, 60.0, false, false)
        if asset == null or asset.find_children("*", "AnimationPlayer", true, false).size() != 1:
            get_tree().quit(1)
            return
        assets.append(asset)
    assets.append(load("res://lod-engine.tscn").instantiate())
    for asset in assets:
        add_child(asset)
    select_page(0)

func select_page(index):
    page = posmod(index, 12)
    phase = 0.0
    var group = floori(page / 3.0)
    var step = page % 3
    for i in range(4):
        assets[i].visible = i == group
        assets[i].process_mode = Node.PROCESS_MODE_INHERIT if i == group else Node.PROCESS_MODE_DISABLED
    var target = Vector3(0, [0.92, 0.35, 0.12, 0.30][group], 0)
    var distance = [2.6, 1.85, 1.3, [2.8, 5.8, 9.5][step]][group]
    camera.fov = 46
    var label = "Expected LOD%d   /   %.1f m" % [step, distance]
    if group != 3:
        label = ["Idle", "Walk", "Flight" if group == 2 else "Run"][step]
        var player = assets[group].find_children("*", "AnimationPlayer", true, false)[0]
        if not player.has_animation(label):
            push_error("Missing " + label)
            get_tree().quit(1)
            return
        player.get_animation(label).loop_mode = Animation.LOOP_LINEAR
        player.play(label, 0.15)
        player.speed_scale = 0 if paused else 1
    elif checking:
        var meshes = assets[group].find_children("*", "MeshInstance3D", true, false)
        var matches = []
        for mesh in meshes:
            if distance >= mesh.visibility_range_begin and (mesh.visibility_range_end == 0 or distance < mesh.visibility_range_end):
                matches.append(mesh.mesh.get_faces().size() / 3)
        if matches != [[768, 384, 192][step]]:
            push_error("Unexpected rock range or triangle count")
            get_tree().quit(1)
            return
    caption.text = "%02d / 12     %s     %s\nLeft / Right   Change view       Space   Pause" % [page+1, NAMES[group], label]
    camera.position = target + Vector3(0.65, 0.35, -1).normalized() * distance
    camera.look_at(target)

func _process(delta):
    if paused or assets.size() != 4:
        return
    phase += delta
    var group = floori(page / 3.0)
    if group != 3:
        assets[group].rotation.y = 0.8 * sin(phase * 0.9)
    if checking or phase >= 5:
        if checking and page == 11:
            print("REVIEW_SEQUENCE_OK")
            get_tree().quit()
        else:
            select_page(page + 1)

func _unhandled_key_input(event):
    if event.is_pressed() and not event.is_echo():
        match event.keycode:
            KEY_LEFT: select_page(page - 1)
            KEY_RIGHT: select_page(page + 1)
            KEY_SPACE:
                paused = not paused
                for i in range(3):
                    assets[i].find_children("*", "AnimationPlayer", true, false)[0].speed_scale = 0 if paused else 1
