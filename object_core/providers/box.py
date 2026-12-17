# SPDX-License-Identifier: GPL-3.0-or-later
"""Static Box provider implementation."""

from math import cos, isfinite, sin, sqrt

from ..models import MeshPart, ObjectMesh
from .base import Parameter


class BoxProvider:
    key, label = "box", "Box"
    supports_rig = supports_idle = uses_skin_weights = supports_materials = False
    parameters = tuple(
        Parameter(key, label, 100, 1, 1000)
        for key, label in (
            ("width_cm", "Width (cm)"),
            ("depth_cm", "Depth (cm)"),
            ("height_cm", "Height (cm)"),
        )
    ) + (Parameter("rock_shape", "Rock Shape", 0, 0, 1),)
    legacy_defaults = {"rock_shape": 0}

    def mesh(self, values):
        dimensions = []
        for field in self.parameters:
            value = values.get(field.key, 0) if field.key in self.legacy_defaults else values[field.key]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise TypeError(field.label + " must be a number")
            if not isfinite(value) or not field.minimum <= value <= field.maximum:
                raise ValueError(field.label + " is outside its supported range")
            dimensions.append(value)

        width, depth, height, rock = dimensions
        if rock:
            return _rock(width, depth, height, rock)
        vertices = (
            (-width / 2, -depth / 2, 0),
            (width / 2, -depth / 2, 0),
            (width / 2, depth / 2, 0),
            (-width / 2, depth / 2, 0),
            (-width / 2, -depth / 2, height),
            (width / 2, -depth / 2, height),
            (width / 2, depth / 2, height),
            (-width / 2, depth / 2, height),
        )
        faces = (
            (3, 2, 1, 0),
            (4, 5, 6, 7),
            (0, 1, 5, 4),
            (1, 2, 6, 5),
            (2, 3, 7, 6),
            (3, 0, 4, 7),
        )
        return ObjectMesh((MeshPart("box", vertices, faces),))


def _rock(width, depth, height, amount):
    """Weld cube lattice seams by integer key before radial shaping."""
    steps = 8
    lookup, points, faces = {}, [], []

    def vertex(axis, side, i, j):
        key = [0, 0, 0]
        key[axis] = side
        key[(axis + 1) % 3] = 2 * i - steps
        key[(axis + 2) % 3] = 2 * j - steps
        key = tuple(key)
        if key not in lookup:
            x, y, z = (v / steps for v in key)
            # Low frequencies keep the silhouette coherent after decimation.
            relief = 1 + .09*sin(4*x + 2*y)*cos(3*z) + .07*sin(5*y - 3*z + x)
            radius = 1 - amount + amount * relief / sqrt(x*x + y*y + z*z)
            lookup[key] = len(points)
            points.append((x*radius, y*radius, z*radius))
        return lookup[key]

    for axis in range(3):
        for side in (-steps, steps):
            for i in range(steps):
                for j in range(steps):
                    quad = tuple(vertex(axis, side, u, v) for u, v in
                                 ((i, j), (i+1, j), (i+1, j+1), (i, j+1)))
                    a, b, c, d = quad if side > 0 else quad[::-1]
                    faces.extend(((a, b, c), (a, c, d)))

    bounds = [(min(column), max(column)) for column in zip(*points)]
    sizes = (width, depth, height)
    vertices = tuple(tuple(size * ((v-low)/(high-low) - center)
                           for v, (low, high), size, center in
                           zip(point, bounds, sizes, (.5, .5, 0))) for point in points)
    return ObjectMesh((MeshPart("box", vertices, tuple(faces)),))
