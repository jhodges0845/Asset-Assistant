# SPDX-License-Identifier: GPL-3.0-or-later
"""Provider-owned semantic mesh edits for Human assets."""

from .semantic_geometry import _number, _scale_value, _transform, _blend_region_transform

from ..models import MeshPart, ObjectMesh
from ..proportions.landmarks import generate_landmarks


def _bounds(proportions, skeleton=None, anatomy=None):
    points = {} if anatomy is not None else generate_landmarks(proportions)
    if anatomy is not None:
        resolved = {landmark.name: landmark.position for landmark in anatomy.landmarks}
        points = dict(points, chin=resolved["chin"], crown=resolved["crown"],
                      hip_center=resolved["pelvis"], shoulder_center=resolved["shoulder.left"],
                      **{"shoulder.right": resolved["shoulder.right"], "hip.right": resolved["hip.right"]})
    elif skeleton is not None:
        bones = {bone.name: bone for bone in skeleton.bones}
        points = dict(points, chin=bones["head"].head, crown=bones["head"].tail,
                      hip_center=bones["torso"].head,
                      shoulder_center=bones["upper_arm.left"].head)
        points["shoulder.right"] = bones["upper_arm.right"].head
        points["hip.right"] = bones["upper_leg.right"].head
    chin_z = points["chin"][2]
    crown_z = points["crown"][2]
    head_span = max(crown_z - chin_z, 1e-9)
    return {
        "hip_z": points["hip_center"][2],
        "shoulder_z": points["shoulder_center"][2],
        "chin_z": chin_z,
        "crown_z": crown_z,
        "jaw_top_z": chin_z + head_span * 0.34,
        "cheek_low_z": chin_z + head_span * 0.28,
        "cheek_high_z": chin_z + head_span * 0.66,
        "shoulder_x": abs(points["shoulder.right"][0]),
        "hip_x": abs(points["hip.right"][0]),
    }


def _selected(target, vertex, proportions, bounds):
    x, y, z = vertex
    hip_z = bounds["hip_z"]
    shoulder_z = bounds["shoulder_z"]
    chin_z = bounds["chin_z"]

    if target == "glutes":
        radius = proportions.standing_height_cm * .066
        return y < 0 and abs(z - (hip_z - proportions.standing_height_cm * .014)) < radius and abs(x) < bounds["hip_x"] * 2
    if target == "body":
        return True
    if target == "torso":
        return hip_z <= z <= shoulder_z + proportions.neck_length_cm * 0.15
    if target == "shoulders":
        band = proportions.upper_arm_thickness_cm * 0.9
        return shoulder_z - band <= z <= shoulder_z + band and abs(x) >= proportions.neck_width_cm * 0.55
    if target == "head":
        return z >= chin_z
    if target == "face":
        return z >= chin_z and y >= -proportions.head_depth_cm * 0.05
    if target == "jaw":
        return chin_z <= z <= bounds["jaw_top_z"] and y >= -proportions.head_depth_cm * 0.12
    if target == "cheeks":
        return bounds["cheek_low_z"] <= z <= bounds["cheek_high_z"] and y >= -proportions.head_depth_cm * 0.08
    if target == "arm.left":
        return x < -proportions.neck_width_cm * 0.6 and z >= hip_z * 0.72
    if target == "arm.right":
        return x > proportions.neck_width_cm * 0.6 and z >= hip_z * 0.72
    if target == "leg.left":
        return x < 0 and z < hip_z + proportions.thigh_thickness_cm * 0.45
    if target == "leg.right":
        return x > 0 and z < hip_z + proportions.thigh_thickness_cm * 0.45
    return False



def _limit_shoulder_displacement(vertices, faces, changed):
    """Smoothly bound relative displacement between neighboring vertices.

    A displacement gradient below 0.45 bounds neutral edge lengths to more
    than 55% and less than 145% of their original lengths. Smooth saturation
    retains monotonic profile strength without a hard amount clamp. This is
    a construction constraint, not a substitute for posed-surface validation.
    """
    from math import dist, sqrt
    shifts = [tuple(b-a for a,b in zip(v,w)) for v,w in zip(vertices, changed)]
    maximum = 0.
    for face in faces:
        for a,b in zip(face, face[1:]+face[:1]):
            length = dist(vertices[a], vertices[b])
            if length > 1e-9:
                maximum = max(maximum, dist(shifts[a], shifts[b])/length)
    factor = 1./sqrt(1.+(maximum/.45)**2)
    return [tuple(a+factor*d for a,d in zip(vertex, shift))
            for vertex,shift in zip(vertices, shifts)]


def _profile(vertices, indices, target, arguments, proportions, bounds, faces):
    profile = arguments.get("profile")
    if not profile:
        return vertices
    amount = _number(arguments, "amount", 0.65)
    if not 0.0 <= amount <= 1.5:
        raise ValueError("profile amount must be between 0.0 and 1.5")

    if target == "glutes" and profile == "full":
        from ..geometry.surface_pelvis import _compact
        result = list(vertices)
        height = proportions.standing_height_cm
        center_z = bounds["hip_z"] - height * .014
        hip_x = max(bounds["hip_x"], 1e-9)
        for index in indices:
            x, y, z = vertices[index]
            rear = max(0., min(1., -y / max(proportions.hip_depth_cm * .5, 1e-9)))
            rear = rear * rear * (3 - 2 * rear)
            fullness = (_compact(abs(x), hip_x, hip_x)
                        * _compact(z, center_z, height * .066) * rear)
            result[index] = (x, y - amount * height * .02 * fullness, z)
        return result
    if target == "torso" and profile == "athletic":
        return _transform(vertices, indices, {
            "x": 1.0 + amount * 0.10,
            "y": 1.0 + amount * 0.06,
            "z": 1.0,
        })
    if target == "shoulders" and profile == "broad":
        changed = _blend_region_transform(vertices, faces, indices, {"x": 1.0 + amount * 0.18, "y": 1.0, "z": 1.0})
        return _limit_shoulder_displacement(vertices, faces, changed)
    if target == "head" and profile == "oval":
        if amount == 0:
            return vertices
        return _blend_region_transform(vertices, faces, indices, {
            "x": 1.0 - amount * .04, "y": 1.0 - amount * .04, "z": 1.0 + amount * .08})
    if target == "face" and profile == "narrow":
        return _transform(vertices, indices, {"x": 1.0 - amount * 0.12, "y": 1.0, "z": 1.0})
    if target == "face" and profile == "defined":
        result = list(vertices)
        chin_z = bounds["chin_z"]
        head_span = max(proportions.head_height_cm, 1e-9)
        for index in indices:
            x, y, z = result[index]
            normalized = max(0.0, min(1.0, (z - chin_z) / head_span))
            jaw_weight = max(0.0, 1.0 - normalized * 2.0)
            result[index] = (x * (1.0 - amount * 0.10 * jaw_weight), y, z)
        return result
    if target == "jaw" and profile == "tapered":
        return _transform(vertices, indices, {
            "x": 1.0 - amount * 0.18,
            "y": 1.0 - amount * 0.05,
            "z": 1.0,
        })
    if target == "jaw" and profile == "strong":
        return _transform(vertices, indices, {
            "x": 1.0 + amount * 0.12,
            "y": 1.0 + amount * 0.04,
            "z": 1.0,
        })
    if target == "cheeks" and profile == "high":
        return _transform(vertices, indices, {
            "x": 1.0 + amount * 0.08,
            "y": 1.0 + amount * 0.05,
            "z": 1.0 + amount * 0.02,
        })
    if target == "cheeks" and profile == "soft":
        return _transform(vertices, indices, {
            "x": 1.0 + amount * 0.05,
            "y": 1.0 + amount * 0.10,
            "z": 1.0,
        })
    if target in ("arm.left", "arm.right") and profile == "lean":
        return _transform(vertices, indices, {"x": 0.94, "y": 0.94, "z": 1.0})
    if target in ("leg.left", "leg.right") and profile == "athletic":
        return _transform(vertices, indices, {"x": 1.0 + amount * 0.07, "y": 1.0 + amount * 0.07, "z": 1.0})

    raise ValueError("Unsupported Human semantic profile " + str(profile) + " for " + target)


def apply_human_semantic_operations(mesh, proportions, operations, *, skeleton=None, anatomy=None):
    """Apply topology-preserving Human semantic geometry operations."""
    if not isinstance(mesh, ObjectMesh) or len(mesh.parts) != 1:
        raise TypeError("Human semantic apply expects one generated ObjectMesh part")
    part = mesh.parts[0]
    vertices = list(part.vertices)
    bounds = _bounds(proportions, skeleton, anatomy)
    regions = {} if anatomy is None else {region.name: region.vertex_indices for region in anatomy.regions}
    if anatomy is not None:
        anatomy.validate_mesh(mesh)

    for operation in operations:
        if operation.operation not in ("shape", "scale"):
            raise ValueError("Human semantic geometry cannot apply " + operation.operation)
        indices = regions.get(operation.target)
        if indices is None:
            indices = [index for index, vertex in enumerate(vertices)
                       if _selected(operation.target, vertex, proportions, bounds)]
        if operation.target == "glutes":
            # Hands can lie beside the pelvis, including after prior semantic edits.
            arms = set(regions.get("arm.left", ())) | set(regions.get("arm.right", ()))
            indices = [index for index in indices if index not in arms]
        if not indices:
            raise ValueError("Semantic target did not resolve to generated vertices")
        arguments = operation.argument_values()
        transform_keys = {"factor", "x", "y", "z", "scale_x", "scale_y", "scale_z", "offset_x", "offset_y", "offset_z"}
        if transform_keys.intersection(arguments):
            vertices = _transform(vertices, indices, arguments)
        if operation.operation == "shape":
            vertices = _profile(vertices, indices, operation.target, arguments, proportions, bounds, part.faces)

    return ObjectMesh((MeshPart(part.name, tuple(vertices), part.faces, part.uvs),))
