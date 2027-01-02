# SPDX-License-Identifier: GPL-3.0-or-later
"""Interactive crease placement and independent rotation of both panels."""
import copy
import math
import time
import traceback
import blf
import bpy
import gpu
import numpy as np
import shapely as sh
from mathutils import Vector,geometry
from bpy.types import Operator
from bpy.props import EnumProperty
from bpy_extras import view3d_utils as view
from . import sheet as S, foldmesh as F, edges, painter as UI, solid

MODES=(('FREE','自由折弯','按 X 或 Y 对齐纸板局部轴，按住右键左右拖动旋转方向'),
       ('X','X 轴','沿纸板局部 X 轴放置折线'),
       ('Y','Y 轴','沿纸板局部 Y 轴放置折线'))
LEVELS=(
    ('SHARP','硬折','两侧直接相交，保留清晰折角'),
    ('LOW','轻微','较窄的过渡，减少分段'),
    ('STANDARD','标准','沿用原有的自适应折弯'),
    ('HIGH','柔和','弧面更宽，保留细致的轮廓'),
    ('MAX','圆润','最宽的弧面和最细的分段'))
FINE_RATIO=.01
MAIN_RADIUS=104.
FINE_INSET=29.
GRIP_LIMIT=79.
TOOLS={}
SIDE=((.25,.88,.93),(1.,.65,.22))
DARK=(.045,.054,.069)
TAU=math.tau

def active(win):return win.as_pointer() in TOOLS

def stop_all():
    for tool in list(TOOLS.values()):
        try:tool.finish(False)
        except (ReferenceError,RuntimeError):pass
    TOOLS.clear()

def stop(win):
    tool=TOOLS.get(win.as_pointer())
    if tool:tool.finish(False)

def cuts(shape,point,axis):
    x,y,X,Y=shape.bounds
    r=math.hypot(X-x,Y-y)*2+1
    a=np.asarray(axis)*r
    line=sh.LineString((point-a,point+a))
    return [tuple(seg.coords) for seg in sh.get_parts(shape.intersection(line))
            if seg.geom_type=='LineString' and seg.length>.0001]

def ray(ctx,reg,rv,xy):
    eye=view.region_2d_to_origin_3d(reg,rv,xy,clamp=1000)
    direction=view.region_2d_to_vector_3d(reg,rv,xy)
    ok,loc,_,face,ob,_=ctx.scene.ray_cast(ctx.evaluated_depsgraph_get(),eye,direction)
    if not ok or not S.is_board(ob) or ob.hide_select or ob.modifiers or face<0:return
    mesh=ob.data
    if face>=len(mesh.polygons):return
    poly=mesh.polygons[face]
    if poly.material_index not in (0,1):return
    s=S.read(ob);pos=ob.matrix_world.inverted_safe()@loc
    sign=1 if poly.material_index==0 else -1
    if s.get('folds'):
        rest=mesh.attributes.get(F.REST)
        if not rest:return
        # Map a hit on a rotated panel back into sheet coordinates. Select
        # a nondegenerate triangle even for large clipped face polygons.
        ids=list(poly.vertices)
        a=ids[0];b=max(ids,key=lambda i:(mesh.vertices[i].co-mesh.vertices[a].co).length_squared)
        va=mesh.vertices[a].co;vb=mesh.vertices[b].co
        c=max(ids,key=lambda i:(vb-va).cross(mesh.vertices[i].co-va).length_squared)
        p=geometry.barycentric_transform(pos,va,vb,mesh.vertices[c].co,
             rest.data[a].vector,rest.data[b].vector,rest.data[c].vector)
    else:p=pos/s['unit']+Vector(F.origin(s))
    return ob,s,(p.x,p.y),sign

def clearance(s,p,f,spans,edit):
    n=F.normal(f)
    shape=S.shape(s)
    if any(not cuts(shape,np.array(p)+n*d,f['axis']) for d in (-f['h'],f['h'])):
        return '折线距边缘太近，请向内移动或选择更窄的档位'
    for i,old in enumerate(s.get('folds',[])):
        if i==edit:continue
        gap=F.normal(old)
        limits=[(np.array(v)-old['p'])@gap for span in spans for v in span]
        if min(limits)<old['h']+f['h'] and max(limits)>-old['h']-f['h']:
            return '折弯范围与已有折痕重叠，请调整位置或档位'
    return ''

def guide(s,p,axis,sign,level=F.DEFAULT):
    shape=S.shape(s)
    f=F.crease(p,axis,s['t'],level)
    folds=s.get('folds',[])
    edit=None
    for i,old in enumerate(folds):
        dist=abs((np.array(p)-old['p'])@F.normal(old))
        if dist<=old['h'] and abs(np.dot(axis,old['axis']))>.9998:
            # Reopen a matching crease without subdividing it a second time.
            edit=i;f=copy.deepcopy(old)
            p=np.asarray(p)-F.normal(f)*((np.asarray(p)-f['p'])@F.normal(f))
            break
    spans=cuts(shape,p,f['axis'])
    if not spans:return
    reason=clearance(s,p,f,spans,edit) if edit is None else ''
    return dict(f=f,p=list(p),spans=spans,edit=edit,reason=reason,sign=sign)

def project(ctx,obj,s,point):
    world=obj.matrix_world@Vector((np.asarray(point)-F.origin(s))*s['unit'])
    return edges.projection(ctx.region,ctx.region_data,world)

def indicator(t,ctx):
    # Project the rotation plane into the viewport. Use a minimum ellipse
    # width for edge-on views, so neither of the two handles disappears.
    g=t.hit;f=g['f'];p=g['p']
    hinge=F.deform([[*p,0.]],t.steps)[0]
    center=project(ctx,t.obj,t.s,hinge)
    if center is None:return
    _,_,_,v,z=t.steps[t.index]
    ds=max(t.s['t']*.1,.001)
    u=project(ctx,t.obj,t.s,hinge+v*ds)
    w=project(ctx,t.obj,t.s,hinge+z*ds)
    if u is None or w is None:return
    u-=center;w-=center
    length=max(u.length,w.length,.000001)
    u/=length;w/=length
    if u.length<.24:
        u=Vector((w.y,-w.x)).normalized()*.32
    if u.length<.01:u=Vector((1.,0.))
    perp=Vector((-u.y,u.x)).normalized()
    depth=perp.dot(w)
    if abs(depth)<.4:w+=perp*(math.copysign(.4,depth if abs(depth)>.0001 else 1.)-depth)
    # Maintain enough projected separation between adjacent grips.
    left,scale,right=np.linalg.svd(np.array([u[:],w[:]]))
    axes=(left*np.clip(scale,.8,1.))@right
    return center,Vector(axes[0]),Vector(axes[1])

def ring_point(basis,i,angle,k,fine=False):
    center,u,w=basis
    a=math.radians(angle)+(math.pi if i==0 else 0.)
    radius=MAIN_RADIUS-(FINE_INSET if fine else 0.)
    return center+(u*math.cos(a)+w*math.sin(a))*radius*k

def dial_angle(basis,xy):
    center,u,w=basis;d=xy-center
    det=u.x*w.y-u.y*w.x
    return math.degrees(math.atan2((u.x*d.y-u.y*d.x)/det,(d.x*w.y-d.y*w.x)/det))

def ring_mid(t):
    # The bisector keeps both panels on their own half even for asymmetric
    # folds. ring_point supplies the opposite 180 degree offset for A.
    a,b=t.hit['f']['angles']
    return (a+b)*.5

def half_arc(basis,i,mid,k,fine):
    return [ring_point(basis,i,mid-90.+j*3,k,fine) for j in range(61)]

def handles(t,basis,k,fine=False):
    mid=ring_mid(t)
    # Leave room for both grips when the panels fold completely together.
    # Only the grips move apart. The bend and angle readouts stay exact.
    return [ring_point(basis,i,mid+max(-GRIP_LIMIT,min(GRIP_LIMIT,a-mid)),k,fine)
            for i,a in enumerate(t.hit['f']['angles'])]

def hit_handle(t,basis,xy,k):
    if basis is None:return None,False
    # Classify the half in the projected rotation plane, using the same
    # diameter as the two visible tracks. Latch this result on mouse-down.
    theta=dial_angle(basis,xy)
    i=int(math.cos(math.radians(theta-ring_mid(t)))>=0.)
    angle=theta-(180 if i==0 else 0)
    for fine in (False,True):
        if (handles(t,basis,k,fine)[i]-xy).length<=(11 if fine else 14)*k:
            return i,fine
        if (ring_point(basis,i,angle,k,fine)-xy).length<=6*k:
            return i,fine
    return None,False

def label(x,y,value,k,color=UI.WHITE,size=13):
    blf.size(0,max(10,round(size*k)));blf.color(0,*color,1)
    width=blf.dimensions(0,value)[0]
    blf.position(0,round(x-width/2),round(y-size*k*.36),0)
    blf.draw(0,value)

def disc(pt,r,color):
    UI.round_rect(color,pt.x-r,pt.y-r,r*2,r*2,r)

def draw_handles(t,basis,k):
    hot,small=(t.drag,t.fine) if t.drag is not None else hit_handle(t,basis,t.xy,k)
    angles=t.hit['f']['angles']
    mid=ring_mid(t)
    for i,color in enumerate(SIDE):
        for fine in (False,True):
            path=half_arc(basis,i,mid,k,fine)
            active=hot==i and small==fine
            width=2.5 if active else (1.05 if fine else 1.7)
            UI.lines(path,(*DARK,.73),(width+1.5)*k)
            UI.lines(path,(*color,1. if active else (.63 if fine else .86)),width*k)
        # Clip the angle highlight to its own semicircle as well.
        start=max(mid-90.,min(mid+90.,0.))
        if abs(angles[i]-start)>.05:
            UI.lines([ring_point(basis,i,start+(angles[i]-start)*j/60,k) for j in range(61)],color,3.5*k)
    main=handles(t,basis,k)
    for i,pt in enumerate(main):
        UI.lines([basis[0],pt],(*SIDE[i],.9),1.5*k)
    for i,pt in enumerate(main):
        disc(pt,12.5*k,DARK);disc(pt,(11.3 if hot==i and not small else 10)*k,SIDE[i])
        label(pt.x,pt.y,'AB'[i],k,DARK,13)
    for i,pt in enumerate(handles(t,basis,k,True)):

        active=hot==i and small
        disc(pt,8*k,DARK);disc(pt,(6.6 if active else 5.5)*k,SIDE[i])
        disc(pt,2.4*k,UI.WHITE if active else DARK)
    disc(basis[0],4.5*k,DARK);disc(basis[0],2.4*k,UI.WHITE)
    return hot if small else None

def footer(reg,k,locked):
    width=min(reg.width-16*k,(616 if locked else 488)*k)
    x=(reg.width-width)/2;y=22*k
    return x,y,width,41*k

def footer_button(reg,k,xy):
    x,y,w,h=footer(reg,k,True)
    for i in (0,1):
        if UI.contains((x+w-(141-68*i)*k,y+6*k,62*k,h-12*k),*xy):return i
    return None

def grade_bar(reg,k):
    x,y,w,h=footer(reg,k,True)
    width=min(w,406*k)
    return x+(w-width)/2,y+h+5*k,width,34*k

def grade_buttons(reg,k):
    x,y,w,h=grade_bar(reg,k)
    step=(w-76*k)/len(LEVELS)
    for i,(level,name,_) in enumerate(LEVELS):
        yield level,name,(x+71*k+step*i,y+4*k,step-3*k,h-8*k)

def draw_grades(t,k):
    x,y,w,h=grade_bar(t.reg,k)
    UI.round_rect((.06,.068,.08,.96),x,y,w,h,7*k)
    label(x+36*k,y+h/2,'平滑度',k,UI.WHITE,12)
    for level,name,box in grade_buttons(t.reg,k):
        selected=level==F.grade(t.hit['f'])
        fill=UI.GOLD if selected else (.25,.29,.34) if UI.contains(box,*t.xy) else UI.RAISED
        UI.round_rect(fill,*box,4*k)
        a,b,u,v=box
        label(a+u*.5,b+v*.5,name,k,DARK if selected else UI.WHITE,12)
    if t.notice and time.monotonic()<t.notice[1]:
        UI.round_rect((.11,.042,.037,.98),x,y+h+5*k,w,28*k,5*k)
        label(x+w*.5,y+h+19*k,t.notice[0],k,(1.,.62,.47),12)

def draw(t):
    c=bpy.context
    if t.closed or c.window!=t.win or c.area!=t.area or c.region!=t.reg:return
    k=max(.76,min(c.preferences.system.ui_scale,c.region.width/645,c.region.height/420))
    saved=gpu.state.blend_get()
    try:
        gpu.state.blend_set('ALPHA')
        g=t.hit
        if g:
            color=(1.,.31,.21) if g['reason'] else UI.GOLD
            for span in g['spans']:
                pts=F.deform([[*v,g['sign']*t.s['t']*.5] for v in span],t.steps)
                line=[project(c,t.obj,t.s,v) for v in pts]
                if any(a is None for a in line):continue
                UI.lines(line,DARK,4.6*k);UI.lines(line,color,2.2*k)
                for a in (line[0],line[-1]):
                    disc(a,4*k,DARK);disc(a,2.5*k,color)
        if t.turn and g:
            pivot=t.axis_pixel(c)
            disc(pivot,6*k,DARK);disc(pivot,4*k,UI.GOLD)
            disc(pivot,1.6*k,DARK)
        if t.locked:
            basis=indicator(t,c)
            fine_side=draw_handles(t,basis,k) if basis else None
            draw_grades(t,k)
        x,y,w,h=footer(c.region,k,t.locked)
        UI.round_rect((.06,.068,.08,.96),x,y,w,h,7*k)
        if t.locked:
            for i,a in enumerate(g['f']['angles']):
                label(x+(56+101*i)*k,y+h/2,'%s  %.2f°'%('AB'[i],a),k,SIDE[i],14)
            tip='微调 %s    转一圈 3.60°'%'AB'[fine_side] if fine_side is not None else '外圈粗调    内圈微调    Shift 吸附 15°'
            if w>=520*k:label(x+(.5*w+27*k),y+h/2,tip,k,UI.WHITE,12)
            for i,name in enumerate(('确认','取消')):
                u=x+w-(141-68*i)*k
                UI.round_rect(UI.GOLD if i==0 else UI.RAISED,u,y+6*k,62*k,h-12*k,4*k)
                label(u+31*k,y+h/2,name,k,DARK if i==0 else UI.WHITE)
        else:
            tip=t.axis+' 轴折弯    在纸板上左键定轴    Esc 退出'
            if t.axis=='FREE':
                direction='X 轴' if t.theta==0. else 'Y 轴' if t.theta==math.pi/2 else '%.1f°'%math.degrees(t.theta)
                tip=direction+'    X / Y 切换    右键旋转    左键定轴    Esc 退出'
            if g and g['reason']:tip=g['reason']
            elif g and g['edit'] is not None:tip='已有折痕    左键调整两侧角度'
            label(x+w/2,y+h/2,tip,k,UI.GOLD if g else UI.WHITE,12.5)
    except ReferenceError:pass
    finally:gpu.state.blend_set(saved)

class CARD_OT_fold(Operator):
    bl_idname='cardboard.fold'
    bl_label='纸板折弯'
    bl_description='选择折线方向，左键定位后拖动两侧旋转手柄'
    axis:EnumProperty(name='方向',items=MODES,default='FREE',options={'SKIP_SAVE'})
    level:EnumProperty(name='新折痕平滑度',items=LEVELS,default=F.DEFAULT)
    @classmethod
    def poll(cls,ctx):return ctx.area and ctx.area.type=='VIEW_3D' and ctx.mode=='OBJECT'
    def invoke(self,ctx,e):
        if active(ctx.window):
            stop(ctx.window);return {'FINISHED'}
        return ctx.window_manager.invoke_props_dialog(self,width=360,confirm_text='开始折弯')
    def draw(self,ctx):
        self.layout.row(align=True).prop(self,'axis',expand=True)
        self.layout.label(text='X / Y 切换方向，右键拖动自由旋转' if self.axis=='FREE' else '折线沿纸板自身的 '+self.axis+' 轴方向')
        self.layout.separator()
        self.layout.label(text='新折痕平滑度')
        self.layout.row(align=True).prop(self,'level',expand=True)
        self.layout.label(text='左键定轴后可切换档位，拖动小圆点微调')
    def execute(self,ctx):
        if edges.active(ctx.window):edges.watchers[ctx.window.as_pointer()].finish()
        result=bpy.ops.cardboard.fold_tool('INVOKE_DEFAULT',axis=self.axis,level=self.level)
        return {'FINISHED'} if 'RUNNING_MODAL' in result else {'CANCELLED'}

class CARD_OT_fold_tool(Operator):
    bl_idname='cardboard.fold_tool'
    bl_label='折弯瓦楞纸板'
    bl_options={'UNDO','INTERNAL'}
    axis:EnumProperty(items=MODES,default='FREE',options={'SKIP_SAVE'})
    level:EnumProperty(items=LEVELS,default=F.DEFAULT)
    def invoke(self,ctx,e):
        stop(ctx.window)
        self.win=ctx.window;self.area=ctx.area;self.key=self.win.as_pointer()
        self.reg=next(r for r in self.area.regions if r.type=='WINDOW')
        self.hit=None;self.obj=None;self.xy=Vector((0.,0.))
        self.locked=False;self.closed=False;self.turn=None;self.drag=None
        self.recenter=None;self.fine=False;self.notice=None
        self.preview=None;self.handle=None;self.steps=[];self.motion=None
        self.theta=0. if self.axis=='X' else math.pi/2
        self.handle=bpy.types.SpaceView3D.draw_handler_add(draw,(self,),'WINDOW','POST_PIXEL')
        TOOLS[self.key]=self
        ctx.window_manager.modal_handler_add(self);self.area.tag_redraw()
        return {'RUNNING_MODAL'}
    def result_mesh(self):
        # Commit just the cuts needed by the final bend. A re-edit with the
        # same number of spans only moves vertices. Rebuild a changed band
        # from the flat pattern so old cuts never accumulate on the sheet.
        f=self.hit['f']
        if not any(f['angles']):
            self.s['folds'].pop(self.index)
            return S.make_mesh(self.s,self.original)
        if F.resolution(f)==(f['segments'],f.get('skin_segments',8)):
            f.setdefault('skin_segments',8)
            F.paper_normals(self.preview,self.flat,self.coords,self.steps)
            self.preview.update()
            return self.preview
        if self.hit['edit'] is not None:
            return S.make_mesh(self.s,self.original)
        mesh=self.original.copy()
        try:
            flat=F.prepare(mesh,self.s,[f])
            F.write(mesh,F.deform(flat,self.steps),self.s['unit'],flat,self.steps,F.origin(self.s))
            return mesh
        except Exception:
            bpy.data.meshes.remove(mesh)
            raise
    def finish(self,commit):
        if self.closed:return {'CANCELLED'}
        self.end_turn()
        if self.preview is not None:
            try:
                if self.obj.data==self.preview:
                    f=self.hit['f']
                    changed=self.initial_angles!=f['angles'] or (any(f['angles']) and (self.initial_level!=F.grade(f) or self.old_joint))
                    if commit and changed:
                        result=self.result_mesh()
                        self.obj.data=result
                        S.stamp(self.obj,self.s)
                        if self.motion:self.motion.follow(self.s)
                        if not self.original.users:
                            solid.invalidate(self.original)
                            bpy.data.meshes.remove(self.original)
                    else:
                        self.obj.data=self.original;commit=False
                if not self.preview.users:
                    solid.invalidate(self.preview)
                    bpy.data.meshes.remove(self.preview)
            except ReferenceError:commit=False
        if not commit and self.motion:
            try:self.motion.restore()
            except ReferenceError:pass
        self.closed=True;TOOLS.pop(self.key,None)
        if self.handle:
            bpy.types.SpaceView3D.draw_handler_remove(self.handle,'WINDOW');self.handle=None
        try:self.area.tag_redraw()
        except ReferenceError:pass
        return {'FINISHED'} if commit else {'CANCELLED'}
    def cancel(self,ctx):self.finish(False)
    def direction(self):
        return (math.cos(self.theta),math.sin(self.theta))
    def aim(self,ctx,rv):
        result=ray(ctx,self.reg,rv,self.xy)
        self.hit=None
        if result:
            self.obj,self.s,p,sign=result
            self.steps=F.frames(self.s.get('folds',[]))
            self.hit=guide(self.s,p,self.direction(),sign,self.level)
    def axis_pixel(self,ctx):
        # The guide can snap to an existing crease, and the panel may have
        # been folded already. Use its current surface position in this view.
        point=self.turn[0]
        if self.hit:
            g=self.hit
            pos=F.deform([[*g['p'],g['sign']*self.s['t']*.5]],self.steps)[0]
            projected=project(ctx,self.obj,self.s,pos)
            if projected is not None:point=projected
        return point
    def end_turn(self,ctx=None):
        if not self.turn:return
        try:
            if ctx is not None and self.hit:
                r=self.reg
                with ctx.temp_override(window=self.win,area=self.area,region=r):
                    p=self.axis_pixel(ctx)
                x=round(p.x);y=round(p.y)
                if 0<=x<r.width and 0<=y<r.height:
                    anchor=Vector((x,y))
                    self.recenter=(anchor,self.xy.copy(),time.monotonic()+.20)
                    self.xy=anchor
                    self.win.cursor_warp(x+r.x,y+r.y)
        finally:
            self.turn=None
            try:self.win.cursor_modal_restore()
            except ReferenceError:pass
    def lock(self):
        g=self.hit
        if not g or g['reason']:return
        from . import joint
        self.s=S.check(self.obj)
        self.motion=joint.Motion(self.obj,self.s)
        folds=self.s.setdefault('folds',[])
        f=g['f']
        self.old_joint=F.grade(f)=='SHARP' and f.get('joint')!=F.SHARP_JOINT
        if F.grade(f)=='SHARP':f['joint']=F.SHARP_JOINT
        self.initial_angles=f['angles'][:]
        self.initial_level=F.grade(f)
        self.original=self.obj.data
        if g['edit'] is None:
            self.index=len(folds)
            folds.append(f)
        else:
            self.index=g['edit']
            folds[self.index]=f
        self.rebuild_preview()
        self.locked=True
    def change_grade(self,level):
        g=self.hit
        if F.grade(g['f'])==level:return
        f=copy.deepcopy(g['f'])
        F.set_grade(f,level,self.s['t'])
        reason=clearance(self.s,g['p'],f,g['spans'],self.index)
        if reason:
            self.notice=(reason,time.monotonic()+2.5)
            return
        self.notice=None
        self.s['folds'][self.index]=g['f']=f
        self.rebuild_preview()
    def rebuild_preview(self):
        # Re-slice just when the profile changes, never on dial motion.
        g=self.hit;f=g['f'];folds=self.s['folds']
        previous=self.preview
        rebuild=g['edit'] is not None
        if rebuild and self.initial_level==F.grade(f):
            old=S.read(self.obj)['folds'][self.index]
            reuse=(not self.old_joint and old.get('segments')==F.resolution(f,True)[0]) if F.grade(f)=='SHARP' else old.get('segments',8)>=4
        else:reuse=False
        mesh=S.make_mesh(dict(self.s,folds=[]),self.original) if rebuild and not reuse else self.original.copy()
        try:
            if reuse:
                xyz=np.empty((len(mesh.vertices),3),'f')
                mesh.attributes[F.REST].data.foreach_get('vector',xyz.ravel())
                self.flat=xyz.astype('d')
                f['segments']=old.get('segments',8)
                f['skin_segments']=old.get('skin_segments',8)
            else:
                self.flat=F.prepare(mesh,self.s,folds if rebuild else [f],preview=f)
            F.preview_shading(mesh,self.flat,folds)
            self.prior=F.frames(folds[:self.index])
            self.initial=F.deform(self.flat,self.prior)
            self.preview=mesh
            self.update()
            self.obj.data=mesh
        except Exception:
            self.preview=previous
            if not mesh.users:bpy.data.meshes.remove(mesh)
            raise
        if previous is not None and not previous.users:
            solid.invalidate(previous)
            bpy.data.meshes.remove(previous)
    def update(self):
        self.steps=F.frames(self.s['folds'])
        self.coords=F.deform(self.flat,self.steps[self.index:],self.initial)
        F.write(self.preview,self.coords,self.s['unit'],offset=F.origin(self.s))
        if self.motion:self.motion.follow(self.s,self.steps)
    def modal(self,ctx,e):
        if self.closed:return {'CANCELLED'}
        try:return self.process(ctx,e)
        except Exception as ex:
            traceback.print_exc()
            self.report({'WARNING'},str(ex))
            return self.finish(False)
    def process(self,ctx,e):
        key=e.type;press=e.value=='PRESS'
        run={'RUNNING_MODAL'};pass_on={'PASS_THROUGH'}
        if key.startswith('TIMER'):return pass_on
        if ctx.mode!='OBJECT' or self.area.type!='VIEW_3D':return self.finish(False)
        if key=='WINDOW_DEACTIVATE':
            self.drag=None;self.end_turn();self.recenter=None;return pass_on
        if key=='ESC' and press:return self.finish(False)
        if self.locked and key=='BACK_SPACE' and press:
            self.drag=None
            self.hit['f']['angles'][:]=[0.,0.]
            self.update();self.area.tag_redraw();return run
        if key in ('RET','NUMPAD_ENTER') and press:return self.finish(self.locked)
        if key=='Z' and e.ctrl and press:return self.finish(False)
        if key in ('X','Y') and self.axis=='FREE' and not self.locked:
            if press and not (e.ctrl or e.alt or e.oskey):
                self.theta=0. if key=='X' else math.pi/2
                # Keep the current guide pivot, including during a right drag.
                # Restart horizontal motion from here so button release cannot
                # restore the pre-shortcut heading.
                if self.turn:
                    _,_,p,sign=self.turn
                    self.turn=(self.xy.copy(),self.theta,p,sign)
                elif self.hit:
                    p,sign=self.hit['p'],self.hit['sign']
                else:p=None
                if p is not None:
                    self.hit=guide(self.s,p,self.direction(),sign,self.level)
                self.area.tag_redraw()
            return run
        if key not in ('LEFTMOUSE','RIGHTMOUSE','MOUSEMOVE','LEFT_SHIFT','RIGHT_SHIFT'):
            if self.turn or self.drag is not None:return run
            if self.locked and press and key not in ('MIDDLEMOUSE','WHEELUPMOUSE','WHEELDOWNMOUSE','TRACKPADPAN','TRACKPADZOOM'):
                return run
            return pass_on
        r=self.reg;xy=Vector((e.mouse_x-r.x,e.mouse_y-r.y))
        if self.recenter:
            anchor,release,deadline=self.recenter
            if key=='MOUSEMOVE':
                # Ignore both the OS warp event and queued motion at the old
                # release position. A deliberate new movement is not delayed.
                if (xy-anchor).length<=1.5:return run
                if time.monotonic()<deadline and (xy-release).length<=1.5:return run
            if key in ('MOUSEMOVE','LEFTMOUSE','RIGHTMOUSE'):self.recenter=None
        self.xy=xy
        inside=0<=xy.x<r.width and 0<=xy.y<r.height
        if self.drag is None and not self.turn:
            if not inside or any(a.type!='WINDOW' and a.width>2 and a.height>2 and
                 a.x<=e.mouse_x<a.x+a.width and a.y<=e.mouse_y<a.y+a.height for a in self.area.regions):
                if not self.locked:self.hit=None
                self.area.tag_redraw()
                if key=='LEFTMOUSE' and press:
                    self.finish(False);return {'CANCELLED','PASS_THROUGH'}
                return pass_on
        self.area.tag_redraw()
        k=max(.76,min(ctx.preferences.system.ui_scale,r.width/645,r.height/420))
        rv=self.area.spaces.active.region_3d
        if not self.locked:
            if self.turn:
                start,theta,p,sign=self.turn
                self.theta=theta-math.radians((xy.x-start.x)*.5*sign/k)
                self.hit=guide(self.s,p,self.direction(),sign,self.level)
                if key=='RIGHTMOUSE' and e.value=='RELEASE':self.end_turn(ctx)
                return run
            if key in ('MOUSEMOVE','RIGHTMOUSE') or (key=='LEFTMOUSE' and press and not self.hit):
                with ctx.temp_override(window=self.win,area=self.area,region=r):self.aim(ctx,rv)
            if key=='RIGHTMOUSE' and press:
                if self.axis=='FREE':
                    if self.hit:
                        self.win.cursor_modal_set('NONE')
                        self.turn=(xy.copy(),self.theta,self.hit['p'],self.hit['sign'])
                    return run
                return self.finish(False)
            if key=='LEFTMOUSE' and press:self.lock()
            return run if key!='MOUSEMOVE' else pass_on
        if key=='RIGHTMOUSE' and press:return self.finish(False)
        if key=='LEFTMOUSE' and press:
            for level,_,box in grade_buttons(r,k):
                if UI.contains(box,*xy):
                    self.change_grade(level)
                    return run
            if UI.contains(grade_bar(r,k),*xy):return run
            action=footer_button(r,k,xy)
            if action is not None:return self.finish(action==0)
            with ctx.temp_override(window=self.win,area=self.area,region=r):basis=indicator(self,ctx)
            i,self.fine=hit_handle(self,basis,xy,k)
            if i is not None:
                self.drag=i;self.basis=basis
                self.prev=dial_angle(basis,xy)
                self.raw=self.hit['f']['angles'][i]
                self.rotated=False
        if self.drag is not None:
            # Stay on the chosen grip across the +/-180 seam.
            if (xy-self.basis[0]).length<7*k:
                self.prev=None
                if key=='LEFTMOUSE' and e.value=='RELEASE':self.drag=None
                return run
            angle=dial_angle(self.basis,xy)
            delta=(angle-self.prev+180)%360-180 if self.prev is not None else 0.
            self.prev=angle
            self.rotated|=abs(delta)>1.e-7
            if not self.rotated and not e.shift:
                if key=='LEFTMOUSE' and e.value=='RELEASE':self.drag=None
                return run
            self.raw+=delta*(FINE_RATIO if self.fine else 1.)
            if self.fine:value=round(self.raw,2)
            else:value=round(self.raw/15)*15 if e.shift else round(self.raw,1)
            angles=self.hit['f']['angles']
            other=angles[1-self.drag]
            lo=max(-180.,other-180.);hi=min(180.,other+180.)
            self.raw=max(lo,min(hi,self.raw))
            value=round(max(lo,min(hi,value)),2)
            if angles[self.drag]!=value:
                f=self.hit['f']
                angles[self.drag]=value
                if F.grade(f)=='SHARP' and f['segments']!=F.resolution(f,True)[0]:
                    self.rebuild_preview()
                else:self.update()
            if key=='LEFTMOUSE' and e.value=='RELEASE':self.drag=None
        return run

classes=(CARD_OT_fold,CARD_OT_fold_tool)
