# SPDX-License-Identifier: GPL-3.0-or-later
"""Run via build.py --test in an isolated Blender process."""
import os
import bpy
if not bpy.app.background or os.environ.get("CARDBOARD_ISOLATED_TEST") != "1":
    raise RuntimeError("Run this file through build.py --test only.")

import numpy as np,math
from pathlib import Path
import shapely as sh
from bl_ext.user_default.cardboard_tools import sheet as S, drawing as D
c=bpy.context
for obj in list(c.scene.objects):bpy.data.objects.remove(obj,do_unlink=True)
s=S.blank(c.scene,240,160,3,100/6,.1)
s['shape']=sh.to_wkt(sh.box(-118,-76,107,78).difference(sh.box(-82,51,-63,79)))
ob=S.create(c,s)
m=ob.data
for side in ('FRONT','BACK'):
    im=bpy.data.images.new('Asymmetric '+side,32,24,alpha=True)
    data=np.ones((24,32,4),'f')
    data[:,:16,:3]=(1,0,0) if side=='FRONT' else (0,0,1)
    data[:,16:,:3]=(0,1,0) if side=='FRONT' else (1,0,1)
    im.pixels.foreach_set(data.ravel());im.update();im.pack()
    spec=dict(cx=-47,cy=9,w=78,h=60,opacity=1.,mode='MIX',name=im.name)
    if side=='BACK':spec['side']=side
    s['images'].append(spec)
    unchanged=m.materials[int(side=='FRONT')]
    S.print_face(ob,s)
    assert ob.data==m and m.materials[int(side=='FRONT')]==unchanged
for i in range(2):
    assert len(S.face_layers(S.check(ob),i))==1
p=D.Pattern(S.check(ob))
assert p.base.bounds[0]==-118
p.flip('BACK')
assert p.base.bounds[0]==-107 and not p.base.contains(sh.Point(70,61))
p.flip('FRONT')
assert not p.base.contains(sh.Point(-70,61))
fn=str(Path('results/duplex.blend').resolve())
bpy.ops.wm.save_as_mainfile(filepath=fn,copy=True)
bpy.ops.wm.open_mainfile(filepath=fn,load_ui=False)
ob=next(iter(c.scene.objects))
s=S.check(ob)
for i in range(2):
    assert len(S.face_layers(s,i))==1
    images=[n.image for n in ob.data.materials[i].node_tree.nodes if n.type=='TEX_IMAGE']
    assert any(pic.name==S.face_layers(s,i)[0]['name'] for pic in images)
    assert all(pic.packed_file for pic in images)
cam=bpy.data.objects.new('Test camera',bpy.data.cameras.new('Camera'))
sc=c.scene;sc.collection.objects.link(cam);sc.camera=cam
cam.data.type='ORTHO';cam.data.ortho_scale=.24;cam.data.clip_start=.001;cam.data.clip_end=10.
sc.render.engine='CYCLES'
sc.cycles.samples=2;sc.cycles.max_bounces=1;sc.cycles.use_denoising=False
sc.render.resolution_x=240;sc.render.resolution_y=160;sc.render.resolution_percentage=100
sc.render.image_settings.file_format='PNG';sc.view_settings.view_transform='Standard'
sc.world=bpy.data.worlds.new('QA')
next(n for n in sc.world.node_tree.nodes if n.type=='BACKGROUND').inputs[0].default_value=(1,1,1,1)
for i in (0,1):
    cam.location=(0,0,-.4 if i else .4);cam.rotation_euler=(0,i*math.pi,0)
    sc.render.filepath=str(Path('results/face-render%d.png'%i).resolve());c.view_layer.update()
    bpy.ops.render.render(write_still=True)
    img=bpy.data.images.load(sc.render.filepath,check_existing=False)
    pixels=np.asarray(img.pixels[:]).reshape(160,240,4)
    patches=np.stack([pixels[85:95,j-6:j+6,:3].mean((0,1)) for j in (53,93,168)])
    print('face',i,'swatches',np.round(patches,3))
    for patch,color in zip(patches,[(0,0,1),(1,0,1)] if i else [(1,0,0),(0,1,0)]):
        assert np.all((patch>.5)==color)
    assert patches[2,0]>patches[2,1]>patches[2,2]
# Further edits of the reverse of one piece must not modify the others.
S.cut(c,ob,s,ob.matrix_world.copy(),sh.box(-91,-31,-20,43).union(sh.box(15,-39,89,57)),'BOTH',separate=True)
parts=list(o for o in c.scene.objects if S.is_board(o));assert len(parts)==3
before=[(o[S.KEY],list(o.data.materials)) for o in parts]
spec=S.check(parts[0]);spec['images'].append(dict(spec['images'][-1],mode='SCREEN'))
S.print_face(parts[0],spec)
assert all((o[S.KEY],list(o.data.materials))==old for o,old in zip(parts[1:],before[1:]))
assert parts[0].data.materials[0]==before[0][1][0] and parts[0].data.materials[1]!=before[0][1][1]
print('LEGACY FRONT, PACK AND RELOAD, CYCLES BOTH FACES, PIECE ISOLATION PASS')
