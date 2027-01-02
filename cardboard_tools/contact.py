# SPDX-License-Identifier: GPL-3.0-or-later
"""Planar contact patches for the assembly preview. No scene geometry changes."""
import numpy as np
import shapely as sh
from shapely.affinity import affine_transform
from mathutils import Vector, Matrix
from . import joint as J


def cross(a,b):
    return a[...,0]*b[...,1]-a[...,1]*b[...,0]


def locate(triangles,xy):
    """Find the covering triangle and weights for transfer into sheet space."""
    a=triangles[:,0]
    u=triangles[:,1]-a;v=triangles[:,2]-a;d=xy-a
    area=cross(u,v)
    good=area!=0.
    div=np.where(good,area,1.)
    i=cross(d,v)/div;j=cross(u,d)/div
    weights=np.column_stack((1.-i-j,i,j))
    k=int(np.argmax(np.where(good,weights.min(axis=1),-np.inf)))
    # Clamp roundoff at the liner boundary, including an exact edge touch.
    w=np.maximum(weights[k],0.)
    return k,w/w.sum()


def face(surf,p):
    """The opposite liner can have different triangles along a bent panel."""
    frame=J.anchor(surf.s,p,surf.world,surf.steps)
    if not surf.steps:return J.Contact(surf,p,frame)
    inds=surf.front if p[2]>0 else surf.back
    i,w=locate(surf.rest[inds,:2].astype('d'),np.array(J.point_mm(surf.s,p)[:2]))
    points=surf.xyz[inds[i]].astype('d')
    x,y,z=map(Vector,points)
    n=(surf.inv.to_3x3().transposed()@(y-x).cross(z-x)).normalized()
    u=frame.col[0].xyz
    if abs(n.dot(u))<.999:
        frame=J.basis(surf.world@Vector(w@points),n.cross(u).cross(n),n.cross(u))
    return J.Contact(surf,p,frame,None,i if p[2]>0 else i+len(surf.front))


class Patch:
    """Reusable footprint in the picked plane, including holes and notches."""
    def __init__(self,hit):
        self.hit=hit
        surf=hit.surface
        if hit.side:
            indices=surf.front if hit.side>0 else surf.back
            xyz=surf.xyz[indices].astype('d')
            rest=surf.rest[indices].astype('d')
        else:
            # Treat a fluted edge as a whole strip, just as for picking.
            xyz=surf.rim[:,[0,3,2,0,2,1]].reshape(-1,3,3).astype('d')
            rest=np.empty_like(xyz)
            rest[:,:,:2]=surf.edges[:,[0,0,1,0,1,1]].reshape(-1,3,2)
            rest[:,:,2]=np.tile([1,-1,-1,1,-1,1],len(surf.edges)).reshape(-1,3)*(.5*surf.s['t'])
        rot=np.array(hit.frame.to_3x3(),'d')
        world=np.array(surf.world.to_3x3(),'d')
        origin=np.array(surf.world.translation-hit.position,'d')
        local=xyz@(world.T@rot)+origin@rot
        # Only material on the chosen plane counts. A wing folded away from
        # that plane must never fill a gap just because it projects onto it.
        scale=max(float(np.max(abs(local))),1.e-8)
        eps=scale*2.e-6+max(map(abs,hit.position))*2.e-7
        keep=np.abs(local[:,:,2]).max(axis=1)<=eps
        if not hit.side:
            keep[2*hit.index:2*hit.index+2]=True
        elif hit.triangle is not None:
            keep[hit.triangle if hit.side>0 else hit.triangle-len(surf.front)]=True
        uv=local[:,:,:2]
        signed=cross(uv[:,1]-uv[:,0],uv[:,2]-uv[:,0])
        keep&=(signed*np.sign(np.linalg.det(world))>0.)
        if not keep.any():raise ValueError('这处折弯没有可用的接触面，请换一段纸面或侧边')
        self.uv=uv[keep];self.rest=rest[keep]
        self.shape=sh.union_all(sh.polygons(self.uv))
        sh.prepare(self.shape)
        self.eps=scale*2.e-7

    def at(self,xy):
        """Record the actual attachment, independently of the moving pivot."""
        hit=self.hit
        i,w=locate(self.uv,xy)
        x,y,z=w@self.rest[i]
        s=hit.surface.s
        p=hit.p.copy()
        p[0]=float(x/s['w']);p[1]=float(y/s['h'])
        if not hit.side and abs(z)>s['t']*1.e-7:
            p=p[:5]+[float(np.clip(z/s['t'],-.5,.5))]
        m=hit.frame.copy()
        m.translation=hit.frame@Vector((xy[0],xy[1],0.))
        return J.Contact(hit.surface,p,m,hit.index,hit.triangle)


def inside(part):
    # The centroid of a ring can lie in its hole. Stay on actual material.
    if hasattr(part,'geoms'):
        part=max(part.geoms,key=lambda g:(g.area,g.length))
        return inside(part)
    if part.geom_type in ('LineString','LinearRing'):
        return part.interpolate(.5,normalized=True)
    p=part.centroid
    return p if part.covers(p) else part.representative_point()


def overlap(fixed,moving,offset,angle):
    """Return a coincident pair of contacts, or None for a real gap."""
    x,y=offset
    if sh.intersects_xy(fixed.shape,x,y) and sh.intersects_xy(moving.shape,0.,0.):
        return fixed.at((x,y)),moving.hit
    c,s=J.roll(fixed.hit,moving.hit,angle)
    b=affine_transform(moving.shape,(c,s,s,-c,x,y))
    common=sh.intersection(fixed.shape,b)
    if common.is_empty:
        # Float32 mesh vertices can differ by an ulp at exact tangency.
        if not sh.dwithin(fixed.shape,b,max(fixed.eps,moving.eps)):return None
        p=sh.get_point(sh.shortest_line(fixed.shape,b),0)
    else:p=inside(common)
    dx=p.x-x;dy=p.y-y
    return fixed.at((p.x,p.y)),moving.at((c*dx+s*dy,s*dx-c*dy))


def preview(fixed,moving,offset,angle):
    """Never clamp or re-centre the object when its overlap changes."""
    a,b=fixed.hit,moving.hit
    shift=a.frame.to_3x3()@Vector((*offset,0.))
    return Matrix.Translation(shift)@J.placement(a,b,angle)
