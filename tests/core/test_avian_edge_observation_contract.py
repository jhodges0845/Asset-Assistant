# SPDX-License-Identifier: GPL-3.0-or-later
"""Host-independent Avian edge identity controls (not normal installed proof)."""
import copy,math,unittest
from types import SimpleNamespace as N
from object_core.precision_avian_edges import AvianEdgeObservationError, observe_avian_edges

def cross(a,b):return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def delta(a,b):return tuple(x-y for x,y in zip(a,b))
def dot(a,b):return sum(x*y for x,y in zip(a,b))
def synthetic_mesh():
    # Closed regular tetrahedron, all interior angles >60, not an Avian profile.
    coords=[(1.,1.,1.),(1.,-1.,-1.),(-1.,1.,-1.),(-1.,-1.,1.)]
    vertices=[N(index=i,co=v)for i,v in enumerate(coords)]
    edges=[];edge_lookup={};loops=[];faces=[];uv=[]
    for tri in ((0,1,2),(0,1,3),(0,2,3),(1,2,3)):
        a,b,c=tri; normal=cross(delta(coords[b],coords[a]),delta(coords[c],coords[a]))
        center=tuple(sum(coords[i][k]for i in tri)/3 for k in range(3))
        if dot(normal,center)<0:tri=(a,c,b);normal=tuple(-x for x in normal)
        li=[]
        for i,v in enumerate(tri):
            pair=(v,tri[(i+1)%3]);key=tuple(sorted(pair))
            if key not in edge_lookup:
                edge_lookup[key]=len(edges)
                edges.append(N(index=len(edges),vertices=pair,use_seam=False,use_edge_sharp=True))
            li.append(len(loops));loops.append(N(index=len(loops),vertex_index=v,edge_index=edge_lookup[key]));uv.append(N(uv=(0.,0.)))
        faces.append(N(index=len(faces),vertices=tri,loop_indices=li,normal=normal,use_smooth=True,material_index=0))
    def attr(name,domain,kind,values,prop='value'):return N(name=name,domain=domain,data_type=kind,data=[N(**{prop:v})for v in values])
    attrs=[attr('.select_vert','POINT','BOOLEAN',[True]*len(vertices)),attr('position','POINT','FLOAT_VECTOR',coords,'vector'),
      attr('.corner_vert','CORNER','INT',[l.vertex_index for l in loops]),
      attr('.corner_edge','CORNER','INT',[l.edge_index for l in loops]),
      attr('.select_poly','FACE','BOOLEAN',[True]*len(faces)),attr('.edge_verts','EDGE','INT32_2D',[e.vertices for e in edges]),
      attr('.select_edge','EDGE','BOOLEAN',[True]*len(edges)),attr('UVMap','CORNER','FLOAT2',[u.uv for u in uv],'vector'),
      attr('sharp_edge','EDGE','BOOLEAN',[True]*len(edges)),attr('material_index','FACE','INT',[0]*len(faces))]
    return N(vertices=vertices,edges=edges,polygons=faces,loops=loops,uv_layers=[N(name='UVMap',data=uv)],attributes=attrs)

def attrs(mesh):return {a.name:a for a in mesh.attributes}
class ExactAvianEdgePolicyTests(unittest.TestCase):
    def test_directed_edges_corners_and_selection_policy(self):
        mesh=synthetic_mesh();before=copy.deepcopy(mesh)
        content,audit=observe_avian_edges(mesh)
        self.assertEqual(mesh,before);self.assertEqual(len(content['directed_edges']),6);self.assertEqual(len(content['corners']),12)
        attrs(mesh)['.select_edge'].data[0].value=False
        other,changed=observe_avian_edges(mesh)
        self.assertEqual(content,other);self.assertNotEqual(audit,changed)

    def test_verified_edge_enumeration_only_can_change(self):
        mesh=synthetic_mesh();content,_=observe_avian_edges(mesh)
        count=len(mesh.edges);mesh.edges.reverse()
        for i,e in enumerate(mesh.edges):e.index=i
        for n in ('.edge_verts','.select_edge','sharp_edge'):attrs(mesh)[n].data.reverse()
        for l,v in zip(mesh.loops,attrs(mesh)['.corner_edge'].data):
            l.edge_index=count-1-l.edge_index;v.value=l.edge_index
        after,_=observe_avian_edges(mesh);self.assertEqual(content,after)

    def test_artist_edges_and_extra_attributes_fail_closed(self):
        def both_sharp(m):
            m.edges[0].use_edge_sharp=False;attrs(m)['sharp_edge'].data[0].value=False
        def unknown(m):m.attributes.append(N(name='artist_edge',domain='EDGE',data_type='BOOLEAN',data=[N(value=False)for _ in m.edges]))
        def unknown_point(m):m.attributes.append(N(name='artist_point',domain='POINT',data_type='BOOLEAN',data=[N(value=False)for _ in m.vertices]))
        for label,edit in (
            ('both sharp flags',both_sharp),('sharp attribute only',lambda m:setattr(attrs(m)['sharp_edge'].data[0],'value',False)),
            ('unknown edge attribute',unknown),('unknown point attribute',unknown_point),
            ('seam',lambda m:setattr(m.edges[0],'use_seam',True)),
            ('smooth',lambda m:setattr(m.polygons[0],'use_smooth',False)),
            ('edge attr wrong direction',lambda m:setattr(attrs(m)['.edge_verts'].data[0],'value',tuple(reversed(m.edges[0].vertices)))),
            ('corner mapping',lambda m:setattr(attrs(m)['.corner_edge'].data[0],'value',1)),
            ('wrong type',lambda m:setattr(attrs(m)['sharp_edge'],'data_type','INT')),
            ('UV change',lambda m:setattr(attrs(m)['UVMap'].data[0],'vector',(.1,.2)))):
            with self.subTest(label=label):
                mesh=synthetic_mesh();edit(mesh)
                with self.assertRaises(AvianEdgeObservationError):observe_avian_edges(mesh)

    def test_near_shading_threshold_is_held(self):
        mesh=synthetic_mesh()
        pair=[f for f in mesh.polygons if set(mesh.edges[0].vertices).issubset(f.vertices)]
        self.assertEqual(len(pair),2)
        pair[0].normal=(1.,0.,0.);pair[1].normal=(.5,math.sqrt(3)/2,0.)
        with self.assertRaisesRegex(AvianEdgeObservationError,'ambiguous'):observe_avian_edges(mesh)

if __name__=='__main__':unittest.main()

