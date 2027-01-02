# SPDX-License-Identifier: GPL-3.0-or-later
"""Run via build.py --test in an isolated Blender process."""
import os
import bpy
if not bpy.app.background or os.environ.get("CARDBOARD_ISOLATED_TEST") != "1":
    raise RuntimeError("Run this file through build.py --test only.")

import bmesh, math, shapely as sh
import numpy as np
from pathlib import Path
from bl_ext.user_default.cardboard_tools import sheet as S,foldmesh as F,fold
c=bpy.context
s=S.blank(c.scene,240,160,5,16.66666603088379)
def check(m):
    assert not m.validate()
    bm=bmesh.new()
    bm.from_mesh(m)
    try:
        assert all(e.is_manifold and e.is_contiguous for e in bm.edges)
        assert all(f.calc_area()>1e-16 for f in bm.faces)
        assert all(np.isfinite(v.co[:]).all() for v in bm.verts)
    finally:bm.free()
    assert m.uv_layers.active and m.attributes.get(F.REST)
def crease(level,deg=90,x=1,y=0,pos=0):
    f=F.crease((0,pos),(x,y),s['t'],level)
    f['angles']=[0,deg]
    return f
counts=[]
for grade,_,_ in fold.LEVELS:
    f=crease(grade)
    m=S.make_mesh(dict(s,folds=[f]))
    check(m)
    print(grade,f,len(m.polygons))
    counts.append(len(m.polygons))
    if grade=='SHARP':
        assert not any(p.use_smooth for p in m.polygons if p.material_index<2)
        for sign in (1,-1):
            z=sign*2.5
            v=F.deform([[0,-15,z],[0,-3,z],[0,0,z],[0,3,z],[0,15,z]],F.frames([f]))
            assert np.allclose(v[:3,2],z) and np.allclose(v[2:,1],-z-2.5)
            if sign<0:assert np.allclose(v[2],(0.,0.,-2.5))
        for deg in [-180,-161,-145,-120,-116,-94,-83,-60,-22,-.03,.03,35,68,90,111,119,128,159,180]:
            f=crease(grade,deg)
            z=-math.copysign(2.5,deg)
            cloud=[[0,y,d] for y in (-80,-37,-7.5,7.5,22,80) for d in (-2.5,0,2.5)]
            co=F.deform(cloud,F.frames([f]))
            assert np.allclose(co[:9],cloud[:9])
            for i in (0,9):
                part=co[i:i+9].reshape(-1,3,3)
                assert np.allclose(np.linalg.norm(part[:,0]-part[:,2],axis=-1),5.)
                assert np.allclose(np.linalg.norm(np.diff(part,axis=0),axis=-1),np.abs(np.diff(np.asarray(cloud[i:i+9])[:,1].reshape(-1,3),axis=0)))
            assert np.all((co[:,2]-z)*deg>=-.00001)
            mesh=S.make_mesh(dict(s,folds=[f]));check(mesh);bpy.data.meshes.remove(mesh)
        print('Rigid wings including both directions to 180 PASS')
    for a in (180,-180):
        f=crease(grade,a,.8,.6,6.77)
        m=S.make_mesh(dict(s,folds=[f]))
        check(m)
    f=crease(grade,-80.95,0,1,0)
    check(S.make_mesh(dict(s,folds=[f])))
assert counts==sorted(set(counts))
obj=S.create(c,dict(s,folds=[crease('SHARP',-73,pos=20),crease('MAX',62,pos=-30)]))
check(obj.data)
S.resize(obj,223,158,1,0)
check(obj.data)
part=S.cut(c,obj,S.check(obj),obj.matrix_world.copy(),sh.box(-27,-64,27,64),'BOTH')
check(obj.data);check(part.data)
assert [F.grade(f) for f in S.check(part)['folds']]==['SHARP','MAX']
targets=(obj.name,part.name)
out=str(Path('results/sharp.blend').resolve())
bpy.ops.wm.save_as_mainfile(filepath=out,copy=True)
bpy.ops.wm.open_mainfile(filepath=out,load_ui=False)
for name in targets:
    ob=bpy.context.scene.objects[name]
    assert [F.grade(f) for f in S.check(ob)['folds']]==['SHARP','MAX']
    check(ob.data)
print('SHARP AND ROUND, MULTI, RESIZE, CUT AND RELOAD PASS')
