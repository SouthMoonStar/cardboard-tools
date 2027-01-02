# SPDX-License-Identifier: GPL-3.0-or-later
"""Viewport assembly tool. Preview is a draw handler, never a temporary object."""
import traceback
import bpy
import gpu
import numpy as np
from bpy.types import Operator
from bpy.props import EnumProperty, BoolProperty
from bpy_extras import view3d_utils as view
from gpu_extras.batch import batch_for_shader
from mathutils import Vector, geometry
from . import joint as J, contact as C, sheet as S, edges, fold, painter as UI, window

TOOLS={}
MINT=(.20,.94,.81)
BLUE=(.28,.73,1.)
GOLD=(1.,.68,.24)
RED=(1.,.43,.27)
DIGITS={name:str(i) for i,name in enumerate('ZERO ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE'.split())}
DIGITS.update({'NUMPAD_'+str(i):str(i) for i in range(10)})

def active(win):return win.as_pointer() in TOOLS
def stop_all():
    for tool in list(TOOLS.values()):tool.close()
    TOOLS.clear()

def carrier(ctx):
    obj=ctx.active_object
    if S.is_board(obj) and obj.select_get():return obj
    selected=[o for o in ctx.selected_objects if S.is_board(o)]
    if len(selected)==1:return selected[0]

def usable(ob):
    S.check(ob)
    if any(p.source==ob for p in window.windows.values()):raise ValueError('请先关闭这张纸板的绘画裁切窗口')
    if ob.hide_select:raise ValueError('这张纸板已禁止选择')
    if abs(ob.matrix_world.to_3x3().determinant())<1.e-18:raise ValueError('纸板缩放过小，无法拼接')

class CARD_OT_join(Operator):
    bl_idname='cardboard.join'
    bl_label='纸板拼接'
    bl_description='选中 A 作为载体，再选 B 和 A 的接触面。拼接后两块纸板仍可单独折弯'
    how:EnumProperty(name='拼接方式',items=J.MODES,default='EDGE',options={'SKIP_SAVE'})
    release:BoolProperty(name='解除与上级的拼接',default=False,options={'SKIP_SAVE'})
    hide_lines:BoolProperty(name='拼接成功后自动隐藏本视图关系线',default=True,
        description='仅在拼接成功后关闭当前视图的父子和约束虚线，其他视图不变')

    @classmethod
    def poll(cls,ctx):return ctx.area and ctx.area.type=='VIEW_3D' and ctx.mode=='OBJECT'
    def invoke(self,ctx,e):
        if active(ctx.window):
            TOOLS[ctx.window.as_pointer()].close();return {'CANCELLED'}
        if not carrier(ctx):
            self.report({'WARNING'},'请先选中一张纸板作为载体 A');return {'CANCELLED'}
        self.release=False
        return ctx.window_manager.invoke_props_dialog(self,width=350,
            confirm_text='确定' if J.attached(carrier(ctx)) else '作为载体')
    def draw(self,ctx):
        ui=self.layout;ob=carrier(ctx)
        if not ob:return
        ui.label(text='载体 A   ·   '+ob.name,icon='PACKAGE')
        if J.attached(ob) or any(J.attached(ch) for ch in ob.children):
            ui.prop(ctx.space_data.overlay,'show_relationship_lines',text='当前视图显示关系线')
        if J.attached(ob):
            ui.prop(self,'release',text='解除与「'+ob.parent.name+'」的拼接')
            if self.release:
                ui.label(text='保留当前位置、材质和折痕',icon='UNLINKED');return
        ui.separator()
        ui.row(align=True).prop(self,'how',expand=True)
        ui.label(text='用 B 的侧边接到 A 的选定面' if self.how=='EDGE' else '用 B 的纸面贴到 A 的选定面')
        ui.separator()
        ui.prop(self,'hide_lines')
        ui.label(text='先点 B，再点 A 的正面、反面或侧边',icon='MOUSE_LMB')
        ui.label(text='移动预览    R 旋转    左键拼接    Esc 取消')
    def execute(self,ctx):
        ob=carrier(ctx)
        if not ob:return {'CANCELLED'}
        try:
            if fold.active(ctx.window):raise ValueError('请先完成当前折弯')
            usable(ob)
            if edges.active(ctx.window):edges.watchers[ctx.window.as_pointer()].finish()
            if self.release:return bpy.ops.cardboard.unjoin('EXEC_DEFAULT',True)
            ret=bpy.ops.cardboard.join_tool('INVOKE_DEFAULT',True,how=self.how,hide_lines=self.hide_lines)
            return {'FINISHED'} if 'RUNNING_MODAL' in ret else {'CANCELLED'}
        except (ValueError,RuntimeError) as e:
            self.report({'WARNING'},str(e));return {'CANCELLED'}

class CARD_OT_unjoin(Operator):
    bl_idname='cardboard.unjoin'
    bl_label='解除纸板拼接'
    bl_options={'UNDO','INTERNAL'}
    def execute(self,ctx):
        try:J.disconnect(ctx,carrier(ctx))
        except ValueError as exc:
            self.report({'WARNING'},str(exc));return {'CANCELLED'}
        return {'FINISHED'}

class Outline:
    def __init__(self,surf):
        self.surf=surf
        self.fill=batch_for_shader(gpu.shader.from_builtin('UNIFORM_COLOR'),'TRIS',
            {'pos':surf.shell.reshape(-1,3)})
        self.lines=batch_for_shader(gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR'),'LINES',
            {'pos':surf.line_vertices})
    def draw(self,color,opacity,delta=None):
        with gpu.matrix.push_pop():
            gpu.matrix.multiply_matrix((delta@self.surf.world) if delta is not None else self.surf.world)
            if opacity:
                shader=gpu.shader.from_builtin('UNIFORM_COLOR')
                shader.bind();shader.uniform_float('color',(*color,opacity));self.fill.draw(shader)
            shader=gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
            shader.bind();shader.uniform_float('color',(*color,.94))
            shader.uniform_float('viewportSize',gpu.state.viewport_get()[2:])
            shader.uniform_float('lineWidth',1.65 if delta is None else 2.4)
            self.lines.draw(shader)

def visible(t):
    ctx=bpy.context
    return not t.closed and ctx.window==t.win and ctx.area==t.area and ctx.region==t.reg

def draw_world(t):
    if not visible(t):return
    blend=gpu.state.blend_get();depth=gpu.state.depth_test_get();mask=gpu.state.depth_mask_get()
    try:
        gpu.state.blend_set('ALPHA');gpu.state.depth_mask_set(False)
        gpu.state.depth_test_set('LESS_EQUAL')
        if t.phase=='SOURCE':
            t.outline(t.a).draw(GOLD,.045)
            if t.hover:t.outline(t.hover.surface).draw(BLUE,.13)
        elif t.phase=='TARGET':
            t.outline(t.b).draw(BLUE,.045)
            t.outline(t.a).draw(GOLD,.045)
        if t.phase=='PLACE' and t.delta is not None:
            gpu.state.depth_test_set('NONE')
            for surface in t.group:t.outline(surface).draw(MINT if t.valid else RED,.18,t.delta)
    except Exception:t.drawing_error()
    finally:
        gpu.state.depth_mask_set(mask);gpu.state.depth_test_set(depth);gpu.state.blend_set(blend)

def draw_hud(t):
    if not visible(t):return
    saved=gpu.state.blend_get()
    try:
        gpu.state.blend_set('ALPHA')
        r=t.reg;w=r.width;k=max(.6,min(bpy.context.preferences.system.ui_scale,(w-44)/670,1.6))
        def project(v):return edges.projection(r,bpy.context.region_data,v)
        def line(a,b,color,weight=2):
            if a is not None and b is not None:UI.lines([a,b],color,weight*k)
        def highlight(hit,delta=None):
            if not hit or hit.side:return
            transform=hit.surface.world
            if delta is not None:transform=delta@transform
            u,v=[project(transform@Vector(p)) for p in hit.surface.mid[hit.index]]
            line(u,v,(.03,.04,.05,.8),5);line(u,v,GOLD,2.6)
        if t.phase!='PLACE':
            highlight(t.source)
            if t.phase=='TARGET':highlight(t.hover)
        else:highlight(t.source,t.delta)
        focus=t.target if t.phase=='PLACE' else t.hover
        if focus:
            p=project(focus.position)
            if p is not None:
                ok=t.valid or t.phase!='PLACE'
                col=MINT if ok else RED
                if t.phase=='PLACE':
                    u=t.delta.to_3x3()@t.source.frame.col[0].xyz
                    j=project(focus.position+u*(t.b.s['w']*t.b.s['unit']*.08))
                    if j is not None and (j-p).length>1:
                        d=(j-p).normalized();z=p+d*(49*k)
                        line(p,z,GOLD,2);short=Vector((-d.y,d.x))*4*k
                        line(z,z-d*7*k+short,GOLD);line(z,z-d*7*k-short,GOLD)
                fold.disc(p,7*k,UI.DARK);fold.disc(p,5*k,col);fold.disc(p,2*k,UI.DARK)
                text=t.hover_text()
                if text:
                    width=max(65,sum(7 if ord(q)<128 else 13 for q in text)+20)*k
                    x=min(w-width-6,max(6,p.x+15*k))
                    y=min(r.height-64*k,max(87*k,p.y+(-42 if t.phase=='PLACE' else 13)*k))
                    UI.round_rect((.07,.087,.093,.95),x,y,width,26*k,5*k)
                    fold.label(x+width/2,y+13*k,text,k,col,12)
        gap=8*k
        width=min(630*k,w-2*gap);x=(w-width)*.5;y=20*k
        UI.round_rect((.075,.086,.098,.96),x,y,width,60*k,9*k)
        current=('SOURCE','TARGET','PLACE').index(t.phase)
        for i,txt in enumerate(('1   选 B','2   点 A 的面','3   拼接')):
            px=x+(10+108*i)*k
            if i==current:UI.round_rect((.14,.29,.29),px,y+32*k,101*k,22*k,5*k)
            fold.label(px+50*k,y+43*k,txt,k,MINT if i==current else UI.SUB,12)
        mode='垂直 · 侧边' if t.how=='EDGE' else '平行 · 纸面'
        detail=('旋转  ' if t.turn else '')+('%g°'%round(t.angle,2))
        fold.label(x+width-147*k,y+43*k,mode+'     '+detail,k,GOLD,13)
        tips={'SOURCE':'点击 B 靠近拼接边的位置    P 切换方式    Esc 取消',
              'TARGET':'点 A 的接触面    Alt 靠近轮廓选侧边    Tab 换边    退格返回',
              'PLACE':'移动定位    R 旋转    P 切换    Tab 换边    F 翻面    左键拼接    Esc 取消'}
        tip=tips[t.phase]
        if t.turn:tip='左右移动或输入角度    Ctrl 吸附 15°    Shift 微调    R 返回定位    左键拼接'
        fold.label(w*.5,y+15*k,t.message or tip,k,RED if t.message else UI.WHITE,12)
    except Exception:t.drawing_error()
    finally:gpu.state.blend_set(saved)

def closest_on_line(hit,eye,ray):
    s=hit.surface;a,b=[s.world@Vector(v) for v in s.mid[hit.index]]
    pair=geometry.intersect_line_line(a,b,eye,eye+ray)
    if not pair:return hit
    _,u=geometry.intersect_point_line(pair[0],a,b)
    return s.edge(hit.index,min(1.,max(0.,u)))

def might_hit(ob,eye,ray):
    inv=ob.matrix_world.inverted_safe()
    p=inv@eye;d=inv.to_3x3()@ray
    near=0;far=1.e20
    for x,v,a,b in zip(p,d,ob.bound_box[0],ob.bound_box[6]):
        if abs(v)<1.e-10:
            if not a<=x<=b:return False
        else:
            t1=(a-x)/v;t2=(b-x)/v
            near=max(near,min(t1,t2));far=min(far,max(t1,t2))
            if near>far:return False
    return True

def plane_step(view_matrix,region,hit,slide,step):
    """Invert the projected plane at the virtual pivot, not at the OS cursor."""
    mat=np.asarray(view_matrix,'d')@np.asarray(hit.frame,'d')
    q=mat@np.array((*slide,0.,1.))
    if q[3]<=1.e-9:return Vector((0.,0.))
    pixels=np.array([region.width,region.height])*.5
    aim=q[:2]/q[3]+np.asarray(step)/pixels
    jac=(mat[:2,:2]-aim[:,None]*mat[3,:2])*pixels[:,None]
    rhs=np.asarray(step)*q[3]
    # A rim slides on the chosen line even beyond either endpoint. At a
    # grazing angle keep only screen directions with useful resolution.
    if hit.side:
        inc=np.linalg.lstsq(jac,rhs,rcond=.015)[0]
    else:
        u=jac[:,0]
        if np.linalg.norm(u)<max(1.e-10,.015*np.linalg.norm(jac)):return Vector((0.,0.))
        inc=np.array([(u@rhs)/(u@u),0.])
    if q[3]+mat[3,:2]@inc<=1.e-9:return Vector((0.,0.))
    return Vector(inc)


class CARD_OT_join_tool(Operator):
    bl_idname='cardboard.join_tool'
    bl_label='拼接瓦楞纸板'
    bl_options={'UNDO','INTERNAL'}
    how:EnumProperty(items=J.MODES,default='EDGE',options={'SKIP_SAVE'})
    hide_lines:BoolProperty(default=True,options={'SKIP_SAVE'})

    def invoke(self,ctx,e):
        self.win=ctx.window;self.key=self.win.as_pointer();self.area=ctx.area
        if active(self.win):return {'CANCELLED'}
        self.reg=next(r for r in self.area.regions if r.type=='WINDOW')
        self.phase='SOURCE';self.closed=False;self.hidden=False;self.error=None
        self.hover=self.source=self.target=self.b=self.chosen=None
        self.angle=0.;self.turn=False;self.flip=False;self.valid=False
        self.message='';self.handles=[];self.outlines={};self.surfaces={}
        self.delta=None;self.xy=Vector((0.,0.));self.warp=None
        self.sample=None;self.camera=None;self.fixed=self.moving=self.pair=None
        try:
            obj=carrier(ctx)
            if not obj:raise ValueError('请先选中载体纸板 A')
            usable(obj)
            self.a=self.surface(obj)
            self.scene=ctx.scene.as_pointer()
            for func,stage in [(draw_world,'POST_VIEW'),(draw_hud,'POST_PIXEL')]:
                self.handles.append(bpy.types.SpaceView3D.draw_handler_add(func,(self,),'WINDOW',stage))
            TOOLS[self.key]=self
            ctx.window_manager.modal_handler_add(self);self.area.tag_redraw()
            return {'RUNNING_MODAL'}
        except Exception as exc:
            self.close();self.report({'WARNING'},str(exc));return {'CANCELLED'}
    def drawing_error(self):
        if not self.error:
            self.error=traceback.format_exc();print(self.error)
    def cursor(self,hidden):
        if hidden==self.hidden:return
        if hidden:self.win.cursor_modal_set('NONE')
        else:self.win.cursor_modal_restore()
        self.hidden=hidden
    def close(self):
        if self.closed:return
        self.closed=True;TOOLS.pop(self.key,None)
        for h in self.handles:bpy.types.SpaceView3D.draw_handler_remove(h,'WINDOW')
        self.outlines.clear();self.surfaces.clear()
        try:
            self.cursor(False);self.area.tag_redraw()
        except ReferenceError:pass
    def cancel(self,ctx):self.close()
    def finish(self,ctx,confirm=False):
        try:
            if confirm:
                if not self.valid: return {'RUNNING_MODAL'}
                for surf in (self.a,self.b):
                    if surf.ob not in list(ctx.visible_objects):raise ValueError('目标不在当前视图')
                    usable(surf.ob)
                J.connect(ctx,*self.pair,self.angle)
                S.select(ctx,self.b.ob)
                if self.hide_lines:
                    self.area.spaces.active.overlay.show_relationship_lines=False
            self.close()
            return {'FINISHED'} if confirm else {'CANCELLED'}
        except Exception:
            self.close();raise
    def outline(self,surf):
        if surf not in self.outlines:self.outlines[surf]=Outline(surf)
        return self.outlines[surf]
    def surface(self,ob):
        if ob not in self.surfaces:self.surfaces[ob]=J.Surface(ob)
        return self.surfaces[ob]
    def hover_text(self):
        if self.phase=='SOURCE':
            return 'B   ·   '+self.hover.surface.ob.name[:15]
        if self.phase=='TARGET':return 'A   ·   '+self.hover.name
        if self.turn:return self.number+'°' if self.number else '旋转  %g°'%round(self.angle,2)
        if not self.valid:return '无接触'
        return 'B '+self.source.name+'  →  A '+self.target.name
    def choose_source(self):
        hit=self.hover if self.phase=='SOURCE' else self.chosen
        if not hit:self.source=None;return
        surf=hit.surface
        self.moving=None
        if self.how=='EDGE':
            self.source=surf.edge(self.edge_idx)
        else:
            # Use the point picked by the user, even on a clipped or already
            # folded part. Attach its reverse so the clicked print stays visible.
            p=hit.p.copy()
            if not hit.side:
                x,y=J.point_mm(surf.s,p)[:2]
                p=J.coords(surf.s,(x,y),1)
            p[2]=(hit.side or 1)*(1 if self.flip else -1)
            self.source=C.face(surf,p)
    def preview(self):
        if self.phase!='PLACE':return
        if self.moving is None:self.moving=C.Patch(self.source)
        self.delta=C.preview(self.fixed,self.moving,self.slide,self.angle)
        self.pair=C.overlap(self.fixed,self.moving,self.slide,self.angle)
        self.valid=self.pair is not None
        if self.valid:
            self.target=self.pair[0];self.message=''
        else:
            # Keep the ghost mobile in empty space, including inside cutouts.
            a=self.fixed.hit
            m=a.frame.copy();m.translation=self.pivot()
            self.target=J.Contact(a.surface,a.p,m,a.index,a.triangle)
            self.message='两板已分离    移动或按 R 旋转，让两板重新接触'
    def pivot(self):
        return self.fixed.hit.frame@Vector((*self.slide,0.))
    def ray(self):
        rv=self.area.spaces.active.region_3d
        depth=max(1.,rv.view_distance*3.+(rv.view_location-self.a.world.translation).length)
        return (view.region_2d_to_origin_3d(self.reg,rv,self.xy,clamp=depth),
                view.region_2d_to_vector_3d(self.reg,rv,self.xy))
    def aim(self,ctx,alt):
        eye,ray=self.ray();self.message=''
        if self.phase=='SOURCE':
            best=None;distance=1.e30
            for ob in ctx.visible_objects:
                if ob==self.a.ob or not S.is_board(ob) or ob.hide_select or not might_hit(ob,eye,ray):continue
                try:
                    J.validate(self.a.ob,ob)
                    if ob not in self.surfaces:usable(ob)
                    hit=self.surface(ob).cast(eye,ray)
                except ValueError as ex:
                    self.message=str(ex);continue
                if hit:
                    z=(hit.position-eye).dot(ray)
                    if z<distance:distance=z;best=hit
            self.hover=best
            if best:
                self.message=''
                self.edge_idx=best.index if best.index is not None else best.surface.nearest(J.point_mm(best.surface.s,best.p))
            self.choose_source()
        elif self.phase=='TARGET':
            self.hover=self.a.cast(eye,ray)
            if alt and self.hover and self.hover.side:
                idx=self.a.nearest(J.point_mm(self.a.s,self.hover.p))
                self.hover=closest_on_line(self.a.edge(idx),eye,ray)
    def toggle_turn(self):
        if not self.turn:
            self.turn=True;self.number='';self.raw=self.angle
        else:
            self.turn=False
            p=edges.projection(self.reg,self.area.spaces.active.region_3d,self.pivot())
            if p and self.in_view(p) and (p-self.xy).length>2:self.recenter(p)
    def in_view(self,xy,margin=0):
        r=self.reg
        return (margin<=xy.x<r.width-margin and margin<=xy.y<r.height-margin and not any(
            a.type!='WINDOW' and a.width>2 and a.height>2 and
            a.x-margin<=xy.x+r.x<a.x+a.width+margin and
            a.y-margin<=xy.y+r.y<a.y+a.height+margin for a in self.area.regions))
    def recenter(self,p):
        # Never feed synthetic cursor movement back into the model.
        self.warp=self.xy.copy()
        self.sample=Vector((round(p.x),round(p.y)))
        self.win.cursor_warp(self.reg.x+int(self.sample.x),self.reg.y+int(self.sample.y))
    def move_preview(self,xy,e):
        view_matrix=self.area.spaces.active.region_3d.perspective_matrix
        if self.sample is None or self.camera!=view_matrix:
            # Re-entering the region or changing the view rebases the mouse.
            self.sample=xy;self.warp=None;self.camera=view_matrix.copy()
            return
        if self.warp is not None:
            # Some drivers queue one more old-position event before a warp.
            if (xy-self.warp).length_squared<(xy-self.sample).length_squared:return
            self.warp=None
        step=xy-self.sample;self.sample=xy
        if step.length_squared==0:return
        if self.turn:
            if not self.number:
                self.raw+=step.x*(.05 if e.shift else .5)
                self.angle=round(self.raw/15.)*15. if e.ctrl else round(self.raw,2)
                self.preview()
        else:
            self.slide+=plane_step(view_matrix,self.reg,self.fixed.hit,self.slide,step)
            self.preview()
        if not self.in_view(xy,12):
            centre=Vector((self.reg.width*.5,self.reg.height*.5))
            if self.in_view(centre,24):self.recenter(centre)
    def modal(self,ctx,e):
        if self.closed:return {'CANCELLED'}
        try:return self.process(ctx,e)
        except Exception as exc:
            traceback.print_exc();self.close();self.report({'WARNING'},str(exc));return {'CANCELLED'}
    def process(self,ctx,e):
        key=e.type;press=e.value=='PRESS'
        run={'RUNNING_MODAL'};skip={'PASS_THROUGH'}
        if self.error:raise RuntimeError('拼接预览绘制失败')
        if ctx.mode!='OBJECT' or self.area.type!='VIEW_3D' or ctx.scene.as_pointer()!=self.scene:
            return self.finish(ctx)
        if key.startswith('TIMER'):return skip
        if key in ('WINDOW_DEACTIVATE','WINDOW_CLOSE') or (key=='F4' and e.alt):
            self.close();return {'CANCELLED','PASS_THROUGH'}
        if press and (key in ('ESC','RIGHTMOUSE') or (key=='Z' and e.ctrl)):return self.finish(ctx)
        if key in ('MIDDLEMOUSE','WHEELUPMOUSE','WHEELDOWNMOUSE','TRACKPADPAN','TRACKPADZOOM',
                   'NDOF_MOTION') or (not self.turn and key.startswith('NUMPAD_') and key!='NUMPAD_ENTER'):
            self.sample=None;self.warp=None
            return skip
        if key=='INBETWEEN_MOUSEMOVE':return run
        r=self.reg;xy=Vector((e.mouse_x-r.x,e.mouse_y-r.y))
        inside=self.in_view(xy)
        self.cursor(inside and self.phase=='PLACE')
        if not inside and key in ('LEFTMOUSE','MOUSEMOVE'):
            self.sample=None;self.warp=None
            if key=='LEFTMOUSE' and press:
                self.close();return {'CANCELLED','PASS_THROUGH'}
            return skip
        self.area.tag_redraw()
        if key=='MOUSEMOVE':
            self.xy=xy
            if self.phase=='PLACE':self.move_preview(xy,e)
            else:self.aim(ctx,e.alt)
            return run
        if key in ('LEFT_ALT','RIGHT_ALT') and self.phase=='TARGET':
            self.aim(ctx,press);return run
        if not press:return run
        if self.turn and key in (*DIGITS,'MINUS','PERIOD','NUMPAD_MINUS','NUMPAD_PERIOD','BACK_SPACE'):
            if key=='BACK_SPACE':self.number=self.number[:-1]
            elif key in ('MINUS','NUMPAD_MINUS'):
                self.number=self.number[1:] if self.number.startswith('-') else '-'+self.number
            elif len(self.number)<8:
                if key in DIGITS:self.number+=DIGITS[key]
                elif '.' not in self.number:self.number+='.'
            try:self.angle=float(self.number)
            except ValueError:self.angle=self.raw
            self.preview();return run
        if key=='BACK_SPACE':
            self.cursor(False);self.turn=False;self.message='';self.warp=None
            self.fixed=self.moving=self.pair=self.sample=None;self.xy=xy
            if self.phase=='PLACE':
                self.phase='TARGET';self.target=None;self.delta=None;self.valid=False
            elif self.phase=='TARGET':
                self.phase='SOURCE';self.source=self.b=self.chosen=None;self.flip=False;self.angle=0.
            self.aim(ctx,e.alt);return run
        if key=='P':
            self.how='EDGE' if self.how=='FACE' else 'FACE'
            self.choose_source();self.preview();return run
        if self.phase!='SOURCE' and key in ('TAB','F'):
            if self.how=='FACE':self.flip=not self.flip
            elif key=='F':self.angle=(self.angle+180.)%360.;self.turn=False
            else:
                order=self.b.order
                self.edge_idx=order[(order.index(self.edge_idx)+(-1 if e.shift else 1))%len(order)]
            self.choose_source();self.preview();return run
        if key=='R' and self.phase=='PLACE' and not e.is_repeat:
            self.toggle_turn();return run
        if key in ('RET','NUMPAD_ENTER') and self.phase=='PLACE':
            if self.turn:self.toggle_turn();return run
            return self.finish(ctx,True)
        if key!='LEFTMOUSE':return run
        self.xy=xy
        if self.phase=='PLACE':
            # Commit the last visible pose, never the hidden cursor location.
            return self.finish(ctx,True)
        self.aim(ctx,e.alt)
        if not self.hover:
            self.message=self.message or ('请选择另一张纸板 B' if self.phase=='SOURCE' else '请点载体 A 的纸面或侧边')
            return run
        if self.phase=='SOURCE':
            self.chosen=self.hover;self.b=self.chosen.surface
            self.group=[self.b]
            for child in self.b.ob.children_recursive:
                if S.is_board(child) and child.visible_get():
                    try:self.group.append(self.surface(child))
                    except ValueError:pass
            self.phase='TARGET';self.hover=None
        else:
            self.fixed=C.Patch(self.hover);self.slide=Vector((0.,0.))
            self.phase='PLACE';self.choose_source()
            self.sample=xy;self.camera=self.area.spaces.active.region_3d.perspective_matrix.copy()
            self.cursor(True);self.preview()
        return run

classes=(CARD_OT_join,CARD_OT_unjoin,CARD_OT_join_tool)
