# SPDX-License-Identifier: GPL-3.0-or-later
import unittest
from object_core.lod import plan_lods


class LODPlanTests(unittest.TestCase):
    def test_budgets_are_measured_from_source(self):
        self.assertEqual([160, 80], [level.triangle_budget for level in plan_lods(320)])

    def test_invalid_and_nonreducing_requests_are_rejected(self):
        for count, ratios in [(7, (.5,)), (True, (.5,)), (320, ()),
                              (320, (float('nan'),)), (320, (True,)),
                              (320, (1.,)), (320, (.25, .5)), (8, (.5, .25))]:
            with self.subTest(count=count, ratios=ratios), self.assertRaises(ValueError):
                plan_lods(count, ratios)

class ExactCuboidBudgetTests(unittest.TestCase):
    def setUp(self):
        self.vertices = [(-1,-2,0),(1,-2,0),(1,2,0),(-1,2,0),
                         (-1,-2,3),(1,-2,3),(1,2,3),(-1,2,3)]
        quads = ((3,2,1,0),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7))
        self.tris = [tri for a,b,c,d in quads for tri in ((a,b,c),(a,c,d))]

    def test_exact_box_refuses_impossible_budget_without_changing_plan(self):
        from object_core.lod import is_exact_rectangular_cuboid, validate_cuboid_lod_budget
        self.assertTrue(is_exact_rectangular_cuboid(self.vertices,self.tris))
        levels = plan_lods(12)
        self.assertEqual([6,4],[x.triangle_budget for x in levels])
        with self.assertRaisesRegex(ValueError,'at least 12 triangles'):
            validate_cuboid_lod_budget(self.vertices,self.tris,[x.triangle_budget for x in levels])
        validate_cuboid_lod_budget(self.vertices,self.tris,[12,24])

    def test_exact_rotated_and_translated_geometry_not_name(self):
        from object_core.lod import is_exact_rectangular_cuboid
        v=[(3*x-4*y+17,4*x+3*y-5,z+11) for x,y,z in self.vertices]
        self.assertTrue(is_exact_rectangular_cuboid(v,self.tris))

    def test_exact_subdivided_faces_and_duplicate_seams(self):
        from object_core.lod import is_exact_rectangular_cuboid, validate_cuboid_lod_budget
        # Four exact children per triangle, duplicating all seam vertices.
        v=[];t=[]
        for i,j,k in self.tris:
            a,b,c=[self.vertices[x] for x in (i,j,k)]
            mid=lambda p,q:tuple((x+y)/2 for x,y in zip(p,q))
            ab,bc,ca=mid(a,b),mid(b,c),mid(c,a)
            for child in [(a,ab,ca),(ab,b,bc),(ca,bc,c),(ab,bc,ca)]:
                t.append(tuple(range(len(v),len(v)+3)));v.extend(child)
        self.assertTrue(is_exact_rectangular_cuboid(v,t))
        with self.assertRaisesRegex(ValueError,'at least 12 triangles'):
            validate_cuboid_lod_budget(v,t,[24,6])
        validate_cuboid_lod_budget(v,t,[24,12])

    def test_nonrectangular_incomplete_and_degenerate_are_not_classified(self):
        from object_core.lod import is_exact_rectangular_cuboid, validate_cuboid_lod_budget
        bevel=list(self.vertices);bevel[5]=(1,-2,2.5)
        shear=[(x+y,y,z) for x,y,z in self.vertices]
        flat=[(x,y,0) for x,y,z in self.vertices]
        for v,t in [(bevel,self.tris),(shear,self.tris),(flat,self.tris),
                    (self.vertices,self.tris[:-1]+[self.tris[0]]),
                    (self.vertices,self.tris+[self.tris[0]])]:
            with self.subTest(vertices=v,triangles=t):
                self.assertFalse(is_exact_rectangular_cuboid(v,t))
                validate_cuboid_lod_budget(v,t,[6])
