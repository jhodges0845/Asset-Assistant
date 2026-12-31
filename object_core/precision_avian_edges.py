# SPDX-License-Identifier: GPL-3.0-or-later
"""Exact Avian generated shading/edge identity; not generic/canine fallback."""
from __future__ import annotations
import math
import struct

class AvianEdgeObservationError(ValueError):
    pass

def _need(ok, text):
    if not ok:raise AvianEdgeObservationError(text)

def _f32(value):
    value=float(value);_need(math.isfinite(value),'Nonfinite Avian edge-associated value')
    return struct.pack('<f',value)

def _normalized(vector):
    vals=tuple(float(x)for x in vector)
    _need(len(vals)==3 and all(math.isfinite(v)for v in vals),'Nonfinite/invalid Avian face normal')
    length=math.sqrt(math.fsum(x*x for x in vals))
    _need(math.isfinite(length) and length>0,'Zero/nonfinite Avian face normal')
    return tuple(x/length for x in vals)

def observe_avian_edges(mesh):
    """Generated normal Avian-only policy, verified by actual default diagnostic.

    Full attribute inventory is checked; selection flags are UI state, audited
    separately, not structural identity. Directed endpoints and corner mapping
    are invariant to edge enumeration only after actual index linkage is checked.
    Actual default-only observation established the expected attribute schema;
    an independent lean installed proof remains mandatory.
    """
    n=len(mesh.vertices);edge_count=len(mesh.edges);face_count=len(mesh.polygons);corner_count=len(mesh.loops)
    counts={'POINT':n,'EDGE':edge_count,'FACE':face_count,'CORNER':corner_count}
    _need(all(type(v)is int and v>0 for v in counts.values()),'Empty Avian mesh')
    expected={'.select_vert':('POINT','BOOLEAN'),'position':('POINT','FLOAT_VECTOR'),
              '.corner_vert':('CORNER','INT'),'.corner_edge':('CORNER','INT'),
              '.select_poly':('FACE','BOOLEAN'),'.edge_verts':('EDGE','INT32_2D'),
              '.select_edge':('EDGE','BOOLEAN'),'UVMap':('CORNER','FLOAT2'),
              'sharp_edge':('EDGE','BOOLEAN'),'material_index':('FACE','INT')}
    attrs={a.name:a for a in mesh.attributes}
    _need(len(attrs)==len(mesh.attributes)==len(expected) and set(attrs)==set(expected),'Unsupported Avian mesh attributes')
    for name,(domain,kind)in expected.items():
        a=attrs[name]
        _need(a.domain==domain and a.data_type==kind and len(a.data)==counts[domain],'Unexpected Avian attribute domain/type/count: '+name)
    selection={}
    for name in ('.select_vert','.select_edge','.select_poly'):
        values=[v.value for v in attrs[name].data]
        _need(all(type(v)is bool for v in values),'Invalid Avian UI selection values')
        selection[name]=values
    for i,(v,attr)in enumerate(zip(mesh.vertices,attrs['position'].data)):
        _need(v.index==i and len(attr.vector)==len(v.co)==3 and all(_f32(a)==_f32(b)for a,b in zip(attr.vector,v.co)),
              'Avian position attribute/index mismatch')
    _need(len(mesh.uv_layers)==1 and mesh.uv_layers[0].name=='UVMap','Unexpected Avian edge-associated UV')
    uv=mesh.uv_layers[0].data
    _need(len(uv)==corner_count and all(len(a.vector)==len(b.uv)==2 and all(_f32(x)==_f32(y)for x,y in zip(a.vector,b.uv))for a,b in zip(attrs['UVMap'].data,uv)),
          'Avian UV attribute/index mismatch')
    edges=[];undirected=set()
    for i,(e,raw,sharp)in enumerate(zip(mesh.edges,attrs['.edge_verts'].data,attrs['sharp_edge'].data)):
        pair=tuple(e.vertices);stored=tuple(raw.value)
        _need(e.index==i and len(pair)==2 and all(type(v)is int and 0<=v<n for v in pair) and pair[0]!=pair[1] and stored==pair,
              'Invalid Avian directed endpoint attribute/index')
        u=tuple(sorted(pair));_need(u not in undirected,'Duplicate Avian edge');undirected.add(u)
        _need(type(e.use_seam)is bool and not e.use_seam and type(e.use_edge_sharp)is bool and
              type(sharp.value)is bool and sharp.value==e.use_edge_sharp,'Avian edge shading/seam/attribute flag mismatch')
        edges.append([*pair,e.use_seam,e.use_edge_sharp])
    _need({v for row in edges for v in row[:2]}==set(range(n)),'Avian vertex endpoint coverage mismatch')
    seen=set();adjacency=[[]for _ in edges];corners=[];normals=[]
    for fi,(face,attr)in enumerate(zip(mesh.polygons,attrs['material_index'].data)):
        fi_vertices=tuple(face.vertices);li_indices=tuple(face.loop_indices)
        _need(face.index==fi and len(fi_vertices)==len(li_indices)>=3 and all(type(v)is int and 0<=v<n for v in fi_vertices),
              'Invalid Avian face identity')
        _need(type(face.use_smooth)is bool and face.use_smooth and type(attr.value)is int and attr.value==face.material_index==0,
              'Avian face smooth/material assignment differs')
        normals.append(_normalized(face.normal))
        for offset,li in enumerate(li_indices):
            _need(type(li)is int and 0<=li<corner_count and li not in seen,'Invalid Avian corner identity');seen.add(li)
            l=mesh.loops[li];ei=l.edge_index
            _need(l.index==li and type(l.vertex_index)is int and l.vertex_index==fi_vertices[offset] and type(ei)is int and 0<=ei<edge_count,
                  'Invalid Avian corner link')
            cv=attrs['.corner_vert'].data[li].value;ce=attrs['.corner_edge'].data[li].value
            _need(type(cv)is int and cv==l.vertex_index and type(ce)is int and ce==ei,'Avian corner attribute/index mismatch')
            endpoints=edges[ei][:2]
            _need(set(endpoints)=={fi_vertices[offset],fi_vertices[(offset+1)%len(fi_vertices)]},'Avian corner endpoints differ')
            adjacency[ei].append(fi)
            corners.append([fi,offset,li,l.vertex_index,*endpoints])
    _need(len(seen)==corner_count and all(len(a)==2 for a in adjacency),'Avian closed manifold corner coverage differs')
    threshold=math.radians(60)
    for row,(left,right)in zip(edges,adjacency):
        _need(left!=right,'Avian repeated adjacent face')
        dot=max(-1.,min(1.,math.fsum(a*b for a,b in zip(normals[left],normals[right]))))
        angle=math.acos(dot)
        # No loosening or float-order claim near the threshold; hold ambiguous.
        _need(abs(angle-threshold)>1e-6,'Avian 60-degree shading classification ambiguous')
        _need(row[3]==(angle>threshold),'Avian edge shading differs from generated 60-degree law')
    canonical={'schema':'asset-assistant/avian-generated-edges/v1',
               'attribute_schema':[[name,domain,kind,counts[domain]]for name,(domain,kind)in sorted(expected.items())],
               'directed_edges':sorted(edges,key=lambda row:(row[0],row[1])),
               'corners':corners,'generated_smoothing_angle_radians_hex':threshold.hex(),
               'selection_is_ui_state':True}
    audit={'schema':'asset-assistant/avian-edge-selection-audit/v1','selection_by_native_index':selection}
    return canonical,audit

