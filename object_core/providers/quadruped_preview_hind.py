# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent original broad-stifle neutral anatomy, 16 meridians / 20 material rings.
Not a modification of the rejected prior hindquarter or v16.
"""
from math import sin,cos,pi,sqrt,atan2,acos
IDENTITY='canine-authoring/hindquarter-vnext-bezier-intrinsic-hock'
BONES=('pelvis','femur','tibia','metatarsus','paw')
BODIES={'standard':(70.,55.,24.),'independent':(76.,72.,17.)}
ROWS=tuple((s,) for s in ['fixed_sacral_cap','upper_pelvic_rim','gluteal_mass','hip_trochanter','upper_thigh_anchor','stifle_arc_start','stifle_arc_1','stifle_arc_2','patellar_broad_turn','stifle_arc_4','stifle_arc_5','stifle_arc_end','tibia_anchor','hock_proximal','calcaneus_hock','metatarsal_shaft','metatarsal_pad_joint','pad_upper','toe_knuckles','flat_sole'])
def norm(x):return sqrt(sum(t*t for t in x))
def vec(a,b,k):return tuple((1-k)*x+k*y for x,y in zip(a,b))
def cage(dim,side):
 L,H,W=dim;sg=1 if side=='left' else -1;n=16;vs=[];ws=[];fs=[];uv=[];zones=[];sole=.02;O=-.24*L;x=sg*.39*W
 G=(x,O,.78*H+sole);E=(x,O+.14*H,.51*H+sole);B=(x,O-.09*H,.24*H+sole);F=(x,O+.03*H,.085*H+sole);T=(x,O+.12*H,sole);sk=[G,E,B,F,T]
 A=vec(G,E,.35);D=vec(E,B,.58);C=[(sg*.27*W,O-.025*H,H+sole),(sg*.28*W,O-.04*H,.94*H+sole),(sg*.32*W,O-.02*H,.875*H+sole),G,vec(G,E,.18)]
 for k in range(7):
  u=k/6;C.append(tuple((1-u)**2*a+2*(1-u)*u*e+u*u*d for a,e,d in zip(A,E,D)))
 C.extend([vec(D,B,.35),vec(D,B,.75),B,vec(B,F,.53),F,(x,O+.057*H,.043*H+sole),(x,O+.068*H,.02*H+sole),(x,O+.060*H,sole)])
 assert len(C)==20
 # Anterior patellar and caudal popliteal radii are independent authored profiles.
 rad=[(.17,.21,.22),(.19,.22,.26),(.18,.21,.30),(.145,.15,.25),(.11,.085,.205)]
 def grade(u,a,b,c):return a+(b-a)*2*u if u<=.5 else b+(c-b)*2*(u-.5)
 for k in range(7):
  u=k/6;rad.append((grade(u,.085,.075,.050),grade(u,.055,.044,.043),grade(u,.18,.14,.12)))
 rad.extend([(.052,.045,.110),(.045,.038,.105),(.042,.039,.100),(.04,.038,.095),(.041,.045,.103),(.055,.045,.13),(.057,.057,.14),(.06,.06,.127)])
 WT=[(1,0,0,0,0),(.92,.08,0,0,0),(.58,.42,0,0,0),(.22,.78,0,0,0),(.04,.96,0,0,0)]
 for k in range(7):
  u=k/6;s=u*u*(3-2*u);WT.append((0,1-s,s,0,0))
 WT.extend([(0,0,1,0,0),(0,0,.78,.22,0),(0,0,.42,.58,0),(0,0,.08,.92,0),(0,0,0,.65,.35),(0,0,0,0,1),(0,0,0,0,1),(0,0,0,0,1)])
 for l,center in enumerate(C):
  ar,cr,w=rad[l];by,bz=1.,0.
  if 4<=l<=15:
   if 5<=l<=11:
    u=(l-5)/6;dy=2*(1-u)*(E[1]-A[1])+2*u*(D[1]-E[1]);dz=2*(1-u)*(E[2]-A[2])+2*u*(D[2]-E[2])
   elif l==4:dy,dz=E[1]-G[1],E[2]-G[2]
   elif 12<=l<=15:
    # One intrinsic constant-angle-per-arclength rule, not per-ring tuning.
    ds=[norm(tuple(b-a for a,b in zip(C[k],C[k+1]))) for k in range(12,15)]
    f=sum(ds[:l-12])/sum(ds);a0=atan2(B[2]-E[2],B[1]-E[1]);a1=atan2(F[2]-B[2],F[1]-B[1]);theta=a0+f*(a1-a0);dy,dz=cos(theta),sin(theta)
   else:dy,dz=C[l+1][1]-C[l-1][1],C[l+1][2]-C[l-1][2]
   ll=sqrt(dy*dy+dz*dz);by,bz=-dz/ll,dy/ll
  for j in range(n):
   a=2*pi*j/n;co,si=cos(a),sin(a);r=ar if si>=0 else cr
   vs.append((center[0]+sg*w*co*W,center[1]+H*r*si*by,center[2]+H*r*si*bz));ws.append(WT[l])
 def ring(l,j):return l*n+j%n
 def add(f,t,group):
  if sg<0:f=tuple(reversed(f));t=tuple(reversed(t))
  fs.append(f);uv.append(t);zones.append(group)
 # UV longitudinal parameter is actual authored neutral material centreline arclength.
 arc=[0.]
 for a,b in zip(C,C[1:]):arc.append(arc[-1]+norm(tuple(v-u for u,v in zip(a,b))))
 for l in range(len(ROWS)-1):
  for j in range(n):
   u=j/n;u1=(j+1)/n;v=.05+.65*(1-arc[l]/arc[-1]);v1=.05+.65*(1-arc[l+1]/arc[-1])
   add((ring(l,j),ring(l+1,j),ring(l+1,j+1),ring(l,j+1)),((.05+.9*u,v),(.05+.9*u,v1),(.05+.9*u1,v1),(.05+.9*u1,v)),('shoulder_axilla' if l<=13 else 'limb'))
 for l,bottom in ((0,False),(len(ROWS)-1,True)):
  ids=[ring(l,j) for j in range(n)];center=tuple(sum(vs[k][a] for k in ids)/n for a in range(3));ci=len(vs);vs.append(center);ws.append(ws[ids[0]]);cu=.23 if not bottom else .72;cv=.85
  ct=lambda j:(cu+.095*cos(2*pi*j/n),cv+(.095 if not bottom else -.095)*sin(2*pi*j/n))
  for j in range(n):
   x,y=(j+1,j) if bottom else (j,j+1);add((ci,ring(l,x),ring(l,y)),((cu,cv),ct(x),ct(y)),('sole' if bottom else 'fixed_pelvis'))
 if sg<0:uv=[tuple((1-u,v) for u,v in t) for t in uv]
 return dict(v=vs,w=ws,f=fs,uv=uv,zone=zones,sk=sk,toe=ring(len(ROWS)-1,n//4),n=n)
