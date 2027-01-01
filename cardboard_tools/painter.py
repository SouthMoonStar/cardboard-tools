# SPDX-License-Identifier: GPL-3.0-or-later
"""DPI-aware drawing window. Positions below use bottom-left pixel coordinates."""
import math
import blf
import bpy
import gpu
from gpu_extras.batch import batch_for_shader
from . import drawing as D, sheet as S, transform as T, preview

BG=(.088,.097,.105);PANEL=(.145,.153,.165);RAISED=(.215,.227,.245)
WHITE=(.93,.936,.95);SUB=(.68,.71,.74);GOLD=(.985,.687,.36)
INK=(.19,.286,.337);MINT=(.245,.935,.79);DARK=(.11,.093,.08)
FIELDS={'brush':('笔画粗细',.2,30.,'mm',.2),'grow':('向外溢出',0.,30.,'mm',.2),
        'imgscale':('图片大小',.01,5.,'%',.05),'opacity':('不透明度',0.,1.,'%',.05),
        'feather':('羽化',0.,30.,'mm',.2)}
IMAGE_FIELDS={'imgscale','opacity','feather'}
def rects(p,region):
    w,h=region.width,region.height
    multi=p.part_count()>1
    scale=max(.25,min(max(1.,bpy.context.preferences.system.ui_scale*.92),h/(797 if p.pic and multi else 760),w/650))
    p.k=scale;p.width=w;p.height=h;p.split=w-243*scale
    p.px=max(.0001,.867*min(p.split/p.w,(h-92*scale)/p.h)*p.zoom)
    p.origin=(p.split/2-p.center[0]*p.px+p.pan[0],h/2-5*scale-p.center[1]*p.px+p.pan[1])
    p.mm=lambda x,y:((x-p.origin[0])/p.px,(y-p.origin[1])/p.px)
    p.at=lambda pair:(p.origin[0]+pair[0]*p.px,p.origin[1]+pair[1]*p.px)
    boxes={}
    def add(name,x,down,width,height):
        boxes[name]=(p.split+x*scale,h-(down+height)*scale,width*scale,height*scale)
    def pair(names,y):
        for i,name in enumerate(names):add(name,15+109*i,y,104,29)
    for i,name in enumerate(D.SIDES):
        boxes[name]=((12+61*i)*scale,h-38*scale,57*scale,29*scale)
    for i,name in enumerate(('undo','redo','clear','fit')):
        boxes[name]=(p.split-(245-59*i)*scale,h-38*scale,54*scale,29*scale)
    pair(('BRUSH','LINE'),38);pair(('ELLIPSE','RECT'),73)
    add('brush',15,111,213,39)
    if p.pic:
        pair(('load','tools'),192)
        add('outline',103,161,89,26);add('remove',199,161,29,26)
        add('mode',15,227,213,27)
        add('imgscale',15,259,213,32);add('opacity',15,294,213,32)
        add('feather',15,329,213,32);add('print',15,367,213,30)
    else:add('load',15,194,213,30)
    d=52 if p.pic else 0
    pair(('INNER','OUTER'),390+d);add('grow',15,429+d,213,40)
    add('keep',15,472+d,213,27)
    pair(('BOTH','ONLY'),541+d);pair(('CLONE','HOLE'),576+d)
    if multi:pair(('GROUP','SEPARATE'),628+d)
    boxes['apply']=(p.split+15*scale,49*scale,213*scale,37*scale)
    boxes['close']=(p.split+15*scale,13*scale,213*scale,28*scale)
    p.boxes=boxes

def find(p,x,y):
    for name,(u,v,w,h) in p.boxes.items():
        if u<=x<=u+w and v<=y<=v+h:return name
    if x<0 or x>=p.split or y<34*p.k or y>p.height-46*p.k:return ''
    return 'canvas'

def round_rect(color,x,y,w,h,r=0.):
    if w<=0 or h<=0:return
    r=min(r,w/2,h/2)
    if r<1:
        vs=[(x,y),(x+w,y),(x+w,y+h),(x,y+h)]
    else:
        vs=[]
        for i,(u,v) in enumerate(((x+w-r,y+h-r),(x+r,y+h-r),(x+r,y+r),(x+w-r,y+r))):
            for j in range(6):
                a=math.pi*.5*(i+j/5);vs.append((u+r*math.cos(a),v+r*math.sin(a)))
    pts=[vs[t] for k in range(1,len(vs)-1) for t in (0,k,k+1)]
    solid('TRIS',pts,color)

def solid(kind,pts,color):
    if not pts:return
    shader=gpu.shader.from_builtin('UNIFORM_COLOR')
    batch=batch_for_shader(shader,kind,{'pos':[(x,y,0) for x,y in pts]})
    shader.bind();shader.uniform_float('color',(*color,1.) if len(color)==3 else color)
    batch.draw(shader)
def lines(pts,color,thick=1.,loop=False):
    if len(pts)<2:return
    if loop:pts=pts+[pts[0]]
    shader=gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    batch=batch_for_shader(shader,'LINE_STRIP',{'pos':[(x,y,0) for x,y in pts]})
    shader.bind();shader.uniform_float('color',(*color,1.) if len(color)==3 else color)
    shader.uniform_float('viewportSize',gpu.state.viewport_get()[2:]);shader.uniform_float('lineWidth',max(1.,thick));batch.draw(shader)

def board(p):
    if p.texture is None:
        img=D.composite(p.s,S.face_layers(p.s,int(p.side=='BACK')),p.pixels,p.side)
        p.texture=preview.texture(img)
    if p.layer:
        preview.draw(p)
    else:
        shader=gpu.shader.from_builtin('IMAGE')
        batch=batch_for_shader(shader,'TRIS',{'pos':[(*p.at(v),0) for v in p.tris],
            'texCoord':[(x/p.s['w']+.5,y/p.s['h']+.5) for x,y in p.tris]})
        shader.bind();shader.uniform_sampler('image',p.texture);batch.draw(shader)
    for ring in p.rings:lines([p.at(v) for v in ring],(.94,.785,.565),1.,True)
    for stroke,size in p.strokes+([(p.current,p.brush)] if p.current else []):
        points=[p.at(v) for v in stroke]
        diameter=max(1,size*p.px)
        lines(points,INK,diameter,stroke is not p.current and D.closed_stroke(stroke,size))
        if diameter>2:
            # Round joins also cover the seams between adjacent GPU line segments.
            loop=[(diameter*.5*math.cos(j*math.pi/6),diameter*.5*math.sin(j*math.pi/6)) for j in range(12)]
            fan=[p for j in range(12) for p in ((0,0),loop[j],loop[(j+1)%12])]
            solid('TRIS',[(x+dx,y+dy) for x,y in points for dx,dy in fan],INK)
    for loop in p.lines:
        coords=[p.at(v) for v in loop]
        lines(coords,(.02,.22,.185),3*p.k,True)
        lines(coords,MINT,1.5*p.k,True)
    if p.layer and p.tool=='MOVE':
        pts=T.display(p)
        k=p.k
        hot=T.locate(p,*p.pointer) if not p.menu else None
        for color,size in (((.09,.105,.12),3.0),(WHITE,1.2)):
            lines(pts[:4],color,size*k,True)
            lines([pts[6],pts[8]],color,size*k)
        for i,(x,y) in enumerate(pts):
            r=5.6 if i==8 else 4.6
            for size,color in ((r+1.5,(.075,.095,.11)),(r,GOLD if i==hot else WHITE)):
                a=size*k
                round_rect(color,x-a,y-a,2*a,2*a,a if i==8 else k)
        x=sum(v[0] for v in pts[:4])/4;y=sum(v[1] for v in pts[:4])/4
        for dx,dy in ((5*k,0),(0,5*k)):
            for color,size in ((DARK,3),(WHITE,1)):
                lines([(x-dx,y-dy),(x+dx,y+dy)],color,size*k)
    if p.hover=='canvas' and p.tool=='BRUSH' and not p.moving and not p.menu:
        x,y=p.pointer
        r=max(2,p.brush*p.px*.5)
        circle=[(x+r*math.cos(i*math.pi/24),y+r*math.sin(i*math.pi/24)) for i in range(48)]
        lines(circle,(.13,.13,.13),2.6,True);lines(circle,WHITE,1,True)

def open_menu(p,kind):
    x,y=p.pointer
    if kind in ('mode','tools') and p.hover==kind:
        x,y,w,h=p.boxes[kind]
    p.menu=(kind,x,y);p.submenu=None
    p.setcursor('DEFAULT')

def close_menu(p):
    p.menu=None;p.submenu=None

def menu_layout(p,child=False):
    kind,x,y=p.menu
    if child:kind='mode'
    rows=[]
    def item(key,label,check=False,enabled=True):
        rows.append((key,label,check,enabled))
    def split():rows.append(('', '',False,False))
    if kind=='mode':
        title='混合模式'
        for key,name in D.MODES.items():item(key,name,p.mode==key)
    elif kind in ('image','tools'):
        title='图片变换'
        for key,label in T.MODES.items():item(key,label,p.tool=='MOVE' and p.transform==key)
        item('reset','重置变换')
        item('outline','预览透明轮廓',p.outline)
        split()
        item('edit_imgscale','图片大小    %.0f %%…'%(p.imgscale*100))
        item('edit_feather','羽化    %.1f mm…'%p.feather)
        item('edit_opacity','不透明度    %.0f %%…'%(p.opacity*100))
        item('mode','混合模式    '+D.MODES[p.mode])
        split()
        item('undo','撤销',False,bool(p.history))
        item('redo','重做',False,bool(p.future))
        item('print','应用图片')
        item('remove','取消图片预览')
    else:
        title='绘画裁切'
        for key,label in D.SIDES.items():item(key,label,p.side==key)
        split()
        for key,label in D.BRUSHES.items():item(key,label,p.tool==key)
        item('edit_brush','笔画粗细    %.1f mm…'%p.brush)
        split()
        item('load','导入图片…')
        item('INNER','内轮廓',p.edge=='INNER')
        item('OUTER','外轮廓',p.edge=='OUTER')
        item('edit_grow','向外溢出    %.1f mm…'%p.grow,False,p.edge=='OUTER')
        item('keep','保留笔画印刷',p.keep)
        split()
        for key,label in D.RESULTS.items():item(key,label,p.result==key)
        if p.part_count()>1:
            item('GROUP','合为一个物体',not p.separate)
            item('SEPARATE','分为 %d 个物体'%p.part_count(),p.separate)
        split()
        item('undo','撤销',False,bool(p.history))
        item('redo','重做',False,bool(p.future))
        item('clear','清空笔画',False,bool(p.strokes))
        item('fit','适应窗口')
        item('apply','确定裁切',False,p.ready())
        item('close','关闭画布')
    k=p.k
    width=(158 if child else 213)*k
    height=(36+sum(26 if r[0] else 9 for r in rows))*k
    if child:
        (px,_,pw,_),_,parent=menu_layout(p)
        _,ry,_,rh=next(row[4] for row in parent if row[0]=='mode')
        x=px+pw if px+pw+width<=p.width-4*k else px-width
        # Keep the selected blend mode level with its trigger when possible.
        y=ry+rh*.5+(43+26*list(D.MODES).index(p.mode))*k
    x=max(4*k,min(x,p.width-width-4*k))
    y=min(p.height-4*k,max(y,height+4*k))
    top=y-30*k
    items=[]
    for key,label,check,enabled in rows:
        dy=(26 if key else 9)*k
        top-=dy
        items.append((key,label,check,enabled,(x+5*k,top,width-10*k,dy)))
    return (x,y-height,width,height),title,items

def contains(box,x,y):
    a,b,w,h=box
    return a<=x<=a+w and b<=y<=b+h

def item_at(layout,x,y):
    for key,_,_,enabled,box in layout[2]:
        if enabled and contains(box,x,y):return key
    return ''

def menu_at(p,x,y):
    if p.submenu:
        child=menu_layout(p,True)
        if contains(child[0],x,y):return item_at(child,x,y)
    return item_at(menu_layout(p),x,y)

def hover_menu(p,x,y):
    if p.menu[0] not in ('image','tools'):return menu_at(p,x,y)
    parent=menu_layout(p)
    if p.submenu:
        child=menu_layout(p,True)
        if contains(child[0],x,y):
            p.submenu={'anchor':None}
            return item_at(child,x,y)
    key=item_at(parent,x,y)
    if key=='mode':
        p.submenu={'anchor':(x,y)}
    elif p.submenu:
        # Keep the flyout alive while crossing the row margin or aiming
        # diagonally at a distant option. Moving straight up/down dismisses it.
        px,_,pw,_=parent[0]
        _,ry,_,rh=next(row[4] for row in parent[2] if row[0]=='mode')
        if px<=x<=px+pw and ry<=y<=ry+rh:return 'mode'
        state=p.submenu
        if state['anchor']:
            ax,ay=state['anchor']
            cx,cy,cw,ch=child[0]
            edge=cx if cx>px else cx+cw
            t=(x-ax)/(edge-ax) if edge!=ax else 0.
            if 0<t<=1 and ay+(cy-ay)*t-3*p.k<=y<=ay+(cy+ch-ay)*t+3*p.k:
                if not state.get('waiting'):
                    state['waiting']=True
                    def expire():
                        if not p.closed and p.menu and p.submenu is state:
                            p.submenu=None;p.area.tag_redraw()
                    bpy.app.timers.register(expire,first_interval=.32)
                return 'mode'
        p.submenu=None
    return key

def paint_menu(p,text):
    hot=menu_at(p,*p.pointer)
    paint_popup(p,text,menu_layout(p),'mode' if p.submenu else hot)
    if p.submenu:paint_popup(p,text,menu_layout(p,True),hot)

def paint_popup(p,text,layout,hot):
    (x,y,w,h),title,items=layout
    k=p.k
    round_rect((.02,.02,.025,.4),x-2*k,y-5*k,w+5*k,h+6*k,7*k)
    round_rect((.085,.091,.102),x,y,w,h,6*k)
    text(x+14*k,y+h-16*k,title,12.5,GOLD)
    for key,label,check,enabled,(a,b,width,height) in items:
        cy=b+height/2
        if not key:
            round_rect((.24,.245,.26),a+6*k,cy,width-12*k,1.)
            continue
        if key==hot:round_rect((.23,.35,.46),a,b,width,height,3*k)
        if check:
            lines([(a+7*k,cy),(a+10*k,cy-3*k),(a+16*k,cy+4*k)],GOLD,1.8*k)
        color=(GOLD if check or key in ('print','apply') else WHITE) if enabled else (.43,.45,.48)
        text(a+25*k,cy,label,12.6,color,maxw=width-(48 if key=='mode' else 29)*k)
        if key=='mode':
            tip=a+width-10*k
            dx=3.5*k if x+w+162*k<=p.width else -3.5*k
            lines([(tip-dx,cy-4*k),(tip,cy),(tip-dx,cy+4*k)],color,1.6*k)

def paint(p):
    ctx=bpy.context
    if p.closed or ctx.window.as_pointer()!=p.win_id or ctx.area.as_pointer()!=p.area_id:return
    rects(p,ctx.region)
    k=p.k;w=p.width;h=p.height;left=p.split
    def text(x,y,t,size=13,color=WHITE,align='LEFT',maxw=0):
        blf.size(0,max(9,round(size*k)));blf.color(0,*color,1.)
        if maxw and blf.dimensions(0,t)[0]>maxw:
            while len(t)>1 and blf.dimensions(0,t+'…')[0]>maxw:t=t[:-1]
            t+='…'
        dx=blf.dimensions(0,t)[0]*{'RIGHT':1,'CENTER':.5}.get(align,0)
        blf.position(0,round(x-dx),round(y-size*k*.36),0);blf.draw(0,t)
    def title(down,t):
        text(left+16*k,h-down*k,t,13.5,GOLD)
    def button(key,label,sel=False,enabled=True):
        x,y,dx,dy=p.boxes[key];hover=key==p.hover and not p.menu
        base=RAISED if not sel else (.455,.338,.218)
        if key=='apply':base=GOLD if enabled else (.295,.258,.228)
        if key=='print':base=(.19,.385,.49)
        if hover and enabled:base=tuple(min(1.,v*1.23) for v in base)
        round_rect(base if enabled else (.19,.197,.205),x,y,dx,dy,4*k)
        col=DARK if key=='apply' and enabled else ((1.,.84,.59) if sel else WHITE) if enabled else (.52,.53,.54)
        if key in D.BRUSHES:
            cx=x+18*k;cy=y+dy/2
            if key=='BRUSH':pts=[(j/2-7,3.5*math.sin(.34*j)) for j in range(29)]
            elif key=='LINE':pts=[(-6,-5),(6,5)]
            elif key=='RECT':pts=[(-6,-5),(6,-5),(6,5),(-6,5),(-6,-5)]
            else:pts=[(5.9*math.cos(math.tau*j/24),5.9*math.sin(math.tau*j/24)) for j in range(25)]
            lines([(cx+a*k,cy+b*k) for a,b in pts],col,1.55*k)
            text(x+dx*.59,cy,label,12.5,col,'CENTER')
        else:text(x+dx/2,y+dy/2,label,14 if key=='apply' else 12.4,col,'CENTER',dx-10*k)
    def slider(key,enabled=True):
        name,low,hi,unit,inc=FIELDS[key]
        x,y,dx,dy=p.boxes[key];v=getattr(p,key)
        pct=max(0.,min(1.,(v-low)/(hi-low)))
        c=GOLD if enabled else (.41,.417,.43)
        text(x+1*k,y+dy-10*k,name,12.4,WHITE if enabled else SUB)
        val=('%.0f %%'%(v*100)) if unit=='%' else ('%.1f mm'%v)
        if p.edit==key:val=p.number+'| '+unit
        text(x+dx-1*k,y+dy-10*k,val,12.7,c,'RIGHT')
        round_rect((.28,.30,.33),x,y+6*k,dx,3*k,1.5*k)
        round_rect(c,x,y+6*k,dx*pct,3*k,1.5*k)
        round_rect(c,x+dx*pct-4*k,y+3.5*k,8*k,8*k,4*k)
    old=gpu.state.blend_get()
    try:
        gpu.state.blend_set('ALPHA')
        round_rect(BG,0,0,w,h)
        dots=[(x,y) for x in range(0,int(left),max(14,round(k*21))) for y in range(0,int(h),max(14,round(k*21)))]
        solid('POINTS',dots,(.235,.247,.258))
        board(p)
        round_rect(PANEL,0,h-46*k,left,46*k);round_rect(PANEL,0,0,left,34*k)
        for key,label in D.SIDES.items():button(key,label,p.side==key,not p.layer or p.side==key)
        if left>525*k:text(144*k,h-23*k,'%.1f × %.1f × %.1f mm'%(p.w,p.h,p.s['t']),12,SUB,maxw=left-400*k)
        for key,label,enabled in [('undo','撤销',p.current or p.history),('redo','重做',p.future),
                                  ('clear','清空',p.current or p.strokes or p.pic),('fit','适应',True)]:
            button(key,label,enabled=bool(enabled))
        status={'BRUSH':'左键绘制    滚轮缩放    中键平移    [ ] 笔宽    回车确认',
                'MOVE':{'SCALE':'拖框内移动    拖控制点拉伸    Shift 等比    顶部圆点旋转    右键工具',
                        'DISTORT':'拖动角点自由形变    拖边点调整一条边    Shift 等比',
                        'ROTATE':'拖动旋转图片    Shift 每 15° 吸附    右键切换工具'}[p.transform],
                'LINE':'拖动绘制直线    按住 Shift 锁定 45° 方向',
                'ELLIPSE':'从一角拖出椭圆    按住 Shift 绘制正圆',
                'RECT':'从一角拖出矩形    按住 Shift 绘制正方形'}[p.tool]
        if p.current and len(p.current)>1 and p.tool in ('RECT','ELLIPSE'):
            xs,ys=zip(*p.current)
            status='%.2f × %.2f mm    '%(max(xs)-min(xs),max(ys)-min(ys))+status
        elif p.current and p.tool=='LINE' and len(p.current)>1:
            status='%.2f mm    '%math.dist(p.current[0],p.current[-1])+status
        text(14*k,17*k,p.note or status,12,(1.,.6,.37) if p.note else SUB,maxw=left-105*k)
        text(left-14*k,17*k,'%.0f%%'%(p.zoom*100),12,SUB,'RIGHT')
        round_rect(PANEL,left,0,w-left,h)
        round_rect((.09,.094,.10),left,0,1.5*k,h)
        d=52 if p.layer else 0
        for top in (156,353+d,506+d):
            round_rect((.236,.245,.25),left+15*k,h-top*k,213*k,1.)
        title(20,'画笔选择')
        for key,label in D.BRUSHES.items():button(key,label,p.tool==key)
        slider('brush')
        title(175,D.SIDES[p.side]+'印刷');button('load','更换图片' if p.layer else '＋  导入图片')
        if p.layer:
            button('tools',T.MODES[p.transform]+'   ▾',p.tool=='MOVE')
            button('outline','轮廓预览',p.outline)
            button('remove','×');button('mode','混合模式      '+D.MODES[p.mode]+'    ▾')
            slider('imgscale');slider('opacity');slider('feather')
            button('print','应用图片')
        else:
            count=len(S.face_layers(p.s,int(p.side=='BACK')))
            if count:
                text(left+121*k,h-265*k,'本面已有 %d 层印刷'%count,13,MINT,'CENTER')
                text(left+121*k,h-291*k,'关闭窗口也会保留印刷',12.4,SUB,'CENTER')
            else:
                text(left+121*k,h-265*k,'导入后可缩放、形变和羽化',12.4,SUB,'CENTER')
                text(left+121*k,h-291*k,'右键打开快捷菜单',12.4,SUB,'CENTER')
        title(372+d,'裁切轮廓')
        button('INNER','内轮廓',p.edge=='INNER');button('OUTER','外轮廓',p.edge=='OUTER')
        slider('grow',p.edge=='OUTER')
        bx,by,_,dy=p.boxes['keep']
        round_rect(GOLD if p.keep else RAISED,bx,by+dy/2-7*k,14*k,14*k,3*k)
        if p.keep:lines([(bx+3*k,by+dy/2),(bx+6*k,by+dy/2-3*k),(bx+11*k,by+dy/2+4*k)],DARK,1.6*k)
        text(bx+22*k,by+dy/2,'保留笔画印刷',12.4)
        count=p.part_count()
        title(523+d,'裁切结果'+('    ·    %d 个区域'%count if count else ''))
        for key,label in D.RESULTS.items():button(key,label,p.result==key)
        if count>1:
            button('GROUP','合为一体',not p.separate)
            button('SEPARATE','分为 %d 件'%count,p.separate)
        button('apply','确定裁切',False,p.ready())
        button('close','关闭画布' if p.applied else '取消')
        if p.menu:paint_menu(p,text)
    except Exception as ex:
        if not p.paint_error:
            import traceback
            traceback.print_exc()
            p.paint_error=str(ex)
    finally:gpu.state.blend_set(old)
