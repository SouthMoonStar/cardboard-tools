# SPDX-License-Identifier: GPL-3.0-or-later
"""Prints in Workbench solid view, without touching viewport shading or lights."""
from functools import lru_cache
import json
import bpy
import gpu
import numpy as np
from gpu_extras.batch import batch_for_shader
from . import drawing as D, sheet as S, paperlib as P

_handle=None
_shader=None
_cache={}
_warned=False

@lru_cache(maxsize=100)
def read_only_spec(raw):
    return json.loads(raw)

def invalidate(mesh=None):
    if mesh is None:
        _cache.clear();read_only_spec.cache_clear()
    else:_cache.pop(mesh.as_pointer(),None)

def register():
    global _handle
    if not bpy.app.background and _handle is None:
        _handle=bpy.types.SpaceView3D.draw_handler_add(draw,(),'WINDOW','POST_VIEW')

def unregister():
    global _handle,_shader
    if _handle is not None:bpy.types.SpaceView3D.draw_handler_remove(_handle,'WINDOW')
    _handle=None;_shader=None;invalidate()

def shader():
    iface=gpu.types.GPUStageInterfaceInfo('cb_print_uv')
    iface.smooth('VEC2','uv')
    iface.smooth('VEC2','sheetUV')
    info=gpu.types.GPUShaderCreateInfo()
    info.push_constant('MAT4','mvp')
    info.push_constant('VEC4','rect')
    info.push_constant('VEC4','params')
    info.push_constant('VEC3','paper')
    info.sampler(0,'FLOAT_2D','ink')
    info.sampler(1,'FLOAT_2D','ground')
    info.push_constant('VEC2','repeats')
    info.vertex_in(0,'VEC3','pos')
    info.vertex_in(1,'VEC2','st')
    info.vertex_out(iface);info.fragment_out(0,'VEC4','frag')
    info.vertex_source("""
    void main(){
        gl_Position=mvp*vec4(pos,1.0);
        gl_Position.z-=0.000002*gl_Position.w;
        uv=(st-vec2(0.5)-rect.xy)/rect.zw+vec2(0.5);
        sheetUV=vec2(params.w<0.0?1.0-st.x:st.x,st.y)*repeats;
    }""")
    info.fragment_source("""
    void main(){
        vec3 base=paper;
        vec2 paperUV=sheetUV;
        float drift=abs(params.w)-1.0;
        if(drift>0.0){
            paperUV.x+=drift*(cos(1.73*max(0.0,paperUV.y-1.0))-1.0);
            paperUV.y+=drift*(cos(1.51*max(0.0,paperUV.x-1.0))-1.0);
        }
        if(params.w!=0.0) base=textureGrad(ground,fract(paperUV),dFdx(paperUV),dFdy(paperUV)).rgb;
        if(params.y<0.0){ frag=vec4(base,0.87);return; }
        if(any(lessThan(uv,vec2(0)))||any(greaterThan(uv,vec2(1)))) discard;
        vec4 pix=texture(ink,uv);
        float a=pix.a*params.x;
        if(a<0.0001) discard;
        vec3 c=pix.rgb;
        if(params.z>0.5)c/=max(pix.a,0.0001);
        int mode=int(params.y+0.5);
        if(mode==0)c*=base;
        if(mode==2)c=1.0-(1.0-base)*(1.0-c);
        if(mode==3)c=mix(2.0*base*c,1.0-2.0*(1.0-base)*(1.0-c),step(0.5,base));
        if(mode==4)c=min(base,c);
        if(mode==5)c=max(base,c);
        frag=vec4(c,a);
    }""")
    return gpu.shader.create_from_info(info)

def surface(mesh,slot=0):
    if not mesh.uv_layers.active:return
    tris=[t for t in mesh.loop_triangles if t.material_index==slot]
    if not tris:return
    coords=np.empty((len(mesh.vertices),3),'f')
    mesh.vertices.foreach_get('co',coords.ravel())
    uv=np.empty((len(mesh.loops),2),'f')
    mesh.uv_layers.active.uv.foreach_get('vector',uv.ravel())
    vi=[v for t in tris for v in t.vertices]
    li=[i for t in tris for i in t.loops]
    # Pick the exterior using UV winding, independent of folding and
    # object transforms. Back artwork is laid out in flipped face space.
    st=uv[li].reshape(-1,3,2)
    a=st[:,1]-st[:,0];b=st[:,2]-st[:,0]
    outside=(a[:,0]*b[:,1]-a[:,1]*b[:,0])*(-1 if slot else 1)>0
    xyz=coords[vi].reshape(-1,3,3)[outside].reshape(-1,3)
    uv=st[outside].reshape(-1,2)
    if slot:uv[:,0]=1.-uv[:,0]
    return batch_for_shader(_shader,'TRIS',{'pos':xyz,'st':uv})

def draw():
    global _shader,_warned
    c=bpy.context
    if c.space_data.shading.type!='SOLID' or not c.region_data:return
    blend=gpu.state.blend_get();mask=gpu.state.depth_mask_get();depth=gpu.state.depth_test_get()
    try:
        for ob in c.visible_objects:
            if not S.is_board(ob) or ob.mode!='OBJECT' or ob.display_type in ('WIRE','BOUNDS'):continue
            if ob.modifiers or ob.data.shape_keys:continue
            raw=ob[S.KEY]
            if '"images":[]' in raw and '"stock"' not in raw and '"paper_v"' not in raw:continue
            mesh=ob.data;key=mesh.as_pointer()
            # Linked objects may have different prints and stocks. Share
            # geometry batches without replacing them every time we draw a copy.
            s=read_only_spec(raw)
            textured=P.pbr.enabled(s) or P.kind(s)!=P.DEFAULT
            slots=(0,1) if textured else sorted({S.layer_slot(layer) for layer in s['images']})
            if not slots:continue
            if _shader is None:_shader=shader()
            tag=(ob.get('cb_sheet_fingerprint'),len(mesh.vertices))
            entry=_cache.get(key)
            if not entry or entry[0]!=tag:
                if len(_cache)>100:invalidate()
                _cache[key]=entry=tag,{}
            batches=entry[1]
            gpu.state.depth_mask_set(False)
            gpu.state.depth_test_set('LESS_EQUAL')
            _shader.bind()
            _shader.uniform_float('mvp',c.region_data.perspective_matrix@ob.matrix_world)
            rx,ry=P.repeat(s)
            if P.pbr.enabled(s):
                scale=ob.matrix_world.to_scale()
                rx*=abs(scale.x);ry*=abs(scale.y)
            _shader.uniform_float('repeats',(rx,ry))
            drift=P.pbr.DRIFT.get(P.kind(s),0.) if P.pbr.enabled(s) else 0.
            gpu.state.blend_set('ALPHA')
            for slot in slots:
                if slot not in batches:batches[slot]=surface(mesh,slot)
                batch=batches[slot]
                if not batch:continue
                mat=ob.material_slots[slot].material if len(ob.material_slots)>slot else None
                _shader.uniform_float('paper',tuple(mat.diffuse_color[:3]) if mat else S.COLORS[slot][:3])
                base=None
                if textured and mat and mat.node_tree:
                    img=next((n.image for n in mat.node_tree.nodes if n.get('cb_role')=='tile' and n.image),None)
                    if img:base=gpu.texture.from_image(img)
                # Encode side in the sign and drift in the magnitude to keep
                # the solid shader within Vulkan's minimum push-constant limit.
                flag=(-1. if slot else 1.)*(1.+drift) if base else 0.
                if base:
                    _shader.uniform_sampler('ground',base)
                    _shader.uniform_sampler('ink',base)
                    _shader.uniform_float('rect',(0.,0.,1.,1.))
                    _shader.uniform_float('params',(1.,-1.,0.,flag))
                    batch.draw(_shader)
                for layer in S.face_layers(s,slot):
                    image=bpy.data.images.get(layer['name'])
                    if not image:continue
                    tex=gpu.texture.from_image(image)
                    _shader.uniform_sampler('ground',base if base else tex)
                    _shader.uniform_sampler('ink',tex)
                    mode=float(list(D.MODES).index(layer['mode']))
                    _shader.uniform_float('params',(layer['opacity'],mode,float(image.alpha_mode=='PREMUL'),flag))
                    _shader.uniform_float('rect',(layer['cx']/s['w'],layer['cy']/s['h'],layer['w']/s['w'],layer['h']/s['h']))
                    batch.draw(_shader)
    except Exception:
        if not _warned:
            import traceback
            _warned=True;traceback.print_exc()
    finally:
        gpu.state.depth_test_set(depth);gpu.state.depth_mask_set(mask);gpu.state.blend_set(blend)
