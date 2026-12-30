# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure directed edge observation for an explicitly versioned neutral identity."""
from __future__ import annotations


class NeutralEdgeObservationError(ValueError):
    """An unsupported or invalid edge identity/index mapping."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise NeutralEdgeObservationError(message)


def canonical_directed_edge_rows(mesh) -> list[list[int | bool]]:
    """Canonical directed edges, with explicit index-link validation.

    The v1 observation recorded enumeration order, which Blender can change
    during serialization. V2 identifies an edge by its two *directed* vertex
    endpoints and retains both flags. Selection is UI state (as in v1).
    No other edge-domain attributes or loose/invalid topology are supported.
    """
    vertex_count = len(mesh.vertices)
    attrs = {".edge_verts": "EDGE", ".select_edge": "EDGE",
             ".corner_edge": "CORNER"}
    for attribute in mesh.attributes:
        if attribute.name in attrs:
            _require(attribute.domain == attrs[attribute.name],
                     "Unexpected built-in edge attribute domain")
        elif attribute.domain == "EDGE":
            raise NeutralEdgeObservationError("Unsupported edge-domain attribute")
    rows = []
    identities = set()
    for index, edge in enumerate(mesh.edges):
        endpoints = tuple(edge.vertices)
        _require(edge.index == index and len(endpoints) == 2 and all(
            type(value) is int and 0 <= value < vertex_count
            for value in endpoints) and endpoints[0] != endpoints[1],
            "Invalid generated edge identity")
        undirected = tuple(sorted(endpoints))
        _require(undirected not in identities, "Duplicate generated edge identity")
        identities.add(undirected)
        _require(type(edge.use_seam) is bool and type(edge.use_edge_sharp) is bool,
                 "Invalid generated edge flags")
        rows.append([*endpoints, edge.use_seam, edge.use_edge_sharp])

    # Blender's .corner_edge is indexed by the current edge enumeration.
    # Validate each actual loop against its polygon vertex and the directed
    # endpoint row before discarding only the enumeration order.
    seen_loops = set()
    used_edges = set()
    for face in mesh.polygons:
        vertices = tuple(face.vertices)
        loops = tuple(face.loop_indices)
        _require(len(vertices) == len(loops) >= 3,
                 "Invalid generated corner topology")
        for offset, loop_index in enumerate(loops):
            _require(type(loop_index) is int and
                     0 <= loop_index < len(mesh.loops) and
                     loop_index not in seen_loops,
                     "Invalid generated loop identity")
            seen_loops.add(loop_index)
            loop = mesh.loops[loop_index]
            edge_index = loop.edge_index
            _require(loop.vertex_index == vertices[offset] and
                     type(edge_index) is int and 0 <= edge_index < len(rows),
                     "Invalid generated corner edge reference")
            endpoints = rows[edge_index][:2]
            following = vertices[(offset + 1) % len(vertices)]
            _require(set(endpoints) == {vertices[offset], following},
                     "Generated corner edge endpoints differ")
            used_edges.add(edge_index)
    _require(len(seen_loops) == len(mesh.loops) and len(used_edges) == len(rows),
             "Incomplete generated corner/edge coverage")
    # Only directed endpoint order becomes independent of enumeration.
    return sorted(rows, key=lambda row: (row[0], row[1]))


