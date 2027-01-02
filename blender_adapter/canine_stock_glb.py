# SPDX-License-Identifier: GPL-3.0-or-later
"""Preserve the canonical generated revised Run quaternion derivatives on GLB export.

Only an internally generated, validated, new GLB is accepted by the adapter.
No existing GLB or editable Blender Action is rewritten.
"""
import json
import os
import struct
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np


def _check(test):
    if not test:
        raise ValueError("The generated gallop GLB differs from the qualified export layout; no final file was written.")


def _quat(m):
    # Return XYZW without normalizing a derivative: rotation of control vectors
    # is linear, even though a sampled quaternion is normalized by the evaluator.
    a = np.array([1 + 2*m[i, i] - np.trace(m) for i in range(3)] + [1 + np.trace(m)])
    i = int(np.argmax(a))
    q = np.zeros(4)
    divisor = 2*np.sqrt(max(a[i], 0.0))
    _check(divisor > 0)
    q[i] = divisor/4
    if i == 3:
        q[:3] = [m[2,1]-m[1,2], m[0,2]-m[2,0], m[1,0]-m[0,1]]
        q[:3] /= divisor
    else:
        j, k = (i+1)%3, (i+2)%3
        q[j] = (m[i,j]+m[j,i])/divisor
        q[k] = (m[i,k]+m[k,i])/divisor
        q[3] = (m[k,j]-m[j,k])/divisor
    return q / np.linalg.norm(q)


def _mul(a, b):
    a,b=np.broadcast_arrays(a,b)
    xyz=a[...,3,None]*b[...,:3]+b[...,3,None]*a[...,:3]+np.cross(a[...,:3],b[...,:3])
    return np.concatenate((xyz,(a[...,3]*b[...,3]-(a[...,:3]*b[...,:3]).sum(-1))[...,None]),axis=-1)


def _correct_owned_source(raw, names, parents, rest, native, frames, values):
    _check(28 < len(raw) <= 4*1024*1024 and raw[:4]==b"glTF" and struct.unpack_from("<II",raw,4)==(2,len(raw)))
    size, kind = struct.unpack_from("<II",raw,12)
    _check(kind==0x4e4f534a and 0 < size <= 256*1024 and not size%4 and 28+size<len(raw))
    doc=json.loads(raw[20:20+size]);offset=28+size
    _check(set(doc)=={"asset","scene","scenes","nodes","animations","materials","meshes","skins","accessors","bufferViews","buffers"})
    _check(doc["asset"]["version"]=="2.0" and struct.unpack_from("<II",raw,20+size)==(len(raw)-offset,0x004e4942))
    _check(doc["buffers"]==[{"byteLength":len(raw)-offset}])
    _check(len(names)==len(set(names))==52 and len(parents)==52 and len(doc["nodes"])==55)
    _check(len(doc["meshes"])==len(doc["animations"])==len(doc["skins"])==len(doc["materials"])==len(doc["scenes"])==1)
    material=doc["materials"][0];_check(set(material)<={"name","doubleSided","pbrMetallicRoughness"} and material.get("doubleSided") is True)
    pbr=material["pbrMetallicRoughness"]
    _check(set(pbr)=={"baseColorFactor","metallicFactor","roughnessFactor"} and np.max(abs(np.array(pbr["baseColorFactor"])-[.55,.55,.55,1.]))<1e-6 and abs(pbr["roughnessFactor"]-.65)<1e-6 and pbr["metallicFactor"]==0)
    views=doc["bufferViews"];acs=doc["accessors"];_check(len(views)==len(acs)==112)
    intervals=[];by_view=set()
    for a in acs:
        _check(set(a)<={"bufferView","componentType","count","type","min","max"} and type(a["bufferView"]) is int and 0<=a["bufferView"]<len(views) and a["bufferView"] not in by_view)
        by_view.add(a["bufferView"]);v=views[a["bufferView"]]
        _check(set(v)<={"buffer","byteOffset","byteLength","target"} and v["buffer"]==0 and type(v["byteOffset"]) is int and type(v["byteLength"]) is int)
        lo=v["byteOffset"];hi=lo+v["byteLength"]
        _check(0<=lo<hi<=len(raw)-offset and lo%4==0)
        intervals.append((lo,hi))
    order=sorted(intervals);_check(all(a[1]<=b[0] for a,b in zip(order,order[1:])))
    target=bytearray(raw)
    def acc(i, typ, width):
        _check(type(i) is int and 0<=i<len(acs))
        a=acs[i];v=views[a["bufferView"]];n=a["count"]
        _check(a["componentType"]==5126 and a["type"]==typ and type(n) is int and n>0 and n*width*4==v["byteLength"])
        arr=np.frombuffer(target,dtype="<f4",count=n*width,offset=offset+v["byteOffset"]).reshape(n,width)
        _check(np.isfinite(arr).all())
        return arr
    nodes=doc["nodes"];skin=doc["skins"][0];joints=skin["joints"]
    _check(len(joints)==52 and len(set(joints))==52 and all(type(i) is int and 0<=i<len(nodes) for i in joints))
    joint_by_name={nodes[j]["name"]:j for j in joints};_check(set(joint_by_name)==set(names))
    parent_of={c:i for i,n in enumerate(nodes) for c in n.get("children",())}
    _check(sum(len(n.get("children",())) for n in nodes)==len(parent_of)==54)
    top=doc["scenes"][0]["nodes"];_check(len(top)==1 and top[0] not in parent_of and doc["scene"]==0)
    nonjoint=set(range(len(nodes)))-set(joints)
    _check(top[0] in nonjoint and set(nodes[top[0]]["children"])==nonjoint-{top[0]})
    _check(all(not set(nodes[i])&{"matrix","rotation","translation","scale"} for i in nonjoint))
    body,=[i for i in nonjoint if nodes[i].get("mesh")==0 and nodes[i].get("skin")==0]
    arm,=nonjoint-{top[0],body};_check(not nodes[body].get("children"))
    for k,name in enumerate(names):
        p=parents[k];_check(parent_of.get(joint_by_name[name])==(arm if p is None else joint_by_name[p]))
    prim,=doc["meshes"][0]["primitives"]
    _check(set(prim)=={"attributes","indices","material"} and prim["material"]==0 and set(prim["attributes"])=={"POSITION","NORMAL","TEXCOORD_0","JOINTS_0","WEIGHTS_0"})
    protected={prim["indices"],skin["inverseBindMatrices"],*prim["attributes"].values()}
    _check(len(protected)==7)
    E=np.array([[1.,0.,0.],[0.,0.,1.],[0.,-1.,0.]])
    G=np.linalg.inv(acc(skin["inverseBindMatrices"],"MAT4",16).astype(float).reshape(52,4,4).transpose(0,2,1))
    positions={name:i for i,name in enumerate(names)};bound={nodes[j]["name"]:G[i] for i,j in enumerate(joints)}
    for k,name in enumerate(names):
        R=bound[name];_check(np.max(abs(R[:3,:3]-E@native[k,:3,:3]))<3e-6 and np.max(abs(R[:3,3]-E@native[k,:3,3]))<2e-6 and np.max(abs(R[3]-[0,0,0,1]))<1e-6)
    anim=doc["animations"][0];_check(set(anim)=={"channels","samplers","name"} and anim["name"]=="Run")
    samplers=anim["samplers"];channels=anim["channels"];_check(len(samplers)==len(channels)==104 and {c["sampler"] for c in channels}==set(range(104)))
    seen=set();outputs=set();time_inputs=set()
    F=np.asarray(frames,dtype=float);Y=np.asarray(values,dtype=float)
    _check(F.ndim==2 and F.shape[0] in (134,135,137) and F.shape[1]==4 and Y.shape==(len(F),4,52,7) and np.isfinite(F).all() and np.isfinite(Y).all() and np.all(np.diff(F,axis=1)>0))
    times=(np.r_[F[:,0],F[-1,3]]-1)/24.
    for ch in channels:
        _check(set(ch)=={"target","sampler"} and set(ch["target"])=={"node","path"})
        node=ch["target"]["node"];kind=ch["target"]["path"];_check(node in joints and kind in ("translation","rotation") and (node,kind) not in seen)
        seen.add((node,kind));name=nodes[node]["name"];k=positions[name];s=samplers[ch["sampler"]]
        _check(set(s)=={"input","output","interpolation"} and s["interpolation"]=="CUBICSPLINE" and s["output"] not in protected|outputs and s["input"] not in protected)
        time_inputs.add(s["input"]);outputs.add(s["output"])
        tt=acc(s["input"],"SCALAR",1).ravel();_check(len(tt)==len(times) and np.max(abs(tt-times))<1e-6 and np.all(np.diff(tt)>0))
        width=3 if kind=="translation" else 4;arr=acc(s["output"],"VEC"+str(width),width)
        _check(len(arr)==3*len(times));K=arr.reshape(len(times),3,width)
        gp=bound[parents[k]] if parents[k] is not None else np.eye(4)
        r=bound[name][:3,:3];src=rest[k,:3,:3]
        if kind=="translation":
            localbase=gp[:3,:3].T@(bound[name][:3,3]-gp[:3,3])
            src_key=np.vstack((Y[:,0,k,:3],Y[-1,3,k,:3]))
            vals=localbase+src_key@(gp[:3,:3].T@E@src).T
            _check(np.max(abs(vals-K[:,1]))<1e-6);continue
        Fq=_quat(r.T@E@src);left=_mul(_quat(gp[:3,:3].T@r),Fq)
        c=_mul(_mul(left,Y[:,:,k,3:]),Fq*[-1.,-1.,-1.,1.])
        keys=np.vstack((c[:,0],c[-1,3]));sign=np.sign((keys*K[:,1]).sum(-1))[:,None]
        _check(np.max(abs(K[:,1]-keys*sign))<1e-6 and np.all(abs(sign)==1))
        # q and -q encode the identical orientation, but opposite cubic endpoints
        # can interpolate through the zero quaternion. Align only by exact sign,
        # never rewrite the source Action or alter the represented key rotation.
        prior=K[:,1].copy()
        convention=sign[0,0]
        flip=(sign[:,0]!=convention)
        K[flip,1]=-prior[flip]
        _check(np.array_equal(K[~flip,1],prior[~flip]) and np.array_equal(K[flip,1],-prior[flip]))
        K[1:,0]=((c[:,3]-c[:,2])/(F[:,3]-F[:,2])[:,None]*24*convention).astype("<f4")
        K[:-1,2]=((c[:,1]-c[:,0])/(F[:,1]-F[:,0])[:,None]*24*convention).astype("<f4")
        # Convex-hull lower bound for every time in every cubic: project its
        # four Bézier controls on its initial unit quaternion. Norm cannot be
        # smaller than this projection, including between numerical probes.
        dt=np.diff(tt.astype(float))[:,None]
        q0=K[:-1,1].astype(float);q1=K[1:,1].astype(float)
        unit=q0/np.linalg.norm(q0,axis=1)[:,None]
        hull=(q0,q0+dt*K[:-1,2]/3,q1-dt*K[1:,0]/3,q1)
        _check(min(np.min((pt*unit).sum(-1)) for pt in hull)>.5)
        _check(np.max(abs(K[0,1]-K[-1,1]))<1e-6)
    _check(len(seen)==104 and len(outputs)==104 and len(time_inputs)==1 and not outputs&time_inputs and len(acs)==len(protected|time_inputs|outputs))
    return bytes(target)


def write_owned_gallop_glb(options, root, context, writer):
    from .animation import generated_actions
    from .animation_records import inspect_animation_record
    from .canine_gallop_export import _canonical_graph, _validate_exact
    final=Path(options["filepath"]);_check(final.suffix==".glb" and not final.exists())
    with TemporaryDirectory(prefix=".aa-gallop-",dir=str(final.parent)) as td:
        folder=Path(td);raw=folder/"Run.glb"
        result=writer(dict(options,filepath=str(raw)),root)
        _check("FINISHED" in result and set(folder.iterdir())=={raw} and not raw.is_symlink() and raw.is_file() and 0<raw.stat().st_size<=4*1024*1024)
        from .canine_identity import provider_for_asset
        provider=provider_for_asset(root);rig,=[n for n in root.children if n.type=="ARMATURE"];body,=[n for n in root.children if n.type=="MESH"]
        action,=generated_actions(root);rec=inspect_animation_record(root,action)
        _validate_exact(root,body,rig,action,provider,rec)
        names,rest,_,frames,controls=_canonical_graph(root["body_preset"],rec.frame_start,rec.fps)
        native=np.array([np.asarray(rig.data.bones[n].matrix_local,dtype=float) for n in names])
        parents=[rig.data.bones[n].parent.name if rig.data.bones[n].parent else None for n in names]
        corrected=_correct_owned_source(raw.read_bytes(),names,parents,rest,native,frames,controls)
        qualified=folder/"qualified.glb"
        with qualified.open("xb") as f:
            _check(f.write(corrected)==len(corrected))
        _check(qualified.read_bytes()==corrected)
        # Atomic, no-replace publication on the same filesystem. Fail closed on
        # filesystems without link support, instead of overwriting or copying piecemeal.
        try:
            os.link(qualified,final)
        except OSError as exc:
            raise ValueError("Use a new output path on a filesystem supporting hard links. Existing files were preserved.") from exc
    return result
