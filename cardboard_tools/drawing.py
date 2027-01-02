# SPDX-License-Identifier: GPL-3.0-or-later
"""Flat pattern, strokes and image previews for the drawing window."""
import math
import bpy
import numpy as np
import shapely as sh
from . import sheet as S, transform as T, paperlib as P

MODES={'MULTIPLY':'油墨印刷','MIX':'正常','SCREEN':'滤色','OVERLAY':'叠加','DARKEN':'变暗','LIGHTEN':'变亮'}
RESULTS={'BOTH':'保留两份','ONLY':'仅留成品','CLONE':'克隆成品','HOLE':'仅留余料'}

BRUSHES={'BRUSH':'自由画笔','LINE':'直线画笔','ELLIPSE':'圆形画笔','RECT':'方形画笔'}

SIDES={'FRONT':'正面','BACK':'反面'}

class Stroke(list):
    def __init__(self,points,kind):
        super().__init__(points)
        self.kind=kind

def drag_path(kind,start,end,shift=False):
    x,y=start
    dx=end[0]-x;dy=end[1]-y
    if kind=='LINE':
        if shift:
            # Like a line tool, snap to 45 degree increments around the anchor.
            length=math.hypot(dx,dy)
            step=math.pi/4
            angle=round(math.atan2(dy,dx)/step)*step
            dx,dy=length*math.cos(angle),length*math.sin(angle)
        return Stroke([start,(x+dx,y+dy)],kind)
    if shift:
        side=max(abs(dx),abs(dy))
        dx=math.copysign(side,dx);dy=math.copysign(side,dy)
    if abs(dx)<1.e-6 or abs(dy)<1.e-6:return Stroke([start],kind)
    if kind=='RECT':
        return Stroke([start,(x+dx,y),(x+dx,y+dy),(x,y+dy),start],kind)
    if kind!='ELLIPSE':raise ValueError('未知的画笔类型')
    # Multiples of four include each extremum exactly, even after a reverse drag.
    steps=4*min(128,max(24,math.ceil(3*math.sqrt(max(abs(dx),abs(dy))))))
    pts=[(x+dx*.5*(1+math.cos(j*math.tau/steps)),
          y+dy*.5*(1+math.sin(j*math.tau/steps))) for j in range(steps)]
    return Stroke(pts+[pts[0]],kind)

def closed_stroke(line,brush):
    if len(line)<3:return False
    # Interpret a small gap as the end of a contour, not an unwanted diagonal.
    gap=math.dist(line[0],line[-1])
    return gap<=max(brush*1.5,sum(math.dist(a,b) for a,b in zip(line,line[1:]))*.12)

def joined_curves(strokes,soft=None):
    # Always work from the original strokes, so undo and zoom do not
    # mutate prior pen samples. Node all intersections before finding faces.
    curves=[];widths=[];ends=[]
    for line,brush in strokes:
        if len(line)<2:continue
        curve=sh.LineString(line)
        if getattr(line,'kind','BRUSH')=='BRUSH':
            curve=curve.simplify(min(.24,max(.035,brush*.04)))
        if curve.length<1.e-5:continue
        coords=list(curve.coords)
        if len(coords)>2 and closed_stroke(line,brush):
            if coords[0]!=coords[-1]:coords.append(coords[0])
            curve=sh.LineString(coords)
        elif not curve.is_closed:
            for pt in (coords[0],coords[-1]):
                ends.append((len(curves),sh.Point(pt),getattr(line,'snap',0.)))
        curves.append(curve);widths.append(brush*.5)
        if soft is not None:soft.append(getattr(line,'soft',0.))
    if len(curves)<2 or not ends:return curves,widths
    # A small missed corner may touch the middle of a longer stroke. Use
    # the nearest point, and split both paths there using a precision grid.
    tree=sh.STRtree(curves)
    reach=max(widths)
    for i,point,snap in ends:
        tol=max(widths[i]+reach,snap)
        best=None
        for j in tree.query(point,predicate='dwithin',distance=tol):
            if i==j:continue
            dist=curves[j].distance(point)
            if dist>max(widths[i]+widths[j],snap):continue
            if best is None or dist<best[0]:best=(dist,j)
        if best is None or best[0]<1.e-5:continue
        j=best[1]
        # Already crossing just behind the pen tip needs no second bridge.
        if curves[i].intersects(curves[j]) and point.distance(curves[i].intersection(curves[j]))<tol*1.5:
            continue
        foot=curves[j].interpolate(curves[j].project(point))
        curves.append(sh.LineString([point,foot]));widths.append(min(widths[i],widths[j]))
        if soft is not None:soft.append(min(soft[i],soft[j]))
    return curves,widths

def contours(strokes,edge,grow,base):
    curves,radii=joined_curves(strokes)
    if not curves:return sh.Polygon(),sh.Polygon(),False
    network=sh.union_all(curves,grid_size=1.e-5)
    area=sh.build_area(network)
    ribbons=[c.buffer(r,quad_segs=8) for c,r in zip(curves,radii)]
    ink=sh.union_all(ribbons,grid_size=1.e-5)
    closed=area.area>=.005
    if closed:
        # Inset/outset the whole boundary, including holes. Clip overshoot
        # from lines at crossings; separate open paths still cut as strips.
        boundary=area.boundary
        if min(radii)==max(radii):
            rim=boundary.buffer(radii[0],quad_segs=8)
        else:
            rim=sh.union_all([sh.intersection(c,boundary,grid_size=1.e-5).buffer(r,quad_segs=8)
                              for c,r in zip(curves,radii)])
        region=area.difference(rim) if edge=='INNER' else area.union(rim)
        loose=[ribbon for curve,ribbon in zip(curves,ribbons) if curve.distance(boundary)>2.e-5]
        if loose:region=region.union(sh.union_all(loose))
    else:region=ink
    if edge=='OUTER' and grow:region=region.buffer(grow,quad_segs=8)
    return S.clean(region.intersection(base)),S.clean(ink.intersection(base)),closed

def cut_region(strokes,edge,grow,base):
    return contours(strokes,edge,grow,base)[:2]

def feathered_alpha(strokes,x,y):
    # Measure perpendicular distance in mm, not in window pixels. Max alpha
    # preserves an opaque crossing stroke and avoids dark joints at samples.
    soft=[]
    curves,radii=joined_curves(strokes,soft)
    out=np.zeros((len(y),len(x)),'f')
    for curve,r,f in zip(curves,radii,soft):
        if not f:
            shape=curve.buffer(r,quad_segs=8);sh.prepare(shape)
            x0,y0,x1,y1=shape.bounds
            a,b=x.searchsorted([x0,x1]);c,d=y.searchsorted([y0,y1])
            out[c:d,a:b][sh.contains_xy(shape,x[None,a:b],y[c:d,None])]=1.
            continue
        coords=list(curve.coords)
        for (u,v),(ex,ey) in zip(coords,coords[1:]):
            dx,dy=ex-u,ey-v
            a,b=x.searchsorted([min(u,ex)-r,max(u,ex)+r])
            c,d=y.searchsorted([min(v,ey)-r,max(v,ey)+r])
            if a==b or c==d:continue
            xx=x[None,a:b]-u
            for row in range(c,d,96):
                end=min(d,row+96)
                yy=y[row:end,None]-v
                t=np.clip((xx*dx+yy*dy)/max(dx*dx+dy*dy,1.e-16),0.,1.)
                alpha=np.clip((r-np.hypot(xx-t*dx,yy-t*dy))/f,0.,1.)
                chunk=out[row:end,a:b]
                np.maximum(chunk,alpha*alpha*(3.-2.*alpha),out=chunk)
    return out


def make_ink(s,ink,strokes=()):
    w,h=s['w'],s['h']
    k=2048/max(w,h)
    nx,ny=max(8,round(w*k)),max(8,round(h*k))
    data=np.empty((ny,nx,4),'f');data[:,:,:3]=(.035,.069,.093)
    x=(np.arange(nx)+.5)*w/nx-w*.5
    y=(np.arange(ny)+.5)*h/ny-h*.5
    sh.prepare(ink)
    data[:,:,3]=sh.contains_xy(ink,x[None,:],y[:,None])
    if any(getattr(line,'soft',0.) for line,w in strokes):
        data[:,:,3]*=feathered_alpha(strokes,x,y)
    img=bpy.data.images.new('纸板 · 画笔',width=nx,height=ny,alpha=True)
    img.pixels.foreach_set(data.ravel());img.update();img.pack()
    return img,dict(name=img.name,cx=0.,cy=0.,w=w,h=h,mode='MIX',opacity=1.)

def image_pixels(pic):
    w,h=pic.size
    if w*h==0:raise ValueError('图像读取失败，请选择另一张图片')
    if w*h>48000000:raise ValueError('图片太大，请先缩小至 4800 万像素以内')
    pixels=np.empty(w*h*4,'f');pic.pixels.foreach_get(pixels)
    skip=max(1,math.ceil(max(w,h)/4096))
    data=np.ascontiguousarray(pixels.reshape(h,w,4)[::skip,::skip,:])
    rgb=data[:,:,:3]
    if not pic.is_float and pic.colorspace_settings.name=='sRGB':
        rgb[:]=np.where(rgb<=.04045,rgb/12.92,((rgb+.055)/1.055)**2.4)
    if pic.alpha_mode=='PREMUL':
        np.divide(rgb,data[:,:,3:4],out=rgb,where=data[:,:,3:4]>1e-7)
    return data

def printed(pic,layer,pixels,edges):
    q=layer['quad'];feather=layer['feather']
    if not feather and q[0][1]==q[1][1] and q[2][1]==q[3][1] and q[0][0]==q[3][0] and q[1][0]==q[2][0] and q[0][0]<q[1][0]:
        if not pic.packed_file:pic.pack()
        w,h=T.dimensions(q);cx,cy=np.mean(q,axis=0)
        img=pic
    else:
        raster,(cx,cy),(w,h)=T.raster(q,pixels,feather,edges)
        rgb=raster[:,:,:3];np.clip(rgb,0.,1.,out=rgb)
        for first in range(0,len(rgb),128):
            part=rgb[first:first+128]
            part[:]=np.where(part<=.0031308,part*12.92,1.055*part**(1/2.4)-.055)
        img=bpy.data.images.new('纸板 · 变换印刷',width=raster.shape[1],height=len(raster),alpha=True)
        try:
            img.pixels.foreach_set(raster.ravel());img.update();img.pack()
        except Exception:
            bpy.data.images.remove(img);raise
    spec=dict(name=img.name,cx=float(cx),cy=float(cy),w=float(w),h=float(h),
              opacity=layer['opacity'],mode=layer['mode'])
    return img,spec

def composite(s,layers,pixels,side='FRONT',scale=(1.,1.)):
    w,h=s['w'],s['h']
    zoom=1280./max(w,h)
    nx,ny=max(8,round(w*zoom)),max(8,round(h*zoom))
    x=(np.arange(nx,dtype='f')+.5)*w/nx-w*.5
    y=(np.arange(ny,dtype='f')+.5)*h/ny-h*.5
    out=np.ones((ny,nx,4),'f')
    rng=np.random.default_rng(100)
    color=S.COLORS[int(side=='BACK')]
    if P.kind(s)==P.DEFAULT and not P.pbr.enabled(s):
        out[:,:,:3]=np.asarray(color[:3],'f')*(1+rng.normal(0.,.026,(ny,nx,1)).astype('f'))
    else:
        tile=P.pbr.canvas(P.kind(s)) if P.pbr.enabled(s) else P.tile(P.kind(s))
        rx,ry=P.repeat(s)
        if P.pbr.enabled(s):rx*=abs(scale[0]);ry*=abs(scale[1])
        u=(.5+(x/w)*(-1 if side=='BACK' else 1))*rx
        v=(.5+y/h)*ry
        drift=P.pbr.DRIFT.get(P.kind(s),0.) if P.pbr.enabled(s) else 0.
        lut=(np.arange(256,dtype='f')/255.)**2.2
        for start in range(0,ny,128):
            row=slice(start,start+128)
            uu=u[None,:];vv=v[row,None]
            if drift:
                uu=uu+drift*(np.cos(1.73*np.maximum(0.,vv-1.))-1.)
                vv=vv+drift*(np.cos(1.51*np.maximum(0.,uu-1.))-1.)
            xi=np.floor(uu*tile.shape[1]).astype(int)%tile.shape[1]
            yi=np.floor(vv*tile.shape[0]).astype(int)%tile.shape[0]
            out[row,:,:3]=lut[tile[yi,xi]]
    for layer in layers:
        name=layer['name']
        if name not in pixels:
            pic=bpy.data.images.get(name)
            if not pic:continue
            pixels[name]=image_pixels(pic)
        p=pixels[name];ph,pw=p.shape[:2]
        u=(x-layer['cx'])/layer['w']+.5;v=(y-layer['cy'])/layer['h']+.5
        xp=np.flatnonzero((u>=0)&(u<1));yp=np.flatnonzero((v>=0)&(v<1))
        if not len(xp) or not len(yp):continue
        sel=p[np.minimum(ph-1,(v[yp]*ph).astype(int))[:,None],np.minimum(pw-1,(u[xp]*pw).astype(int))[None,:]]
        a=sel[:,:,3:4]*layer['opacity']
        f=sel[:,:,:3];b=out[yp[0]:yp[-1]+1,xp[0]:xp[-1]+1,:3]
        mode=layer['mode']
        if mode=='MULTIPLY':f=b*f
        elif mode=='SCREEN':f=1-(1-b)*(1-f)
        elif mode=='OVERLAY':f=np.where(b<.5,2*b*f,1-2*(1-b)*(1-f))
        elif mode=='DARKEN':f=np.minimum(b,f)
        elif mode=='LIGHTEN':f=np.maximum(b,f)
        b[:]=b+(f-b)*a
    out[:,:,:3]=np.power(np.clip(out[:,:,:3],0,1),1/2.2)
    return out

class Pattern:
    def __init__(self,s):
        self.s=s;self.side='FRONT';self.separate=False
        self.pages={};self.parts=0;self.offcuts=0
        self.set_base()
        self.result='BOTH';self.current=[]
        self.mask=sh.Polygon();self.lines=[]
        self.pic=None;self.layer=None;self.imgscale=1.;self.mode='MULTIPLY';self.opacity=1.
        self.texture=None;self.pixels={};self.note=''
        self.feather=0.;self.transform='SCALE';self.preview=None
        self.distance_cache=None;self.applied=0;self.menu=None;self.outline=True
        self.tool='BRUSH';self.anchor=None;self.tip=None
        self.new_page()
    def set_base(self):
        self.base=S.face_space(S.shape(self.s),self.side);self.rings=list(S.rings(self.base))
        self.tris=[v for p in S.polys(self.base) for tri in S.triangles(p) for v in tri]
        self.x0,self.y0,self.x1,self.y1=self.base.bounds
        self.w=self.x1-self.x0;self.h=self.y1-self.y0
        self.center=((self.x0+self.x1)/2,(self.y0+self.y1)/2)
    def new_page(self):
        self.brush=3.;self.edge='OUTER';self.grow=0.;self.keep=True
        self.strokes=[];self.history=[];self.future=[];self.owned_images={}
        self.ink=sh.Polygon();self.local_mask=sh.Polygon()
        self.selection=set();self.gesture=None;self.reshape=None
    def flip(self,side):
        if self.side==side:return
        if self.layer:
            self.note='翻面前请先应用或取消当前图片'
            return
        self.abort_stroke()
        self.reshape=None
        fields=('brush','edge','grow','keep','strokes','history','future','owned_images','ink','local_mask','selection')
        self.pages[self.side]={name:getattr(self,name) for name in fields}
        self.side=side;self.set_base()
        saved=self.pages.pop(side,None)
        if saved:
            for name,value in saved.items():setattr(self,name,value)
        else:self.new_page()
        self.texture=None;self.preview=None
        self.calculate()
        self.note='当前编辑%s，印刷分面保存，裁切贯穿纸板'%SIDES[side]
    def print_inks(self):
        for side,page in self.pages.items():
            if page['keep'] and not page['ink'].is_empty:yield side,page['ink']
        if self.keep and not self.ink.is_empty:yield self.side,self.ink
    def part_count(self):
        return self.offcuts if self.result=='HOLE' else self.parts
    def snapshot(self):
        # Completed strokes are immutable. Share points between undo states.
        return (tuple(self.strokes),self.pic.name if self.pic else None,
                dict(self.layer) if self.layer else None,getattr(self,'imgsize',None),
                self.imgscale,self.opacity,self.mode,frozenset(self.selection))
    def remember(self,state=None):
        self.history.append(state if state is not None else self.snapshot())
        del self.history[:-64]
        self.future.clear()
        self.release_unused()
    def release_unused(self,closing=False):
        keep=set()
        if not closing:
            keep={st[1] for st in self.history+self.future}
            if self.pic:keep.add(self.pic.name)
        if closing:
            for page in self.pages.values():self.owned_images.update(page['owned_images'])
            self.pages.clear()
        for name,img in list(self.owned_images.items()):
            if name in keep:continue
            self.owned_images.pop(name);self.pixels.pop(name,None)
            try:
                if not img.users:bpy.data.images.remove(img)
            except ReferenceError:pass
    def restore(self,state):
        strokes,name,layer,self.imgsize,self.imgscale,self.opacity,self.mode,selected=state
        self.selection=set(selected);self.reshape=None;self.gesture=None
        self.strokes=list(strokes);self.abort_stroke()
        self.pic=self.owned_images.get(name)
        self.layer=dict(layer) if layer else None
        self.feather=self.layer['feather'] if self.layer else 0.
        if self.layer:self.tool='MOVE'
        elif self.tool=='MOVE':self.tool='BRUSH'
        self.preview=None;self.distance_cache=None;self.calculate()
    def history_action(self,action):
        if self.current:
            self.abort_stroke()
            if action!='clear':self.note='已取消当前笔画';return
        if action=='clear':
            if not self.strokes and not self.pic:self.note='画布上没有新增内容';return
            self.remember();self.strokes.clear();self.remove_img()
            self.selection.clear();self.reshape=None
            self.calculate();self.note='已清空笔画及未应用的图片，可撤销'
            return
        undo=action=='undo'
        take,put=(self.history,self.future) if undo else (self.future,self.history)
        if not take:
            self.note='没有可以撤销的操作' if undo else '没有可以重做的操作'
            return
        put.append(self.snapshot());self.restore(take.pop())
        self.note=('已撤销' if undo else '已重做')+'    当前 %d 笔'%len(self.strokes)
    def begin_stroke(self,point):
        self.anchor=self.tip=point
        self.current=Stroke([point],self.tool)
    def drag_stroke(self,point,shift=False,final=False):
        if self.anchor is None:return
        self.tip=point
        if self.tool=='BRUSH':
            if math.dist(self.current[-1],point)*self.px>=(1 if final else 1.7):
                self.current.append(point)
        else:self.current=drag_path(self.tool,self.anchor,point,shift)
    def abort_stroke(self):
        self.current=[];self.anchor=None;self.tip=None
    def calculate(self):
        self.note='';self.mask=sh.Polygon();self.ink=sh.Polygon();self.lines=[]
        self.local_mask=sh.Polygon();self.parts=self.offcuts=0
        try:
            self.local_mask,self.ink,closed=contours(self.strokes,self.edge,self.grow,self.base)
            self.mask=self.local_mask
            for page in self.pages.values():
                other=S.face_space(page['local_mask'],'BACK')
                if not other.is_empty:self.mask=S.clean(self.mask.union(other))
            self.lines=list(S.rings(self.mask))
            self.parts=sum(1 for _ in S.polys(self.mask))
            if self.parts:self.offcuts=sum(1 for _ in S.polys(S.clean(self.base.difference(self.mask))))
            if self.strokes and self.local_mask.is_empty:self.note='切线为空，请减小笔宽或扩大轮廓'
            elif self.strokes and not closed:self.note='线条尚未闭合，继续连接端点即可裁出整块'
            elif self.parts>1:self.note='检测到 %d 个区域，可在右侧选择整体或分件裁切'%self.parts
        except Exception as exc:
            self.mask=sh.Polygon();self.lines=[];self.note=str(exc)
    def stroke_end(self):
        pts=self.current;self.abort_stroke()
        if len(pts)<2 or all(math.dist(pts[0],q)*self.px<1 for q in pts):return
        self.remember()
        pts.snap=min(5./self.px,sh.LineString(pts).length*.2)
        self.strokes.append((pts,self.brush))
        self.calculate()
    def import_img(self,file):
        img=bpy.data.images.load(file,check_existing=False)
        try:
            data=image_pixels(img)
            k=min(self.w/img.size[0],self.h/img.size[1])
            self.remember()
            self.imgsize=(k*img.size[0],k*img.size[1])
            self.remove_img()
            self.owned_images[img.name]=img
            self.pixels[img.name]=data;self.pic=img;self.imgscale=1.
            self.layer=dict(name=img.name,quad=T.fit(self.center,self.imgsize),mode=self.mode,opacity=self.opacity,feather=0.)
            self.transform='SCALE';self.feather=0.;self.tool='MOVE'
            self.note=''
        except Exception:
            if not img.users:bpy.data.images.remove(img)
            raise
    def remove_img(self):
        self.pic=None;self.layer=None;self.preview=None;self.distance_cache=None
        if self.tool=='MOVE':self.tool='BRUSH'
    def distance_field(self):
        if self.distance_cache is None:
            self.distance_cache=T.distances(self.pixels[self.pic.name])
        return self.distance_cache
    def place(self,quad):
        if quad is None:return
        self.layer['quad']=quad
        w,h=T.dimensions(quad)
        self.imgscale=math.sqrt((w*h)/(self.imgsize[0]*self.imgsize[1]))
    def image_update(self):
        if self.layer:self.layer.update(mode=self.mode,opacity=self.opacity,feather=self.feather)
    def image_saved(self):
        # The print is now part of the scene. Keep the independent stroke
        # history without ever resurrecting a duplicate copy of that print.
        self.remove_img();self.texture=None;self.applied+=1
        prior=[]
        for old in self.history+[self.snapshot()]:
            if not prior or len(prior[-1][0])!=len(old[0]) or any(
                    a is not b for a,b in zip(prior[-1][0],old[0])):
                prior.append((old[0],None,None,None,1.,1.,'MULTIPLY',old[7]))
        self.history=prior[:-1];self.future.clear()
        self.release_unused()
        self.note='图片已应用到纸板，可继续绘制、导入图片或关闭窗口'
    def ready(self):
        return self.layer is None and not self.mask.is_empty
