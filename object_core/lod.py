# SPDX-License-Identifier: GPL-3.0-or-later
"""Host-independent triangle budgets for explicit LOD preview workflows."""
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class LODLevel:
    index: int
    ratio: float
    triangle_budget: int


def plan_lods(source_triangles, ratios=(.5, .25)):
    if isinstance(source_triangles, bool) or not isinstance(source_triangles, int) or source_triangles < 8:
        raise ValueError("LOD source must contain at least eight triangles")
    ratios = tuple(ratios)
    if not 1 <= len(ratios) <= 4:
        raise ValueError("Choose between one and four LOD levels")
    levels = []
    previous = source_triangles
    for index, ratio in enumerate(ratios, 1):
        if isinstance(ratio, bool) or not isinstance(ratio, (int, float)) or not isfinite(ratio) or not 0 < ratio < 1:
            raise ValueError("LOD ratios must be finite numbers between zero and one")
        budget = max(4, int(source_triangles * ratio))
        if budget >= previous:
            raise ValueError("Each LOD must have a smaller triangle budget")
        levels.append(LODLevel(index, float(ratio), budget))
        previous = budget
    return tuple(levels)


CUBOID_MIN_TRIANGLES = 12
CUBOID_LOD_MESSAGE = (
    "A rectangular cuboid needs at least 12 triangles to preserve its six flat faces. "
    "Choose a budget of at least 12 triangles, or keep LOD0 for an already minimal box."
)


def is_exact_rectangular_cuboid(vertices, triangles):
    """Recognize a complete nondegenerate rectangular cuboid, without tolerance.

    The proof uses exact rational coordinates, orthogonal face normals, six
    rectangular support planes, consistently wound nonoverlapping face
    boundaries, and full face area.  Object names, provider tags and world
    transforms are not evidence.  Subdivided flat faces and coincident seam
    vertices are supported; unproved geometry is not classified.
    """
    from collections import defaultdict
    from fractions import Fraction
    from itertools import product

    def sub(a, b):
        return tuple(x-y for x, y in zip(a, b))

    def cross(a, b):
        return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2],
                a[0]*b[1]-a[1]*b[0])

    def dot(a, b):
        return sum(x*y for x, y in zip(a, b))

    zero = (0, 0, 0)
    # Stop early on nonplanar geometry.  Convert only vertices encountered
    # while inspecting triangles until the candidate orthogonal axes are known.
    coords = {}
    def point(index):
        if index not in coords:
            if not isinstance(index, int) or not 0 <= index < len(vertices):
                raise ValueError("invalid vertex index")
            raw = vertices[index]
            if len(raw) != 3 or any(not isfinite(v) for v in raw):
                raise ValueError("invalid vertex")
            coords[index] = tuple(Fraction(v) for v in raw)
        return coords[index]

    if len(vertices) < 8 or len(triangles) < CUBOID_MIN_TRIANGLES:
        return False
    normals = []
    facets = []
    try:
        for tri in triangles:
            if len(tri) != 3:
                return False
            a, b, c = (point(i) for i in tri)
            normal = cross(sub(b, a), sub(c, a))
            if normal == zero:
                return False
            axis = next((i for i, n in enumerate(normals) if cross(normal, n) == zero), None)
            if axis is None:
                if len(normals) == 3 or any(dot(normal, n) != 0 for n in normals):
                    return False
                normals.append(normal)
                axis = len(normals)-1
            facets.append((axis, a, b, c))
    except (TypeError, ValueError, OverflowError, IndexError):
        return False
    if len(normals) != 3 or len(coords) != len(vertices):
        return False
    points = set(coords.values())
    projected = {p: tuple(dot(p, n) for n in normals) for p in points}
    low = tuple(min(p[i] for p in projected.values()) for i in range(3))
    high = tuple(max(p[i] for p in projected.values()) for i in range(3))
    if any(a == b for a, b in zip(low, high)):
        return False
    corners = set(product(*zip(low, high)))
    if not corners.issubset(projected.values()):
        return False

    faces = defaultdict(list)
    for axis, *tri in facets:
        a, b, c = (projected[p] for p in tri)
        t = a[axis]
        if t not in (low[axis], high[axis]) or b[axis] != t or c[axis] != t:
            return False
        faces[axis, t].append((a, b, c))

    # Each side is a rectangular plane.  Edges on the interior cancel with
    # opposite winding; the uncancelled boundary must tile the four complete
    # sides exactly once.  Together with consistent triangle winding and exact
    # area, this rules out gaps, duplicate faces and overlapping coverage.
    if len(faces) != 6:
        return False
    for (axis, _), tris in faces.items():
        u, v = (i for i in range(3) if i != axis)
        winding = None
        area2 = 0
        edges = defaultdict(list)
        for a, b, c in tris:
            signed = (b[u]-a[u])*(c[v]-a[v])-(b[v]-a[v])*(c[u]-a[u])
            sign = signed > 0
            if signed == 0 or (winding is not None and winding != sign):
                return False
            winding = sign
            area2 += abs(signed)
            for x, y in ((a, b), (b, c), (c, a)):
                edges[tuple(sorted((x, y)))].append((x, y))
        if area2 != 2*(high[u]-low[u])*(high[v]-low[v]):
            return False
        boundaries = defaultdict(list)
        for (a, b), directions in edges.items():
            if len(directions) == 2:
                if directions[0] != directions[1][::-1]:
                    return False
                continue
            if len(directions) != 1:
                return False
            # Boundary edges must lie on a rectangle side, with positive length.
            if a[u] == b[u] and a[u] in (low[u], high[u]) and a[v] != b[v]:
                boundaries[u, a[u]].append(tuple(sorted((a[v], b[v]))))
            elif a[v] == b[v] and a[v] in (low[v], high[v]) and a[u] != b[u]:
                boundaries[v, a[v]].append(tuple(sorted((a[u], b[u]))))
            else:
                return False
        for coordinate, other in ((u, v), (v, u)):
            for bound in (low[coordinate], high[coordinate]):
                cursor = low[other]
                for start, stop in sorted(boundaries[coordinate, bound]):
                    if start != cursor or stop <= start:
                        return False
                    cursor = stop
                if cursor != high[other]:
                    return False
    return True


def validate_cuboid_lod_budget(vertices, triangles, budgets):
    """Reject a mathematically impossible reduced cuboid budget only."""
    if any(budget < CUBOID_MIN_TRIANGLES for budget in budgets):
        if is_exact_rectangular_cuboid(vertices, triangles):
            raise ValueError(CUBOID_LOD_MESSAGE)
