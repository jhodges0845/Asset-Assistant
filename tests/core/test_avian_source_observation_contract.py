# SPDX-License-Identifier: GPL-3.0-or-later
"""Host-independent observer contract tests; not installed or rendered proof."""
import copy
from types import SimpleNamespace as N
import unittest
from object_core.objects import get_provider
from blender_adapter.precision_avian_source_observer import (
    AvianSourceObservation, AvianObservationError, _exact_mesh, _skin_flags, _animation_data_flags
)

def fake_mesh():
    provider=get_provider('avian');values={p.key:p.default for p in provider.parameters}
    source=provider.mesh(values);part,=source.parts;weights,=provider.skin_weights(source,values)
    names=sorted({w.bone_name for row in weights.vertices for w in row})
    class Groups(list):
        def keys(self):return [g.name for g in self]
    groups=Groups(N(name=n,lock_weight=False)for n in names)
    vertices=[N(co=[x*.01 for x in p],groups=[N(group=names.index(w.bone_name),weight=w.weight)for w in row])
              for p,row in zip(part.vertices,weights.vertices)]
    polygons=[];uv=[]
    for face,points in zip(part.faces,part.uvs):
        start=len(uv);uv.extend(N(uv=list(p))for p in points)
        polygons.append(N(vertices=list(face),loop_total=len(points),loop_indices=list(range(start,len(uv)))))
    mesh=N(vertices=vertices,polygons=polygons,uv_layers=[N(name='UVMap',data=uv)])
    return N(data=mesh,vertex_groups=groups),part,weights.vertices

class ExactAvianObserverContractTests(unittest.TestCase):
    def test_actual_instance_audit_is_separate_from_stable_digest(self):
        x=AvianSourceObservation(b'r',b'c',b'o',b's',b'UUID1')
        y=AvianSourceObservation(b'r',b'c',b'o',b's',b'UUID2')
        self.assertNotEqual(x,y)
        for name in ('recipe_sha256','content_sha256','ownership_sha256','source_sha256'):
            self.assertEqual(getattr(x,name),getattr(y,name))
        z=AvianSourceObservation(b'r',b'c',b'o',b'edited key bytes',b'UUID1')
        self.assertNotEqual(x.source_sha256,z.source_sha256)

    def test_skin_mask_and_animdata_defaults_are_exact_observed_flags(self):
        mod=N(show_viewport=True,show_render=True,use_vertex_groups=True,use_bone_envelopes=False,
              use_deform_preserve_volume=False,vertex_group='',invert_vertex_group=False)
        data=N(action_blend_type='REPLACE',action_influence=1.,use_nla=True,
               action_extrapolation='HOLD',use_tweak_mode=False)
        mask=_skin_flags(mod);flags=_animation_data_flags(data)
        self.assertEqual(mask['vertex_group'],'')
        self.assertIs(mask['invert_vertex_group'],False)
        self.assertEqual(flags,dict(action_blend_type='REPLACE',action_influence=float(1.).hex(),
                                    use_nla=True,action_extrapolation='HOLD',use_tweak_mode=False))
        for target,name,value,check in (
            (mod,'vertex_group','wing.left',_skin_flags),
            (mod,'invert_vertex_group',True,_skin_flags),
            (data,'action_blend_type','ADD',_animation_data_flags),
            (data,'action_influence',.5,_animation_data_flags),
            (data,'use_nla',False,_animation_data_flags),
            (data,'action_extrapolation','NOTHING',_animation_data_flags),
            (data,'use_tweak_mode',True,_animation_data_flags)):
            with self.subTest(flag=name):
                original=getattr(target,name);setattr(target,name,value)
                try:
                    with self.assertRaises(AvianObservationError):check(target)
                finally:setattr(target,name,original)

    def test_generated_mesh_untouched_read_only(self):
        body,part,weights=fake_mesh()
        before=copy.deepcopy(body)
        _exact_mesh(body,part,weights,.01)
        self.assertEqual(body,before)

    def test_float32_mesh_uv_weights_and_topology_fail_closed(self):
        for label,edit in (
            ('coordinate',lambda x:setattr(x.data.vertices[0],'co',[x.data.vertices[0].co[0]+.00001,*x.data.vertices[0].co[1:]])),
            ('UV',lambda x:setattr(x.data.uv_layers[0].data[0],'uv',[.321789,.123456])),
            ('weight',lambda x:setattr(x.data.vertices[0].groups[0],'weight',x.data.vertices[0].groups[0].weight*.5)),
            ('topology',lambda x:x.data.polygons[0].vertices.reverse()),
            ('locked group',lambda x:setattr(x.vertex_groups[0],'lock_weight',True))):
            with self.subTest(label=label):
                body,part,weights=fake_mesh();edit(body)
                with self.assertRaises(AvianObservationError):_exact_mesh(body,part,weights,.01)

if __name__=='__main__':unittest.main()

