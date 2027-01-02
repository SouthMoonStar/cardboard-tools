# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared paper stock catalog, embedded textures and non-destructive slot edits."""
from functools import lru_cache
from pathlib import Path
import json
import zlib
import bpy
import bpy.utils.previews
import numpy as np
from . import baker, pbr

DEFAULT='PLAIN'
CATALOG={
    DEFAULT:('经典原纸','自然原浆 · 细密短纤维',0),
    'HONEY':('麦芽牛皮','细短纸纤维 · 暖金色',270),
    'COCOA':('深棕粗纤','交错的长纸浆纤维',310),
    'RECYCLED':('再生灰板','灰纸浆 · 斑驳碎屑',260),
    'IVORY':('象牙白卡','细腻柔和的浅色纸面',235),
    'RIBBED':('竖纹牛皮','平行辊压纹 · 暖棕色',256),
    'OAT':('燕麦麻纸','浅米纸浆 · 长纤维碎片',275),
    'DIAMOND':('菱格压纹','交叉斜纹 · 浮雕质感',288),
    'WORN':('旧箱折痕','不规则褶皱与深浅压痕',420),
    'BRICK':('砖红横纹','砖红染浆 · 水平细纹',245),
    'SAGE':('松绿布纹','纵横交织的亚麻纹路',300),
    'DENIM':('靛蓝斜纤','蓝色染浆 · 斜向纤维',350),
    'COAL':('炭黑细格','深色纸面 · 细格颗粒',325),
}
ROOT=Path(__file__).parent/'paper_assets'
_icons=None
_items=[]
def kind(s):
    value=s.get('stock',DEFAULT)
    return value if value in CATALOG else DEFAULT

def set_kind(spec,key):
    if key not in CATALOG:raise ValueError('找不到该纸板材质')
    if key==DEFAULT:spec.pop('stock',None)
    else:spec['stock']=key

def repeat(s):
    if pbr.enabled(s):return pbr.mapping(s,kind(s))[:2]
    size=CATALOG[kind(s)][2] or 1
    return s['w']/size,s['h']/size

def path(key):return ROOT/(key.lower()+'.png')

@lru_cache(maxsize=3)
def tile(key):
    # The offline generator writes a single indexed 1024x1024 PNG with
    # unfiltered rows. Read these assets without adding images to the scene.
    if key==DEFAULT:
        gray=np.random.default_rng(100).normal(0,4,(512,512,1))
        return np.clip(np.array([199,149,100])+gray,0,255).astype('uint8')
    raw=path(key).read_bytes()
    palette=np.frombuffer(raw,'uint8',768,raw.index(b'PLTE')+4).reshape(256,3)
    offset=raw.index(b'IDAT',809)
    idx=np.frombuffer(zlib.decompress(raw[offset+4:]),'uint8').reshape(1024,1025)[:,1:]
    return palette[idx[::-1]]

@lru_cache(maxsize=13)
def sample_pixels(key):
    return baker.pixels(baker.ROOT/'previews'/(key+'.png'))

def swatch(key):
    return sample_pixels(key).astype('f')/255.

def items(self,ctx):
    return _items

def register():
    global _icons
    _items.clear()
    if not bpy.app.background:_icons=bpy.utils.previews.new()
    for index,(key,(label,desc,_)) in enumerate(CATALOG.items()):
        icon=0
        if _icons is not None:
            p=_icons.new(key)
            rgba=np.ones((128,128,4),'f')
            rgba[:,:,:3]=swatch(key).reshape(128,4,128,4,3).mean(axis=(1,3))
            p.image_size=(128,128);p.image_pixels_float=rgba.ravel()
            p.icon_size=(32,32);p.icon_pixels_float=rgba.reshape(32,4,32,4,4).mean(axis=(1,3)).ravel()
            icon=p.icon_id
        _items.append((key,label,desc,icon,index))
    tile.cache_clear()

def unregister():
    global _icons
    if _icons is not None:bpy.utils.previews.remove(_icons)
    _icons=None;_items.clear();tile.cache_clear();sample_pixels.cache_clear();pbr.canvas.cache_clear()

def selector(ui,owner):
    row=ui.row(align=False)
    row.use_property_split=False
    row.template_icon_view(owner,'stock',show_labels=True,scale=3.1,scale_popup=4.45)
    info=row.column();info.alignment='CENTER'
    key=owner.stock or DEFAULT
    info.label(text='材质类型   ·   '+CATALOG[key][0])
    info.label(text='点击样本预览 13 种纸纹',icon='IMAGE_DATA')
    ui.row().prop(owner,'quality',expand=True)



def base_target(nt):
    out=nt.get_output_node('ALL')
    link=out.inputs.get('Surface') if out else None
    bs=link.links[0].from_node if link and link.is_linked else None
    if not bs or 'Base Color' not in bs.inputs:raise ValueError('未找到面纸基础色，已保留现有材质')
    target=bs.inputs['Base Color']
    # Follow only our print layers, including the untagged 1.9.x nodes.
    visited=set()
    while target.is_linked:
        n=target.links[0].from_node
        if n.type!='MIX_RGB' or n in visited:break
        visited.add(n)
        if not n.get('cb_print'):
            fac=n.inputs[0];color=n.inputs[2]
            if not (fac.is_linked and color.is_linked and color.links[0].from_node.type=='TEX_IMAGE'):break
            im=color.links[0].from_node
            factor=fac.links[0].from_node
            if factor.type!='MATH' or factor.operation!='MULTIPLY' or not factor.inputs[0].is_linked:break
            if factor.inputs[0].links[0].from_node!=im:break
        target=n.inputs[1]
    return target

def setup(mat,s,slot):
    key=kind(s) if slot<2 else ('EDGE' if slot==2 else 'CORE')
    pbr.setup(mat,s,key,slot,base_target)

def rescaled(mat,s):
    stock=mat.get('cb_stock')
    if mat.get('cb_surface')==pbr.VERSION and stock in baker.SIZES:
        desired=pbr.mapping(s,stock)
    elif kind(s)!=DEFAULT:desired=(*repeat(s),1.)
    else:return mat
    scale=next((n for n in mat.node_tree.nodes if n.get('cb_role')=='scale'),None) if mat.node_tree else None
    if scale and any(abs(a-b)>1e-5 for a,b in zip(scale.inputs['Scale'].default_value,desired)):
        mat=mat.copy()
        mat.node_tree.nodes[scale.name].inputs['Scale'].default_value=desired
    return mat

def replace(boards,key,quality=None):
    # Stage all changes before touching a material slot. Never regenerate
    # geometry, remap UVs, reset transforms, or edit a material used elsewhere.
    from . import sheet as S, solid
    plans=[];created=[];touched=[]
    try:
        for ob in boards:
            if not S.is_board(ob) or ob.library or ob.mode!='OBJECT':
                raise ValueError('请选择物体模式下的本地纸板')
            s=S.read(ob)
            size=quality or pbr.quality(s)
            if key==kind(s) and pbr.enabled(s) and pbr.quality(s)==size:continue
            set_kind(s,key);pbr.mark(s,size)
            if len(ob.material_slots)<2:raise ValueError('缺少正面或反面材质槽')
            slots=[]
            for i in (0,1):
                slot=ob.material_slots[i];mat=slot.material
                if mat is None:raise ValueError('缺少面纸材质，未执行替换')
                copy=mat.copy();created.append(copy)
                if 'cb_paper' in copy:del copy['cb_paper']
                setup(copy,s,i)
                copy.name='纸板 · '+CATALOG[key][0]+(' · 正面' if i==0 else ' · 反面')
                slots.append((i,slot.link,mat,copy))
            plans.append((ob,ob[S.KEY],json.dumps(s,separators=(',',':'),ensure_ascii=False),slots))
        for ob,prev,new,slots in plans:
            touched.append((ob,prev,slots))
            for i,link,mat,copy in slots:
                slot=ob.material_slots[i]
                if link=='DATA' and (ob.data.users>1 or ob.data.library):slot.link='OBJECT'
                slot.material=copy
            ob[S.KEY]=new
            ob.update_tag(refresh={'DATA'});solid.invalidate(ob.data)
    except Exception:
        for ob,prev,slots in reversed(touched):
            for i,link,material,_ in slots:
                slot=ob.material_slots[i]
                if slot.link!=link:slot.link=link
                if slot.material!=material:slot.material=material
            ob[S.KEY]=prev
        for mat in created:
            if not mat.users:bpy.data.materials.remove(mat)
        raise
    return len(plans)
