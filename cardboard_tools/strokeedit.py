# SPDX-License-Identifier: GPL-3.0-or-later
"""Stroke picking and reversible group edits in physical sheet coordinates."""
import math
import numpy as np
import shapely as sh
from . import drawing as D, transform as T

FIELDS={'path_length':'长度','path_width':'粗细','path_soft':'羽化'}
TOOLS={'path_scale':('SCALE','缩放 / 拉伸'),'path_distort':('DISTORT','自由形变'),
       'path_rotate':('ROTATE','旋转')}


def path(line,width):
    if D.closed_stroke(line,width) and line[0]!=line[-1]:
        return sh.LineString([*line,line[0]])
    return sh.LineString(line)


def copy_path(old,points=None,soft=None,ratio=1.):
    new=D.Stroke(old if points is None else [tuple(map(float,pt)) for pt in points],old.kind)
    new.snap=getattr(old,'snap',0.)*ratio
    new.soft=getattr(old,'soft',0.) if soft is None else soft
    return new


def hit(p,point):
    pos=sh.Point(point)
    tol=max(4.,5*p.k)/p.px
    for i in reversed(range(len(p.strokes))):
        line,width=p.strokes[i]
        if path(line,width).distance(pos)<=width*.5+tol:return i


def field_value(p,key):
    values=[]
    for i in p.selection:
        line,w=p.strokes[i]
        v=path(line,w).length if key=='path_length' else w if key=='path_width' else getattr(line,'soft',0.)
        values.append(round(v,3))
    if not values or min(values)!=max(values):return '多值'
    return '%g mm'%values[0]


def apply_number(p,key,value):
    if not math.isfinite(value) or not p.selection:return
    if key=='path_length':
        if value<.01 or value>1.e6:raise ValueError('长度范围为 0.01 至 1000000 mm')
    elif not (0. if key=='path_soft' else .01)<=value<=1000.:
        raise ValueError('粗细必须大于 0，羽化可为 0，最大值为 1000 mm')
    new=list(p.strokes)
    for i in p.selection:
        line,w=new[i]
        if key=='path_length':
            # Each path keeps its own centre and direction, even in a group.
            old=path(line,w).length
            if old<1.e-8:raise ValueError('请先选择有长度的笔画')
            points=np.asarray(line)
            pivot=(points.min(axis=0)+points.max(axis=0))*.5
            ratio=value/old
            line=copy_path(line,pivot+(points-pivot)*ratio,ratio=ratio)
        elif key=='path_width':w=value
        else:line=copy_path(line,soft=value)
        new[i]=(line,w)
    p.remember()
    p.strokes=new;p.calculate()
    p.note='已修改 %d 笔的%s'%(len(p.selection),FIELDS[key])
    if key=='path_soft':p.note+='    羽化只影响印刷边缘'


def bounds(p):
    if p.gesture and p.gesture['mode']=='handle':return p.gesture['quad']
    points=np.vstack([p.strokes[i][0] for i in p.selection])
    lo=points.min(axis=0);hi=points.max(axis=0)
    extent=np.maximum(hi-lo,max(24*p.k/p.px,.2))
    return T.fit((lo+hi)*.5,extent)


def handles(p):
    pts=[p.at(q) for q in T.handles(bounds(p))]
    a,b=pts[3],pts[2];d=max(math.dist(a,b),.0001)
    x,y=pts[6]
    pts.append((x-(b[1]-a[1])*24*p.k/d,y+(b[0]-a[0])*24*p.k/d))
    return pts


def handle_at(p):
    if not p.reshape or not p.selection:return
    dist,i=min((math.dist(v,p.pointer),i) for i,v in enumerate(handles(p)))
    if dist<=max(7.,9*p.k):return T.ROTATE if p.reshape=='ROTATE' else i
    if sh.Polygon(bounds(p)).covers(sh.Point(p.mm(*p.pointer))):
        return T.ROTATE if p.reshape=='ROTATE' else T.MOVE


def begin(p,mm,ctrl):
    index=handle_at(p)
    picked=hit(p,mm)
    mode='handle' if index is not None else 'box' if picked is None else 'move'
    q=bounds(p) if index is not None else None
    p.gesture=dict(mode=mode,picked=picked,start=mm,last=mm,ctrl=ctrl,selected=p.selection.copy(),
                   before=p.snapshot(),changed=False,handle=index,original=q,quad=q)
    if index is None:p.reshape=None


def drag(p,mm,shift=False):
    g=p.gesture;g['last']=mm
    if not g['changed'] and math.dist(g['start'],mm)*p.px<max(3,3*p.k):return
    g['changed']=True
    original=g['before'][0]
    if g['mode']=='box':
        rect=sh.box(*g['start'],*mm)
        hits={i for i,(line,w) in enumerate(original) if path(line,w).distance(rect)<=w*.5}
        p.selection=(g['selected']|hits) if g['ctrl'] or not hits else hits
        return
    if g['mode']=='move':
        i=g['picked']
        if i not in p.selection:p.selection=p.selection|{i} if g['ctrl'] else {i}
        delta=np.subtract(mm,g['start'])
        def project(points):return points+delta
    else:
        src=g['original']
        q=T.drag(src,g['handle'],g['start'],mm,p.reshape,shift)
        if q is None:return
        # Compose the two projective frames so straight strokes stay straight.
        matrix=np.linalg.solve(T.inverse(q),T.inverse(src))
        g['quad']=q
        def project(points):
            a=points@matrix[:,:2].T+matrix[:,2]
            return a[:,:2]/a[:,2:]
    for i in p.selection:
        line,w=original[i]
        p.strokes[i]=(copy_path(line,project(np.asarray(line))),w)


def finish(p,cancel=False):
    g=p.gesture
    if not g:return
    p.gesture=None
    if cancel:
        p.selection=g['selected'];p.strokes=list(g['before'][0])
    elif g['changed'] and g['mode']!='box':
        p.remember(g['before']);p.calculate()
    elif not g['changed']:
        i=g['picked']
        if i is not None:
            p.reshape=None
            if i in p.selection:p.selection.remove(i)
            elif g['ctrl']:p.selection.add(i)
            else:p.selection={i}
    p.note=''


def command(p,key):
    p.reshape=None
    if key=='deselect':
        p.selection.clear();p.note='已取消选择'
    elif key in TOOLS and p.selection:
        p.tool='SELECT';p.reshape=TOOLS[key][0];p.note=''
    elif key in FIELDS and p.selection:
        p.edit=key;p.number='';p.note=''
