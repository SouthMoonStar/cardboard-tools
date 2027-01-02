# SPDX-License-Identifier: GPL-3.0-or-later
import bpy,traceback,copy
import shapely as sh
from bpy.types import Operator
from bpy.props import StringProperty,EnumProperty
from bpy_extras.io_utils import ImportHelper
from mathutils import Matrix
from . import sheet as S, edges, drawing as D, painter as UI, transform as T, strokeedit as E

windows={}
DIGITS={key:str(i) for i,key in enumerate(('ZERO','ONE','TWO','THREE','FOUR','FIVE','SIX','SEVEN','EIGHT','NINE'))}
DIGITS.update({'NUMPAD_'+str(i):str(i) for i in range(10)})
DIGITS.update(NUMPAD_PERIOD='.',PERIOD='.',COMMA='.')

def close_window(win_id):
    # Defer until Blender has returned from this window's modal handler.
    def later():
        ctx=bpy.context
        for win in ctx.window_manager.windows:
            if win.as_pointer()==win_id and len(ctx.window_manager.windows)>1:
                with ctx.temp_override(window=win):bpy.ops.wm.window_close()
                break
    bpy.app.timers.register(later,first_interval=.05)

def stop_all():
    for p in list(windows.values()):
        p.end();close_window(p.win_id)
    windows.clear()

class Drawing(D.Pattern):
    def __init__(self,ctx,ob,spec):
        super().__init__(spec)
        self.source=ob;self.additive=ob is None
        self.check_id=ob.get('cb_sheet_fingerprint') if ob else None
        self.check_spec=ob.get(S.KEY) if ob else None
        self.parent=ctx.window;self.parent_area=ctx.area
        self.scene_id=ctx.scene.as_pointer()
        self.pointer=(0,0);self.hover='';self.tool='BRUSH'
        self.moving=None;self.zoom=1.;self.pan=(0,0);self.slider=None
        self.paint_error='';self.closed=False;self.handle=None;self.cursor=None
        self.edit=None;self.number='';self.committed=False
        self.before_change=None;self.submenu=None
    def setcursor(self,cursor):
        if self.cursor==cursor:return
        if self.cursor:self.win.cursor_modal_restore()
        if cursor:self.win.cursor_modal_set(cursor)
        self.cursor=cursor
    def end(self):
        if self.closed:return
        from . import stockpicker
        picker=stockpicker.pickers.get(self.win_id)
        if picker:picker.close()
        self.closed=True;windows.pop(self.win_id,None)
        if self.handle:
            bpy.types.SpaceImageEditor.draw_handler_remove(self.handle,'WINDOW');self.handle=None
        try:self.setcursor(None)
        except ReferenceError:pass
        self.pixels.clear();self.texture=None;self.preview=None;self.distance_cache=None;self.menu=None
        self.release_unused(closing=True)
        self.pic=None;self.history.clear();self.future.clear()
    def finish_move(self):
        self.moving=None;self.slider=None
        if self.before_change is not None:
            old=self.before_change;self.before_change=None
            if old[2]!=self.layer:self.remember(old)
    def value(self,key,v):
        _,lo,hi,suffix,step=UI.FIELDS[key]
        value=max(lo,min(hi,round(v,2 if suffix=='%' else 1)))
        if key=='imgscale' and self.layer:
            self.place(T.scale(self.layer['quad'],value/self.imgscale))
        else:setattr(self,key,value)
        if key=='grow':self.calculate()
        if key in UI.IMAGE_FIELDS:self.image_update()
    def enter(self,apply=True):
        if self.edit and self.number and apply:
            try:
                if self.edit in E.FIELDS:E.apply_number(self,self.edit,float(self.number))
                else:
                    if self.edit in UI.IMAGE_FIELDS:self.before_change=self.snapshot()
                    self.value(self.edit,float(self.number)*(.01 if UI.FIELDS[self.edit][3]=='%' else 1.))
                    self.finish_move()
            except ValueError as exc:self.note=str(exc)
        self.edit=None;self.number=''
        if self.note.startswith('在右侧输入数值'):self.note=''
    def command(self,key):
        if key in E.TOOLS or key in E.FIELDS or key=='deselect':
            E.command(self,key)
        elif key in ('undo','redo','clear'):
            self.finish_move();self.history_action(key)
        elif key in D.SIDES:
            self.finish_move()
            self.flip(key)
        elif key in ('GROUP','SEPARATE'):
            self.separate=key=='SEPARATE'
        elif key=='fit':self.zoom=1.;self.pan=(0,0);self.note='已适应窗口'
        elif key in D.BRUSHES or key in ('MOVE','SELECT'):
            if key!='MOVE' or self.layer:self.tool=key;self.reshape=None
        elif key=='stock':
            self.finish_move();self.setcursor(None)
            bpy.ops.cardboard.stock('INVOKE_DEFAULT',True,window_key=str(self.win_id))
        elif key=='load':
            self.reshape=None;self.setcursor(None)
            bpy.ops.cardboard.picture('INVOKE_DEFAULT',window_key=str(self.win_id))
        elif key=='remove' and self.pic:
            self.remember();self.remove_img();self.note='已取消图片预览，可撤销'
        elif key=='outline':self.outline=not self.outline
        elif key in ('mode','tools'):
            UI.open_menu(self,key)
        elif key in D.MODES and self.layer and self.mode!=key:
            self.remember();self.mode=key;self.image_update()
        elif key in T.MODES and self.layer:
            self.tool='MOVE';self.transform=key;self.reshape=None
        elif key=='reset' and self.layer:
            self.remember();self.place(T.fit(self.center,self.imgsize))
            self.transform='SCALE';self.tool='MOVE';self.reshape=None
        elif key.startswith('edit_'):
            self.edit=key[5:];self.number=''
            self.note='在右侧输入数值，按回车确认，Esc 取消'
        elif key=='print' and self.layer:
            bpy.ops.cardboard.apply_picture('EXEC_DEFAULT',True,window_key=str(self.win_id))
        elif key in ('INNER','OUTER'):self.edge=key;self.calculate()
        elif key=='keep':self.keep=not self.keep
        elif key in D.RESULTS:self.result=key

    def target(self,ctx):
        from .actions import start_point
        ob=self.source
        if self.scene_id!=ctx.scene.as_pointer():raise ValueError('场景已切换，请重新打开绘画裁切窗口')
        if ob is not None:
            S.check(ob)
            if ob.get('cb_sheet_fingerprint')!=self.check_id or ob.get(S.KEY)!=self.check_spec:
                raise ValueError('原纸板已修改，请重新打开绘画裁切')
            if ob.name not in ctx.view_layer.objects:raise ValueError('原纸板已不在当前视图')
            mat=ob.matrix_world.copy()
        else:mat=Matrix.Translation(start_point(ctx,self.s))
        return ob,mat
    def apply_picture(self,ctx):
        if not self.layer:raise ValueError('请先导入图片')
        ob,mat=self.target(ctx)
        if self.base.intersection(sh.Polygon(self.layer['quad'])).area<.000001:
            raise ValueError('图片在纸板外，请移回纸面再应用')
        s=copy.deepcopy(self.s)
        image,layer=D.printed(self.pic,self.layer,self.pixels[self.pic.name],
                              self.distance_field() if self.feather else None)
        layer['side']=self.side
        s['images'].append(layer)
        try:
            if ob:S.print_face(ob,s)
            else:ob=S.create(ctx,s,mat)
        except Exception:
            if image!=self.pic and not image.users:bpy.data.images.remove(image)
            raise
        self.source=ob;self.check_id=ob.get('cb_sheet_fingerprint')
        self.check_spec=ob.get(S.KEY);self.s=s
        self.image_saved()
        self.show_print(ctx,ob)

    def show_print(self,ctx,ob):
        self.note='图片已应用到「%s」%s，原有显示模式已保留'%(ob.name,D.SIDES[self.side])
        ob.update_tag(refresh={'DATA'})
        for win in ctx.window_manager.windows:
            for area in win.screen.areas:
                if area.type=='VIEW_3D':area.tag_redraw()

    def commit(self,ctx):
        if not self.ready():raise ValueError('请先应用或取消图片，再绘制有效的裁切轮廓')
        ob,mat=self.target(ctx)
        s=copy.deepcopy(self.s);prints=[]
        try:
            for side,ink in self.print_inks():
                strokes=self.strokes if side==self.side else self.pages[side]['strokes']
                image,layer=D.make_ink(s,ink,strokes);prints.append(image)
                layer['side']=side;s['images'].append(layer)
            mask=S.face_space(self.mask,self.side)
            result=S.cut(ctx,ob,s,mat,mask,self.result,len(prints),self.additive,
                         separate=self.separate and self.part_count()>1,back=self.side=='BACK')
            self.committed=True
            return result
        except Exception:
            for image in prints:
                if not image.users:bpy.data.images.remove(image)
            raise

class CARD_OT_apply_picture(Operator):
    bl_idname='cardboard.apply_picture'
    bl_label='应用纸板图片'
    bl_options={'INTERNAL','UNDO'}
    window_key:StringProperty(options={'HIDDEN'})
    def execute(self,ctx):
        p=windows.get(int(self.window_key))
        if not p:return {'CANCELLED'}
        try:
            p.apply_picture(ctx);return {'FINISHED'}
        except Exception as exc:
            p.note=str(exc);self.report({'WARNING'},str(exc));return {'CANCELLED'}

class CARD_OT_picture(Operator,ImportHelper):
    bl_idname='cardboard.picture'
    bl_label='导入印刷图片'
    bl_options={'INTERNAL'}
    window_key:StringProperty(options={'HIDDEN'})
    filter_glob:StringProperty(default='*.png;*.jpg;*.jpeg;*.bmp;*.tga;*.tif;*.tiff;*.webp;*.exr;*.hdr;*.psd',options={'HIDDEN'})
    def execute(self,ctx):
        p=windows.get(int(self.window_key))
        if not p:return {'CANCELLED'}
        try:
            p.import_img(self.filepath);p.area.tag_redraw()
            return {'FINISHED'}
        except Exception as exc:
            p.note=str(exc);self.report({'WARNING'},str(exc));return {'CANCELLED'}

class CARD_OT_commit(Operator):
    bl_idname='cardboard.commit'
    bl_label='纸板绘画裁切'
    bl_options={'INTERNAL','UNDO'}
    window_key:StringProperty(options={'HIDDEN'})
    def execute(self,ctx):
        p=windows.get(int(self.window_key))
        if not p:return {'CANCELLED'}
        try:
            p.commit(ctx);return {'FINISHED'}
        except Exception as exc:
            p.note=str(exc);self.report({'WARNING'},str(exc));return {'CANCELLED'}

class CARD_OT_draw(Operator):
    bl_idname='cardboard.paint_window'
    bl_label='纸板画布'
    # BLOCKING holds the OS mouse capture until this operator exits, including
    # when idle. Only consume actual canvas events so the native frame works.
    bl_options={'INTERNAL'}
    def invoke(self,ctx,event):
        p=windows.get(ctx.window.as_pointer())
        if not p:return {'CANCELLED'}
        self.p=p;p.area=ctx.area;p.area_id=p.area.as_pointer()
        p.reg=next(r for r in p.area.regions if r.type=='WINDOW')
        p.handle=bpy.types.SpaceImageEditor.draw_handler_add(UI.paint,(p,),'WINDOW','POST_PIXEL')
        ctx.window_manager.modal_handler_add(self);p.area.tag_redraw()
        return {'RUNNING_MODAL'}
    def cancel(self,ctx):
        if hasattr(self,'p'):self.p.end()
    def finish(self,ctx,apply):
        p=self.p
        if apply:
            if not p.ready():
                p.note='请先应用图片或取消图片预览' if p.layer else '请先在纸板上绘制有效轮廓'
                return {'RUNNING_MODAL'}
            result=bpy.ops.cardboard.commit('EXEC_DEFAULT',True,window_key=str(p.win_id))
            if 'FINISHED' not in result:return {'RUNNING_MODAL'}
            p.area.tag_redraw()
        p.end();close_window(p.win_id)
        return {'FINISHED'} if apply else {'CANCELLED'}
    def modal(self,ctx,event):
        if self.p.closed:return {'CANCELLED'}
        try:return self.handle(ctx,event)
        except Exception as exc:
            traceback.print_exc()
            self.p.note=str(exc)
            if isinstance(exc,ReferenceError):return self.finish(ctx,False)
            return {'RUNNING_MODAL'}
    def handle(self,ctx,e):
        p=self.p
        if p.closed:return {'CANCELLED'}
        key=e.type;press=e.value=='PRESS'
        if key.startswith('TIMER'):return {'PASS_THROUGH'}
        if key in {'WINDEACTIVATE','WINDOW_DEACTIVATE'}:
            E.finish(p,cancel=True)
            p.setcursor(None);p.finish_move();p.abort_stroke();p.hover=''
            UI.close_menu(p)
            p.area.tag_redraw()
            return {'PASS_THROUGH'}
        if e.alt and key in {'F4','SPACE','TAB'}:return {'PASS_THROUGH'}
        # Let Blender handle system shortcuts including Ctrl+Space outside drawing.
        if key in {'WINDOW_ACTIVATE','WINDOW_CLOSE','WINDOW_RESIZE'}:return {'PASS_THROUGH'}
        if key=='INBETWEEN_MOUSEMOVE':return {'RUNNING_MODAL'}
        if key in ('MOUSEMOVE','LEFTMOUSE') and ctx.window.as_pointer()!=p.win_id:return {'PASS_THROUGH'}
        p.area.tag_redraw()
        UI.rects(p,p.reg)
        x=e.mouse_x-p.reg.x;y=e.mouse_y-p.reg.y
        if not (0<=x<p.width and 0<=y<p.height) and key in {'LEFTMOUSE','MIDDLEMOUSE','MOUSEMOVE'} and not (p.current or p.slider or p.moving or p.gesture):
            p.setcursor(None);p.hover='';return {'PASS_THROUGH'}
        p.pointer=(x,y);p.hover=UI.find(p,x,y)
        hit=p.hover;mm=p.mm(x,y)
        if p.menu:
            if press and key in ('ESC','RIGHTMOUSE'):
                if p.submenu and key=='ESC':p.submenu=None
                else:UI.close_menu(p)
                p.setcursor(None)
            elif press and key=='LEFTMOUSE':
                choice=UI.menu_at(p,x,y)
                if choice in ('mode','stroke_menu'):
                    UI.hover_menu(p,x,y)
                    return {'RUNNING_MODAL'}
                UI.close_menu(p);p.setcursor(None);p.note=''
                if choice=='apply':return self.finish(ctx,True)
                if choice=='close':return self.finish(ctx,False)
                if choice:p.command(choice)
            elif key=='MOUSEMOVE':
                p.setcursor('HAND_POINT' if UI.hover_menu(p,x,y) else 'DEFAULT')
            return {'RUNNING_MODAL'}
        if p.gesture:
            if key=='MOUSEMOVE' or key in ('LEFT_SHIFT','RIGHT_SHIFT'):
                E.drag(p,mm,e.shift if key=='MOUSEMOVE' else press)
            elif key=='LEFTMOUSE' and e.value=='RELEASE':
                E.drag(p,mm,e.shift);E.finish(p)
            elif press and key in ('ESC','RIGHTMOUSE'):
                E.finish(p,cancel=True)
            return {'RUNNING_MODAL'}
        if key in {'LEFT_SHIFT','RIGHT_SHIFT'} and p.moving and p.moving[0]!='pan':
            index,down,quad=p.moving
            p.place(T.drag(quad,index,down,mm,p.transform,press))
            return {'RUNNING_MODAL'}
        if key in {'LEFT_SHIFT','RIGHT_SHIFT'} and p.current and p.tool!='BRUSH':
            p.drag_stroke(p.tip,press);return {'RUNNING_MODAL'}
        if p.edit and press:
            if key in ('LEFTMOUSE','RIGHTMOUSE'):
                numeric=p.edit in E.FIELDS
                p.enter()
                if numeric:return {'RUNNING_MODAL'}
            else:
                if key in ('RET','NUMPAD_ENTER','ESC'):p.enter(key!='ESC')
                elif key=='BACK_SPACE':p.number=p.number[:-1]
                elif len(p.number)<7:
                    char=(e.unicode or DIGITS.get(key,'')).replace(',','.')
                    if char.isdecimal() or (char=='.' and '.' not in p.number):p.number+=char
                return {'RUNNING_MODAL'}
        if press and key=='RIGHTMOUSE':
            p.finish_move();p.abort_stroke()
            UI.open_menu(p,'image' if p.layer else 'paint')
            return {'RUNNING_MODAL'}
        if press and key=='ESC':
            if p.current:p.abort_stroke();return {'RUNNING_MODAL'}
            if p.slider or p.moving:
                old=p.before_change;p.before_change=None;p.finish_move()
                if old:p.restore(old)
                return {'RUNNING_MODAL'}
            if p.selection:p.command('deselect');return {'RUNNING_MODAL'}
            if p.layer:p.command('remove');return {'RUNNING_MODAL'}
            return self.finish(ctx,False)
        if press and key in ('RET','NUMPAD_ENTER'):
            p.finish_move()
            if p.current:p.stroke_end()
            if p.layer:p.command('print');return {'RUNNING_MODAL'}
            return self.finish(ctx,True)
        if press and (key=='BACK_SPACE' or (key in ('Z','Y') and e.ctrl)):
            p.command('redo' if key=='Y' or (key=='Z' and e.shift) else 'undo')
            return {'RUNNING_MODAL'}
        if press and key in ('LEFT_BRACKET','RIGHT_BRACKET'):
            p.value('brush',p.brush+(.5 if key=='RIGHT_BRACKET' else -.5));return {'RUNNING_MODAL'}
        if key=='MOUSEMOVE':
            if p.slider:
                name=p.slider;bx,by,bw,bh=p.boxes[name];_,lo,hi,_,_=UI.FIELDS[name]
                p.value(name,lo+(hi-lo)*(x-bx)/bw)
            elif p.moving:
                index,down,start=p.moving
                if index=='pan':p.pan=(start[0]+x-down[0],start[1]+y-down[1])
                else:p.place(T.drag(start,index,down,mm,p.transform,e.shift))
            elif p.current:
                p.drag_stroke(mm,e.shift)
            elif hit=='canvas':
                if p.tool in D.BRUSHES:p.setcursor('PAINT_CROSS')
                elif p.tool=='SELECT':
                    p.setcursor('SCROLL_XY' if E.handle_at(p) is not None or E.hit(p,mm) is not None else 'DEFAULT')
                elif p.layer:
                    i=T.locate(p,x,y)
                    if i is None:p.setcursor(None)
                    elif i==T.ROTATE:p.setcursor('CROSSHAIR')
                    elif i in (5,7):p.setcursor('MOVE_X')
                    elif i in (4,6):p.setcursor('MOVE_Y')
                    else:p.setcursor('SCROLL_XY')
            elif hit:p.setcursor('HAND_POINT')
            else:p.setcursor(None)
        elif key in ('WHEELUPMOUSE','WHEELDOWNMOUSE'):
            direction=1 if key=='WHEELUPMOUSE' else -1
            if p.current or p.moving or p.slider:return {'RUNNING_MODAL'}
            if hit in UI.FIELDS and (hit!='grow' or p.edge=='OUTER'):
                if hit in UI.IMAGE_FIELDS:p.before_change=p.snapshot()
                p.value(hit,getattr(p,hit)+direction*UI.FIELDS[hit][4])
                p.finish_move()
            elif hit=='canvas':
                p.zoom=max(.2,min(25.,p.zoom*1.15**direction));UI.rects(p,p.reg)
                nx,ny=p.at(mm);p.pan=(p.pan[0]+x-nx,p.pan[1]+y-ny)
        elif key=='MIDDLEMOUSE':
            if not p.current and not p.slider and (not p.moving or p.moving[0]=='pan'):
                p.moving=('pan',(x,y),p.pan) if press and hit=='canvas' else None
        elif key=='LEFTMOUSE' and press:
            p.note=''
            if hit=='apply':return self.finish(ctx,True)
            if hit=='close':return self.finish(ctx,False)
            if hit=='canvas':
                if p.tool=='SELECT':E.begin(p,mm,e.ctrl)
                elif p.tool=='MOVE' and p.layer:
                    i=T.locate(p,x,y)
                    if i is not None:
                        p.before_change=p.snapshot()
                        p.moving=(i,mm,p.layer['quad'])
                    else:p.note='拖动框内移动图片，拖动控制点变换，右键选择工具'
                else:p.begin_stroke(mm)
            elif hit in UI.FIELDS:
                if hit=='grow' and p.edge!='OUTER':return {'RUNNING_MODAL'}
                bx,by,bw,bh=p.boxes[hit]
                if y>by+bh*.51:
                    p.edit=hit;p.number=''
                else:
                    if hit in UI.IMAGE_FIELDS:p.before_change=p.snapshot()
                    p.slider=hit;_,lo,hi,_,_=UI.FIELDS[hit]
                    p.value(hit,lo+(hi-lo)*(x-bx)/bw)
            else:p.command(hit)
        elif key=='LEFTMOUSE' and e.value=='RELEASE':
            if p.moving and p.moving[0]!='pan':
                index,down,quad=p.moving
                p.place(T.drag(quad,index,down,mm,p.transform,e.shift))
            p.finish_move()
            if p.current:
                p.drag_stroke(mm,e.shift,final=True)
                p.stroke_end()
        return {'RUNNING_MODAL'}

class CARD_OT_canvas(S.BoardSettings,Operator):
    bl_idname='cardboard.canvas'
    bl_label='绘画裁切'
    bl_description='选择新建纸板或打开选中的瓦楞纸板，在独立窗口绘制并裁切'
    source:EnumProperty(name='纸板来源',items=[
        ('NEW','新建瓦楞纸板','在应用图片或确定裁切时添加新纸板'),
        ('SELECTED','打开选中的瓦楞纸板','平铺并编辑当前选中的纸板')],options={'SKIP_SAVE'})

    @staticmethod
    def selected(ctx):
        ob=ctx.active_object
        if S.is_board(ob) and ob.select_get():return ob
        boards=[o for o in ctx.selected_objects if S.is_board(o)]
        return boards[0] if len(boards)==1 else None
    def draw(self,ctx):
        ob=self.selected(ctx)
        layout=self.layout
        layout.prop_enum(self,'source','NEW',icon='FILE_NEW')
        row=layout.row()
        row.enabled=ob is not None
        row.prop_enum(self,'source','SELECTED',icon='PACKAGE')
        if not ob:layout.label(text='未选中纸板，当前可新建。',icon='INFO')
        if self.source=='NEW':
            self.dimensions_ui(layout.column())
        elif ob:
            layout.label(text=ob.name,icon='MESH_DATA')
            layout.label(text='%.2f × %.2f × %.2f mm'%tuple(d/S.read(ob)['unit'] for d in ob.dimensions))
    @classmethod
    def poll(cls,ctx):return ctx.area and ctx.area.type=='VIEW_3D' and ctx.mode=='OBJECT'
    def invoke(self,ctx,event):
        if windows:
            self.report({'INFO'},'已有绘画裁切窗口，请先完成或关闭该窗口')
            return {'CANCELLED'}
        self.source='SELECTED' if self.selected(ctx) else 'NEW'
        return ctx.window_manager.invoke_props_dialog(self,width=355,confirm_text='进入画布')
    def execute(self,ctx):
        if windows:return {'CANCELLED'}
        ob=self.selected(ctx) if self.source=='SELECTED' else None
        if self.source=='SELECTED' and not ob:
            self.report({'WARNING'},'请选择一张由本插件生成的纸板')
            return {'CANCELLED'}
        from . import fold
        fold.stop(ctx.window)
        if edges.active(ctx.window):edges.watchers[ctx.window.as_pointer()].finish()
        try:
            p=Drawing(ctx,ob,S.check(ob) if ob else self.new_sheet(ctx.scene))
            prior={w.as_pointer() for w in ctx.window_manager.windows}
            bpy.ops.screen.area_dupli('INVOKE_DEFAULT')
            win=next((w for w in ctx.window_manager.windows if w.as_pointer() not in prior),None)
            if not win:raise RuntimeError('未能创建绘画窗口')
            area=next(a for a in win.screen.areas if a.type=='VIEW_3D')
            p.win=win;p.win_id=win.as_pointer()
            windows[p.win_id]=p
            area.type='IMAGE_EDITOR'
            space=area.spaces.active
            for name in ('show_region_toolbar','show_region_ui','show_region_header','show_region_tool_header','show_gizmo','show_region_asset_shelf'):
                if hasattr(space,name) and not space.is_property_readonly(name):setattr(space,name,False)
            reg=next(r for r in area.regions if r.type=='WINDOW')
            with ctx.temp_override(window=win,area=area,region=reg):
                status=bpy.ops.cardboard.paint_window('INVOKE_DEFAULT')
                if 'RUNNING_MODAL' not in status:raise RuntimeError('画布启动失败')
            def monitor():
                if p.closed:return None
                if not any(w.as_pointer()==p.win_id for w in bpy.context.window_manager.windows):
                    p.end();return None
                if any(r.type=='TOOL_HEADER' and r.height>2 for r in area.regions):
                    with bpy.context.temp_override(window=win,area=area,region=p.reg):
                        space.show_region_tool_header=False
                        area.tag_redraw()
                return .4
            bpy.app.timers.register(monitor,first_interval=.09)
            return {'FINISHED'}
        except Exception as exc:
            traceback.print_exc()
            if windows:stop_all()
            self.report({'ERROR'},str(exc));return {'CANCELLED'}

classes=(CARD_OT_picture,CARD_OT_apply_picture,CARD_OT_commit,CARD_OT_draw,CARD_OT_canvas)
