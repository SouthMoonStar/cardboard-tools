# SPDX-License-Identifier: GPL-3.0-or-later
"""Ray-plane dragging, with a small mode controller per Blender window."""
import math
import copy
import numpy as np
import bpy, gpu, blf
from bpy.types import Operator
from bpy.props import StringProperty,FloatProperty
from bpy_extras import view3d_utils as view
from mathutils import Vector,Matrix
from gpu_extras.batch import batch_for_shader
from . import sheet as S,foldmesh as F

watchers={}
cache={}

def projection(region,v,p):return view.location_3d_to_region_2d(region,v,p)

def local(wm,reg,v,xy,z):
    ray=view.region_2d_to_vector_3d(reg,v,xy)
    origin=view.region_2d_to_origin_3d(reg,v,xy,clamp=1000)
    inv=wm.inverted_safe()
    d=inv.to_3x3()@ray;o=inv@origin
    if abs(d.z)<1e-6:return None
    return o+d*((z-o.z)/d.z)

def bounds(ob):
    key=(ob.as_pointer(),ob.data.as_pointer(),ob.get('cb_sheet_fingerprint'))
    if key in cache:return cache[key]
    s=S.read(ob);g=S.shape(s)
    data=(s,g.bounds,[list(poly.exterior.coords)[:-1] for poly in S.polys(g)])
    if len(cache)>80:cache.clear()
    cache[key]=data;return data

def corner_hit(box,corners,xy,tol,p,q):
    # A cut rectangle can contain extra points or a small roundover.
    # Check the projected corner only after a hit on the actual outline.
    x0,y0,x1,y1=box
    right=p>(x0+x1)*.5;top=q>(y0+y1)*.5
    if abs(p-(x1 if right else x0))>.24*(x1-x0):return None
    if abs(q-(y1 if top else y0))>.24*(y1-y0):return None
    corner=corners[(3-int(right)) if top else int(right)]
    if corner is not None and (xy-corner).length<tol*1.35:
        return (1 if right else -1,1 if top else -1)

def folded_hits(ob,s,box,loops,region,rv,xy,tol,eye,ray):
    # Split the flat outline at the same bend stations used by the mesh.
    # Hit-test the displayed outline rather than an invisible flat rectangle.
    mat=ob.matrix_world.copy()
    unit=s['unit'];steps=F.frames(s['folds']);x0,y0,x1,y1=box
    samples=[];spans=[]
    for loop in loops:
        for a,b in zip(loop,loop[1:]+loop[:1]):
            p=np.asarray(a);d=np.subtract(b,a)
            values=[0.,1.]
            for f in s['folds']:
                n=F.normal(f);den=d@n
                if abs(den)<1.e-8:continue
                values.extend(v for v in (F.stations(f)-(p-f['p'])@n)/den if 0<v<1)
            start=len(samples)
            samples.extend(p+d*t for t in sorted(values))
            spans.append((start,len(samples)))
    if not samples:return
    for sign in (1,-1):
        flat=np.column_stack((samples,np.full(len(samples),sign*s['t']*.5)))
        points=(F.deform(flat,steps)-F.origin(s))*unit
        projections=[projection(region,rv,mat@Vector(v)) for v in points]
        corners=(F.deform([(a,b,sign*s['t']*.5) for a,b in ((x0,y0),(x1,y0),(x1,y1),(x0,y1))],steps)-F.origin(s))*unit
        bb=[projection(region,rv,mat@Vector(v)) for v in corners]
        for lo,hi in spans:
            for j in range(lo,hi-1):
                a,b=projections[j:j+2]
                if a is None or b is None:continue
                d=b-a
                if d.length_squared<1.e-6:continue
                t=max(0.,min(1.,(xy-a).dot(d)/d.length_squared))
                err=(xy-a-t*d).length
                if err>tol:continue
                p,q=flat[j,:2]*(1-t)+flat[j+1,:2]*t
                dx,dy=flat[hi-1,:2]-flat[lo,:2]
                sx=1 if p>(x0+x1)*.5 else -1
                sy=1 if q>(y0+y1)*.5 else -1
                if not corner_hit(box,bb,xy,tol,p,q):
                    if abs(dx)<abs(dy):sy=0
                    else:sx=0
                _,_,u,v,z=F.frame(F.crease((p,q),(1.,0.),s['t']),steps)
                if (mat.inverted_safe().to_3x3()@ray).dot(Vector(z))*sign>=0:continue
                plane=Matrix((u,v,z)).transposed().to_4x4()
                plane.translation=Vector(points[j]*(1-t)+points[j+1]*t)
                world=mat@plane
                center=projection(region,rv,world.translation)
                along=projection(region,rv,world@Vector((sx*unit,sy*unit,0.)))
                if center is None or along is None:continue
                delta=along-center
                cursor='SCROLL_XY' if sx and sy else ('MOVE_X' if abs(delta.x)>abs(delta.y) else 'MOVE_Y')
                info=dict(ob=ob,s=s,m=mat,z=0.,sx=sx,sy=sy,bounds=box,cursor=cursor,
                          plane=world,ends=[Vector(v) for v in points[lo:hi]],flat=flat[lo:hi].copy())
                yield ((world.translation-eye).dot(ray),err,info)

def pick(ctx,region,rv,xy):
    tol=8*max(.8,ctx.preferences.system.ui_scale)
    results=[]
    eye=view.region_2d_to_origin_3d(region,rv,xy,clamp=1000)
    ray=view.region_2d_to_vector_3d(region,rv,xy)
    for ob in ctx.visible_objects:
        if not S.is_board(ob) or ob.hide_select:continue
        s,(x0,y0,x1,y1),loops=bounds(ob)
        if s.get('folds'):
            results.extend(folded_hits(ob,s,(x0,y0,x1,y1),loops,region,rv,xy,tol,eye,ray))
            continue
        m=ob.matrix_world.copy();u=s['unit']
        local_view=m.inverted_safe().to_3x3()@ray
        if abs(local_view.z)<1.e-7:continue
        ox,oy,oz=F.origin(s)
        z=((-1 if local_view.z>0 else 1)*s['t']*.5-oz)*u
        def point(x,y):return Vector(((x-ox)*u,(y-oy)*u,z))
        def screen(x,y):return projection(region,rv,m@point(x,y))
        bb=[screen(x,y) for x,y in [(x0,y0),(x1,y0),(x1,y1),(x0,y1)]]
        if None in bb:continue
        if any(xy[i]<min(p[i] for p in bb)-tol or xy[i]>max(p[i] for p in bb)+tol for i in range(2)):continue
        for loop in loops:
            projected=[screen(*v) for v in loop]
            if None in projected:continue
            for i,a in enumerate(projected):
                b=projected[(i+1)%len(loop)];d=b-a
                if d.length<.01:continue
                t=max(0.,min(1.,(xy-a).dot(d)/d.length_squared))
                if (xy-a-t*d).length>tol:continue
                x,y=loop[i];X,Y=loop[(i+1)%len(loop)]
                p=x+(X-x)*t;q=y+(Y-y)*t
                sx=sy=0
                if abs(X-x)<abs(Y-y):sx=1 if p>(x0+x1)*.5 else -1
                else:sy=1 if q>(y0+y1)*.5 else -1
                corner=corner_hit((x0,y0,x1,y1),bb,xy,tol,p,q)
                if corner:sx,sy=corner
                axis=screen(p+(sx or 0),q+(sy or 0))
                if axis is None:continue
                origin=screen(p,q)
                if origin is None:continue
                delta=axis-origin
                if delta.length<.0005:continue
                cursor='SCROLL_XY' if sx and sy else ('MOVE_X' if abs(delta.x)>abs(delta.y) else 'MOVE_Y')
                world=m@point(p,q)
                distance=(world-eye).dot(ray)
                # Keep the picked segment on the local face, including the near-side Z.
                ends=(point(x,y),point(X,Y))
                results.append((distance,(xy-a-t*d).length,dict(ob=ob,s=s,m=m,z=z,sx=sx,sy=sy,bounds=(x0,y0,x1,y1),ends=ends,cursor=cursor)))
    if not results:return None
    results.sort(key=lambda r:r[:2]);dist,_,info=results[0]
    result=ctx.scene.ray_cast(ctx.evaluated_depsgraph_get(),eye,ray)
    if result[0] and result[4]!=info['ob'] and (result[1]-eye).dot(ray)<dist-.0001:return None
    return info

def resize_values(info,delta,proportional):
    x0,y0,x1,y1=info['bounds']
    sx,sy=info['sx'],info['sy']
    w,h=x1-x0,y1-y0
    if proportional and sx and sy:
        # Project the drag onto the corner diagonal. Recompute from the
        # original dimensions on each event, including Shift transitions.
        ratio=1+(w*sx*delta.x+h*sy*delta.y)/(w*w+h*h)
        rx=ry=min(10000./max(w,h),max(.5/min(w,h),ratio))
    else:
        def scale(size,increment):
            if not increment:return 1.
            return max(.5,min(10000.,round(size+increment,2)))/size
        rx,ry=scale(w,sx*delta.x),scale(h,sy*delta.y)
    return rx,ry,(x0 if sx>0 else x1)*(1-rx),(y0 if sy>0 else y1)*(1-ry)

class CARD_OT_resize(Operator):
    bl_idname='cardboard.resize'
    bl_label='调整纸板边缘'
    bl_options={'UNDO','INTERNAL'}
    obj_name:StringProperty()
    w:FloatProperty();h:FloatProperty();dx:FloatProperty();dy:FloatProperty()
    def execute(self,ctx):
        ob=ctx.scene.objects.get(self.obj_name)
        try:
            S.resize(ob,self.w,self.h,self.dx,self.dy)
            S.select(ctx,ob)
            return {'FINISHED'}
        except Exception as exc:
            self.report({'ERROR'},str(exc));return {'CANCELLED'}

def highlight_points(hit,region,rv):
    # Reproject both transformed endpoints. In perspective even the slope
    # changes as one edge moves and the opposite edge remains stationary.
    mat=hit['ob'].matrix_world
    return tuple(projection(region,rv,mat@p) for p in hit['ends'])

def paint_highlight(tool):
    c=bpy.context
    if tool.closed or not tool.hit or c.window!=tool.win or c.area!=tool.area:return
    s=max(.8,c.preferences.system.ui_scale)
    try:points=highlight_points(tool.hit,c.region,c.region_data)
    except ReferenceError:return
    if any(p is None for p in points):return
    shader=gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    batch=batch_for_shader(shader,'LINE_STRIP',{'pos':[(p.x,p.y,0) for p in points]})
    shader.bind();shader.uniform_float('viewportSize',gpu.state.viewport_get()[2:])
    shader.uniform_float('lineWidth',3*s);shader.uniform_float('color',(1.,.53,.09,1.))
    batch.draw(shader)
    if tool.drag:
        blf.size(0,round(15*s));blf.color(0,1.,.86,.53,1)
        blf.position(0,max(8,min(c.region.width-192*s,tool.xy.x+18*s)),tool.xy.y+18*s,0)
        blf.enable(0,blf.SHADOW);blf.shadow(0,5,0,0,0,.9)
        blf.draw(0,tool.label);blf.disable(0,blf.SHADOW)

def active(win):return win.as_pointer() in watchers

def stop_all():
    for tool in list(watchers.values()):
        try:tool.finish()
        except Exception:pass
    watchers.clear();cache.clear()

class CARD_OT_edges(Operator):
    bl_idname='cardboard.edges'
    bl_label='边缘缩放'
    bl_description='左键拖动边缘或四角。按住 Shift 拖动角点等比缩放，Esc 退出'
    bl_options={'INTERNAL'}
    def invoke(self,ctx,event):
        from . import fold
        fold.stop(ctx.window)
        key=ctx.window.as_pointer()
        if key in watchers:
            watchers[key].finish()
            return {'FINISHED'}
        self.key=key;self.area=ctx.area;self.win=ctx.window
        self.closed=False;self.cursor=None;self.hit=None;self.drag=False
        self.handle=bpy.types.SpaceView3D.draw_handler_add(paint_highlight,(self,),'WINDOW','POST_PIXEL')
        watchers[key]=self
        ctx.window_manager.modal_handler_add(self);ctx.area.tag_redraw()
        return {'RUNNING_MODAL'}
    def mouse(self,cursor):
        if cursor==self.cursor:return
        if self.cursor:self.win.cursor_modal_restore()
        self.cursor=cursor
        if cursor:self.win.cursor_modal_set(cursor)
    def reset(self):
        if self.drag:
            try:
                ob=self.hit['ob']
                if 'motion' in self.hit:
                    self.hit['motion'].restore()
                    ob.matrix_basis=self.hit['local_basis']
                else:ob.matrix_world=self.hit['m']
                if 'original' in self.hit:
                    tmp=ob.data;ob.data=self.hit['original']
                    if not tmp.users:bpy.data.meshes.remove(tmp)
            except ReferenceError:pass
        self.hit=None;self.drag=False;self.mouse(None)
        if self.area:self.area.tag_redraw()
    def finish(self):
        if self.closed:return
        self.closed=True
        if watchers.get(self.key)==self:watchers.pop(self.key,None)
        if self.handle:
            bpy.types.SpaceView3D.draw_handler_remove(self.handle,'WINDOW');self.handle=None
        self.reset()
    def cancel(self,ctx):self.finish()
    def modal(self,ctx,event):
        if self.closed:return {'FINISHED'}
        try:return self.process(ctx,event)
        except Exception as exc:
            import traceback
            traceback.print_exc();self.finish()
            self.report({'WARNING'},str(exc));return {'CANCELLED'}
    def process(self,ctx,e):
        if e.type=='ESC' and e.value=='PRESS':
            if self.drag:self.reset();return {'RUNNING_MODAL'}
            self.finish();return {'FINISHED'}
        if e.type in ('WINDOW_DEACTIVATE','RIGHTMOUSE') and self.drag:
            self.reset();return {'RUNNING_MODAL'}
        if e.type=='WINDOW_DEACTIVATE':self.reset()
        if ctx.mode!='OBJECT':
            self.finish();return {'FINISHED','PASS_THROUGH'}
        shift_event=e.type in ('LEFT_SHIFT','RIGHT_SHIFT')
        if shift_event and not self.drag:return {'PASS_THROUGH'}
        shifted=e.value=='PRESS' if shift_event else e.shift
        if not shift_event and e.type not in ('MOUSEMOVE','LEFTMOUSE','INBETWEEN_MOUSEMOVE'):
            return {'RUNNING_MODAL'} if self.drag else {'PASS_THROUGH'}
        if not self.drag and e.type=='INBETWEEN_MOUSEMOVE':return {'PASS_THROUGH'}
        def inside(r):return r.x<=e.mouse_x<r.x+r.width and r.y<=e.mouse_y<r.y+r.height
        if not self.drag:
            area=next((a for a in self.win.screen.areas if a.type=='VIEW_3D' and inside(a)),None)
            if not area or any(inside(r) and r.width>2 and r.height>2 and r.type!='WINDOW' for r in area.regions):
                if self.hit:self.reset()
                return {'PASS_THROUGH'}
            self.area=area
        reg=next(r for r in self.area.regions if r.type=='WINDOW')
        xy=self.xy if shift_event else Vector((e.mouse_x-reg.x,e.mouse_y-reg.y))
        rv=self.area.spaces.active.region_3d
        if not self.drag:
            if e.ctrl or e.alt:
                if self.hit:self.reset()
                return {'PASS_THROUGH'}
            if e.type=='LEFTMOUSE' and e.value!='PRESS':return {'PASS_THROUGH'}
            prev=self.hit
            with ctx.temp_override(window=self.win,area=self.area,region=reg):
                self.hit=pick(ctx,reg,rv,xy)
            if shifted and self.hit and not (self.hit['sx'] and self.hit['sy']):self.hit=None
            if self.hit or prev:self.area.tag_redraw()
            self.mouse(self.hit['cursor'] if self.hit else None)
            if e.type!='LEFTMOUSE' or not self.hit:return {'PASS_THROUGH'}
            hit=self.hit
            try:S.check(hit['ob'])
            except ValueError as exc:self.report({'WARNING'},str(exc));self.reset();return {'RUNNING_MODAL'}
            self.zero=local(hit.get('plane',hit['m']),reg,rv,xy,hit['z'])
            if self.zero is None:return {'PASS_THROUGH'}
            self.drag=True;self.xy0=xy;self.xy=xy;self.label='';self.values=None
            from . import joint
            obj=hit['ob'];mesh=obj.data
            motion=joint.Motion(obj,hit['s'])
            if motion.links:
                hit.update(motion=motion,local_basis=obj.matrix_basis.copy(),attached=joint.attached(obj))
            if 'plane' in hit or motion.links:
                coords=np.empty((len(mesh.vertices),3),'f')
                if 'plane' in hit:
                    mesh.attributes[F.REST].data.foreach_get('vector',coords.ravel())
                else:
                    mesh.vertices.foreach_get('co',coords.ravel())
                    coords/=hit['s']['unit']
                    coords+=F.origin(hit['s'])
                    hit['flat']=np.asarray(hit['ends'],dtype='d')/hit['s']['unit']+F.origin(hit['s'])
                hit.update(original=mesh,rest=coords)
                obj.data=mesh.copy()
            return {'RUNNING_MODAL'}
        info=self.hit;self.xy=xy
        mat=info['m'];s=info['s'];ob=info['ob']
        p=local(info.get('plane',mat),reg,rv,xy,info['z'])
        if p is not None:
            delta=(p-self.zero)/s['unit']
            x0,y0,x1,y1=info['bounds']
            proportional=bool(shifted and info['sx'] and info['sy'])
            rx,ry,dx,dy=resize_values(info,delta,proportional)
            self.values=(s['w']*rx,s['h']*ry,dx,dy)
            self.label=('等比  ' if proportional else '')+'%.2f × %.2f mm'%((x1-x0)*rx,(y1-y0)*ry)
            offset=F.origin(s)*(rx-1.,ry-1.,0.)
            moved=mat@Matrix.Translation(Vector((offset+(dx,dy,0.))*s['unit']))
            if 'original' in info:
                scaled=copy.deepcopy(s);F.rescale(scaled,rx,ry)
                scaled.update(w=s['w']*rx,h=s['h']*ry)
                steps=F.frames(scaled.get('folds',[]))
                ratio=np.array((rx,ry,1.))
                F.write(ob.data,F.deform(info['rest']*ratio,steps),s['unit'],offset=F.origin(scaled))
                info['ends']=[Vector(v) for v in (F.deform(info['flat']*ratio,steps)-F.origin(scaled))*s['unit']]
                if not info.get('attached'):ob.matrix_world=moved
                if 'motion' in info:info['motion'].follow(scaled,steps)
            else:ob.matrix_world=moved@Matrix.Diagonal((rx,ry,1.,1.))
            self.area.tag_redraw()
        if e.type=='LEFTMOUSE' and e.value=='RELEASE':
            values=self.values;length=(xy-self.xy0).length
            self.reset()
            if 'motion' in info:ctx.view_layer.update()
            if values and length>1.5:
                w,h,dx,dy=values
                with ctx.temp_override(window=self.win,area=self.area,region=reg):
                    try:bpy.ops.cardboard.resize('EXEC_DEFAULT',True,obj_name=ob.name,w=w,h=h,dx=dx,dy=dy)
                    except RuntimeError as exc:self.report({'WARNING'},str(exc))
                self.area.tag_redraw()
        return {'RUNNING_MODAL'}
