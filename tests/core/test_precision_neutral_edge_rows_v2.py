# SPDX-License-Identifier: GPL-3.0-or-later
"""Pure exact directed edge-order observation contract; no Blender runtime."""
from types import SimpleNamespace as NS
import unittest

from object_core.precision_neutral_edges import (
    NeutralEdgeObservationError, canonical_directed_edge_rows,
)


def quad(order=(0, 1, 2, 3)):
    directed = ((0, 1), (1, 2), (2, 3), (3, 0))
    edges = [NS(index=i, vertices=directed[j],
                use_seam=False, use_edge_sharp=False)
             for i, j in enumerate(order)]
    loops = [NS(vertex_index=i, edge_index=order.index(i)) for i in range(4)]
    return NS(vertices=[None] * 4, edges=edges, loops=loops,
              polygons=[NS(vertices=(0, 1, 2, 3), loop_indices=range(4))],
              attributes=[NS(name=".edge_verts", domain="EDGE"),
                          NS(name=".corner_edge", domain="CORNER")])


class EdgeRowsV2Tests(unittest.TestCase):
    def test_permutation_with_exact_index_mapping(self):
        self.assertEqual(canonical_directed_edge_rows(quad()), canonical_directed_edge_rows(quad((3, 1, 0, 2))))

    def test_orientation_and_flags_remain_content(self):
        original = canonical_directed_edge_rows(quad())
        mesh = quad()
        mesh.edges[0].vertices = (1, 0)
        self.assertNotEqual(original, canonical_directed_edge_rows(mesh))
        mesh = quad()
        mesh.edges[0].use_seam = True
        self.assertNotEqual(original, canonical_directed_edge_rows(mesh))
        mesh = quad()
        mesh.edges[0].use_edge_sharp = True
        self.assertNotEqual(original, canonical_directed_edge_rows(mesh))

    def test_deleted_added_duplicate_or_invalid_edge(self):
        for mutation in (
            lambda m: m.edges.pop(),
            lambda m: m.edges.append(NS(index=4, vertices=(0, 2),
                                        use_seam=False, use_edge_sharp=False)),
            lambda m: setattr(m.edges[1], "vertices", (1, 0)),
            lambda m: setattr(m.edges[1], "vertices", (0, 1)),
            lambda m: setattr(m.edges[0], "vertices", (0, 0)),
            lambda m: setattr(m.edges[0], "vertices", (-1, 1)),
            lambda m: setattr(m.edges[0], "vertices", (0, 4)),
            lambda m: setattr(m.edges[0], "vertices", (0.0, 1)),
            lambda m: setattr(m.edges[0], "vertices", (True, 1)),
            lambda m: setattr(m.edges[0], "index", 1),
            lambda m: setattr(m.edges[0], "use_seam", 0),
        ):
            with self.subTest(mutation=mutation):
                mesh = quad()
                mutation(mesh)
                with self.assertRaises(NeutralEdgeObservationError):
                    canonical_directed_edge_rows(mesh)

    def test_index_link_refusals(self):
        for mutation in (
            lambda m: setattr(m.loops[0], "edge_index", 1),
            lambda m: setattr(m.loops[0], "edge_index", -1),
            lambda m: setattr(m.loops[0], "vertex_index", 1),
            lambda m: setattr(m.polygons[0], "loop_indices", (0, 1, 2, 2)),
            lambda m: m.loops.append(NS(vertex_index=0, edge_index=0)),
            lambda m: setattr(m.polygons[0], "loop_indices", (0, 1, 2)),
            lambda m: m.attributes.append(NS(name="crease_edge", domain="EDGE")),
            lambda m: setattr(m.attributes[1], "domain", "EDGE"),
        ):
            with self.subTest(mutation=mutation):
                mesh = quad()
                mutation(mesh)
                with self.assertRaises(NeutralEdgeObservationError):
                    canonical_directed_edge_rows(mesh)

    def test_ui_selection_attribute_not_semantic_content(self):
        mesh = quad()
        mesh.attributes.append(NS(name=".select_edge", domain="EDGE"))
        self.assertEqual(canonical_directed_edge_rows(mesh), canonical_directed_edge_rows(quad()))


if __name__ == "__main__":
    unittest.main(verbosity=2)
