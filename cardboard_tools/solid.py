# SPDX-License-Identifier: GPL-3.0-or-later
"""Prints in Workbench solid view, without touching viewport shading or lights."""
import bpy
import gpu
import numpy as np
from gpu_extras.batch import batch_for_shader
from . import drawing as D, sheet as S

_handle=None
_shader=None
_cache={}
_warned=False

def invalidate(mesh=None):
    if mesh is None:_cache.clear()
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
    info=gpu.types.GPUShaderCreateInfo()
    info.push_constant('MAT4','mvp')
    info.push_constant('VEC4','rect')
    info.push_constant('VEC4','params')
    info.push_constant('VEC3','paper')
    info.sampler(0,'FLOAT_2D','ink')
    info.vertex_in(0,'VEC3','pos')
    info.vertex_in(1,'VEC2','st')
    info.vertex_out(iface);info.fragment_out(0,'VEC4','frag')
    info.vertex_source("""
    void main(){
        gl_Position=mvp*vec4(pos,1.0);
        gl_Position.z-=0.000002*gl_Position.w;
        uv=(st-vec2(0.5)-rect.xy)/rect.zw+vec2(0.5);
    }""")
    info.fragment_source("""
    void main(){
        if(any(lessThan(uv,vec2(0)))||any(greaterThan(uv,vec2(1)))) discard;
        vec4 pix=texture(ink,uv);
        float a=pix.a*params.x;
        if(a<0.0001) discard;
        vec3 c=pix.rgb;
        if(params.z>0.5)c/=max(pix.a,0.0001);
        int mode=int(params.y+0.5);
        if(mode==0)c*=paper;
        if(mode==2)c=1.0-(1.0-paper)*(1.0-c);
        if(mode==3)c=mix(2.0*paper*c,1.0-2.0*(1.0-paper)*(1.0-c),step(0.5,paper));
        if(mode==4)c=min(paper,c);
        if(mode==5)c=max(paper,c);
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
            if '"images":[]' in raw:continue
            mesh=ob.data;key=mesh.as_pointer()
            tag=(raw,ob.get('cb_sheet_fingerprint'),len(mesh.vertices))
            entry=_cache.get(key)
            if not entry or entry[0]!=tag:
                s=S.read(ob)
                if not s['images']:continue
                if _shader is None:_shader=shader()
                if len(_cache)>100:invalidate()
                batches={slot:surface(mesh,slot) for slot in {S.layer_slot(layer) for layer in s['images']}}
                _cache[key]=entry=tag,s,batches
            _,s,batches=entry
            gpu.state.depth_mask_set(False)
            gpu.state.depth_test_set('LESS_EQUAL')
            _shader.bind()
            _shader.uniform_float('mvp',c.region_data.perspective_matrix@ob.matrix_world)
            for layer in s['images']:
                slot=S.layer_slot(layer);batch=batches[slot]
                if not batch:continue
                mat=ob.material_slots[slot].material if len(ob.material_slots)>slot else None
                _shader.uniform_float('paper',tuple(mat.diffuse_color[:3]) if mat else S.COLORS[slot][:3])
                image=bpy.data.images.get(layer['name'])
                if not image:continue
                mode=layer['mode']
                # Blender draws overlay handlers into a separate transparent
                # buffer, so destination multiplication would erase the ink.
                gpu.state.blend_set('ALPHA')
                _shader.uniform_sampler('ink',gpu.texture.from_image(image))
                _shader.uniform_float('params',(layer['opacity'],float(list(D.MODES).index(mode)),float(image.alpha_mode=='PREMUL'),0.))
                _shader.uniform_float('rect',(layer['cx']/s['w'],layer['cy']/s['h'],layer['w']/s['w'],layer['h']/s['h']))
                batch.draw(_shader)
    except Exception:
        if not _warned:
            import traceback
            _warned=True;traceback.print_exc()
    finally:
        gpu.state.depth_test_set(depth);gpu.state.depth_mask_set(mask);gpu.state.blend_set(blend)
