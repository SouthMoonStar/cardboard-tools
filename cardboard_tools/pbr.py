# SPDX-License-Identifier: GPL-3.0-or-later
"""Paper shading, with scratch bakes and embedded per-file texture sharing."""
from functools import lru_cache
from pathlib import Path
import bpy
from . import baker

VERSION=2
QUALITY=tuple((x,x,'从 4096 原生高度场生成 '+x+' 贴图') for x in ('1K','2K','4K'))
def quality(s):return s.get('paper_size','2K')
def mark(s,size):
    if size not in {'1K','2K','4K'}:raise ValueError('未知贴图分辨率')
    s.update(paper_v=VERSION,paper_size=size)
def enabled(s):return s.get('paper_v')==VERSION
def scratch():
    return Path(bpy.app.tempdir)/'cardboard-surfaces-v2'

@lru_cache(maxsize=3)
def canvas(key):
    return baker.pixels(baker.ROOT/'canvas'/(key+'.png'))

def images(key,size):
    n=int(size[0])*1024
    desc=f'CB.P{VERSION}.{key}.{size}.'
    found={}
    for pic in bpy.data.images:
        tag=pic.get('cb_bake','')
        if not isinstance(tag,str) or not tag.startswith(desc) or pic.is_dirty or pic.library:continue
        name=tag[len(desc):]
        if pic.packed_file and pic.colorspace_settings.name==('sRGB' if name=='BaseColor' else 'Non-Color'):
            found[name]=pic
    if all(k in found for k in baker.RUNTIME):return found
    paths=baker.files(scratch(),key,n)
    for channel,path in paths.items():
        if channel in found:continue
        pic=bpy.data.images.load(str(path),check_existing=False)
        try:
            pic.colorspace_settings.name='sRGB' if channel=='BaseColor' else 'Non-Color'
            pic['cb_bake']=desc+channel
            if channel=='BaseColor':pic['cb_tile_v2']=key
            pic.name=path.name
            pic.filepath_raw='//cardboard_textures/'+path.name
            raw=path.read_bytes()
            pic.pack(data=raw,data_len=len(raw))
            found[channel]=pic
        except Exception:
            bpy.data.images.remove(pic);raise
    return found

def mapping(s,key):
    size=baker.SIZES[key]
    rx,ry=s['w']/size,s['h']/size
    if key=='CORE':
        from .sheet import pitch
        t=s['t'];a=(t-2*min(.09*t,.28)-min(.055*t,.18))*.5
        # Account for the extra length of each slope of a fluted web.
        slope=2*a/pitch(s)
        rx*=4*((.1007**2+(.0805*slope)**2)**.5)+2*((.2986**2+(.839*slope)**2)**.5)
    if key=='EDGE':return 1/size,1/size,1/size
    return rx,ry,1.

def scale_group():
    # Measuring the three transformed basis vectors works with a scaled
    # parent too. It needs no per-object drivers or UV changes.
    for g in bpy.data.node_groups:
        if g.bl_idname=='ShaderNodeTree' and g.get('cb_paper_scale')==VERSION:return g
    g=bpy.data.node_groups.new('纸纹 · 实际比例','ShaderNodeTree')
    g.interface.new_socket(name='展开坐标',in_out='INPUT',socket_type='NodeSocketVector')
    g.interface.new_socket(name='纸纹坐标',in_out='OUTPUT',socket_type='NodeSocketVector')
    def node(name,x,y):
        n=g.nodes.new(name);n.location=(x,y);n.select=False;return n
    link=g.links.new
    inp=node('NodeGroupInput',-120,220)
    out=node('NodeGroupOutput',410,80)
    xyz=node('ShaderNodeCombineXYZ',-120,0)
    for i,axis in enumerate('XYZ'):
        v=node('ShaderNodeVectorTransform',-620,-260*i)
        v.vector_type='VECTOR';v.convert_from='OBJECT';v.convert_to='WORLD'
        v.label='局部 '+axis+' 轴'
        v.inputs[0].default_value=tuple(float(i==j) for j in range(3))
        length=node('ShaderNodeVectorMath',-374,-260*i);length.operation='LENGTH'
        link(v.outputs[0],length.inputs[0]);link(length.outputs['Value'],xyz.inputs[i])
    mul=node('ShaderNodeVectorMath',143,80);mul.operation='MULTIPLY'
    link(inp.outputs[0],mul.inputs[0]);link(xyz.outputs[0],mul.inputs[1]);link(mul.outputs[0],out.inputs[0])
    g['cb_paper_scale']=VERSION
    return g

# Two consecutive shears, each with determinant one. The first tile and
# manufactured patterns are exact. Texture lookup in the canvas and
# Workbench uses the same continuous functions of the flat UV coordinates.
DRIFT={'PLAIN':.098,'HONEY':.077,'COCOA':.113,'RECYCLED':.119,
       'IVORY':.045,'OAT':.112,'WORN':.155}
def drift_group():
    for g in bpy.data.node_groups:
        if g.bl_idname=='ShaderNodeTree' and g.get('cb_paper_drift')==VERSION:return g
    g=bpy.data.node_groups.new('纸纹 · 纤维分布','ShaderNodeTree')
    g.interface.new_socket(name='平铺坐标',in_out='INPUT',socket_type='NodeSocketVector')
    g.interface.new_socket(name='错位幅度',in_out='INPUT',socket_type='NodeSocketFloat')
    g.interface.new_socket(name='纸纹坐标',in_out='OUTPUT',socket_type='NodeSocketVector')
    def node(kind,x,y):
        n=g.nodes.new(kind);n.location=(x,y);n.select=False;return n
    link=g.links.new
    inputs=node('NodeGroupInput',-1740,0)
    separate=node('ShaderNodeSeparateXYZ',-1540,0)
    link(inputs.outputs[0],separate.inputs[0])
    def shift(base,across,rate,y):
        def op(kind,src,b,i):
            n=node('ShaderNodeMath',-1330+189*i,y);n.operation=kind
            link(src,n.inputs[0])
            if isinstance(b,float):n.inputs[1].default_value=b
            elif b is not None:link(b,n.inputs[1])
            return n.outputs[0]
        a=op('SUBTRACT',across,1.,0)
        a=op('MAXIMUM',a,0.,1)
        a=op('MULTIPLY',a,rate,2)
        a=op('COSINE',a,None,3)
        a=op('SUBTRACT',a,1.,4)
        a=op('MULTIPLY',a,inputs.outputs[1],5)
        return op('ADD',base,a,6)
    u=shift(separate.outputs[0],separate.outputs[1],1.73,0)
    v=shift(separate.outputs[1],u,1.51,-320)
    xyz=node('ShaderNodeCombineXYZ',90,0);link(u,xyz.inputs[0]);link(v,xyz.inputs[1])
    link(xyz.outputs[0],node('NodeGroupOutput',315,0).inputs[0])
    g['cb_paper_drift']=VERSION
    return g

def setup(mat,s,key,slot,base_target):
    from . import paperlib as P
    size=quality(s)
    nt=mat.node_tree
    if not nt:raise ValueError('材质没有可编辑的节点，已保留原材质')
    nodes=nt.nodes;link=nt.links.new;active=nodes.active
    roles={n.get('cb_role'):n for n in nodes if n.get('cb_role')}
    out=nt.get_output_node('ALL')
    surf=out.inputs.get('Surface') if out else None
    bs=surf.links[0].from_node if surf and surf.is_linked else None
    if not bs or 'Base Color' not in bs.inputs:
        raise ValueError('未找到可编辑的面纸着色器，已保留原材质')
    pics=images(key,size)
    if 'fiber' not in roles:
        target=base_target(nt)
        x=bs.location.x-420;y=min(n.location.y for n in nodes)-810
        def add(kind,dx,dy,role,label,width=166):
            n=nodes.new('ShaderNode'+kind);n.location=(x+dx,y+dy)
            n['cb_role']=role;n.label=label;n.select=False;n.width=width;roles[role]=n
            return n
        if 'paper' not in roles:
            old=target.links[0].from_socket if target.is_linked else None
            uv=add('TexCoord',-1520,0,'uv','原始纸面坐标')
            scale=add('Mapping',-1280,0,'scale','物理尺寸 · 平铺')
            if key=='EDGE':
                # Flat XY UVs collapse on the thin vertical cut walls. Use
                # a projection in rest millimetres without writing a UV layer.
                rest=add('Attribute',-2310,-460,'rest','折弯前的坐标');rest.attribute_name='cb_rest_mm'
                mill=add('VectorMath',-2310,0,'mm','物体坐标 → 毫米');mill.operation='SCALE'
                link(uv.outputs['Object'],mill.inputs[0]);mill.inputs['Scale'].default_value=1/s['unit']
                test=add('VectorMath',-2070,-520,'detect','检测折弯坐标');test.operation='LENGTH'
                link(rest.outputs['Vector'],test.inputs[0])
                gt=add('Math',-1870,-520,'has','折弯网格');gt.operation='GREATER_THAN';gt.inputs[1].default_value=.000001
                link(test.outputs['Value'],gt.inputs[0])
                switch=add('MixRGB',-1640,-520,'space','物体 / 展开');switch.use_clamp=False
                link(gt.outputs[0],switch.inputs[0]);link(mill.outputs[0],switch.inputs[1]);link(rest.outputs['Vector'],switch.inputs[2])
                separate=add('SeparateXYZ',-1440,-540,'xyz','层厚分量')
                link(switch.outputs[0],separate.inputs[0])
                lift=add('VectorMath',-1240,-560,'lift','厚度方向投影');lift.operation='SCALE'
                lift.inputs[0].default_value=(.73,.69,0.)
                link(separate.outputs['Z'],lift.inputs['Scale'])
                combine=add('VectorMath',-1020,-560,'project','裁切边独立投影');combine.operation='ADD'
                link(lift.outputs[0],combine.inputs[0]);link(switch.outputs[0],combine.inputs[1])
                uv.location.x=x-2560;scale.location=(x-795,y-540)
                link(combine.outputs[0],scale.inputs[0])
            else:link(uv.outputs['UV'],scale.inputs['Vector'])
            tile=add('TexImage',-555,0,'tile','基础颜色 · sRGB',250)
            link(scale.outputs[0],tile.inputs[0])
            switch=add('MixRGB',12,0,'paper','原底色 / 纸纹')
            link(tile.outputs[0],switch.inputs[2])
            if old:link(old,switch.inputs[1])
            else:switch.inputs[1].default_value=target.default_value
            link(switch.outputs[0],target)
        else:
            # Keep the existing 1.10 base-colour switch beneath all print layers.
            scale=roles['scale'];tile=roles['tile']
        coords=scale.inputs['Vector']
        if key=='EDGE':
            fixed=add('Group',-1640,-802,'density','实际比例');fixed.node_tree=scale_group()
            link(roles['space'].outputs[0],fixed.inputs[0])
            link(fixed.outputs[0],roles['xyz'].inputs[0])
            link(fixed.outputs[0],roles['project'].inputs[1])
        elif coords.is_linked:
            fixed=add('Group',-1295,0,'density','实际比例');fixed.node_tree=scale_group()
            scale.location=(x-1055,y)
            roles['uv'].location=(x-1545,y)
            link(coords.links[0].from_socket,fixed.inputs[0]);link(fixed.outputs[0],coords)
            if roles['tile'].location.y!=y:
                roles['tile'].location=(x-555,y);roles['paper'].location=(x+12,y)
        for role,at,label in [('rough',-330,'粗糙度 · Non-Color'),('fiber',-665,'微纤维 · OpenGL'),('relief',-1000,'压纹高度 · 16 bit')]:
            tex=add('TexImage',-555,at,role,label,250)
            link(scale.outputs[0],tex.inputs['Vector'])
        if slot<2:
            drift=add('Group',-805,-125,'drift','纸纹 · 大幅面错位',192)
            drift.node_tree=drift_group()
            link(scale.outputs[0],drift.inputs[0])
            for role in ('tile','fiber','rough','relief'):
                tex=roles[role]
                if tex.inputs[0].is_linked and tex.inputs[0].links[0].from_node==scale:
                    link(drift.outputs[0],tex.inputs[0])
        normal=add('NormalMap',-252,-665,'tangent','微观法线 · +Y')
        normal.space='TANGENT'
        link(roles['fiber'].outputs[0],normal.inputs['Color'])
        bump=add('Bump',12,-958,'relief_mix','宏观与中观 · 毫米')
        bump.inputs['Distance'].default_value=1.024*s['unit']
        link(roles['relief'].outputs[0],bump.inputs['Height'])
        if key!='EDGE':
            link(normal.outputs[0],bump.inputs['Normal'])
        else:
            # A cut wall has degenerate surface UV tangents. Recover the high
            # band in screen space from the scalar height for this slot.
            roles['fiber'].label='纤维法线 · 供导出（裁边使用完整高度）'
        if 'Roughness' in bs.inputs:
            rough=bs.inputs['Roughness']
            ratio=add('Math',-252,-330,'ratio','纸纹 / 基准粗糙度')
            ratio.operation='DIVIDE';link(roles['rough'].outputs[0],ratio.inputs[0]);ratio.inputs[1].default_value=.89
            mul=add('Math',12,-330,'finish','保留原粗糙度调节');mul.operation='MULTIPLY';mul.use_clamp=True
            if rough.is_linked:link(rough.links[0].from_socket,mul.inputs[0])
            else:mul.inputs[0].default_value=rough.default_value
            link(ratio.outputs[0],mul.inputs[1]);link(mul.outputs[0],rough)
        if 'Normal' in bs.inputs:
            socket=bs.inputs['Normal']
            if socket.is_linked:
                # Compose existing normal perturbation with the new paper detail.
                geo=add('NewGeometry',-251,-1400,'geometry','几何法线')
                delta=add('VectorMath',12,-1400,'delta','已有法线偏差');delta.operation='SUBTRACT'
                link(socket.links[0].from_socket,delta.inputs[0]);link(geo.outputs['Normal'],delta.inputs[1])
                plus=add('VectorMath',236,-1150,'sum','叠加用户法线');plus.operation='ADD'
                link(bump.outputs[0],plus.inputs[0]);link(delta.outputs[0],plus.inputs[1])
                unit=add('VectorMath',460,-1150,'unit','单位法线');unit.operation='NORMALIZE'
                link(plus.outputs[0],unit.inputs[0]);link(unit.outputs[0],socket)
            else:link(bump.outputs[0],socket)
        if 'cb_initial_color' not in mat:mat['cb_initial_color']=list(mat.diffuse_color)
    for role,ch in [('tile','BaseColor'),('fiber','FiberGL'),('rough','Roughness'),('relief','Relief')]:
        roles[role].image=pics[ch]
    if 'drift' in roles:roles['drift'].inputs[1].default_value=DRIFT.get(key,0.)
    roles['paper'].inputs[0].default_value=1.
    roles['scale'].inputs['Scale'].default_value=mapping(s,key)
    mat['cb_stock']=key;mat['cb_surface']=VERSION;mat['cb_quality']=size
    if active:nodes.active=active
    rgb=canvas(key)[::8,::8].mean(axis=(0,1))/255.
    mat.diffuse_color=(*(((rgb+.055)/1.055)**2.4),mat.diffuse_color[3])
