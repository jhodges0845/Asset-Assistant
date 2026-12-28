# SPDX-License-Identifier: GPL-3.0-or-later
"""Authored connected canine torso; frozen v17 frontier, legacy untouched."""
from .quadruped_preview_fore import cage as fore_cage
from .quadruped_preview_hind import cage as hind_cage
from math import sin,cos,pi,sqrt
def add(a,b):return tuple(x+y for x,y in zip(a,b))
def sub(a,b):return tuple(x-y for x,y in zip(a,b))
def mul(a,s):return tuple(x*s for x in a)
def norm(a):return sqrt(sum(x*x for x in a))
def unit(a):return mul(a,1/norm(a))
def dot(a,b):return sum(x*y for x,y in zip(a,b))
def cross(a,b):return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
PROFILE=((-0.48,.28,.09),(-.24,.48,.14),(-.04,.42,.115),(.16,.52,.14),(.48,.28,.10))
BODIES={'standard':(70.,55.,24.),'tall':(76.,72.,17.)}
OPENINGS=(('hind','left',4,26),('hind','right',4,18),('fore','left',14,26),('fore','right',14,18))
def build_torso(dim):
 L,H,W=dim;v=[];faces=[];uv=[];groups=[];keys=[];charts=[]
 def vertex(key,p):i=len(v);v.append(tuple(p));keys.append(key);return i
 def face(f,t,group,chart):faces.append(tuple(f));uv.append(tuple(t));groups.append(group);charts.append(chart)
 def profile(s):
  for (a,w0,h0),(b,w1,h1) in zip(PROFILE[:-1],PROFILE[1:]):
   if s<=b+1e-12:
    u=max(0.,min(1.,(s-a)/(b-a)));u=u*u*(3-2*u);return w0+(w1-w0)*u,h0+(h1-h0)*u
  raise ValueError(s)
 def point(i,j):
  s=-.48+.96*i/24;w,h=profile(s);theta=2*pi*(j%32)/32
  return (W*w*cos(theta),L*s,H*(.89+h*sin(theta))+.02)
 def unused(i,j):return any(a<i<a+4 and b<j<b+4 for _,_,a,b in OPENINGS)
 missing=lambda i,j:any(a<=i<a+4 and b<=j<b+4 for _,_,a,b in OPENINGS)
 G={}
 for i in range(25):
  for j in range(32):
   if not unused(i,j):G[i,j]=vertex(('trunk',i,j),point(i,j))
 bodyuv=lambda i,j:(.02+.46*i/24,.02+.46*j/32)
 for i in range(24):
  for j in range(32):
   if missing(i,j):continue
   face((G[i,j],G[i+1,j],G[i+1,(j+1)%32],G[i,(j+1)%32]),(bodyuv(i,j),bodyuv(i+1,j),bodyuv(i+1,j+1),bodyuv(i,j+1)),'trunk','trunk')
 for i,back in [(0,True),(24,False)]:
  ci=vertex(('torso_cap',i,0),(0.,L*(-.48 if back else .48),.89*H+.02));x=.12 if back else .32;y=.60
  U=lambda j:(x+.07*cos(2*pi*j/32),y+(.07 if back else -.07)*sin(2*pi*j/32))
  for j in range(32):
   a,b=(j,j+1) if back else (j+1,j)
   face((ci,G[i,a%32],G[i,b%32]),((x,y),U(a),U(b)),'torso_cap','torso_cap_'+str(i))
 branchmaps={};rigspec={};certs={}
 fore_src=fore_cage(dim,'left')['v'];hind_src=hind_cage(dim,'left')['v'];fore_y=min(p[1] for p in fore_src[7*16:18*16]);hind_y=max(p[1] for p in hind_src[7*16:20*16]);sep=(fore_y+hind_y)*.5;clear=.02
 if fore_y-hind_y<=2*clear:raise ValueError('distal material corridor incompatible')

 for idx,(role,side,i0,j0) in enumerate(OPENINGS):
  sg=1 if side=='left' else -1;mid=i0+2;hi=i0+4;low=i0;ja=j0+4 if sg>0 else j0;jb=j0 if sg>0 else j0+4;jm=j0+2;direction=1 if jb>ja else -1
  # Exact square perimeter sampled one edge-grid step at a time, start lateral midpoint.
  targets=[(mid,ja),(hi,ja),(hi,jm),(hi,jb),(mid,jb),(low,jb),(low,jm),(low,ja),(mid,ja)];path=[]
  for (a,b),(e,m) in zip(targets[:-1],targets[1:]):
   n=abs(e-a)+abs(m-b);assert n==2
   for j in range(n):path.append((a+(e-a)*j//n,b+(m-b)*j//n))
  assert len(path)==16
  root=[G[i,j] for i,j in path];lower=(fore_cage if role=='fore' else hind_cage)(dim,side);nr=len(lower['v'])//16;assert nr in (18,20)
  # Authored neutral lane: exact signed root centroid, coherent original cage/pivots.
  # No change to sagittal shape, material coordinates, or prior root/control law.
  lane=sum(v[i][0] for i in root)/16;dx=lane-sg*.39*W
  lower['v']=[(p[0]+dx,p[1],p[2]) for p in lower['v']];lower['sk']=[(p[0]+dx,p[1],p[2]) for p in lower['sk']]
  src=lower['v'];ring7=src[7*16:8*16];ring8=src[8*16:9*16];ctrl=[];rootdots=[];distaldots=[];movement=[]
  def project(p):
   xx=max(clear,sg*p[0])*sg
   yy=max(sep+clear,p[1]) if role=='fore' else min(sep-clear,p[1]);return (xx,yy,p[2])
  def margin(p):return min(sg*p[0]-clear,p[1]-sep-clear if role=='fore' else sep-clear-p[1])
  for j,(i,k) in enumerate(path):
   p0=v[root[j]];p3=ring7[j];delta=sub(p3,p0);d=norm(delta)
   n0=unit(cross(sub(point(i+1,k),point(i-1,k)),sub(point(i,k+1),point(i,k-1))))
   p1=add(p0,mul(unit(add(n0,unit(delta))),.28*d));p2=sub(p3,mul(unit(sub(ring8[j],ring7[j])),.30*d));q1,q2=project(p1),project(p2)
   rootdots.append(dot(unit(sub(q1,p0)),n0));distaldots.append(dot(unit(sub(p3,q2)),unit(sub(ring8[j],ring7[j]))));movement.append([norm(sub(q1,p1)),norm(sub(q2,p2))]);ctrl.append((p0,q1,q2,p3))
  ctr=tuple(sum(v[i][k] for i in root)/16 for k in range(3));jac=[]
  for j,(p0,p1,p2,p3) in enumerate(ctrl):
   j1=(j+1)%16;adj=ctrl[j1];d0=mul(add(sub(p1,p0),sub(adj[1],adj[0])),1.5);edge0=sub(adj[0],p0);rad=sub(mul(add(p0,adj[0]),.5),ctr);normal=mul(cross(d0,edge0),sg);jac.append(dot(normal,rad)/max(1e-30,norm(normal)*norm(rad)))
  mins=min(margin(p) for c in ctrl for p in c);distalmin=min(margin(p) for p in src[7*16:nr*16]);endptsmin=min(margin(p) for c in ctrl for p in (c[0],c[3]));certs[role+'-'+side]=dict(separator_y_cm=sep,clearance_cm=clear,control_hull_min_margin_cm=mins,distal_min_margin_cm=distalmin,endpoint_min_margin_cm=endptsmin,max_control_projection_cm=max(x for r in movement for x in r),min_root_outward_cos=min(rootdots),min_root_positive_jacobian_cos=min(jac),min_distal_continuity_cos=min(distaldots),controls=ctrl,pass_certificate=bool(min(mins,distalmin,endptsmin)>=-1e-12 and min(rootdots)>0 and min(jac)>0 and min(distaldots)>=.999999))
  rings=[root]
  for k in range(1,8):
   t=k/8;u=1-t;r=[]
   for j,(p0,p1,p2,p3) in enumerate(ctrl):
    q=tuple(u**3*a+3*u*u*t*b+3*u*t*t*c+t**3*d for a,b,c,d in zip(p0,p1,p2,p3));r.append(vertex((role,side,'transition',k,j),q))
   rings.append(r)
  for row in range(7,nr):
   rings.append([vertex((role,side,'lower',row,j),src[row*16+j]) for j in range(16)])
  branchmaps[role+'-'+side]=dict(perimeter_grid=path,rings=rings,neutral_lane_x_cm=lane,source_x_translation_cm=dx);rigspec[role+'-'+side]=lower['sk']
  x=.52+.24*(idx%2);y=.02+.24*(idx//2);Buv=lambda l,j:(x+.2*j/16,y+.2*(1-l/(len(rings)-1)))
  for l in range(len(rings)-1):
   for j in range(16):
    a=(rings[l][j],rings[l+1][j],rings[l+1][(j+1)%16],rings[l][(j+1)%16]);u=(Buv(l,j),Buv(l+1,j),Buv(l+1,j+1),Buv(l,j+1))
    if sg<0:a=tuple(reversed(a));u=tuple((2*x+.2-xx,yy) for xx,yy in reversed(u))
    face(a,u,role+'-'+side+('-transition' if l<8 else '-lower'),role+'-'+side)
  bottom=rings[-1];c=tuple(sum(v[i][k] for i in bottom)/16 for k in range(3));ci=vertex((role,side,'sole_cap',0,0),c);cu=[.12,.32,.58,.84][idx];cv=.82
  def du(j):return (cu+.065*cos(2*pi*j/16),cv-.065*sin(2*pi*j/16))
  for j in range(16):
   a=(ci,bottom[(j+1)%16],bottom[j]);u=((cu,cv),du(j+1),du(j))
   if sg<0:a=tuple(reversed(a));u=tuple((2*cu-xx,yy) for xx,yy in reversed(u))
   face(a,u,role+'-'+side+'-sole',role+'-'+side+'-sole')
 return dict(recipe_identity='private-neutral-dual-lane-v1',dimensions=dim,vertices=v,faces=faces,uv=uv,groups=groups,charts=charts,keys=keys,branches=branchmaps,anatomical_pivots=rigspec,proximal_certificates=certs,distal_fore_min_y=fore_y,distal_hind_max_y=hind_y)
