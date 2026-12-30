# SPDX-License-Identifier: GPL-3.0-or-later
"""Complete authored canine neutral frontier, explicit preview recipe."""
from .quadruped_preview_torso import build_torso
from math import sin,cos,pi,sqrt
def add(a,b):return tuple(x+y for x,y in zip(a,b))
def sub(a,b):return tuple(x-y for x,y in zip(a,b))
def mul(a,s):return tuple(x*s for x in a)
def dot(a,b):return sum(x*y for x,y in zip(a,b))
def norm(a):return sqrt(dot(a,a))
def unit(a):return mul(a,1/norm(a))
def cross(a,b):return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def smooth(t):return t*t*(3-2*t)
def blend(a,b,t):return a+(b-a)*smooth(t)
def bump(x):return 0. if abs(x)>=1 else (1-x*x)**2
def adist(a,b):return abs((a-b+pi)%(2*pi)-pi)
def build_complete(dim, *, revised=False):
 if type(revised) is not bool:raise ValueError('Explicit preview revision required')
 d=build_torso(dim,revised=revised);L,H,W=d['dimensions'];h=24.;T=35.
 v=d['vertices'];f=d['faces'];uv=d['uv'];g=d['groups'];ch=d['charts'];keys=d['keys'];idx={tuple(k):i for i,k in enumerate(keys)};z0=.89*H+.02
 capidx={side:[i for i,x in enumerate(ch)if x=='torso_cap_'+str(side)]for side in (0,24)}
 assert all(len(x)==32 for x in capidx.values())
 def vertex(k,p):a=len(v);v.append(tuple(p));keys.append(k);return a
 def face(a,b,group,chart,slot=None):
  if slot is None:f.append(tuple(a));uv.append(tuple(b));g.append(group);ch.append(chart)
  else:f[slot]=tuple(a);uv[slot]=tuple(b);g[slot]=group;ch[slot]=chart
 # head axial coordinate from existing front ring. t=.15 anatomical neck–head boundary; tip=1.15.
 tx=(0,.10,.15,.25,.35,.45,.55,.65,.75,.85,1.,1.10,1.125)
 zz=(0,.02,.04,.11,.18,.22,.23,.19,.11,.08,.075,.075,.075)
 rxh=min(.37*W,.29*h);rzh=min(.18*H,.34*h)
 xx=(.28*W,*[rxh*x for x in (.80,.72,.78,.90,1,1,.90,.74,.58,.48,.36,.22)])
 rr=(.10*H,*[rzh*x for x in (.78,.72,.78,.90,1,1,.85,.62,.49,.42,.34,.22)])
 def station(t):
  for i in range(len(tx)-1):
   if t<=tx[i+1]+1e-12:
    u=max(0,min(1,(t-tx[i])/(tx[i+1]-tx[i])));return blend(xx[i],xx[i+1],u),blend(rr[i],rr[i+1],u),h*blend(zz[i],zz[i+1],u)
  raise ValueError(t)
 def headpos(t,j):
  th=2*pi*(j%32)/32;x,r,z=station(t);d0=min(adist(th,pi/8),adist(th,7*pi/8))
  # Bounded original socket/lid/closed integrated eye radial relief. Mouth/lip and nostril compact masks.
  e=bump((t-.65)/.10);rel=e*(-.04*bump(d0/(pi/8))+.018*bump((d0-pi/10)/(pi/28))+.045*bump(d0/(pi/20)))
  m=min(adist(th,-pi/8),adist(th,9*pi/8));rel+=bump((t-.90)/.16)*(-.025*bump(m/(pi/16))+.012*bump((m-pi/22)/(pi/32)))
  nost=min(adist(th,pi/6),adist(th,5*pi/6));rel+=-.025*bump((t-1.10)/.055)*bump(nost/(pi/12))
  assert .93<=1+rel<=1.07
  return (x*cos(th)*(1+rel),.48*L+h*t,z0+z+r*sin(th)*(1+rel))
 hs=[i/20 for i in range(23)]+[1.125]
 # Remove only strictly interior vertices of new ear-root openings, never prior mesh indices.
 openings=[(7,2),(7,10)]
 unused=lambda i,j:any(a<i<a+4 and b<j<b+4 for a,b in openings)
 missing=lambda i,j:any(a<=i<a+4 and b<=j<b+4 for a,b in openings)
 G={(0,j):idx['trunk',24,j] for j in range(32)}
 for i,t in enumerate(hs[1:],1):
  for j in range(32):
   if not unused(i,j):G[i,j]=vertex(('head_ring',i,j),headpos(t,j))
 def HU(i,j):return (.52+.44*hs[i]/hs[-1],.49+.24*j/32)
 for i in range(len(hs)-1):
  for j in range(32):
   if missing(i,j):continue
   ii=i+1;jj=(j+1)%32;region='neck' if hs[ii]<=.15+1e-10 else 'head' if hs[i]<.75-1e-10 else 'muzzle'
   face((G[i,j],G[ii,j],G[ii,jj],G[i,jj]),(HU(i,j),HU(ii,j),HU(ii,j+1),HU(i,j+1)),region,'head_strip')
 ci=idx['torso_cap',24,0];v[ci]=(0.,.48*L+1.15*h,z0+.075*h);keys[ci]=('head_tip',0,0);i=len(hs)-1
 for j,slot in enumerate(capidx[24]):
  U=lambda k:(.32+.07*cos(2*pi*k/32),.60-.07*sin(2*pi*k/32))
  face((ci,G[i,(j+1)%32],G[i,j]),((.32,.60),U(j+1),U(j)),'muzzle','muzzle_cap',slot)
 # Ears, each shared patch primitive. Positive physical side is PRODUCT right.
 rootdot={};earroot={};earlength={};emap={}
 path=[(7,j)for j in range(2,6)] # construct oriented removed patch cycle below
 path=[(i,2)for i in range(7,11)]+[(11,j)for j in range(2,6)]+[(i,6)for i in range(11,7,-1)]+[(7,j)for j in range(6,2,-1)]
 assert len(path)==16 and len(set(path))==16
 for side,sg in [('right',1),('left',-1)]:
  pth=path if sg==1 else [(i,16-j)for i,j in path]
  root=[G[a,b]for a,b in pth];earroot[side]=root;C=tuple(sum(v[k][j]for k in root)/16 for j in range(3));A=unit((sg*.30,-.10,1.));E=unit(sub((0,1,0),mul(A,dot(A,(0,1,0)))));F=unit(cross(A,E))
  es=[0,.17,.34,.51,.68,.85,.96];rings=[root]
  rs=[sub(v[k],C) for k in root]
  for l,t in enumerate(es[1:],1):
   c=add(add(C,mul(A,.36*h*t)),(0,-.06*h*t*t,0));r=[]
   for j,o in enumerate(rs):
    q=add(c,add(mul(E,dot(E,o)*(1-.88*t)),add(mul(F,dot(F,o)*(1-.91*t)*(1-.35*smooth(t))),mul(A,dot(A,o)*(1-smooth(t))))))
    r.append(vertex(('ear',side,l,j),q))
   rings.append(r)
  c=add(add(C,mul(A,.36*h)),(0,-.06*h,0));tip=vertex(('ear_tip',side,0,0),c);earlength[side]=dot(sub(add(c,(0,.06*h,0)),C),A)
  # outward radial normal from original parent head parameterization, using finite exact neighboring stations
  rootdot[side]=min(dot(unit(sub(v[rings[1][j]],v[rings[0][j]])),unit(cross(sub(headpos(hs[a]+.0001,b),headpos(hs[a]-.0001,b)),sub(headpos(hs[a],b+.0001),headpos(hs[a],b-.0001)))))for j,(a,b)in enumerate(pth))
  # Positive side cycle as original removed patch; mirrored side faces reversed.
  x=.52 if sg==1 else .76
  def EU(l,j):return (x+.20*j/16,.90+.05*es[l]/es[-1])
  for l in range(len(rings)-1):
   for j in range(16):
    k=(j+1)%16;a=(rings[l][j],rings[l][k],rings[l+1][k],rings[l+1][j]);b=(EU(l,j),EU(l,j+1),EU(l+1,j+1),EU(l+1,j))
    if sg<0:a=a[::-1];b=tuple((2*x+.20-u,w)for u,w in b[::-1])
    face(a,b,'ear.'+side,'ear_'+side+'_strip')
  cu=x+.1;cv=.965;r=.012
  def CU(j):return(cu+r*cos(2*pi*j/16),cv+(r if sg==1 else -r)*sin(2*pi*j/16))
  for j in range(16):
   a=(tip,rings[-1][j],rings[-1][(j+1)%16]);b=((cu,cv),CU(j),CU(j+1))
   if sg<0:a=a[::-1];b=b[::-1]
   face(a,b,'ear.'+side,'ear_'+side+'_cap')
 # tail: 4 rump collar sections and 16 longitudinal sections incl .98 last finite ring.
 y0=d['rear_trunk_y_cm'] if revised else -.48*L;delta=min(.10*H,.18*T);rb=min(.12*W,.09*H,.18*T);yb=y0-delta;zb=z0+.08*H
 root=[idx['trunk',0,j]for j in range(32)];rings=[root];tlength=[0.]
 for k in range(1,5):
  t=k/4;cx=blend(.28*W,rb,t);cz=blend(.09*H,.85*rb,t);cy=y0-delta*t;cc=blend(z0,zb,t)
  rings.append([vertex(('tail_ring',k,j),(cx*cos(2*pi*j/32),cy,cc+cz*sin(2*pi*j/32)))for j in range(32)]);tlength.append(delta*t)
 # Exact original material surfaces sampled with conservative both-diagonal q lower bound.
 def analytic_ring(u):
  r=rb*(1-.88*smooth(u));cy=yb-T*u;cc=zb+.18*T*smooth(u)
  return [(r*cos(2*pi*j/32),cy,cc+.85*r*sin(2*pi*j/32))for j in range(32)]
 def interval_bound(a,b):
  A,B=analytic_ring(a),analytic_ring(b)
  chords=[norm(sub(R[j],R[(j+1)%32]))for R in (A,B)for j in range(32)]
  cmin,cmax=min(chords),max(chords)
  lon=max(norm(sub(A[j],B[j]))for j in range(32))
  diag=max(max(norm(sub(A[j],B[(j+1)%32])),norm(sub(A[(j+1)%32],B[j])))for j in range(32))
  dy=T*(b-a)
  return 2*sqrt(3)*cmin*dy/(cmax*cmax+lon*lon+diag*diag),dy,cmax
 frozen=[0.]+[k/16 for k in range(1,16)]+[.98]
 samples=[];split_receipt=[]
 def resolve(a,b,depth=0):
  q,dy,cmax=interval_bound(a,b)
  if q>=.0501:
   samples.append((a,b,q,depth))
   if len(samples)>64:raise ValueError('tail span cap')
   return
  if depth>=3 or dy<=cmax:raise ValueError('tail analytic bound unsupported')
  split_receipt.append((a,b,q,depth));m=(a+b)/2
  resolve(a,m,depth+1);resolve(m,b,depth+1)
 for a,b in zip(frozen,frozen[1:]):resolve(a,b)
 ts=[b for a,b,q,depth in samples]
 assert all(u in [0.]+ts for u in frozen)
 d['tail_sampling_certificate']={'frozen_original_stations':frozen,'actual_intervals':samples,'split_intervals':split_receipt,'analytic_min_q_bound':min(x[2] for x in samples),'span_cap':64,'depth_cap':3,'inward_q_bound':.0501}
 for k,u in enumerate(ts,5):
  r=rb*(1-.88*smooth(u));cy=yb-T*u;cc=zb+.18*T*smooth(u)
  rings.append([vertex(('tail_ring',k,j),(r*cos(2*pi*j/32),cy,cc+.85*r*sin(2*pi*j/32)))for j in range(32)]);tlength.append(delta+T*u)
 def TU(l,j):return (.02+.46*tlength[l]/tlength[-1],.90+.08*(1-j/32))
 for l in range(len(rings)-1):
  for j in range(32):
   k=(j+1)%32
   face((rings[l][j],rings[l][k],rings[l+1][k],rings[l+1][j]),(TU(l,j),TU(l,j+1),TU(l+1,j+1),TU(l+1,j)),'tail','tail_strip')
 ci=idx['torso_cap',0,0];v[ci]=(0.,yb-T,zb+.18*T);keys[ci]=('tail_tip',0,0)
 for j,slot in enumerate(capidx[0]):
  U=lambda k:(.12+.07*cos(2*pi*k/32),.60+.07*sin(2*pi*k/32))
  face((ci,rings[-1][j],rings[-1][(j+1)%32]),((.12,.60),U(j),U(j+1)),'tail','tail_cap',slot)
 # Keep all prior source internals exact; product semantic ownership map only (no alterations to proven physical names).
 d['recipe_identity']='canine/18/rig-18' if revised else 'canine/17/rig-17'
 d['product_semantic_side_map']={'left':'right','right':'left'}
 d['new_anchors']={'head_length_cm':h,'tail_length_cm':T,'head_base_y_cm':.48*L+.15*h,'nose_tip_y_cm':.48*L+1.15*h,'tail_base_y_cm':yb,'tail_tip_y_cm':yb-T,'ear_length_axis_cm':earlength,'ear_root_outward_min_cos':rootdot,'ear_root_ids':earroot}
 d['material_mask_intent']={'muzzle':'connected radial lip/nostril relief; UV semantic region','eye':'connected radial socket/lid relief; UV mask only','paws':'unchanged existing sole UV, semantic pad/digit/nail mask intent only; no material field or additional component'}
 return d
