# SPDX-License-Identifier: GPL-3.0-or-later
"""Run via build.py --test in an isolated Blender process."""
import os
import bpy
if not bpy.app.background or os.environ.get("CARDBOARD_ISOLATED_TEST") != "1":
    raise RuntimeError("Run this file through build.py --test only.")

import numpy as np, shapely as sh, json
from mathutils import Vector, Matrix
from pathlib import Path
from bl_ext.user_default.cardboard_tools import sheet as S, joint as J, foldmesh as F, pbr, paperlib as P
c=bpy.context
for o in list(c.scene.objects):bpy.data.objects.remove(o,do_unlink=True)
def make(w,h,t,stock='PLAIN',shape=None,folds=None):
    s=S.blank(c.scene,w,h,t,100/6,.1);pbr.mark(s,'1K');P.set_kind(s,stock)
    if shape is not None:s['shape']=sh.to_wkt(shape)
    if folds:s['folds']=folds
    return S.create(c,s)
def same(a,b):return np.allclose(a,b,atol=1.e-6)
def contact(b):
    a=b.parent
    rec=json.loads(b[J.KEY])
    p=J.anchor(S.read(a),rec['target'],a.matrix_world)
    q=J.anchor(S.read(b),rec['source'],b.matrix_world)
    gap=(p.translation-q.translation).length
    assert gap<1.5e-6 and p.col[2].xyz.dot(q.col[2].xyz)<-.9999,(gap,p,q)
    return gap
def cast(s,p,d):
    w=s.world
    return s.cast(w@Vector(p),(w.to_3x3()@Vector(d)).normalized())
def snapshot(o):
    return (o.data,o[S.KEY],o['cb_sheet_fingerprint'],[q.material for q in o.material_slots],tuple(o.scale),o.matrix_basis.copy())
def bend(ob,deg,axis,pos,level):
    s=S.check(ob);mo=J.Motion(ob,s)
    f=F.crease(pos,axis,s['t'],level);f['angles']=list(deg)
    s.setdefault('folds',[]).append(f)
    S.swap(ob,S.make_mesh(s,ob),s)
    mo.follow(s);c.view_layer.update()
def vtx(m):
    v=np.empty((len(m.vertices),3),'f');m.vertices.foreach_get('co',v.ravel());return v
def xyz(ob):
    co=vtx(ob.data)
    return np.asarray(ob.matrix_world.to_3x3(),'d')@co.T+np.asarray(ob.matrix_world.translation)[:,None]
def center(ob):
    co=vtx(ob.data)
    assert abs(co.min(0)+co.max(0)).max()<2.e-6,(ob.name,co.min(0),co.max(0))
def check_position(ob,mat):
    center(ob)
    mesh=ob.data;s=S.check(ob);m=S.make_mesh({k:v for k,v in s.items() if k!='origin_mm'},ob)
    expected=np.array(mat.to_3x3())@vtx(m).T+np.asarray(mat.translation)[:,None]
    assert np.max(abs(xyz(ob)-expected))<1.e-6,(ob.name,np.max(abs(xyz(ob)-expected)))
    uv1=np.empty((len(m.loops),2),'f');uv2=np.empty_like(uv1)
    m.uv_layers.active.uv.foreach_get('vector',uv1.ravel())
    mesh.uv_layers.active.uv.foreach_get('vector',uv2.ravel())
    assert np.allclose(uv1,uv2)
    assert mesh.attributes.get(F.REST)
    assert same(vtx(S.make_mesh(s,ob)),vtx(mesh))
    bpy.data.meshes.remove(m)
count=0
for fold in [False,True]:
    for action in ['ONLY','HOLE','CLONE','BOTH']:
        for split in (False,True):
            a=make(300,170,5)
            a.location=(.35,.1,.4);a.scale=(1.3,.72,1.24);a.rotation_euler=(.2,-.73,-.6)
            c.view_layer.update()
            if fold:bend(a,(0.,129.),(1.,0.),(-.7,-12),'SHARP')
            mask=sh.box(48,-38,120,57).union(sh.Point(-91,50).buffer(17,quad_segs=6))
            if action=='HOLE':mask=sh.box(-40,-120,10,130)
            mat=a.matrix_world.copy()
            old={o.as_pointer() for o in c.scene.objects}
            base=snapshot(a)
            ob=S.cut(c,a,S.check(a),mat,mask,action,separate=split,back=split)
            parts=[o for o in c.scene.objects if o.as_pointer() not in old]
            if action in ('ONLY','HOLE'):parts.append(a)
            if action=='CLONE':
                assert snapshot(a)==base
                mat=mat@Matrix.Translation((0.,0.,-.0075 if split else .0075))
            assert len(parts)==(2 if split else 1)
            c.view_layer.update()
            for p in parts:check_position(p,mat);count+=1
assert count==24
print('CENTERED CUT PARTS / MATRIX / UV / BOTH SIDES / REBUILD PASS',count)
a=make(240,200,5)
a.location=(.8,1.2,.305);a.rotation_euler=(.4,-.33,1.3);c.view_layer.update()
mat=a.matrix_world.copy()
p=S.cut(c,a,S.check(a),mat,sh.box(32,-87,111,5),'ONLY')
check_position(p,mat)
p=S.cut(c,p,S.check(p),p.matrix_world.copy(),sh.box(48,-81,88,-31),'ONLY')
check_position(p,mat)
assert same(F.origin(S.read(p)),(68,-56,0))
P.replace([p],'WORN')
q=cast(J.Surface(p),(0,0,.03),(0,0,-1))
assert same(J.point_mm(S.read(p),q.p),(68,-56,2.5))
b=make(44,52,4)
J.connect(c,q,J.Surface(b).edge(0),0.)
contact(b)
child=b.matrix_world.copy()
S.cut(c,p,S.check(p),p.matrix_world.copy(),sh.box(56,-78,85,-41),'ONLY')
assert same(child,b.matrix_world)
check_position(p,mat);contact(b)
S.resize(p,300,250,1,3);c.view_layer.update()
contact(b);center(p)
bend(p,(0.,86.),(0.,1.),(96,-68),'SHARP')
contact(b)
print('RECUT + PRINT POSITIONS + ATTACHMENT + RESIZE + REBEND PASS')
s=S.check(p)
p=S.cut(c,p,s,p.matrix_world.copy(),sh.box(73,-95,104,-58),'ONLY')
center(p);contact(b)
with bpy.context.temp_override():
    fname=str(Path('results/pivots.blend').resolve());pn=p.name;bn=b.name
    bpy.ops.wm.save_as_mainfile(filepath=fname,compress=True,copy=True)
    bpy.ops.wm.open_mainfile(filepath=fname,load_ui=False)
    center(bpy.data.objects[pn]);contact(bpy.data.objects[bn])
print('RELOAD AFTER CUT PASS')

# Upgrade old cut parts without disturbing their attachments or other linked meshes.
a=make(300,240,5,shape=sh.box(21,-77,118,1))
a.name='old parent';a.scale=(1.25,1.11,.88);a.rotation_euler=(.12,-.47,.36)
a.location=(.5,.35,.21);c.view_layer.update()
b=make(180,150,4,shape=sh.box(-72,26,41,63))
b.location=(.18,-.3,0.)
untouched=a.copy();c.collection.objects.link(untouched)
keep=untouched.data
c.view_layer.update()
P.replace([a],'SAGE')
front=a.material_slots[0].material
def coords(o):
    return np.array([o.matrix_world@v.co for v in o.data.vertices])
sa=J.Surface(a);sb=J.Surface(b)
J.connect(c,cast(sa,(.067,-.052,.15),(0,0,-1)),sb.edge(1),15.)
contact(b)
S.select(c,a);b.select_set(True)
before=[coords(o) for o in [a,b,untouched]]
assert 'FINISHED' in bpy.ops.cardboard.center_cuts()
for o,points in zip([a,b,untouched],before):
    assert same(coords(o),points),(o.name,np.max(abs(coords(o)-points)))
    if o!=untouched:assert np.max(abs(np.mean(o.bound_box,axis=0)))<1.e-7
assert a.material_slots[0].material==front and untouched.data==keep
contact(b)
assert 'CANCELLED' in bpy.ops.cardboard.center_cuts()
print('LEGACY RECENTER / PARENT + CHILD / SHARED MESH / MATERIAL / IDEMPOTENT PASS')
