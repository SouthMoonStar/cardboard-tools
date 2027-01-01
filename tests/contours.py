# SPDX-License-Identifier: GPL-3.0-or-later
"""Run via build.py --test in an isolated Blender process."""
import os
import bpy
if not bpy.app.background or os.environ.get("CARDBOARD_ISOLATED_TEST") != "1":
    raise RuntimeError("Run this file through build.py --test only.")

import bmesh,math
from bl_ext.user_default.cardboard_tools import sheet as S, drawing as D
import shapely as sh
c=bpy.context
def validate(mesh):
    bm=bmesh.new()
    try:
        bm.from_mesh(mesh)
        bad=sum(not e.is_manifold for e in bm.edges)
        small=sum(f.calc_area()<1e-16 for f in bm.faces)
        assert not bad and not small
    finally:bm.free()
import random, numpy as np
from bl_ext.user_default.cardboard_tools import edges
from mathutils import Vector
s=S.blank(c.scene,240,160,3,100/6,.1)
base=S.shape(s)
def lines(segments,widths=(3,)):
    return [(D.Stroke([a,b],'LINE'),widths[i%len(widths)]) for i,(a,b) in enumerate(segments)]
def test(strokes,edge='OUTER',grow=0):
    area,ink,closed=D.contours(strokes,edge,grow,base)
    assert area.is_valid and not area.is_empty
    assert closed and area.contains(sh.Point(0,0)) and not ink.contains(sh.Point(0,0)),(area.bounds,closed,ink.area,area.area)
    return area
v=[(-50,35),(39,29),(34,-30),(-52,-21)]
rng=random.Random(142)
for i in range(150):
    jitter=lambda p:tuple(q+rng.uniform(-.63,.63) for q in p)
    trace=[(jitter(a),jitter(b)) for a,b in zip(v,v[1:]+v[:1])]
    trace=[(a,b) if rng.random()<.5 else (b,a) for a,b in trace]
    rng.shuffle(trace)
    try:
        g=test(lines(trace,(3.,2.,4.,1.8)),'INNER' if i%2 else 'OUTER')
        assert 3900<g.area<6200 and len(list(S.polys(g)))==1,(g.area,g.geom_type)
    except Exception:print('jitter',i,trace);raise
print('150 jittered combinations PASS')
segments=[((-50,30),(50,30)),((40,36),(40,-36)),((50,-30),(-50,-30)),((-40,-36),(-40,35))]
for edge,grow,width,height in [('INNER',0,78,54),('OUTER',0,82,66),('OUTER',3,88,72)]:
    g=test(lines(segments,(6,2)),edge,grow)
    assert abs(g.intersection(sh.LineString([(-90,0),(90,0)])).length-width)<.01,g.bounds
    assert abs(g.intersection(sh.LineString([(0,-70),(0,70)])).length-height)<.01,g.bounds
g,ink,closed=D.contours(lines(segments[:3]),'INNER',0,base)
assert not closed and g.equals(ink)
g=test(lines(segments+[((68,1),(86,20))]))
assert len(list(S.polys(g)))==2
rect=D.drag_path('RECT',(-50,-43),(50,44));oval=D.drag_path('ELLIPSE',(-20,-23),(20,24))
for edge in ['OUTER','INNER']:
    g,ink,closed=D.contours([(rect,3),(oval,2)],edge,0,base)
    assert closed and len(list(S.polys(g)))==1 and len(g.interiors)==1 and not g.contains(sh.Point(0,0))
    assert abs(g.bounds[2]-(51.5 if edge=='OUTER' else 48.5))<.001
print('intersections, mixed brushes, open strokes, nested holes PASS')
p=D.Pattern(s);p.px=4.
for a,b in [(1,0),(3,2),(1,2),(3,0)]:
    p.tool='BRUSH' if a==1 else 'LINE'
    p.begin_stroke(v[a]);p.drag_stroke(v[b]);p.stroke_end()
assert p.ready() and p.mask.contains(sh.Point(0,0))
p.keep=False;p.edge='INNER';p.calculate();front=p.mask
p.flip('BACK')
assert p.mask.equals(S.face_space(front,'BACK')) and not p.history
p.tool='RECT';p.begin_stroke((-93,-30));p.drag_stroke((-77,40));p.stroke_end()
assert p.parts==2 and len(list(p.print_inks()))==1
p.flip('FRONT')
assert p.parts==2 and not p.keep and p.mask.contains(sh.Point(89,20))
p.history_action('undo');assert not p.mask.contains(sh.Point(0,0)) and p.mask.contains(sh.Point(89,20))
p.history_action('redo');assert p.parts==2
print('mixed strokes, bidirectional history PASS')
left=sh.box(-90,-50,-5,35).difference(sh.box(-45,-25,-15,10))
right=sh.Point(45,0).buffer(30)
both=left.union(right)
for split in (False,True):
    for mode in ('ONLY','BOTH','CLONE','HOLE'):
        for existing in [False,True]:
            initial=set(c.scene.objects)
            obj=S.create(c,s) if existing else None
            mask=sh.box(-10,-100,10,100) if mode=='HOLE' else both
            from mathutils import Matrix
            result=S.cut(c,obj,s,Matrix.Identity(4),mask,mode,separate=split,back=True)
            items=list(set(c.scene.objects)-initial)
            assert result in items and len(items)==1+int(split)+int(mode in ('BOTH','CLONE'))
            for item in items:
                validate(item.data)
                spec=S.check(item)
                if mode=='CLONE' and spec['shape']:assert item.location.z<0
            area=sum(S.shape(S.read(t)).area for t in items)
            expect={'BOTH':base.area,'CLONE':base.area+both.area,'ONLY':both.area,'HOLE':base.difference(mask).area}
            assert abs(area-expect[mode])<.05,(mode,area,expect[mode])
            if mode=='ONLY':
                assert sum(len(list(S.polys(S.shape(S.read(t))))) for t in items)==2
                assert sum(len(poly.interiors) for t in items for poly in S.polys(S.shape(S.read(t))))==1
print('16 cut variations, meshes, holes & area PASS')
for sx in (-1,1):
    for sy in (-1,1):
        for offset in [-2000,340,20000]:
            w,h,dx,dy=edges.resize_values(dict(bounds=(-78,-20,45,90),sx=sx,sy=sy),Vector((offset,offset)),True)
            assert w==h and .5/110<=w<=10000/123
            assert abs(dx+(w-1)*(-78 if sx>0 else 45))<1e-6
            assert abs(dy+(h-1)*(-20 if sy>0 else 90))<1e-6
print('all corner signs and limits PASS')
