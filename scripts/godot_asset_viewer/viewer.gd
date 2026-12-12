extends Node3D

var player: AnimationPlayer
var camera: Camera3D
var center := Vector3.ZERO
var radius := 2.0
var angle := PI + 0.35
var status: Label

func _ready() -> void:
	var model := $Model
	var meshes := model.find_children("*", "MeshInstance3D", true, false)
	var bounds := AABB()
	var first := true
	for mesh in meshes:
		var box: AABB = mesh.global_transform * mesh.get_aabb()
		bounds = box if first else bounds.merge(box)
		first = false
	center = bounds.get_center()
	radius = maxf(bounds.size.length() * 2.1, 0.5)
	camera = Camera3D.new()
	camera.fov = 40.0
	camera.near = maxf(radius / 1000.0, 0.001)
	camera.far = radius * 100.0
	add_child(camera)
	camera.current = true
	_update_camera()
	var light := DirectionalLight3D.new()
	light.rotation_degrees = Vector3(-35, -35, 0)
	light.light_energy = 1.4
	add_child(light)
	var environment_node := WorldEnvironment.new()
	var environment := Environment.new()
	environment.background_mode = Environment.BG_COLOR
	environment.background_color = Color(0.09, 0.11, 0.15)
	environment.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	environment.ambient_light_color = Color(0.8, 0.86, 1.0)
	environment.ambient_light_energy = 0.65
	environment_node.environment = environment
	add_child(environment_node)
	var players := model.find_children("*", "AnimationPlayer", true, false)
	if not players.is_empty():
		player = players[0]
	var canvas := CanvasLayer.new()
	add_child(canvas)
	var panel := VBoxContainer.new()
	panel.position = Vector2(24, 24)
	canvas.add_child(panel)
	var title := Label.new()
	title.text = "Asset Assistant - GLB import test"
	title.add_theme_font_size_override("font_size", 24)
	panel.add_child(title)
	var buttons := HFlowContainer.new()
	buttons.custom_minimum_size.x = 650
	panel.add_child(buttons)
	var clips: Array[String] = []
	if player:
		for clip_name in player.get_animation_list():
			if clip_name != &"RESET":
				clips.append(str(clip_name))
	for clip in clips:
		var button := Button.new()
		button.text = clip
		button.custom_minimum_size = Vector2(90, 38)
		button.disabled = player == null or not player.has_animation(clip)
		button.pressed.connect(_play.bind(clip))
		buttons.add_child(button)
	var pause := Button.new()
	pause.text = "Pause / Resume"
	pause.pressed.connect(_pause)
	buttons.add_child(pause)
	status = Label.new()
	panel.add_child(status)
	var help := Label.new()
	help.text = "Left / Right: orbit   |   Mouse wheel: zoom\nSelect a clip above to inspect the imported animation."
	panel.add_child(help)
	if not clips.is_empty():
		_play("Idle" if clips.has("Idle") else clips[0])
	else:
		status.text = "Static model - no animation clips"
	print("ASSET_VIEWER_READY meshes=", meshes.size(), " animations=", player.get_animation_list() if player else [])

func _play(clip: String) -> void:
	if player and player.has_animation(clip):
		player.get_animation(clip).loop_mode = Animation.LOOP_LINEAR
		player.play(clip)
		status.text = "Playing: " + clip

func _pause() -> void:
	if player:
		if player.is_playing():
			player.pause()
			status.text = "Paused"
		else:
			player.play()
			status.text = "Playing: " + str(player.current_animation)

func _process(delta: float) -> void:
	if Input.is_physical_key_pressed(KEY_LEFT):
		angle -= delta
	if Input.is_physical_key_pressed(KEY_RIGHT):
		angle += delta
	_update_camera()

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventMouseButton and event.pressed:
		if event.button_index == MOUSE_BUTTON_WHEEL_UP:
			radius *= 0.9
		elif event.button_index == MOUSE_BUTTON_WHEEL_DOWN:
			radius *= 1.1

func _update_camera() -> void:
	if camera:
		camera.position = center + Vector3(sin(angle), 0.16, cos(angle)) * radius
		camera.look_at(center)
