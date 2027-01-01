# SPDX-License-Identifier: GPL-3.0-or-later
"""Preview a placed image without resampling on the CPU during a drag."""
import gpu
from gpu_extras.batch import batch_for_shader
from . import transform as T, drawing as D

def texture(data):
    ny,nx,ch=data.shape
    buf=gpu.types.Buffer('FLOAT',data.size,data.ravel())
    tex=gpu.types.GPUTexture((nx,ny),format='RGBA16F' if ch==4 else 'RG16F',data=buf)
    tex.filter_mode(True)
    return tex

def create():
    iface=gpu.types.GPUStageInterfaceInfo('cardboard_print')
    iface.smooth('VEC2','sheetPos')
    info=gpu.types.GPUShaderCreateInfo()
    info.push_constant('VEC4','screenTransform')
    for name in ('row0','row1','row2','params'):
        info.push_constant('VEC4',name)
    info.push_constant('FLOAT','showBoundary')
    info.sampler(0,'FLOAT_2D','paperTex')
    info.sampler(1,'FLOAT_2D','printTex')
    info.sampler(2,'FLOAT_2D','edgeTex')
    info.vertex_in(0,'VEC2','pos')
    info.vertex_in(1,'VEC2','millimeters')
    info.vertex_out(iface)
    info.fragment_out(0,'VEC4','outColor')
    info.vertex_source("""
        void main(){
            sheetPos = millimeters;
            gl_Position = vec4(pos*screenTransform.xy+screenTransform.zw,0.0,1.0);
        }
    """)
    info.fragment_source("""
        void main(){
            vec3 p = vec3(sheetPos,1.0);
            vec2 paperUV = sheetPos / vec2(row0.w,row1.w) + 0.5;
            vec3 base = pow(max(texture(paperTex,paperUV).rgb,vec3(0.0)),vec3(2.2));
            float d = dot(row2.xyz,p);
            vec2 uv = vec2(dot(row0.xyz,p),dot(row1.xyz,p))/max(d,1.e-10);
            if (d>0.0 && all(greaterThanEqual(uv,vec2(0.0))) && all(lessThanEqual(uv,vec2(1.0)))) {
                vec2 pad = 0.5 / vec2(textureSize(printTex,0));
                vec2 t = clamp(uv,pad,1.0-pad);
                vec4 ink = texture(printTex,t);
                float alpha = ink.a * params.x;
                if(params.y>0.0){
                    vec2 gap = texture(edgeTex,t).rg * params.zw;
                    alpha *= smoothstep(0.0,params.y,min(gap.x,gap.y));
                }
                vec3 col=ink.rgb;
                int mode=int(row2.w+0.5);
                if(mode==0) col=base*col;
                else if(mode==2) col=1.0-(1.0-base)*(1.0-col);
                else if(mode==3) col=mix(2.0*base*col,1.0-2.0*(1.0-base)*(1.0-col),step(0.5,base));
                else if(mode==4) col=min(base,col);
                else if(mode==5) col=max(base,col);
                base=mix(base,col,alpha);
                if (showBoundary>0.0) {
                    // A screen-space guide along transparent artwork. Never
                    // included in the texture that gets written to the sheet.
                    vec2 dx=dFdx(uv)*showBoundary;
                    vec2 dy=dFdy(uv)*showBoundary;
                    vec4 around=vec4(texture(printTex,clamp(t+dx,pad,1.0-pad)).a,
                                     texture(printTex,clamp(t-dx,pad,1.0-pad)).a,
                                     texture(printTex,clamp(t+dy,pad,1.0-pad)).a,
                                     texture(printTex,clamp(t-dy,pad,1.0-pad)).a);
                    float lo=min(min(around.x,around.y),min(around.z,around.w));
                    float hi=max(max(around.x,around.y),max(around.z,around.w));
                    if (lo<0.5 && hi>=0.5) {
                        float dash=step(0.5,fract((gl_FragCoord.x+gl_FragCoord.y)/9.0));
                        base=mix(base,vec3(dash),0.8);
                    }
                }
            }
            // Match the sRGB conversion performed by Blender's built-in IMAGE
            // shader when displaying the committed sheet in the same editor.
            vec3 rgb = pow(clamp(base,0.0,1.0),vec3(1.0/2.2));
            outColor=vec4(mix(rgb/12.92,pow((rgb+0.055)/1.055,vec3(2.4)),step(0.04045,rgb)),1.0);
        }
    """)
    return gpu.shader.create_from_info(info)

def draw(p):
    if p.preview is None:
        p.preview=[create(),texture(p.pixels[p.pic.name]),None]
    if p.feather and p.preview[2] is None:
        p.preview[2]=texture(p.distance_field())
    shader,ink,edge=p.preview
    q=p.layer['quad']
    mat=T.inverse(q)
    batch=batch_for_shader(shader,'TRIS',{'pos':[p.at(v) for v in p.tris],'millimeters':p.tris})
    shader.bind()
    # POST_PIXEL is axis-aligned. Pass only scale and translation to stay
    # within the guaranteed push-constant budget on smaller GPUs.
    m=gpu.matrix.get_projection_matrix()@gpu.matrix.get_model_view_matrix()
    shader.uniform_float('screenTransform',(m[0][0],m[1][1],m[0][3],m[1][3]))
    for i,v in enumerate((p.s['w'],p.s['h'],list(D.MODES).index(p.mode))):
        shader.uniform_float('row'+str(i),(*mat[i],float(v)))
    shader.uniform_float('params',(p.opacity,p.feather,*T.dimensions(q)))
    shader.uniform_float('showBoundary',max(.68,.65*p.k) if p.outline and p.tool=='MOVE' else 0.)
    shader.uniform_sampler('paperTex',p.texture)
    shader.uniform_sampler('printTex',ink)
    shader.uniform_sampler('edgeTex',edge or ink)
    batch.draw(shader)
