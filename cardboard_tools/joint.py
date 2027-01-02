# SPDX-License-Identifier: GPL-3.0-or-later
"""Rigid paper contacts in rest space. No booleans, constraints or extra mesh data."""
import json
import math
import numpy as np
from mathutils import Vector, Matrix, geometry
from mathutils.bvhtree import BVHTree
from . import sheet as S, foldmesh as F

KEY='cb_joint_v1'
NAMES={1:'正面',-1:'反面',0:'侧边'}
MODES=(('EDGE','垂直','B 的侧边接到 A 的选定面'),
       ('FACE','平行','B 的纸面贴到 A 的选定面'))

def basis(point,x,y):
    z=x.cross(y)
    if z.length_squared<1.e-35:raise ValueError('选中的接触面过窄，请改选另一处')
    z.normalize();x=x.normalized()
    m=Matrix((x,z.cross(x),z)).transposed().to_4x4()
    m.translation=point
    return m

def coords(s,uv,side,along=(1.,0.)):
    # Stable even after cutting or re-tessellating a fold. XY are fractions
    # of the full blank, not coordinates relative to a clipped bounding box.
    return [float(uv[0])/s['w'],float(uv[1])/s['h'],int(side),
            float(along[0])/s['w'],float(along[1])/s['h']]

def point_mm(s,p):
    # A partial overlap can put the contact off the middle of a rim.
    # Old five-value rim records remain at half thickness.
    height=p[5] if len(p)>5 and not p[2] else p[2]*.5
    return (p[0]*s['w'],p[1]*s['h'],height*s['t'])

def anchor(s,p,world,steps=None):
    if steps is None:steps=F.frames(s.get('folds',[]))
    origin=np.asarray(point_mm(s,p),'d')
    t=np.array([p[3]*s['w'],p[4]*s['h'],0.])
    t/=np.linalg.norm(t)
    bitan=np.array([0.,p[2],0.]) if p[2] else np.array([0.,0.,1.])
    # Symmetric finite differences on the developed sheet, then transform
    # the tangent pair so non-uniform object scale is accounted for once.
    a,b,c,d,e=F.deform([origin,origin+.001*t,origin-.001*t,origin+.001*bitan,origin-.001*bitan],steps)
    m=world.to_3x3()
    x=m@Vector(b-c);y=m@Vector(d-e)
    if m.determinant()<0:y.negate()
    return basis(world@Vector((a-F.origin(s))*s['unit']),x,y)

class Surface:
    """Closed picking proxy made only from the two outside liners and rim.
    The open flutes consequently accept a side hit even between two waves.
    The proxy is entirely in memory and never becomes a scene object.
    """
    def __init__(self,ob):
        s=self.s=S.check(ob);mesh=ob.data
        self.ob=ob;self.world=ob.matrix_world.copy()
        self.steps=F.frames(s.get('folds',[]))
        xyz=np.empty((len(mesh.vertices),3),'f')
        mesh.vertices.foreach_get('co',xyz.ravel())
        attr=mesh.attributes.get(F.REST)
        if self.steps or attr is not None:
            if not attr:raise ValueError('这张纸板缺少折弯坐标')
            rest=np.empty_like(xyz);attr.data.foreach_get('vector',rest.ravel())
        else:rest=xyz/s['unit']+F.origin(s)
        self.xyz=xyz;self.rest=rest
        triangles=mesh.loop_triangles
        inds=np.empty((len(triangles),3),'i');triangles.foreach_get('vertices',inds.ravel())
        mats=np.empty(len(triangles),'i');triangles.foreach_get('material_index',mats)
        self.front=inds[(mats==0)&(rest[inds,2].min(axis=1)>.49*s['t'])]
        self.back=inds[(mats==1)&(rest[inds,2].max(axis=1)<-.49*s['t'])]
        if not len(self.front) or not len(self.back):raise ValueError('没有找到两侧面纸')
        # Winding on the original +Z skin gives outward rim normals,
        # including the walls of actual holes and non-convex cutouts.
        border={}
        for tri in self.front.tolist():
            for a,b in ((tri[0],tri[1]),(tri[1],tri[2]),(tri[2],tri[0])):
                if (b,a) in border:del border[b,a]
                else:border[a,b]=True
        edges=np.array(list(border),dtype='i')
        if not len(edges):raise ValueError('无法找到可拼接的侧边')
        xy=rest[edges,:2].astype('d')
        lens=np.linalg.norm(xy[:,1]-xy[:,0],axis=1)
        good=lens>1.e-5
        edges=edges[good];xy=xy[good]
        if not len(edges):raise ValueError('纸板轮廓过小')
        self.edges=xy
        self.top=xyz[edges]
        low=np.column_stack((xy.reshape(-1,2),np.full(2*len(xy),-.5*s['t'])))
        self.bottom=((F.deform(low,self.steps)-F.origin(s))*s['unit']).reshape(-1,2,3).astype('f')
        self.mid=(self.top+self.bottom)*.5
        self.rim=np.concatenate((self.top,self.bottom[:,::-1]),axis=1)
        base=len(xyz)
        corners=np.arange(len(edges)*4,dtype='i').reshape(-1,4)+base
        self.walls=corners[:,[0,3,2,0,2,1]].reshape(-1,3)
        coords=np.vstack((xyz,self.rim.reshape(-1,3)))
        tri=np.vstack((self.front,self.back,self.walls))
        self.shell=coords[tri]
        self.tree=BVHTree.FromPolygons(coords.tolist(),tri.tolist(),all_triangles=True)
        self.inv=self.world.inverted_safe()
        self.line_vertices=np.vstack((self.top,self.bottom)).reshape(-1,3)
        # Consecutive edge order, for Tab cycling. Keep contact choice
        # deterministic when Blender renumbers vertices during a rebuild.
        starts={a:i for i,(a,b) in enumerate(edges.tolist())}
        remaining=set(range(len(edges)));order=[]
        for j in range(len(edges)):
            while j in remaining:
                remaining.remove(j);order.append(j)
                j=starts.get(int(edges[j,1]),-1)
        self.order=order
    def edge(self,i,fraction=.5):
        a,b=self.edges[i];xy=a+(b-a)*fraction
        p=coords(self.s,xy,0,b-a)
        m=anchor(self.s,p,self.world,self.steps)
        lo,hi=self.mid[i]
        m.translation=self.world@Vector(lo+fraction*(hi-lo))
        return Contact(self,p,m,i)
    def nearest(self,p):
        a=self.edges[:,0];d=self.edges[:,1]-a
        u=np.clip(np.sum((np.asarray(p[:2])-a)*d,axis=1)/np.sum(d*d,axis=1),0.,1.)
        return int(np.argmin(np.sum((a+u[:,None]*d-p[:2])**2,axis=1)))
    def cast(self,eye,ray):
        local=self.inv@eye;direction=(self.inv.to_3x3()@ray).normalized()
        v,n,i,dist=self.tree.ray_cast(local,direction)
        if v is None:return
        if i>=len(self.front)+len(self.back):
            j=(i-len(self.front)-len(self.back))//2
            a,b=map(Vector,self.mid[j])
            _,t=geometry.intersect_point_line(v,a,b)
            return self.edge(j,max(0.,min(1.,t)))
        sign=1 if i<len(self.front) else -1
        indices=self.front[i] if sign==1 else self.back[i-len(self.front)]
        src=list(map(Vector,self.xyz[indices]));flat=list(map(Vector,self.rest[indices]))
        # Orthographic rays may start hundreds of metres from a 5 mm
        # sheet. Drop their float32 depth error onto the actual triangle.
        v=v-n*((v-src[0]).dot(n))
        pt=geometry.barycentric_transform(v,*src,*flat)
        p=coords(self.s,pt,sign)
        # The real hit on a faceted arc takes precedence over the ideal arc.
        frame=anchor(self.s,p,self.world,self.steps)
        z=(self.inv.to_3x3().transposed()@n).normalized()
        x=frame.col[0].xyz
        if abs(x.dot(z))<.999:
            frame=basis(self.world@v,z.cross(x).cross(z),z.cross(x))
        else:frame.translation=self.world@v
        return Contact(self,p,frame,None,i)

class Contact:
    def __init__(self,surface,p,m,edge=None,triangle=None):
        self.surface=surface;self.p=p;self.frame=m;self.index=edge;self.triangle=triangle
    @property
    def side(self):return self.p[2]
    @property
    def position(self):return self.frame.translation
    @property
    def name(self):return NAMES[self.side]

def roll(target,source,degrees):
    # Flip the local Y and Z axes, then rotate about the contact normal.
    # Use the same two in-plane axes for overlap, preview and confirmation.
    extra=180 if target.side==source.side==0 else 0.
    theta=math.radians((degrees+extra)%360.)
    return math.cos(theta),math.sin(theta)

def placement(target,source,degrees=0.):
    c,s=roll(target,source,degrees)
    rotation=Matrix(((c,s,0.),(s,-c,0.),(0.,0.,-1.))).to_4x4()
    return target.frame@rotation@source.frame.inverted()

def attached(ob):
    return bool(S.is_board(ob) and S.is_board(ob.parent) and ob.parent_type=='OBJECT' and ob.get(KEY))

def validate(a,b):
    if a==b:raise ValueError('请点另一张纸板作为 B')
    parent=a
    while parent:
        if parent==b:raise ValueError('B 是载体的上级，不能循环拼接')
        parent=parent.parent
    if b.parent and not attached(b):raise ValueError('B 已有其他父级，请先解除原父级')


def saved_pose(ob):
    return (ob.parent,ob.parent_type,ob.matrix_parent_inverse.copy(),ob.matrix_basis.copy(),ob.get(KEY))

def restore_pose(ob,state):
    parent,kind,inv,local,record=state
    ob.parent=parent;ob.parent_type=kind;ob.matrix_parent_inverse=inv;ob.matrix_basis=local
    if record is not None:ob[KEY]=record
    elif KEY in ob:del ob[KEY]

def connect(ctx,target,source,angle):
    a=target.surface.ob;b=source.surface.ob
    validate(a,b)
    for c in (target,source):
        ob=c.surface.ob
        if S.check(ob)!=c.surface.s or ob.matrix_world!=c.surface.world:
            raise ValueError('纸板已变化，请重新拼接')
    transform=placement(target,source,angle)
    world=transform@b.matrix_world
    previous=saved_pose(b)
    try:
        # Keep B's original transform channels, including signed scales.
        inv=a.matrix_world.inverted()@world@b.matrix_basis.inverted()
        b.parent=a;b.parent_type='OBJECT';b.matrix_parent_inverse=inv
        b[KEY]=json.dumps(dict(target=target.p,source=source.p,angle=angle),separators=(',',':'))
        ctx.view_layer.update()
        if not np.allclose(b.matrix_world,world,atol=2.e-5,rtol=1.e-5):
            raise ValueError('物体变换受其他设置控制，无法保持接点')
    except Exception:
        restore_pose(b,previous);ctx.view_layer.update();raise

def disconnect(ctx,ob):
    if not attached(ob):raise ValueError('当前纸板没有拼接到上级')
    world=ob.matrix_world.copy();saved=saved_pose(ob)
    try:
        ob.parent=None;ob.matrix_parent_inverse=Matrix.Identity(4);ob.matrix_world=world
        del ob[KEY];ctx.view_layer.update()
        if not np.allclose(ob.matrix_world,world,atol=2.e-5,rtol=1.e-5):
            raise ValueError('上级变换包含剪切，解除会改变外观，已取消')
    except Exception:
        restore_pose(ob,saved);ctx.view_layer.update();raise

class Motion:
    """One immutable pose per operation, so dial motion never accumulates error."""
    def __init__(self,ob,s):
        self.ob=ob;self.world=ob.matrix_world.copy();self.links=[]
        for part,own in [(ob,True)]+[(ch,False) for ch in ob.children if S.is_board(ch)]:
            if not attached(part):continue
            p=json.loads(part[KEY])['source' if own else 'target']
            frame=anchor(s,p,self.world)
            parent=part.parent.matrix_world.copy()
            self.links.append((part,own,p,frame,parent,part.matrix_parent_inverse.copy()))
    def follow(self,s,steps=None):
        if not self.links:return
        if steps is None:steps=F.frames(s.get('folds',[]))
        for part,own,p,start,parent,inv in self.links:
            now=anchor(s,p,self.world,steps)
            delta=start@now.inverted() if own else now@start.inverted()
            part.matrix_parent_inverse=parent.inverted()@delta@parent@inv
    def restore(self):
        for part,own,p,start,parent,inv in self.links:part.matrix_parent_inverse=inv
