# SPDX-License-Identifier: GPL-3.0-or-later
"""Native Blender meshes. All contour calculations use local millimetres."""
from bisect import bisect_right
import json
import math
import zlib
import bpy
import numpy as np
import shapely as sh
from shapely import affinity
from mathutils import Matrix, Vector
from . import paperlib as P, pbr

KEY='corrugated_sheet_v1'
BROWN=(.58,.303,.128,1.)
COLORS=[BROWN,(.49,.248,.101,1.),(.73,.438,.196,1.),(.4,.178,.058,1.)]
SLOTS=['面纸','里纸','裁切边','瓦楞芯']

class BoardSettings:
    """Both creation dialogs use the same Blender properties and sheet spec."""
    length:bpy.props.FloatProperty(name='长 (mm)',default=1000.,min=1,max=10000.,precision=2)
    width:bpy.props.FloatProperty(name='宽 (mm)',default=1000.,min=1,max=10000.,precision=2)
    thickness:bpy.props.FloatProperty(name='厚 (mm)',default=5.,min=.2,max=100.,precision=2)
    bulk_density:bpy.props.FloatProperty(name='表观密度 (g/cm³)',default=.10,min=.01,max=10.,soft_max=1.,step=1,precision=2,
        description='按含空隙的整板体积估算质量。波浪的疏密由下方的波浪数单独控制')
    density:bpy.props.FloatProperty(name='波浪数 (楞/100 mm)',description='沿长度方向每 100 mm 的波浪数，越大越密',
        default=100/6,min=1.,max=100.,soft_max=50.,precision=2)

    stock:bpy.props.EnumProperty(name='材质类型',items=P.items,default=0,options={'SKIP_SAVE'})

    quality:bpy.props.EnumProperty(name='贴图精度',items=pbr.QUALITY,default='4K')

    def new_sheet(self,scene):
        s=blank(scene,self.length,self.width,self.thickness,self.density,self.bulk_density)
        P.set_kind(s,self.stock or P.DEFAULT);pbr.mark(s,self.quality)
        return s

    def dimensions_ui(self,col):
        col.use_property_split=True;col.use_property_decorate=False
        for key in ('length','width','thickness','bulk_density','density'):col.prop(self,key)
        mass=mass_g(self.length*self.width,self.thickness,self.bulk_density)
        col.label(text='楞距 %.2f mm     ·     估算质量 %.2f g'%(100/self.density,mass),icon='DRIVER_DISTANCE')
        col.separator()
        P.selector(col,self)

def mass_g(area_mm2,thickness_mm,bulk_density):
    # Apparent volume includes the air channels, but excludes cutouts.
    return area_mm2*thickness_mm*bulk_density/1000.

def pitch(s):
    # Projects created before 1.2 derived flute spacing from the thickness.
    return 100/s['density'] if s.get('density') else max(1.1,2*s['t'])

def blank(scene,length=240.,width=160.,thick=3.,density=None,bulk_density=None):
    scale=scene.unit_settings.scale_length if scene.unit_settings.system!='NONE' else 1.
    s=dict(w=length,h=width,t=thick,unit=.001/scale,phase=0.,shape='',images=[],
           density=density if density is not None else 100/max(1.1,2*thick),profile='compact')
    pbr.mark(s,'2K')
    if bulk_density is not None:s['bulk_density']=round(bulk_density,6)
    return s

def is_board(ob):
    return bool(ob and ob.type=='MESH' and KEY in ob and ob[KEY])

def read(ob):
    return json.loads(ob[KEY])

def fingerprint(mesh):
    xyz=np.empty(len(mesh.vertices)*3,'f')
    mesh.vertices.foreach_get('co',xyz)
    return '%d.%d.%08x'%(len(mesh.vertices),len(mesh.polygons),zlib.crc32(xyz))

def check(ob):
    if not is_board(ob) or ob.mode!='OBJECT' or ob.library:
        raise ValueError('请在物体模式选中可编辑的瓦楞纸板')
    if ob.get('cb_sheet_fingerprint')!=fingerprint(ob.data) or ob.data.shape_keys:
        raise ValueError('网格已经手工修改，已保留原模型。请使用未经编辑的纸板')
    if ob.modifiers or ob.constraints or min(abs(v) for v in ob.scale)<1e-7:
        raise ValueError('纸板带有修改器、约束或零缩放，无法安全更新')
    return read(ob)

def shape(s):
    if s['shape']:return sh.from_wkt(s['shape'])
    w,h=s['w']/2,s['h']/2
    return sh.box(-w,-h,w,h)

def face_space(geom,side):
    # The back is viewed by turning the board about its vertical axis.
    # The same transform maps canvas geometry back into flat sheet space.
    if side!='BACK' or geom.is_empty:return geom
    return sh.orient_polygons(affinity.scale(geom,xfact=-1.,yfact=1.,origin=(0,0)))

def layer_slot(layer):
    return int(layer.get('side','FRONT')=='BACK')

def face_layers(s,slot):
    return [lay for lay in s['images'] if layer_slot(lay)==slot]

def polys(g):
    if g.is_empty:return
    if g.geom_type=='Polygon':
        if g.area>1.e-8:yield g
    elif hasattr(g,'geoms'):
        for item in g.geoms:yield from polys(item)

def clean(g):
    if not g.is_valid:g=sh.make_valid(g)
    out=sh.union_all(list(polys(g)),grid_size=1e-5)
    return sh.orient_polygons(out)

def rings(g):
    for poly in polys(g):
        for ring in (poly.exterior,*poly.interiors):yield list(ring.coords)[:-1]

def triangles(poly):
    return [list(sh.orient_polygons(tri).exterior.coords)[:3] for tri in sh.get_parts(sh.constrained_delaunay_triangles(poly))]

def faces_of(poly):
    outline=list(poly.exterior.coords)[:-1]
    if len(outline)<=4 and not poly.interiors and poly.equals(poly.convex_hull):return [outline]
    return triangles(poly)

# Six linear spans per wave. The two shoulders per half-wave keep the
# maximum profile error below 0.033 of its amplitude, comparable to the
# former twelve equally spaced cosine samples, with no extra crest height.
COMPACT=((0.,1.),(.1007,.839),(.3993,-.839),(.5,-1.),(.6007,-.839),(.8993,.839))
LEGACY=tuple((i/12,math.cos(i*math.pi/6)) for i in range(12))

def wave_samples(s,low,high):
    # All fragments share the same continuous, phase-locked profile. Keep the
    # legacy samples for existing parts, including an unmodified clone source.
    profile=COMPACT if s.get('profile')=='compact' else LEGACY
    period=pitch(s);phase=s['phase']
    first=math.floor((low+phase)/period)
    last=math.floor((high+phase)/period)
    if (last-first)*len(profile)>30000:
        raise ValueError('楞芯太密，请缩小纸板或降低瓦楞密度')
    u,z=np.asarray(profile).T
    cycles=np.arange(first-1,last+2,dtype='d')
    x=((cycles[:,None]+u)*period-phase).ravel()
    y=np.tile(z,len(cycles))
    # Clip only the first and last spans. Both cutouts and whole blanks
    # interpolate at the actual boundary rather than starting a new wave.
    keep=(x>low+1.e-7)&(x<high-1.e-7)
    a,b=np.interp([low,high],x,y)
    return [low,*x[keep].tolist(),high],[float(a),*y[keep].tolist(),float(b)]

def straight_web(xs,zs,ymin,ymax,amp,web,point,face):
    # Each cross-section has four vertices. The two long surfaces stay
    # separate from the narrow exposed edges so only the core shades smooth.
    rows=[]
    for x,z in zip(xs,zs):
        lo=amp*z-web*.5;hi=amp*z+web*.5
        rows.append((point(x,ymin,lo),point(x,ymax,lo),point(x,ymin,hi),point(x,ymax,hi)))
    for a,b in zip(rows,rows[1:]):
        face((a[2],b[2],b[3],a[3]),3)
        face((a[1],b[1],b[0],a[0]),3)
    a,b=rows[0],rows[-1]
    face((a[1],a[0],a[2],a[3]),2)
    face((b[0],b[1],b[3],b[2]),2)
    # Merge coplanar rim segments only between adjacent extrema. Avoid
    # long thin n-gons across many periods and keep each channel open.
    start=0
    for i in range(1,len(rows)):
        if i!=len(rows)-1 and abs(zs[i])<1.:continue
        run=rows[start:i+1]
        face([r[0] for r in run]+[r[2] for r in reversed(run)],2)
        face([r[1] for r in reversed(run)]+[r[3] for r in run],2)
        start=i

def geometry(s):
    g=shape(s)
    if g.is_empty or g.area<.001:raise ValueError('纸板轮廓太小')
    if sh.get_num_coordinates(g)>18000:raise ValueError('线条过于复杂，请分几次裁切')
    w,h,t,unit=s['w'],s['h'],s['t'],s['unit']
    ply=min(t*.09,.28);web=min(t*.055,.18)
    low,ymin,high,ymax=g.bounds
    xs,zs=wave_samples(s,low,high)
    if s['shape'] and s.get('profile')=='compact':
        # A stored float pitch can miss a straight cut by a few millionths
        # of a millimetre. Snap such coincidences before clipping the core,
        # otherwise the thin sliver degenerates when the panel rotates.
        edges=np.unique(sh.get_coordinates(g)[:,0])
        xx=np.asarray(xs)
        idx=np.searchsorted(edges,xx).clip(1,len(edges)-1)
        a,b=edges[idx-1],edges[idx]
        closest=np.where(np.abs(a-xx)<np.abs(b-xx),a,b)
        xx=np.where(np.abs(closest-xx)<.00005,closest,xx)
        keep=np.r_[True,np.diff(xx)>0]
        xs=xx[keep].tolist();zs=np.asarray(zs)[keep].tolist()
    vertices=[];faces=[];materials=[];indices={}
    def point(x,y,z):
        key=(round(x,7),round(y,7),round(z,7))
        j=indices.get(key)
        if j is None:
            j=len(vertices);indices[key]=j
            vertices.append((x*unit,y*unit,z*unit))
        return j
    def face(ids,mat):
        ids=list(dict.fromkeys(ids))
        if len(ids)>2:
            faces.append(ids);materials.append(mat)
        if len(faces)>350000:raise ValueError('网格面数过多，请简化线条或缩小纸板')
    # Separate watertight solids for the two outer sheets and the fluted medium.
    for height,mat in [(t*.5-ply,0),(-t*.5,1)]:
        indices.clear()
        for p in polys(sh.orient_polygons(g)):
            for tri in faces_of(p):
                face([point(x,y,height+ply) for x,y in tri],mat)
                face([point(x,y,height) for x,y in tri[::-1]],mat)
            for ring in rings(p):
                for a,b in zip(ring,ring[1:]+ring[:1]):
                    face((point(*a,height),point(*b,height),point(*b,height+ply),point(*a,height+ply)),2)
    indices.clear()
    borders={}
    amp=(t-2*ply-web)*.5
    if not s['shape'] and s.get('profile')=='compact':
        straight_web(xs,zs,ymin,ymax,amp,web,point,face)
        return vertices,faces,materials
    def medium(v,up):
        x,y=v
        i=max(0,min(len(xs)-2,bisect_right(xs,x)-1))
        r=(x-xs[i])/(xs[i+1]-xs[i])
        z=amp*((1-r)*zs[i]+r*zs[i+1])
        return point(x,y,z+web*(.5 if up else -.5))
    def strip(top,outline):
        ids=[medium(v,top) for v in outline]
        face(ids if top else ids[::-1],3)
    def add(polyfaces,bounds):
        for f in polyfaces:strip(True,f);strip(False,f)
        for loop in bounds:
            for a,b in zip(loop,loop[1:]+loop[:1]):
                i,j=medium(a,False),medium(b,False)
                if i==j:continue
                key=(min(i,j),max(i,j))
                if key in borders:del borders[key]
                else:borders[key]=(i,j,medium(b,True),medium(a,True))
    if not s['shape']:
        for a,b in zip(xs,xs[1:]):
            r=[(a,ymin),(b,ymin),(b,ymax),(a,ymax)]
            add([r],[r])
    else:
        boundaries=np.asarray(xs)
        for i in range(0,len(boundaries)-1,256):
            part=boundaries[i:i+257]
            areas=sh.intersection(g,sh.box(part[:-1],ymin-1,part[1:],ymax+1))
            for item in sh.orient_polygons(areas):
                for p in polys(item):add(faces_of(p),rings(p))
    for ids in borders.values():face(ids,2)
    if not faces:raise ValueError('没有有效的纸板面')
    return vertices,faces,materials

def ink_nodes(node,link,tex,x,y,s,layer,pic,color):
    mapping=node('Mapping',x,y+390)
    mapping.vector_type='TEXTURE'
    flip=-1. if layer_slot(layer) else 1.
    mapping.inputs['Location'].default_value=(.5+flip*(layer['cx']-layer['w']/2)/s['w'],.5+(layer['cy']-layer['h']/2)/s['h'],0)
    mapping.inputs['Scale'].default_value=(flip*layer['w']/s['w'],layer['h']/s['h'],1)
    link(tex.outputs['UV'],mapping.inputs['Vector'])
    im=node('TexImage',x+210,y+390);im.extension='CLIP';im.image=pic
    link(mapping.outputs[0],im.inputs['Vector'])
    amount=node('Math',x+510,y+410);amount.operation='MULTIPLY';amount.inputs[1].default_value=layer['opacity']
    link(im.outputs['Alpha'],amount.inputs[0])
    mix=node('MixRGB',x+730,y+100);mix.blend_type=layer['mode'];mix['cb_print']=True
    link(amount.outputs[0],mix.inputs[0]);link(im.outputs[0],mix.inputs[2])
    if color.is_output:
        link(color,mix.inputs[1])
    else:mix.inputs[1].default_value=color.default_value
    return mix.outputs[0]

def overprint(base,s,layer=None):
    # Add one color layer to a private copy. Keep the user's paper shader,
    # roughness, custom nodes, existing layers and viewport color intact.
    if layer is None:layer=s['images'][-1]
    pic=bpy.data.images.get(layer['name'])
    if pic is None:raise ValueError('找不到印刷图片')
    m=base.copy()
    try:
        m.name='瓦楞纸板 · '+SLOTS[layer_slot(layer)]+' · 印刷'
        if 'cb_paper' in m:del m['cb_paper']
        nt=m.node_tree
        if not nt:raise ValueError('面纸材质没有可用的节点，已保留原材质')
        out=nt.get_output_node('ALL')
        socket=out.inputs['Surface'] if out else None
        surface=socket.links[0].from_node if socket and socket.is_linked else None
        if not surface or 'Base Color' not in surface.inputs:
            raise ValueError('面纸着色器无基础色输入，已保留原材质')
        target=surface.inputs['Base Color']
        old=target.links[0].from_socket if target.is_linked else target
        active=nt.nodes.active
        def node(kind,x,y):
            o=nt.nodes.new('ShaderNode'+kind);o.location=(x,y);return o
        x=surface.location.x-1060
        y=min(n.location.y for n in nt.nodes)-810.
        tex=node('TexCoord',x-220,y+390)
        ink=ink_nodes(node,nt.links.new,tex,x,y,s,layer,pic,old)
        nt.links.new(ink,target)
        if active:nt.nodes.active=active
        return m
    except Exception:
        bpy.data.materials.remove(m)
        raise

def paper(slot,s):
    imgs=face_layers(s,slot) if slot<2 else []
    key='瓦楞纸板 · '+SLOTS[slot]
    textured=pbr.enabled(s) or (slot<2 and P.kind(s)!=P.DEFAULT)
    if textured:key+=' · '+(P.CATALOG[P.kind(s)][0] if slot<2 else '原生纸浆')+' · '+pbr.quality(s)
    m=bpy.data.materials.new(key+(' · 印刷' if imgs else ''))
    if not imgs:m['cb_paper']=slot
    m.diffuse_color=COLORS[slot];m.use_nodes=True
    nt=m.node_tree;nt.nodes.clear()
    def node(kind,x,y):
        o=nt.nodes.new('ShaderNode'+kind);o.location=(x,y);return o
    link=nt.links.new
    tex=node('TexCoord',-900,0)
    noise=node('TexNoise',-670,40);noise.inputs['Scale'].default_value=2200.
    link(tex.outputs['Object'],noise.inputs['Vector'])
    ramp=node('ValToRGB',-395,45)
    for it,k in zip(ramp.color_ramp.elements,(.7,1.3)):
        it.color=(*(min(1.,v*k) for v in COLORS[slot][:3]),1.)
    link(noise.outputs['Fac'],ramp.inputs[0])
    color=ramp.outputs[0];x=0
    for layer in imgs:
        pic=bpy.data.images.get(layer['name'])
        if not pic:continue
        color=ink_nodes(node,link,tex,x,0,s,layer,pic,color);x+=950
    bs=node('BsdfPrincipled',x,0)
    link(color,bs.inputs['Base Color']);bs.inputs['Roughness'].default_value=.89
    out=node('OutputMaterial',x+340,0);link(bs.outputs[0],out.inputs[0])
    if textured:P.setup(m,s,slot)
    return m

def keep_rest(mesh,coords,s):
    # Use the original developed positions for the thickness projection
    # on cut edges, including pieces that have not yet been bent.
    from .foldmesh import REST
    if mesh.attributes.get(REST) is None:
        attr=mesh.attributes.new(REST,'FLOAT_VECTOR','POINT')
        attr.data.foreach_set('vector',np.asarray(coords/s['unit'],dtype='f').ravel())

def make_mesh(s,old=None,refresh=False):
    verts,faces,mats=geometry(s)
    mesh=bpy.data.meshes.new('瓦楞纸板')
    try:
        mesh.from_pydata(verts,[],faces)
        for i in range(4):
            if isinstance(old,bpy.types.Object):
                mat=old.material_slots[i].material if len(old.material_slots)>i else None
            else:mat=old.materials[i] if old and len(old.materials)>i else None
            if mat:mat=P.rescaled(mat,s)
            if mat and refresh and i<2:
                for layer in s['images'][-int(refresh):]:
                    if layer_slot(layer)==i:mat=overprint(mat,s,layer)
            mesh.materials.append(mat or paper(i,s))
        mesh.polygons.foreach_set('material_index',mats)
        if s.get('profile')=='compact':
            mesh.polygons.foreach_set('use_smooth',np.asarray(mats)==3)
        uv=mesh.uv_layers.new(name='纸面')
        inds=np.empty(len(mesh.loops),'i');mesh.loops.foreach_get('vertex_index',inds)
        coords=np.array(verts,dtype='f')[inds,:2]
        coords=coords/np.array([s['unit']*s['w'],s['unit']*s['h']],'f')+.5
        uv.uv.foreach_set('vector',coords.ravel())
        # UVs, prints, folds and flute phase belong to the original blank.
        # Offset only the Blender vertex coordinates, after generating UVs.
        if 'origin_mm' in s:
            keep_rest(mesh,np.asarray(verts),s)
            local=np.asarray(verts)-np.asarray(s['origin_mm'])*s['unit']
            mesh.vertices.foreach_set('co',local.astype('f').ravel())
        mesh.update()
        if s.get('folds'):
            from . import foldmesh
            foldmesh.rebuild(mesh,s)
        return mesh
    except Exception:
        bpy.data.meshes.remove(mesh);raise

def stamp(ob,s):
    ob[KEY]=json.dumps(s,separators=(',',':'),ensure_ascii=False)
    ob['cb_sheet_fingerprint']=fingerprint(ob.data)
    ob['长 mm']=round(s['w'],4);ob['宽 mm']=round(s['h'],4);ob['厚 mm']=round(s['t'],4)
    ob['瓦楞密度 (楞/100 mm)']=round(100/pitch(s),4)
    if 'bulk_density' in s:
        ob['表观密度 (g/cm³)']=s['bulk_density']
        ob['估算质量 (g)']=round(mass_g(shape(s).area,s['t'],s['bulk_density']),6)

def select(ctx,obj):
    for prev in getattr(ctx,'selected_objects',None) or [v for v in ctx.view_layer.objects if v.select_get()]:
        if prev!=obj:prev.select_set(False)
    obj.select_set(True);ctx.view_layer.objects.active=obj
    ctx.view_layer.update()

def swap(ob,mesh,s):
    prior=ob.data;ob.data=mesh
    for i,slot in enumerate(ob.material_slots):
        if i<2 and slot.link=='OBJECT':slot.material=mesh.materials[i]
    stamp(ob,s)
    if not prior.users:bpy.data.meshes.remove(prior)

def added(ctx,ob):
    # Existing selection and active object belong to the user.
    if ctx.view_layer.objects.active is None and not any(o.select_get() for o in ctx.view_layer.objects):
        ob.select_set(True)
        ctx.view_layer.objects.active=ob
    ctx.view_layer.update()

def create(ctx,s,matrix=None):
    mesh=make_mesh(s)
    ob=bpy.data.objects.new('瓦楞纸板',mesh)
    ctx.collection.objects.link(ob)
    if matrix is None:ob.location=ctx.scene.cursor.location
    else:ob.matrix_world=matrix
    stamp(ob,s);added(ctx,ob)
    return ob

def resize(ob,new_w,new_h,dx,dy):
    from . import joint
    s=check(ob);mat=ob.matrix_world.copy()
    motion=joint.Motion(ob,s)
    if s['shape']:
        g=affinity.scale(shape(s),xfact=new_w/s['w'],yfact=new_h/s['h'],origin=(0,0))
        s['shape']=sh.to_wkt(g,rounding_precision=7)
    for lay in s['images']:
        lay['cx']*=new_w/s['w'];lay['cy']*=new_h/s['h']
        lay['w']*=new_w/s['w'];lay['h']*=new_h/s['h']
    from . import foldmesh
    delta=foldmesh.rescale(s,new_w/s['w'],new_h/s['h'])
    s.update(w=new_w,h=new_h,phase=s['phase']+dx)
    mesh=make_mesh(s,ob)
    swap(ob,mesh,s)
    if not joint.attached(ob):
        ob.matrix_world=mat@Matrix.Translation(Vector((delta+(dx,dy,0.))*s['unit']))
    motion.follow(s)

def print_face(obj,s):
    # Do not change any shared mesh or material. Preserve custom UVs, existing
    # vertex data, and every material slot except the chosen paper face.
    check(obj)
    index=layer_slot(s['images'][-1])
    if len(obj.material_slots)<=index:raise ValueError('纸板缺少对应的纸面材质槽')
    base=obj.material_slots[index].material
    material=overprint(base,s) if base else paper(index,s)
    if obj.material_slots[index].link=='DATA' and (obj.data.users>1 or obj.data.library):
        obj.data=obj.data.copy()
    obj.material_slots[index].material=material
    obj[KEY]=json.dumps(s,separators=(',',':'),ensure_ascii=False)

def center_piece(mesh,part):
    """Move the pivot to the actual piece bounds, including folded thickness."""
    coords=np.empty((len(mesh.vertices),3),'f')
    mesh.vertices.foreach_get('co',coords.ravel())
    keep_rest(mesh,coords,s=part)
    center=(coords.min(axis=0).astype('d')+coords.max(axis=0))*.5
    part['origin_mm']=(np.asarray(part.get('origin_mm',(0.,0.,0.)))+center/part['unit']).tolist()
    coords-=center
    mesh.vertices.foreach_set('co',coords.ravel())
    mesh.update()
    return Vector(center)

def move_pivot(ob,delta):
    # Post-translate in mesh space. Keep signed scales and inherited shear,
    # and compensate the children so their world transforms do not move.
    if not delta.length_squared:return
    ob.location+=ob.matrix_basis.to_3x3()@delta
    inverse=Matrix.Translation(-delta)
    for child in ob.children:
        child.matrix_parent_inverse=inverse@child.matrix_parent_inverse

def cut(ctx,obj,s,matrix,mask,action,refresh=False,additive=False,separate=False,back=False):
    if obj:check(obj)
    base=shape(s);inside=clean(base.intersection(mask));outside=clean(base.difference(mask))
    if inside.area<.01:raise ValueError('裁切范围没有落在纸板上')
    if action=='HOLE' and outside.area<.01:raise ValueError('没有可保留的余料')
    def clip(geom):
        return dict(s,shape=sh.to_wkt(geom,rounding_precision=7))
    def fragments(geom,label):
        if not separate:return [(clip(geom),label)]
        pieces=sorted(polys(geom),key=lambda p:(p.bounds[0],-p.bounds[3]))
        if any(p.area<.001 for p in pieces):
            raise ValueError('有过小的独立区域，请清理细碎线条或选择整体裁切')
        return [(clip(p),label) for p in pieces]
    if action=='CLONE':
        plans=[(s,'瓦楞纸板')]+fragments(inside,'纸板 · 克隆')
    elif action=='HOLE':
        plans=fragments(outside,'纸板 · 余料')
    elif action=='BOTH' and outside.area>=.01:
        plans=[(clip(outside),'纸板 · 余料')]+fragments(inside,'纸板 · 切片')
    else:plans=fragments(inside,'纸板 · 切片')
    meshes=[]
    try:
        for i,(part,label) in enumerate(plans):
            if i==0 and obj and action=='CLONE' and not refresh:meshes.append(None)
            elif meshes:
                # Reuse already printed materials. Each part still gets
                # its own geometry, and future print edits copy the slot.
                meshes.append(make_mesh(part,meshes[0] if meshes[0] is not None else obj))
            else:meshes.append(make_mesh(part,obj,refresh))
        # Leave the source in clone mode and the original in a two-piece
        # cut alone. Every cut-out (including the first reused object in
        # ONLY / HOLE mode) receives its own independent pivot.
        preserve=action=='CLONE' or (action=='BOTH' and outside.area>=.01)
        shifts=[Vector((0.,0.,0.)) if i==0 and preserve else center_piece(mesh,part)
                for i,((part,label),mesh) in enumerate(zip(plans,meshes))]
    except Exception:
        for m in meshes:
            if m and not m.users:bpy.data.meshes.remove(m)
        raise
    target=next(iter(obj.users_collection),None) if obj else None
    target=target or ctx.collection or ctx.scene.collection
    spawned=[]
    try:
        for i,((part,label),mesh) in enumerate(zip(plans,meshes)):
            if i==0 and obj:continue
            item=bpy.data.objects.new(label,mesh);spawned.append(item)
            target.objects.link(item);stamp(item,part)
            shift=shifts[i].copy()
            if action=='CLONE' and i>=1:
                shift.z+=s['t']*s['unit']*(-1.5 if back else 1.5)
            item.matrix_world=matrix@Matrix.Translation(shift)
        if obj and meshes[0]:
            swap(obj,meshes[0],plans[0][0])
            move_pivot(obj,shifts[0])
    except Exception:
        for item in spawned:bpy.data.objects.remove(item,do_unlink=True)
        for mesh in meshes:
            if mesh and not mesh.users:bpy.data.meshes.remove(mesh)
        raise
    result=spawned[-1] if spawned else obj
    if obj and not additive:select(ctx,result)
    else:added(ctx,result)
    return result
