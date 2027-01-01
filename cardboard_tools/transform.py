# SPDX-License-Identifier: GPL-3.0-or-later
"""Picture placement in sheet millimetres. Corners run BL, BR, TR, TL."""
import math
import numpy as np

MODES={'SCALE':'缩放','DISTORT':'自由形变','ROTATE':'旋转'}
ROTATE=8
MOVE=9

def corners(points):
    # Always make a new immutable quad so undo snapshots can share it.
    return tuple((float(x),float(y)) for x,y in points)

def fit(center,size):
    x,y=center;w,h=size[0]/2,size[1]/2
    return ((x-w,y-h),(x+w,y-h),(x+w,y+h),(x-w,y+h))

def handles(q):
    return tuple(q)+tuple(((a[0]+b[0])/2,(a[1]+b[1])/2) for a,b in zip(q,q[1:]+q[:1]))

def display(p):
    pts=[p.at(v) for v in handles(p.layer['quad'])]
    x,y=pts[6];dx=pts[2][0]-pts[3][0];dy=pts[2][1]-pts[3][1]
    k=24*p.k/max(.0001,math.hypot(dx,dy))
    pts.append((x-dy*k,y+dx*k))
    return pts

def locate(p,x,y):
    pts=display(p)
    dist,i=min((math.dist(v,(x,y)),i) for i,v in enumerate(pts))
    if dist<=max(7,9*p.k):return ROTATE if p.transform=='ROTATE' else i
    for a,b in zip(pts[:4],pts[1:4]+pts[:1]):
        if (b[0]-a[0])*(y-a[1])<(b[1]-a[1])*(x-a[0]):return None
    return ROTATE if p.transform=='ROTATE' else MOVE

def dimensions(q):
    return tuple((math.dist(q[i],q[i+1])+math.dist(q[i+2],q[(i+3)%4]))/2 for i in (0,1))

def scale(q,ratio):
    pts=np.asarray(q);center=pts.mean(axis=0)
    return corners(center+(pts-center)*ratio)

def valid(pts):
    edges=np.roll(pts,-1,axis=0)-pts
    a,b=edges.T
    cross=a*np.roll(b,-1)-b*np.roll(a,-1)
    lengths=np.hypot(a,b)
    return bool(np.all(cross>np.maximum(lengths,np.roll(lengths,-1))*.02))

def drag(q,i,down,now,mode,shift):
    pts=np.array(q,dtype=float);delta=np.subtract(now,down)
    if i==MOVE:return corners(pts+delta)
    if i==ROTATE:
        cx,cy=pts.mean(axis=0)
        angle=math.atan2(now[1]-cy,now[0]-cx)-math.atan2(down[1]-cy,down[0]-cx)
        if shift:angle=round(angle*12/math.pi)*math.pi/12
        c,s=math.cos(angle),math.sin(angle)
        return corners((pts-(cx,cy))@np.array([[c,s],[-s,c]])+(cx,cy))
    if mode=='DISTORT' and not shift:
        pts[i%4]+=delta
        if i>=4:pts[(i+1)%4]+=delta
    else:
        knots=handles(q)
        anchor=np.array(knots[(i+2)%4+(4 if i>=4 else 0)])
        axis=knots[i]-anchor
        if shift:
            ratio=max(.001,1+np.dot(delta,axis)/np.dot(axis,axis))
            pts=anchor+(pts-anchor)*ratio
        else:
            # Opposite side midpoints define the local axes, even after rotation.
            basis=np.stack((np.subtract(knots[5],knots[7]),np.subtract(knots[6],knots[4])),axis=1)
            inv=np.linalg.inv(basis)
            ratios=1+np.divide(inv@delta,inv@axis,out=np.zeros(2),where=np.abs(inv@axis)>1.e-6)
            ratios=np.maximum(.001,ratios)
            pts=anchor+(pts-anchor)@(basis@np.diag(ratios)@inv).T
    if not valid(pts):return None
    return corners(pts)

def inverse(q):
    # Solve the forward projective map and invert it. Fitting an inverse
    # directly fails when the board origin lies on the vanishing line.
    rows=[];values=[]
    for (x,y),(u,v) in zip(q,((0,0),(1,0),(1,1),(0,1))):
        rows.extend(((u,v,1,0,0,0,-u*x,-v*x),(0,0,0,u,v,1,-u*y,-v*y)))
        values.extend((x,y))
    H=np.append(np.linalg.solve(rows,values),1.).reshape(3,3)
    return np.linalg.inv(H)

def distances(rgba):
    """Distance to the frame or transparent silhouettes, in UV units."""
    h,w=rgba.shape[:2]
    empty=rgba[:,:,3]<=.005
    result=np.empty((h,w,2),'f')
    for i,n in enumerate((w,h)):
        z=empty if i==0 else empty.T
        index=np.arange(n,dtype='i')
        left=index-np.maximum.accumulate(np.where(z,index,-1),axis=1)
        right=np.minimum.accumulate(np.where(z,index,n)[:,::-1],axis=1)[:,::-1]-index
        d=(np.minimum(left,right)-.5)/n
        result[:,:,i]=d if i==0 else d.T
    return result

def raster(q,rgba,feather,distances_uv):
    # Rectify into the smallest axis-aligned texture. The UV placement is
    # stored separately so tiny prints do not lose resolution on large boards.
    low=np.min(q,axis=0);high=np.max(q,axis=0)
    w,h=high-low
    ph,pw=rgba.shape[:2]
    dw,dh=dimensions(q)
    k=min(4096/max(w,h),max(pw/dw,ph/dh,512/max(w,h)))
    nx,ny=max(2,round(w*k)),max(2,round(h*k))
    out=np.empty((ny,nx,4),'f')
    mat=inverse(q)
    x=(np.arange(nx)+.5)*w/nx+low[0]
    for offset in range(0,ny,96):
        tile=out[offset:offset+96]
        y=(np.arange(offset,offset+len(tile))[:,None]+.5)*h/ny+low[1]
        def row(i):
            a,b,c=mat[i]
            return a*x+b*y+c
        den=row(2)
        den=np.where(den>1.e-12,den,1.e-12)
        u,v=row(0)/den,row(1)/den
        inside=(u>=0)&(u<=1)&(v>=0)&(v<=1)
        fx=np.clip(u*pw-.5,0,pw-1);fy=np.clip(v*ph-.5,0,ph-1)
        ix=fx.astype('i');iy=fy.astype('i')
        jx=np.minimum(ix+1,pw-1);jy=np.minimum(iy+1,ph-1)
        tx=(fx-ix).astype('f')[:,:,None];ty=(fy-iy).astype('f')[:,:,None]
        def sample(src):
            return ((1-tx)*src[iy,ix]+tx*src[iy,jx])*(1-ty)+((1-tx)*src[jy,ix]+tx*src[jy,jx])*ty
        tile[:]=sample(rgba)
        tile[:,:,3]*=inside
        if feather:
            d=sample(distances_uv)
            t=np.clip(np.minimum(d[:,:,0]*dw,d[:,:,1]*dh)/feather,0,1)
            tile[:,:,3]*=t*t*(3-2*t)
    return out,tuple((low+high)/2),(w,h)
