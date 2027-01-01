# SPDX-License-Identifier: GPL-3.0-or-later
"""Local, millimetre-space folds. Flat coordinates stay available for cutting."""
import math
import bmesh
import numpy as np
from mathutils import Vector
from . import solid

REST='cb_rest_mm'
DEFAULT='STANDARD'
# Half-widths in board thicknesses. The sharp joint uses room for its
# miter inside the sheet, not an arc on the exterior.
WIDTH={'SHARP':1.5,'LOW':.85,'STANDARD':1.,'HIGH':1.6,'MAX':2.5}

def grade(f):
    return f.get('grade',DEFAULT)

def set_grade(f,level,thickness):
    f['grade']=level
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
        if grade(f)=='SHARP':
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
    if level=='SHARP':return 2,2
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

def write(mesh,coords,unit,flat=None,steps=None):
    mesh.vertices.foreach_set('co',np.asarray(coords*unit,dtype='f').ravel())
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
        write(mesh,deform(flat,steps),s['unit'],flat,steps)

def rescale(s,rx,ry):
    for f in s.get('folds',[]):
        f['p']=[f['p'][0]*rx,f['p'][1]*ry]
        axis=np.asarray(f['axis'])*[rx,ry]
        f['axis']=(axis/np.linalg.norm(axis)).tolist()
