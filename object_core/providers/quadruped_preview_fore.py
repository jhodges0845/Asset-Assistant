# SPDX-License-Identifier: GPL-3.0-or-later
"""Original forequarter mechanical specimen. Centimeters, +Y cranial, +Z dorsal.
No surface derived from prior mesh; no retopology, generated shell or portable runtime deps.
"""
from math import sin,cos,pi,sqrt,atan2,acos
IDENTITY="canine-authoring/forequarter-cage-1-private"
BONES=("rib","scapula","humerus","forearm","paw")
BODIES={"standard":(70.,55.,24.),"independent":(76.,72.,17.)}
# (named section, center_z/height, caudal & cranial y/trunk-length, center X/width,
# ML half-width/width, thorax/scapula/humerus/forearm/paw native weights)
ROWS=(
 ("fixed_dorsal_thorax",1.00,-.14,.225,.27,.22,(1,0,0,0,0)),
 ("upper_ribs",.948,-.160,.263,.28,.26,(.91,.09,0,0,0)),
 ("scapular_spine",.885,-.170,.296,.30,.28,(.62,.38,0,0,0)),
 ("scapular_fossa",.805,-.173,.307,.32,.30,(.38,.57,.05,0,0)),
 ("glenoid_deltoid",.726,-.151,.292,.35,.29,(.20,.59,.21,0,0)),
 ("caudal_axillary_pleat",.665,-.115,.251,.37,.25,(.10,.46,.44,0,0)),
 ("axillary_slack",.615,-.038,.209,.39,.22,(.04,.29,.67,0,0)),
 ("triceps_belly",.558,-.018,.149,.39,.185,(0,.09,.86,.05,0)),
 ("elbow_proximal",.510,-.041,.111,.39,.15,(0,0,.79,.21,0)),
 ("olecranon",.469,-.056,.101,.39,.14,(0,0,.45,.55,0)),
 ("radius_proximal",.417,-.025,.120,.39,.13,(0,0,.12,.88,0)),
 ("radius_mid",.305,.020,.131,.39,.112,(0,0,0,1,0)),
 ("carpus_proximal",.170,.068,.152,.39,.095,(0,0,0,1,0)),
 ("carpus",.112,.076,.158,.39,.098,(0,0,0,.85,.15)),
 ("metacarpals",.079,.080,.179,.39,.105,(0,0,0,.40,.60)),
 ("pad_upper",.043,.081,.218,.39,.135,(0,0,0,0,1)),
 ("toe_knuckles",.020,.083,.238,.39,.140,(0,0,0,0,1)),
 ("flat_sole",0,.091,.237,.39,.127,(0,0,0,0,1)),
)
def norm(v):return sqrt(sum(x*x for x in v))
def cage(dim,side):
 L,H,W=dim;sg=1 if side=='left' else -1;n=16;vs=[];ws=[];fs=[];uv=[];zones=[];sole=.02
 for l,(name,z,back,front,x,w,weights) in enumerate(ROWS):
  for j in range(n):
   a=2*pi*j/n;co,si=cos(a),sin(a);y=(front+back)*.5+(front-back)*.5*si
   # Anterior/lateral scapular ridge, caudomedial ribcage & axillary pleat
   # appear in section contour and influence flow; no additional overlaid surface.
   sculpt=(max(0,co)*max(0,si)*.07 if 2<=l<=6 else 0)
   if 3<=l<=6:sculpt-=.08*max(0,-si)*max(0,co)
   xg=(x+w*co*(1+sculpt))*W
   zg=z*H+sole
   if l in (4,5,6):zg+=max(0.,-si)*(.016 if l==5 else .008)*H
   vs.append((sg*xg,y*L,zg));ww=list(weights)
   if 2<=l<=6:
    # Caudomedial ribs stay under thoracic control; forward/lateral surface slides with scapula.
    a0=min(ww[1],(.25 if l<5 else .12)*max(-si,0)*(.5+.5*max(-co,0)))
    ww[0]+=a0;ww[1]-=a0
   ws.append(tuple(ww))
 def ring(l,j):return l*n+j%n
 def add(f,t,zone):
  if sg<0:f=tuple(reversed(f));t=tuple(reversed(t))
  fs.append(f);uv.append(t);zones.append(zone)
 # Contiguous sewn-by-index surface, not a pile of shell parts; seam is UV-only.
 for l in range(len(ROWS)-1):
  for j in range(n):
   u=j/n;u1=(j+1)/n;v=.05+.65*(1-l/(len(ROWS)-1));v1=.05+.65*(1-(l+1)/(len(ROWS)-1))
   add((ring(l,j),ring(l+1,j),ring(l+1,j+1),ring(l,j+1)),
       ((.05+.9*u,v),(.05+.9*u,v1),(.05+.9*u1,v1),(.05+.9*u1,v)),('shoulder_axilla' if l in range(1,8) else 'limb'))
 # Positive separate cap charts entirely outside side strip. Both are physical caps.
 for l,bottom in ((0,False),(len(ROWS)-1,True)):
  ids=[ring(l,j) for j in range(n)];center=tuple(sum(vs[k][a] for k in ids)/n for a in range(3));ci=len(vs);vs.append(center);ws.append(ws[ids[0]]);cu=.23 if not bottom else .72;cv=.85
  ct=lambda j:(cu+.095*cos(2*pi*j/n),cv+(.095 if not bottom else -.095)*sin(2*pi*j/n))
  for j in range(n):
   x,y=(j+1,j) if bottom else (j,j+1);add((ci,ring(l,x),ring(l,y)),((cu,cv),ct(x),ct(y)),('sole' if bottom else 'fixed_thorax'))
 # Mirror the UV x coordinate also when winding reverses so the right chart stays positive.
 if sg<0:uv=[tuple((1-u,v) for u,v in t) for t in uv]
 xx=sg*.39*W
 sk=[(xx,-.011*L,.971*H+sole),(xx,.182*L,.716*H+sole),(xx,.017*L,.473*H+sole),(xx,.119*L,.105*H+sole),(xx,.237*L,sole)]
 # Tip anterior vertex j=n/4 on last row is the actual toe contact.
 return dict(v=vs,w=ws,f=fs,uv=uv,zone=zones,sk=sk,toe=ring(len(ROWS)-1,n//4),n=n)
