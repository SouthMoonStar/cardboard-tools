# SPDX-License-Identifier: GPL-3.0-or-later
"""Local, millimetre-space folds. Flat coordinates stay available for cutting."""
import math
import bmesh
import numpy as np
from mathutils import Vector
from . import solid

REST='cb_rest_mm'
DEFAULT='STANDARD'
SHARP_JOINT=4

def origin(s):
    """Mesh origin in folded sheet mm. Rest coordinates and UVs never move."""
    return np.asarray(s.get('origin_mm',(0.,0.,0.)),dtype='d')

# Half-widths in board thicknesses. The sharp joint uses room for its
# miter inside the sheet, not an arc on the exterior.
WIDTH={'SHARP':1.5,'LOW':.85,'STANDARD':1.,'HIGH':1.6,'MAX':2.5}

def grade(f):
    return f.get('grade',DEFAULT)

def set_grade(f,level,thickness):
    f['grade']=level
    if level=='SHARP':f['joint']=SHARP_JOINT
    else:f.pop('joint',None)
    f['h']=float(thickness)*WIDTH[level]

def normal(f):
    x,y=f['axis']
    return np.array((-y,x))

def crease(point,axis,thickness,level=DEFAULT):
    f=dict(p=list(map(float,point)),axis=list(map(float,axis)),angles=[0.,0.])
    set_grade(f,level,thickness)
    return f

def frame(f,earlier):
    # Carry a short local basis through preceding folds. Non-crossing crease
    # lines lie in one rigid part of the sheet, even if that part is tilted.
    p=np.array([*f['p'],0.])
    u=np.array([*f['axis'],0.])
    v=np.array([*normal(f),0.])
    if earlier:
        pts=deform(np.array([p,p+.0001*u,p+.0001*v]),earlier)
        p=pts[0];u=pts[1]-p;v=pts[2]-p
        u/=np.linalg.norm(u)
        v-=u*np.dot(u,v);v/=np.linalg.norm(v)
    return (f,p,u,v,np.cross(u,v))

def frames(folds):
    out=[]
    for f in folds:out.append(frame(f,out))
    return out

def deform(flat,steps,initial=None):
    # At each bend, preserve the neutral sheet length through a circular arc.
    # Rotate the thickness vector with its tangent. Beyond the arc the two
    # panels are rigid. An unturned side remains in its exact original place.
    flat=np.asarray(flat,dtype='d')
    pts=flat.copy() if initial is None else initial.copy()
    for f,origin,u,v,z in steps:
        a,b=map(math.radians,f['angles'])
        if not a and not b:continue
        h=f['h']
        d=(flat[:,:2]-f['p'])@normal(f)
        rel=pts-origin
        y0=rel@v;z0=rel@z
        if grade(f)=='SHARP' and f.get('joint')==SHARP_JOINT:
            # Both wings are rigid rotations. Only the strip [-h,h] bridges
            # the crease. In particular a stationary wing never gets thinner.
            half=(b-a)*.5;mid=(a+b)*.5
            sn=abs(math.sin(half));cs=math.cos(half)
            sign=math.copysign(1.,half)
            thick=h/WIDTH['SHARP']
            # Switch continuously from a miter to a pinched, pointed return.
            # Bound the miter BEFORE closure, so we never divide by cos(90).
            limit=math.radians(73.)
            blend=max(0.,min(1.,(abs(half)-limit)/(math.pi*.5-limit)))
            blend=blend*blend*(3.-2.*blend)
            taper=.72*blend
            reach=(1.-blend)/max(cs,math.cos(limit))+taper
            inside=thick*(.5+.001*blend)
            radius=thick*((1.-blend)*min(reach,1.16/max(sn,1.e-9))+taper)
            pivot=sign*(inside-radius*cs)
            reference=a+(b-a)*abs(a)/(abs(a)+abs(b))
            sa=np.where(d<0,math.sin(a),math.sin(b))
            ca=np.where(d<0,math.cos(a),math.cos(b))
            depth=z0-pivot
            y1=ca*y0-sa*depth-pivot*math.sin(reference)
            z1=sa*y0+ca*depth+pivot*math.cos(reference)
            # Map every ply onto the same cross-section. The contact skins
            # approach each other while the outside liner ends at one apex.
            weight=np.maximum(0.,1.-abs(d)/h)
            ridge=sign*(radius-(inside-sign*z0)*reach)
            y1+=weight*(sa*depth-math.sin(mid)*ridge)
            z1+=weight*(math.cos(mid)*ridge-ca*depth)
            pts+=(y1-y0)[:,None]*v+(z1-z0)[:,None]*z
            continue
        if grade(f)=='SHARP' and f.get('joint')==3:
            # A single cut. Meet the two outer planes on the crease and
            # intersect each successive layer along their angle bisector.
            mid=(a+b)*.5;half=(b-a)*.5
            sn=math.sin(half);cs=math.cos(half)
            thick=h/WIDTH['SHARP']
            outer=-math.copysign(thick*.5,half)
            pivot=a+(b-a)*abs(a)/(abs(a)+abs(b))
            depth=z0-outer
            if abs(cs)<1.e-8:
                # At exactly 180 degrees parallel skins have no finite
                # intersection. Close the stack with one square end face.
                fixed=1 if abs(b)>=abs(a) else -1
                distance=d-fixed*h*.5
                u0=np.clip(distance/(h*.5),-1.,1.)
                # Keep the stationary outer corner at the chosen crease.
                # Recess the inner return so that no coplanar caps overlap.
                y=fixed*thick*1.001+u0*(thick*1.001-depth*sn)
                run=np.maximum(0.,np.abs(distance)-h*.5)
                zz=sn*run+depth*np.maximum(0.,1.-run/(thick*1.25))
            else:
                # The outer surface stays straight at all angles. Slide the
                # inner pleats along each wing instead of adding a chamfer.
                # Limit the reach of a near-parallel miter at the crushed tip.
                reach=min(1./cs,6.)
                span=max(h,thick*abs(sn)*reach*1.1)
                falloff=np.maximum(0.,1.-abs(d)/span)
                side=np.sign(d)
                dy=y0+side*depth*sn*reach*falloff
                if reach*cs<1.-1.e-9:
                    # Near closure, a full ply would cross the opposite
                    # wing. Recover its thickness as the wedge opens up.
                    clearance=cs*np.maximum(abs(d),span)/(1.1*thick*abs(sn))
                    dz=depth*np.minimum(1.,clearance)
                else:dz=depth
                y=dy*cs-side*dz*sn
                zz=side*dy*sn+dz*cs
                seam=abs(d)<1.e-5
                y[seam]=0.
                zz[seam]=depth[seam]*reach
            y1=math.cos(mid)*y-math.sin(mid)*zz-outer*math.sin(pivot)
            z1=math.sin(mid)*y+math.cos(mid)*zz+outer*math.cos(pivot)
            pts+=(y1-y0)[:,None]*v+(z1-z0)[:,None]*z
            continue
        if grade(f)=='SHARP' and f.get('joint')==2:
            # Anchor the outside liner itself at the crease. A centre-plane
            # miter would overrun this line by (t / 2) * tan(abs(half)).
            mid=(a+b)*.5;half=(b-a)*.5
            sn=math.sin(half);cs=math.cos(half)
            thick=h/WIDTH['SHARP']
            outer=-math.copysign(thick*.5,half)
            depth=z0-outer
            # The outer pivot stays on the stationary wing. This also handles
            # equal rotations (a single rigid transformation) without drift.
            anchor=a+(b-a)*abs(a)/(abs(a)+abs(b))
            side=np.where(d<0,-1.,1.)
            amount=np.minimum(abs(d)/h,1.)
            reach=y0-side*np.minimum(abs(d),h)
            # For nearly closed folds there is insufficient room for an
            # internal miter. Compress the inner wall within existing spans.
            spread=max(0.,thick*(abs(sn)+.025)-h*cs)
            inside=min(1./max(cs,1.e-8),max(1.,cs+h/thick*abs(sn)-.025))
            y=side*amount*(h*cs-depth*sn+spread)+reach*cs
            # Give clearance to the moving panel, leaving the fixed outer
            # face flush with the pivot even at a complete 180 degree fold.
            bias=(abs(b)-abs(a))/(abs(a)+abs(b))
            y+=bias*spread*(amount+(1.-amount)*abs(depth)/thick)
            zz=(1-amount)*depth*inside+amount*(h*sn+depth*cs)+reach*side*sn
            y1=math.cos(mid)*y-math.sin(mid)*zz-outer*math.sin(anchor)
            z1=math.sin(mid)*y+math.cos(mid)*zz+outer*math.cos(anchor)
            pts+=(y1-y0)[:,None]*v+(z1-z0)[:,None]*z
            continue
        if grade(f)=='SHARP':
            # Preserve unedited historical bends in existing projects.
            # In bisector coordinates the two offset planes meet at
            # (0, z / cos(half)). Limit the miter beyond 135 degrees:
            # two flat facets close the spine without a spike at 180.
            mid=(a+b)*.5
            half=(b-a)*.5
            limit=math.radians(67.5)
            join=min(limit,max(-limit,half))
            c=math.cos(join);sn=math.sin(join)
            side=np.where(d<0,-1.,1.)
            amount=np.minimum(abs(d)/h,1.)
            reach=y0-side*np.minimum(abs(d),h)
            y=side*amount*(h*c-z0*math.sin(half))+reach*math.cos(half)
            zz=(1.-amount)*z0/c+amount*(h*sn+z0*math.cos(half))+reach*side*math.sin(half)
            y1=math.cos(mid)*y-math.sin(mid)*zz
            z1=math.sin(mid)*y+math.cos(mid)*zz
            pts+=(y1-y0)[:,None]*v+(z1-z0)[:,None]*z
            continue
        dist=np.clip(d,-h,h)
        angle=a+(b-a)*(dist+h)/(2*h)
        cs=np.cos(angle);sn=np.sin(angle)
        # sin(x)/x form stays stable as the difference approaches zero.
        half=(angle-a)*.5
        length=(dist+h)*np.sinc(half/np.pi)
        span=2*h*np.sinc((b-a)/(2*np.pi))
        weight=abs(a)/(abs(a)+abs(b))
        def start(fn):
            return -h*fn(a)-weight*(span*fn((a+b)*.5)-h*(fn(a)+fn(b)))
        y1=start(math.cos)+length*np.cos(half+a)+(y0-dist)*cs-z0*sn
        z1=start(math.sin)+length*np.sin(half+a)+(y0-dist)*sn+z0*cs
        pts+=(y1-y0)[:,None]*v+(z1-z0)[:,None]*z
    return pts

def segment_count(f):
    # Bound the gap between the chord and the outermost surface of the
    # circular bend to 4% of board thickness. Equal angles are a rigid turn.
    angle=math.radians(abs(f['angles'][1]-f['angles'][0]))
    if angle<1.e-8:return 0
    radius=2*f['h']/angle+f['h']*.5
    step=2*math.acos(1-.04*f['h']/radius)
    return math.ceil(angle/step)

def resolution(f,preview=False):
    level=grade(f)
    count=6 if preview else segment_count(f)
    if not count:return 0,0
    if level=='SHARP':
        if f.get('joint')==SHARP_JOINT:
            # Keep support cuts only where the closed tip needs them. Use
            # a constant topology during the drag across the transition.
            return (3,3) if preview or abs(f['angles'][1]-f['angles'][0])>146. else (1,1)
        if f.get('joint')!=3:return 2,2
        return (2,2) if abs(f['angles'][1]-f['angles'][0])>=179.999999 else (1,1)
    if level=='LOW':
        count=max(1,round(count*2/3))
        return count,2*count
    if level in ('HIGH','MAX'):
        count=math.ceil(count*1.5) if level=='HIGH' else count*2
        return count,2*count
    # Parallel to the flutes a cut crosses only one strip of web. Here the
    # rim dominates cost, so share all eight cuts at the tightest bends.
    if count>4 and abs(f['axis'][0])<1.e-7:return 8,8
    return count,2*count

def stations(f,core=False):
    # Older files have eight spans until their mesh is rebuilt.
    count=f.get('segments',8)
    if not core:count=f.get('skin_segments',count)
    if count and grade(f)=='SHARP' and f.get('joint')==SHARP_JOINT:
        return np.array([0.]) if count==1 else np.array([-f['h'],0.,f['h']])
    if count and grade(f)=='SHARP' and f.get('joint')==3:
        if count==1:return np.array([0.])
        a,b=f['angles']
        return np.array([0.,f['h'] if abs(b)>=abs(a) else -f['h']])
    return np.linspace(-f['h'],f['h'],count+1) if count else np.empty(0)

def outer_geometry(bm,t):
    # Keep the visible profile detailed. Web flats need no extra faces, but
    # peaks and valleys must follow the paper between stations as well.
    faces=[face for face in bm.faces if face.material_index!=3]
    edges={e for face in faces for e in face.edges}
    peak=t*.5-min(t*.09,.28)
    shoulder=peak-min(t*.055,.18)
    for e in bm.edges:
        if e in edges:continue
        a,b=e.verts
        z=a.co.z
        if abs(z-b.co.z)<1.e-5 and min(abs(abs(z)-peak),abs(abs(z)-shoulder))<1.e-5:
            edges.add(e)
    return [*{v for e in edges for v in e.verts},*edges,*faces]

def prepare(mesh,s,new,preview=None):
    # Split only along the narrow bend zones. BMesh interpolates all UV,
    # material and loop data for every layer, including the corrugated web.
    n=len(mesh.vertices)
    old=mesh.attributes.get(REST)
    xyz=np.empty((n,3),'f')
    if old:old.data.foreach_get('vector',xyz.ravel())
    else:
        mesh.vertices.foreach_get('co',xyz.ravel())
        xyz/=s['unit']
        xyz+=origin(s)
    mesh.vertices.foreach_set('co',xyz.ravel())
    bm=bmesh.new()
    try:
        bm.from_mesh(mesh)
        for f in new:
            direction=Vector((*normal(f),0.))
            center=Vector((*f['p'],0.))
            # Use the maximum needed for a 180 degree turn while dragging.
            # Only commit the cuts needed at the actual angle.
            f['segments'],f['skin_segments']=resolution(f,f is preview)
            if not f['segments']:continue
            def split(geom,offset):
                result=bmesh.ops.bisect_plane(bm,geom=geom,
                    plane_co=center+direction*float(offset),plane_no=direction,dist=1.e-5)
                if grade(f)=='SHARP':
                    for edge in result['geom_cut']:
                        if isinstance(edge,bmesh.types.BMEdge):edge.smooth=False
                return result['geom']
            for offset in stations(f,core=True):
                split(bm.verts[:]+bm.edges[:]+bm.faces[:],offset)
            if f['segments']==f['skin_segments']:continue
            skin=outer_geometry(bm,s['t'])
            for offset in stations(f)[1::2]:
                skin=split(skin,offset)
        bm.normal_update()
        bm.to_mesh(mesh)
    finally:bm.free()
    xyz=np.empty((len(mesh.vertices),3),'f')
    mesh.vertices.foreach_get('co',xyz.ravel())
    attr=mesh.attributes.get(REST) or mesh.attributes.new(REST,'FLOAT_VECTOR','POINT')
    attr.data.foreach_set('vector',xyz.ravel())
    return xyz.astype('d')

def preview_shading(mesh,flat,folds):
    # Mark only the curved skin faces for auto-smoothing. Computing custom
    # split normals on each mouse move is much slower than the bend itself.
    custom=mesh.attributes.get('custom_normal')
    if custom:mesh.attributes.remove(custom)
    mats=np.empty(len(mesh.polygons),'i')
    mesh.polygons.foreach_get('material_index',mats)
    ids=np.empty(len(mesh.loops),'i')
    mesh.loops.foreach_get('vertex_index',ids)
    starts=np.empty(len(mats),'i')
    mesh.polygons.foreach_get('loop_start',starts)
    size=np.diff(np.r_[starts,len(ids)])
    centers=np.add.reduceat(flat[ids,:2],starts,axis=0)/size[:,None]
    curved=np.zeros(len(mats),bool)
    for f in folds:
        if grade(f)!='SHARP':
            curved|=np.abs((centers-f['p'])@normal(f))<f['h']
    smooth=np.empty(len(mats),bool)
    mesh.polygons.foreach_get('use_smooth',smooth)
    smooth[mats<2]=curved[mats<2]
    mesh.polygons.foreach_set('use_smooth',smooth)

def paper_normals(mesh,flat,coords,steps):
    # The two skins should meet their rigid panels tangentially even at low
    # segment counts. A unit displacement through the ply follows exactly the
    # local surface normal. Leave the cut rims sharp and the web automatic.
    mats=np.empty(len(mesh.polygons),'i')
    mesh.polygons.foreach_get('material_index',mats)
    skin=mats<2
    if any(grade(f)=='SHARP' for f,*_ in steps):
        # Keep all sharp facets flat, even for a sheet which also has
        # round folds. Restrict custom normals to the round bends.
        preview_shading(mesh,flat,[step[0] for step in steps])
        smoothed=np.empty(len(mats),bool)
        mesh.polygons.foreach_get('use_smooth',smoothed)
        skin&=smoothed
    if not skin.any():return
    smooth=np.empty(len(mats),bool)
    mesh.polygons.foreach_get('use_smooth',smooth)
    if not smooth[skin].all():
        mesh.polygons.foreach_set('use_smooth',smooth|skin)
    sizes=np.empty(len(mats),'i')
    mesh.polygons.foreach_get('loop_total',sizes)
    mask=np.repeat(skin,sizes)
    ids=np.empty(len(mesh.loops),'i')
    mesh.loops.foreach_get('vertex_index',ids)
    unique,index=np.unique(ids[mask],return_inverse=True)
    points=flat[unique]
    normal=deform(points+[0.,0.,1.],steps)-coords[unique]
    height=points[:,2]
    level=np.abs(height)
    outside=level>(level.max()+level.min())*.5
    sign=np.sign(height)*np.where(outside,1.,-1.)
    loops=np.zeros((len(ids),3),'f')
    loops[mask]=(normal*sign[:,None])[index]
    mesh.normals_split_custom_set(loops)

def write(mesh,coords,unit,flat=None,steps=None,offset=0.):
    mesh.vertices.foreach_set('co',np.asarray((coords-offset)*unit,dtype='f').ravel())
    mesh.update()
    if flat is not None:
        paper_normals(mesh,flat,coords,steps)
        mesh.update()
    solid.invalidate(mesh)

def rebuild(mesh,s):
    folds=s.get('folds',[])
    if folds:
        flat=prepare(mesh,s,folds)
        steps=frames(folds)
        write(mesh,deform(flat,steps),s['unit'],flat,steps,origin(s))

def rescale(s,rx,ry):
    for f in s.get('folds',[]):
        f['p']=[f['p'][0]*rx,f['p'][1]*ry]
        axis=np.asarray(f['axis'])*[rx,ry]
        f['axis']=(axis/np.linalg.norm(axis)).tolist()
    before=origin(s)
    if 'origin_mm' in s:s['origin_mm']=(before*(rx,ry,1.)).tolist()
    return origin(s)-before
