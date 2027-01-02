# SPDX-License-Identifier: GPL-3.0-or-later
"""Material preview shared by the 3D toolbar and the cutting canvas."""
import bpy
import blf
import gpu
import numpy as np
from bpy.props import EnumProperty, StringProperty
from gpu_extras.batch import batch_for_shader
from . import paperlib as P, sheet as S, painter as UI, preview

pickers={}

def stop_all():
    for picker in list(pickers.values()):picker.close()

def selected(ctx):
    return [ob for ob in ctx.selected_objects if S.is_board(ob)]

def candidates(ctx):
    return {ob.as_pointer():ob for ob in ctx.visible_objects
            if S.is_board(ob) and ob.mode=='OBJECT' and not ob.library and not ob.hide_select}

def draw_image(tex,box):
    x,y,w,h=box
    shader=gpu.shader.from_builtin('IMAGE')
    dy=.5*h/w
    batch=batch_for_shader(shader,'TRI_FAN',{
        'pos':[(x,y),(x+w,y),(x+w,y+h),(x,y+h)],
        'texCoord':[(0,.5-dy),(1,.5-dy),(1,.5+dy),(0,.5+dy)]})
    shader.bind();shader.uniform_sampler('image',tex);batch.draw(shader)

def layout(p):
    w,h=p.region.width,p.region.height
    left=bottom=0;right=w;top=h
    for r in p.area.regions:
        if r.width<=2 or r.height<=2:continue
        if r.type=='TOOLS':left=max(left,r.x+r.width-p.region.x)
        if r.type=='UI':right=min(right,r.x-p.region.x)
        if r.type in {'HEADER','TOOL_HEADER','ASSET_SHELF','ASSET_SHELF_HEADER'}:
            if r.y-p.region.y>h/2:top=min(top,r.y-p.region.y)
            else:bottom=max(bottom,r.y+r.height-p.region.y)
    k=min(max(1.,bpy.context.preferences.system.ui_scale*.8),(right-left-44)/908,(top-bottom-42)/534)
    k=max(.18,k)
    x=(left+right-908*k)/2;y=(bottom+top-534*k)/2
    p.bounds=(x,y,908*k,534*k)
    p.k=k
    p.boxes={P.DEFAULT:(x+24*k,y+24*k,155*k,37*k),
             'cancel':(x+636*k,y+24*k,103*k,37*k),
             'apply':(x+751*k,y+24*k,133*k,37*k)}
    if p.choices:
        p.boxes['scope']=(x+366*k,y+480*k,231*k,37*k)
        if p.listing:
            for i in range(min(9,len(p.choices)-p.scroll)):
                p.boxes['row'+str(i+p.scroll)]=(x+239*k,y+(391-32*i)*k,338*k,30*k)
            for i,name in enumerate(('all','selected','done')):
                p.boxes[name]=(x+(239+115*i)*k,y+91*k,108*k,32*k)
    for j,(size,_,_) in enumerate(P.pbr.QUALITY):
        p.boxes[size]=(x+(310+67*j)*k,y+24*k,61*k,37*k)
    for j,key in enumerate(list(P.CATALOG)[1:]):
        p.boxes[key]=(x+(24+146*(j%4))*k,y+(344-128*(j//4))*k,136*k,118*k)

def inside(box,x,y):
    a,b,w,h=box
    return a<=x<=a+w and b<=y<=b+h

def paint(p):
    ctx=bpy.context
    if p.closed or ctx.window!=p.win or ctx.area!=p.area or ctx.region!=p.region:return
    old=gpu.state.blend_get()
    try:
        layout(p)
        k=p.k;x,y,w,h=p.bounds
        def txt(a,b,label,color,size=13,center=False):
            blf.size(0,max(9,round(size*k)));blf.color(0,*color,1.)
            if center:a-=blf.dimensions(0,label)[0]*.5
            blf.position(0,round(a),round(b-size*k*.36),0);blf.draw(0,label)
        def sample(key):
            if key not in p.images:
                rgb=P.swatch(key);rgba=np.ones((512,512,4),'f')
                rgba[:,:,:3]=rgb
                p.images[key]=preview.texture(rgba)
            return p.images[key]
        gpu.state.blend_set('ALPHA')
        r=UI.round_rect
        r((.018,.021,.025,.58),0,0,p.region.width,p.region.height)
        r((.038,.041,.047,.7),x-4*k,y-7*k,w+8*k,h+10*k,13*k)
        r((.155,.165,.184),x,y,w,h,10*k)
        txt(x+24*k,y+499*k,'材质贴图',UI.WHITE,20)
        txt(x+130*k,y+498*k,'13 种 PBR 纸纹    /    '+p.target_label,UI.SUB,13)
        txt(x+630*k,y+499*k,'纹理预览',UI.GOLD,15)
        txt(x+820*k,y+499*k,'正反两面',UI.SUB,13)
        r((.27,.28,.30),x+613*k,y+88*k,k,374*k)
        for key in list(P.CATALOG)[1:]:
            a,b,u,v=p.boxes[key];hot=key==p.hot;sel=key==p.stock
            if sel or hot:
                r(UI.GOLD if sel else UI.SUB,a-2*k,b-2*k,u+4*k,v+4*k,6*k)
            r((.255,.247,.23) if sel else (.10,.11,.125),a,b,u,v,5*k)
            draw_image(sample(key),(a+4*k,b+33*k,u-8*k,v-37*k))
            txt(a+u*.5,b+16*k,P.CATALOG[key][0],UI.GOLD if sel else UI.WHITE,13,True)
        key=p.hot if p.hot in P.CATALOG else p.stock
        draw_image(sample(key),(x+630*k,y+208*k,254*k,254*k))
        txt(x+630*k,y+178*k,P.CATALOG[key][0],UI.WHITE,18)
        txt(x+630*k,y+149*k,P.CATALOG[key][1],UI.SUB,13)
        txt(x+630*k,y+104*k,'已选   '+P.CATALOG[p.stock][0],UI.GOLD,14)
        apply='批量替换 %d 张'%len(p.checked) if p.choices and len(p.checked)>1 else '确定替换'
        for key,label in [(P.DEFAULT,'经典原纸'),('cancel','取消'),('apply',apply)]:
            a,b,u,v=p.boxes[key]
            color=UI.GOLD if key=='apply' else (.39,.30,.22) if key==p.stock else UI.RAISED
            if p.hot==key:color=tuple(min(c*1.17,1.) for c in color)
            r(color,a,b,u,v,5*k)
            if key==P.DEFAULT:
                draw_image(sample(key),(a+4*k,b+4*k,31*k,29*k))
                a+=30*k;u-=30*k
            txt(a+u*.5,b+v*.5,label,UI.DARK if key=='apply' else UI.WHITE,14,True)
        txt(x+231*k,y+42*k,'贴图精度',UI.SUB,13)
        for size,_,_ in P.pbr.QUALITY:
            a,b,u,v=p.boxes[size]
            selected=size==p.quality
            r((.40,.29,.17) if selected else (.27,.29,.32) if p.hot==size else UI.RAISED,a,b,u,v,5*k)
            txt(a+u*.5,b+v*.5,size,UI.GOLD if selected else UI.WHITE,14,True)
        if p.choices:
            a,b,u,v=p.boxes['scope']
            r((.40,.29,.17) if p.hot=='scope' or p.listing else UI.RAISED,a,b,u,v,5*k)
            txt(a+u*.5,b+v*.5,'替换范围    %d 张纸板    ▾'%len(p.checked),UI.GOLD,14,True)
        if p.listing:
            r((.025,.027,.03,.58),x,y+75*k,w,391*k,6*k)
            r((.099,.107,.12),x+224*k,y+78*k,368*k,387*k,7*k)
            txt(x+245*k,y+444*k,'勾选纸板    %d / %d'%(len(p.checked),len(p.choices)),UI.GOLD,14)
            if len(p.choices)>9:txt(x+445*k,y+444*k,'滚轮查看更多',UI.SUB,12)
            for i,(ptr,name) in enumerate(p.choices[p.scroll:p.scroll+9],p.scroll):
                key='row'+str(i);a,b,u,v=p.boxes[key]
                on=ptr in p.checked
                r((.24,.34,.4) if p.hot==key else (.16,.175,.19),a,b,u,v,3*k)
                r(UI.GOLD if on else (.32,.33,.34),a+8*k,b+7*k,16*k,16*k,3*k)
                if on:UI.lines([(a+11*k,b+15*k),(a+15*k,b+11*k),(a+21*k,b+19*k)],UI.DARK,1.7*k)
                txt(a+33*k,b+.5*v,name if len(name)<=21 else name[:14]+'…'+name[-6:],UI.WHITE,13)
            for key,label in [('all','全部可见'),('selected','视口选择'),('done','完成')]:
                a,b,u,v=p.boxes[key]
                r(UI.GOLD if key=='done' else UI.RAISED,a,b,u,v,4*k)
                txt(a+u/2,b+v/2,label,UI.DARK if key=='done' else UI.WHITE,13,True)
    except Exception:
        if not p.error:
            import traceback
            p.error=traceback.format_exc();print(p.error)
    finally:gpu.state.blend_set(old)

class CARD_OT_stock(bpy.types.Operator):
    bl_idname='cardboard.stock'
    bl_label='材质贴图替换'
    bl_description='预览并替换选中纸板的正反面纸纹，保留印刷和几何形状'
    bl_options={'UNDO'}
    stock:EnumProperty(name='材质类型',items=P.items,default=0,options={'SKIP_SAVE'})
    window_key:StringProperty(options={'HIDDEN','SKIP_SAVE'})
    quality:EnumProperty(name='贴图精度',items=P.pbr.QUALITY,default='2K',options={'SKIP_SAVE'})

    def targets_for(self,ctx):
        from . import window,fold
        if self.window_key:
            canvas=window.windows.get(int(self.window_key))
            if not canvas or canvas.closed or canvas.win!=ctx.window:raise ValueError('画布已关闭')
            obj,_=canvas.target(ctx)
            return canvas,([obj] if obj is not None else [])
        if fold.active(ctx.window):raise ValueError('请先完成当前折弯')
        if ctx.mode!='OBJECT':raise ValueError('请在物体模式选择纸板')
        targets=selected(ctx)
        if not targets:raise ValueError('请先选中一张或多张瓦楞纸板')
        # An open drawing canvas is refreshed on commit after checking its
        # original spec. A pending stroke or picture remains local to it.
        return None,targets

    def invoke(self,ctx,event):
        try:
            canvas,targets=self.targets_for(ctx)
            self.id=ctx.window.as_pointer()
            if self.id in pickers:return {'CANCELLED'}
            self.win=ctx.window;self.area=ctx.area
            self.region=next(r for r in self.area.regions if r.type=='WINDOW')
            self.space=bpy.types.SpaceImageEditor if canvas else bpy.types.SpaceView3D
            self.target_label='当前画布' if canvas else '已选 %d 张纸板'%len(targets)
            spec=canvas.s if canvas else S.read(ctx.active_object if ctx.active_object in targets else targets[0])
            self.stock=P.kind(spec);self.quality=P.pbr.quality(spec)
            self.hot='';self.error='';self.closed=False;self.images={}
            self.selection=tuple(sorted(ob.as_pointer() for ob in targets))
            self.checked=set(self.selection);self.listing=False;self.scroll=0
            self.choices=[]
            if not canvas:
                self.choices=sorted(((ptr,ob.name) for ptr,ob in candidates(ctx).items()),
                                    key=lambda row:(row[0] not in self.checked,row[1]))
                self.target_label='视口选中 %d 张'%len(targets)
            layout(self)
            self.handle=self.space.draw_handler_add(paint,(self,),'WINDOW','POST_PIXEL')
            pickers[self.id]=self
            self.win.cursor_modal_set('DEFAULT')
            ctx.window_manager.modal_handler_add(self)
            self.area.tag_redraw()
            return {'RUNNING_MODAL'}
        except Exception as e:
            self.report({'WARNING'},str(e));return {'CANCELLED'}

    def close(self):
        if self.closed:return
        self.closed=True;pickers.pop(self.id,None)
        self.space.draw_handler_remove(self.handle,'WINDOW')
        self.images.clear()
        try:
            self.win.cursor_modal_restore()
            self.area.tag_redraw()
        except ReferenceError:pass

    def cancel(self,ctx):self.close()

    def modal(self,ctx,e):
        if self.closed:return {'CANCELLED'}
        if e.type.startswith('TIMER'):return {'PASS_THROUGH'}
        if e.type=='WINDOW_DEACTIVATE' or e.type=='WINDOW_CLOSE' or (e.alt and e.type=='F4'):
            self.close();return {'CANCELLED','PASS_THROUGH'}
        if self.listing:
            if e.type in {'WHEELUPMOUSE','WHEELDOWNMOUSE'}:
                self.scroll=max(0,min(len(self.choices)-9,self.scroll+(1 if e.type=='WHEELDOWNMOUSE' else -1)))
                self.area.tag_redraw();return {'RUNNING_MODAL'}
            if e.type in {'ESC','RIGHTMOUSE','RET','NUMPAD_ENTER'} and e.value=='PRESS':
                self.listing=False;self.area.tag_redraw();return {'RUNNING_MODAL'}
        if e.type in {'ESC','RIGHTMOUSE'} and e.value=='PRESS':
            self.close();return {'CANCELLED'}
        if self.error:
            self.close();self.report({'WARNING'},'纸纹预览已取消');return {'CANCELLED'}
        if e.type in ('MOUSEMOVE','LEFTMOUSE'):
            layout(self)
            x=e.mouse_x-self.region.x;y=e.mouse_y-self.region.y
            self.hot=next((key for key,box in self.boxes.items() if inside(box,x,y)
                           and (not self.listing or key.startswith('row') or key in ('all','done','selected'))),'')
            self.area.tag_redraw()
            if e.type=='LEFTMOUSE' and e.value=='PRESS':
                if self.listing:
                    if self.hot.startswith('row'):
                        ptr=self.choices[int(self.hot[3:])][0]
                        self.checked.symmetric_difference_update({ptr})
                    elif self.hot=='all':self.checked={ptr for ptr,name in self.choices}
                    elif self.hot=='selected':self.checked=set(self.selection)
                    else:self.listing=False
                    return {'RUNNING_MODAL'}
                if self.hot=='scope':
                    self.listing=True;return {'RUNNING_MODAL'}
                if self.hot=='cancel' or not inside(self.bounds,x,y):
                    self.close();return {'CANCELLED'}
                if self.hot in P.CATALOG:self.stock=self.hot
                elif self.hot in ('1K','2K','4K'):self.quality=self.hot
                elif self.hot=='apply':
                    if self.choices and not self.checked:
                        self.listing=True;return {'RUNNING_MODAL'}
                    self.close();return self.execute(ctx)
        if e.type in ('RET','NUMPAD_ENTER') and e.value=='PRESS':
            if self.choices and not self.checked:
                self.listing=True;self.area.tag_redraw();return {'RUNNING_MODAL'}
            self.close();return self.execute(ctx)
        return {'RUNNING_MODAL'}

    def execute(self,ctx):
        try:
            canvas,boards=self.targets_for(ctx)
            if hasattr(self,'selection') and self.selection!=tuple(sorted(ob.as_pointer() for ob in boards)):
                raise ValueError('选择已改变，请重新打开材质预览')
            from . import window
            if not canvas and hasattr(self,'checked'):
                pool=candidates(ctx)
                pool.update((ob.as_pointer(),ob) for ob in boards)
                if not self.checked or not self.checked.issubset(pool):
                    raise ValueError('纸板已变化，请重新勾选替换范围')
                boards=[ob for ptr,ob in pool.items() if ptr in self.checked]
            opened=[p for p in window.windows.values() if p.source in boards and not p.closed]
            for p in opened:p.target(ctx)
            key=self.stock
            if canvas and not boards:
                P.set_kind(canvas.s,key);P.pbr.mark(canvas.s,self.quality)
            else:
                P.replace(boards,key,self.quality if self.properties.is_property_set('quality') else None)
            if canvas and not boards:opened.append(canvas)
            for p in opened:
                if p.source:
                    p.check_spec=p.source[S.KEY];p.s=S.read(p.source);p.applied+=1
                p.texture=None
                p.note='面纸已切换为「%s」，保留双面印刷'%P.CATALOG[key][0]
                p.area.tag_redraw()
            if not canvas and len(boards)>1:
                self.report({'INFO'},'%d 张纸板已使用「%s」'%(len(boards),P.CATALOG[key][0]))
            for win in ctx.window_manager.windows:
                for area in win.screen.areas:
                    if area.type=='VIEW_3D':area.tag_redraw()
            return {'FINISHED'}
        except Exception as e:
            self.report({'WARNING'},str(e));return {'CANCELLED'}
