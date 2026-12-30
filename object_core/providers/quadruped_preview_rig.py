# SPDX-License-Identifier: GPL-3.0-or-later
"""Ordinary 52-bone preview rest rig; retain the tested 47-bone limb bind."""
from math import cos, sin, pi
from ..models import Bone, Skeleton, BoneWeight, SkinWeights
from . import quadruped_preview_fore as fore, quadruped_preview_hind as hind
from .quadruped_preview_torso import add, sub, mul, norm, unit, dot

_STATIONS = {'fore': (3, 5, 7), 'hind': (6, 8, 10)}
_PIN = {'fore': (1, 9), 'hind': (4, 12)}
_PARENTS = {'fore': (0, 1, 2), 'hind': (1, 1, 2)}
_LIMBS = (('fore', 'left'), ('hind', 'left'), ('fore', 'right'), ('hind', 'right'))
_N = 16


def product_side(physical):
    # The authored proof used +X as "left"; the public legacy convention is -X left.
    return 'right' if physical == 'left' else 'left'


def _smooth(t):
    return t*t*(3-2*t)


def _limb_source(src, role, side):
    recipe = fore if role == 'fore' else hind
    original = recipe.cage(src['dimensions'], side)
    dx = src['branches'][role+'-'+side]['source_x_translation_cm']
    points = [(x+dx, y, z) for x, y, z in original['v']]
    pivots = [(x+dx, y, z) for x, y, z in original['sk']]
    guides = [(l,j) for l in _STATIONS[role] for j in (4,12)]
    names = list(recipe.BONES) + ['guide.'+recipe.ROWS[l][0]+('.cranial' if j == 4 else '.caudal') for l,j in guides]
    weights = [list(w)+[0.]*6 for w in original['w']]
    lo,hi = _PIN[role]
    for l in range(lo+1,hi):
        for j in range(_N):
            theta=(1+cos(2*pi*(j-4)/_N))/2
            row=[0.]*11
            for k,(li,ji) in enumerate(guides):
                row[5+k]=max(0.,1.-abs(l-li)/2)*(theta if ji==4 else 1-theta)
            if l==lo+1:
                row[:5]=[.5*v for v in original['w'][lo*_N+j]]
            if l==hi-1:
                row[:5]=[.5*v for v in original['w'][hi*_N+j]]
            weights[l*_N+j]=row
    return points,pivots,guides,names,weights


def _prefix(role, side):
    return role+'.'+product_side(side)+'.'


def _tail_center(src, u):
    L,H,W=src['dimensions']
    return (0.,src['new_anchors']['tail_base_y_cm']-35.*u,.89*H+.02+.08*H+.18*35.*_smooth(u))


def build_rig(src, part_name, *, revised=False):
    """Build the same limb skin from topology and append neck/head/tail controls."""
    if type(revised) is not bool:raise ValueError('Explicit preview revision required')
    L,H,W=src['dimensions'];z=.89*H
    bones=[Bone('trunk',(0,0,z),(0,0,z+1)),
           Bone('pelvis_axis',(0,-.24*L,z),(0,-.24*L,z+1),'trunk'),
           Bone('rib_axis',(0,.16*L,z),(0,.16*L,z+1),'trunk')]
    limbs={}
    for role,side in _LIMBS:
        points,pivots,guides,names,weights=limbs[role,side]=_limb_source(src,role,side)
        pr=_prefix(role,side);S,G,E,A,T=pivots
        heads=[add(S,(0,0,1)),S,G,E,A]
        parent='rib_axis' if role=='fore' else 'pelvis_axis'
        for name,h,t in zip(names[:5],heads,pivots):
            bones.append(Bone(pr+name,h,t,parent));parent=pr+name
        for k,((l,j),name) in enumerate(zip(guides,names[5:])):
            q=points[l*_N+j]
            direction=unit(sub(points[(l+1)*_N+j],points[(l-1)*_N+j]))
            bones.append(Bone(pr+name,q,add(q,mul(direction,2)),pr+names[_PARENTS[role][k//2]]))
    # Existing 47 bones unchanged apart from semantic side names; new controls only.
    front=(0,.48*L,z+.02);neck_end=(0,.48*L+.15*24,z+.02+.04*24)
    nose=(0,.48*L+1.15*24,z+.02+.075*24)
    bones.extend((Bone('neck',front,neck_end,'rib_axis'),Bone('head',neck_end,nose,'neck')))
    parent='pelvis_axis'
    for i in range(3):
        name='tail.'+str(i+1);bones.append(Bone(name,_tail_center(src,i/3),_tail_center(src,(i+1)/3),parent));parent=name
    assert len(bones)==52

    rows=[]
    head_stations=[i/20 for i in range(23)]+[1.125]
    tail_stations=[q[1] for q in src['tail_sampling_certificate']['actual_intervals']]
    for key in src['keys']:
        w={}
        def put(name,val):
            if val>1e-15:w[name]=w.get(name,0.)+float(val)
        kind=key[0]
        if kind=='trunk':
            if revised:
                t=max(0.,min(1.,(key[1]-8)/6));put('pelvis_axis',1-t);put('rib_axis',t)
            else:
                t=max(0.,min(1.,(key[1]-10)/4));put('pelvis_axis',1-t);put('rib_axis',t)
        elif kind=='head_ring':
            t=head_stations[key[1]]
            if revised:
                # Distributed raised-neck support. Three existing controls only;
                # smooth nonnegative partition of unity, pure head by ear roots.
                if t>=.35:
                    put('head',1.)
                else:
                    a=_smooth(min(1.,t/.25));b=_smooth(max(0.,min(1.,(t-.15)/.20)))
                    put('rib_axis',1-a);put('neck',a*(1-b));put('head',a*b)
            else:
                if t<=.15:
                    a=_smooth(t/.15);put('rib_axis',1-a);put('neck',a)
                else:
                    a=_smooth(min(1.,(t-.15)/.10));put('neck',1-a);put('head',a)
        elif kind in ('head_tip','ear','ear_tip'):
            put('head',1.)
        elif kind=='tail_ring':
            r=key[1]
            if r<=4:
                a=_smooth(r/4);put('pelvis_axis',1-a);put('tail.1',a)
            else:
                t=tail_stations[r-5]
                # Smooth between adjacent ordinary segment controls.
                s=t*3
                if s<=1:
                    a=_smooth(s);put('tail.1',1-a);put('tail.2',a)
                elif s<=2:
                    a=_smooth(s-1);put('tail.2',1-a);put('tail.3',a)
                else:put('tail.3',1.)
        elif kind=='tail_tip':
            put('tail.3',1.)
        else:
            role,side,region,row,j=key;_,_,_,names,weights=limbs[role,side];pr=_prefix(role,side)
            def write(values,f=1.):
                for name,v in zip(names,values):put(pr+name,f*v)
            if region in ('lower','sole_cap'):
                q=row*_N+j if region=='lower' else len(weights)-1
                write(weights[q])
            elif region=='transition':
                t=row/8;zidx=7*_N+j;axial='rib_axis' if role=='fore' else 'pelvis_axis'
                max_support=max(sum(v>1e-15 for v in q) for q in weights[7*_N:8*_N])
                # At the authored discrete rings the exact C1 last-cell law samples
                # smoothstep through t=.75 and exactly one at t=.875. No intermediate
                # t exists; the next ring is the exact retained distal weights.
                if 1+max_support<=4:
                    a=_smooth(t);put(axial,1-a);write(weights[zidx],a)
                elif row<=6:
                    a=_smooth(t);put(axial,1-a)
                    upper=2 if role=='fore' else 0;theta=(1+cos(2*pi*(j-4)/_N))/2
                    put(pr+names[5+2*upper],a*theta);put(pr+names[6+2*upper],a*(1-theta))
                elif row==7:
                    upper=2 if role=='fore' else 0;theta=(1+cos(2*pi*(j-4)/_N))/2
                    put(pr+names[5+2*upper],theta);put(pr+names[6+2*upper],1-theta)
                else:raise ValueError('unexpected material row')
                # Fixed symmetric local guide-share correction derived from
                # the six exact old source gaits. Geometry, total guide weight,
                # axis weight, distal bind and guide bones are unchanged.
                # Same support 3..6 / caudal-lateral arc; zero at endpoints.
                d=(j-13+8)%16-8
                if revised and 2<row<7 and abs(d)<4:
                    alpha=(0.17195743686692727 if role=='fore' else 0.7337023788969844)
                    share=alpha*sin(pi*(row-2)/5)**2*cos(pi*d/8)**2
                    station='triceps_belly' if role=='fore' else 'stifle_arc_1'
                    cranial=pr+'guide.'+station+'.cranial'
                    caudal=pr+'guide.'+station+'.caudal'
                    transfer=w.get(caudal,0.)*share
                    if transfer>1e-15:
                        w[caudal]-=transfer
                        put(cranial,transfer)

            else:raise ValueError('unknown material vertex '+repr(key))
        if not (1<=len(w)<=4 and abs(sum(w.values())-1.)<1e-12):
            raise ValueError('preview weights violate normalized four-influence contract')
        rows.append(tuple(BoneWeight(k,v) for k,v in sorted(w.items())))
    return Skeleton(tuple(bones)), (SkinWeights(part_name,tuple(rows)),)
