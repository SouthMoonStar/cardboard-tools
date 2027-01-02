// SPDX-License-Identifier: GPL-3.0-or-later
// Cardboard Tools. Original toroidal paper process, calibrated in micrometres.
// The DLL only writes the supplied memory. It has no file, network or Blender API.
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <vector>
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
namespace {
using Byte=unsigned char;
using V=std::vector<float>;
constexpr int N=4096,M=N-1,NN=N*N;
constexpr float pi=3.14159265359f;
inline int ix(int x,int y){return (y&M)*N+(x&M);}
inline float sq(float x){return x*x;}
inline float sat(float x){return std::min(1.f,std::max(0.f,x));}
inline float cubic(float x){return x*x*(3-2*x);}
inline float interp(float a,float b,float x){return a+(b-a)*x;}
inline Byte byte(float f){return Byte(std::clamp(f+0.5f,0.f,255.f));}
inline unsigned mix(unsigned q){
    q^=q>>16;q*=0x7feb352dU;q^=q>>15;q*=0x846ca68bU;return q^(q>>16);
}
struct Stream{
    unsigned seed;
    float rand(){seed+=0x9e3779b9u;return (mix(seed)>>8)*(1.f/16777216);}
    float sym(){return 2*rand()-1;}
};
template<class F> struct Pool {
    F& func; int end; std::atomic<int> counter{0};
    static DWORD WINAPI work(LPVOID ptr){
        auto &p=*static_cast<Pool*>(ptr);
        for(;;){
            int a=p.counter.fetch_add(8);
            if(a>=p.end)break;
            for(int i=a;i<std::min(p.end,a+8);++i)p.func(i);
        }return 0;
    }
};
template<class F> void rows(int n,F f){
    Pool<F> pool{f,n};
    HANDLE h[15];int count=0;
    int limit=std::clamp((int)GetActiveProcessorCount(0xffff)/2-1,1,15);
    while(count<limit){
        auto t=CreateThread(nullptr,0,Pool<F>::work,&pool,0,nullptr);
        if(!t) break;
        h[count++]=t;
    }
    Pool<F>::work(&pool);
    for(int i=0;i<count;i++){WaitForSingleObject(h[i],INFINITE);CloseHandle(h[i]);}
}
// Layers are process parameters, not variations of a single colour image.
struct Recipe{
    float r,g,b,rough,loft,cloud,angle,align,len,lint,poresize,roughVar;
};
constexpr Recipe recipes[]={
// RGB (sRGB), gloss response, loose pulp, dye spread, machine direction,
// orientation bias, fibre length factor, long fragments, pits, sizing variation
{190,139,91,.79f,1,1, .12f,.46f,1,1,1,1},
{204,154,91,.70f,.78f,.82f,-.04f,.68f,.85f,.62f,.76f,.76f},
{119,77,53,.88f,1.52f,1.21f,.52f,.34f,1.63f,2.32f,1.44f,1.24f},
{151,146,135,.83f,1.09f,1.02f,-.3f,.14f,.64f,1.85f,1.23f,1.12f},
{230,227,216,.49f,.245f,.39f,0,.67f,.66f,.15f,.36f,.46f},
{179,125,75,.74f,.82f,.75f,pi*.5f,.78f,1.1f,.86f,.72f,.90f},
{215,195,154,.81f,.94f,.83f,-.4f,.31f,1.27f,1.40f,.89f,.82f},
{183,139,103,.65f,.55f,.65f,0,.42f,.88f,.38f,.62f,.66f},
{151,106,66,.86f,1.25f,1.55f,.14f,.46f,1.21f,1.38f,1.24f,1.18f},
{165,64,49,.71f,.74f,.88f,.01f,.83f,1.22f,.78f,.79f,.84f},
{103,135,109,.76f,.71f,.7f,0,.85f,1.24f,.73f,.65f,.83f},
{54,86,117,.79f,1,.77f,-.73f,.92f,1.6f,1.1f,.86f,.9f},
{47,46,46,.63f,.59f,.5f,.8f,.25f,.52f,.46f,.55f,.64f},
{185,138,91,.92f,1.34f,1.32f,.02f,.64f,.75f,1.32f,1.72f,1.22f},
{154,103,61,.86f,1.16f,1.1f,pi*.5f,.77f,1.41f,1.04f,1.23f,1.16f}
};
struct Paper{
    int id;Recipe c;float um;Stream rng;
    V pulp,pigment,tint,wear;
    Paper(int k,float pitch):id(k),c(recipes[k]),um(pitch),rng{mix(37413+k*1739)},
       pulp(NN),pigment(NN),tint(NN),wear(NN){}
    // A tapered curved ribbon or inclusion. Dominant-axis traversal limits
    // the rasterization footprint, with a soft subpixel coverage edge.
    void fibre(float x,float y,float angle,float len,float rad,float sag,float hue,
               float shade,float rise,int kind){
        float ca=cosf(angle),sa=sinf(angle);
        bool swap=fabsf(sa)>fabsf(ca);
        if(swap){std::swap(ca,sa);std::swap(x,y);}
        if(ca<0){ca=-ca;sa=-sa;}
        float ex=ca*len*.5f,sk=sa/ca;
        int left=(int)floorf(x-ex),right=(int)ceilf(x+ex);
        float phase=rng.rand()*6.28318f;
        for(int a=left;a<=right;a++){
            float t=(a-x)/ex,p=1-t*t;
            if(p<=0)continue;
            float center=y+(a-x)*sk+sag*p*(.75f+t*.55f)+.095f*sinf(phase+a*.41f);
            float width=rad*(.4f+.6f*p)*(.95f+.09f*sinf(phase+a*.22f));
            float reach=(width+.5f)/ca;
            for(int b=int(floorf(center-reach));b<=int(center+reach);b++){
                float d=fabsf((b-center)*ca);
                float v=cubic(sat((width+.48f-d)/(.54f+.5f*width)))*sat(p*4);
                if(v<.001f)continue;
                int i=swap?ix(b,a):ix(a,b);
                float bump=v*(1-.37f*sat(d/width));
                if(kind==0){
                    pulp[i]=interp(pulp[i],rise*bump,.7f*v)+.32f*rise*bump;
                    pigment[i]=interp(pigment[i],shade,.54f*v);
                }else{
                    pulp[i]+=rise*bump;
                    pigment[i]=interp(pigment[i],shade,v);
                }
                tint[i]=interp(tint[i],hue,v);
                wear[i]+=v*(kind==2?.67f:kind==1?.31f:.12f);
            }
        }
    }
    void mat(){
        for(int i=0;i<312000;++i){
            float angle=c.angle+rng.sym()*pi*.5f*(rng.rand()<c.align?.22f:1);
            if(id==10 && rng.rand()<.5f)angle+=pi*.5f;
            float len=(7+43*sq(rng.rand()))*c.len;
            float rad=.38f+1.34f*sq(rng.rand());
            float y=rng.sym(),x=rng.sym();
            fibre(rng.rand()*N,rng.rand()*N,angle,len,rad,.063f*len*x,
                6*rng.sym(),(22*y+5)*c.cloud,(2+9*rng.rand())*c.loft,0);
        }
        for(int i=0;i<int(12300*c.lint);++i){
            float angle=c.angle+rng.sym()*pi*.5f*(rng.rand()<c.align?.25f:1);
            if(id==10 && rng.rand()<.5f)angle+=pi*.5f;
            float l=(13+63*sq(rng.rand()))*c.len,rad=.48f+1.23f*sq(rng.rand());
            float ink=(rng.rand()<.53f?-1.f:1.f)*(11+27*rng.rand());
            if(id==3||id==6){rad*=1.65f;ink*=1.45f;l*=.66f;}
            float x=rng.rand()*N,y=rng.rand()*N;
            float rise=(7+11*rng.rand())*c.loft;
            float sag=l*rng.sym()*.115f;
            float color=9*rng.sym();
            fibre(x,y,angle,l,rad,sag,color,ink,rise,1);
            if(rng.rand()<.25f)fibre(x+2,y+1,angle+.06f,l*.72f,rad*.45f,sag*.8f,color,ink*.6f,rise*.56f,1);
        }
        // Shives, ink flakes and visible broken bundles.
        int chips=(id==3?16400:id==6?2980:id==8?2580:id==2?3500:670);
        for(int j=0;j<chips;j++){
            float x=N*rng.rand(),y=N*rng.rand(),a=rng.sym()*pi;
            float sign=rng.rand()<.47f?1.f:-1.f;
            float dye=sign*(15+52*rng.rand())*(id==3||id==6?1.2f:.62f)*c.cloud;
            float hue=rng.sym()*17,sz=.4f+sq(rng.rand());
            for(int z=0;z<4;z++)fibre(x+2*rng.sym(),y+2*rng.sym(),a+rng.sym()*.32f,
               (6+17*rng.rand())*sz,(1+2*rng.rand())*sz,rng.sym(),hue,dye,3*c.loft,1);
        }
        for(int i=0;i<int(47000*c.poresize);++i){
            float r=(.49f+2.1f*sq(rng.rand()))*c.poresize;
            fibre(N*rng.rand(),N*rng.rand(),rng.sym()*pi,3.2f*r+1,r,0,0,
                  -c.cloud*(11+17*rng.rand()),-(6+14*rng.rand())*c.loft,2);
        }
    }
};
struct Grid{
    int w,h;V g;
    Grid(int nx,int ny,int seed):w(nx),h(ny),g(w*h){
        Stream r{mix(seed+18213)};
        for(float &v:g)v=r.sym();
    }
    float operator()(int px,int py)const{
        float x=px*(w*(1.f/N)),y=py*(h*(1.f/N));
        int a=int(x),b=int(y);float u=cubic(x-a),v=cubic(y-b);
        int j=a+1<w?a+1:0,m=b*w,n=b+1<h?m+w:0;
        return interp(interp(g[m+a],g[m+j],u),interp(g[n+a],g[n+j],u),v);
    }
};
// Localized buckling and damage around an irregular crush line.
// No directional shadow or highlight is present in the pigment channels.
void crush(V &low,Paper &p){
    auto &r=p.rng;
    for(int j=0;j<32;j++){
        float x0=r.rand()*N,y0=r.rand()*N,theta=pi*r.sym();
        float len=(j<8?920:125)+(j<8?1180:770)*r.rand();
        float width=3+5*r.rand(),power=(j<8?1.f:.68f)*(.63f+.54f*r.rand());
        if(j==0){x0=762;y0=2474;theta=.39f;len=1812;width=6;power=1.12f;}
        if(j==1){x0=2100;y0=2240;theta=2.18f;len=1680;width=4.1f;power=.86f;}
        if(j==2){x0=1220;y0=3390;theta=-.56f;len=796;width=5.7f;power=.80f;}
        float dx=cosf(theta),dy=sinf(theta);bool flip=fabsf(dy)>fabsf(dx);
        if(flip){std::swap(x0,y0);std::swap(dx,dy);}
        int steps=(int)(len*fabsf(dx));
        for(int i=0;i<steps;i++){
            float t=(float)i/steps;
            float w=width*(1+.17f*sinf(23*t)+.1f*sinf(95*t));
            float y=y0+dy*i/dx+len*(.031f*sinf(6*t+j)+.009f*sinf(15*t+j)+.0021f*sinf(41*t+2*sinf(t*13+j)))+
                    .9f*sinf(i*.026f+j)+.34f*sinf(i*.093f+j);
            float e=power*sat(t*(1-t)*5)*(.91f+.13f*sinf(t*19)+.037f*sinf(i*.071f));
            for(int b=int(y-150);b<=int(y+150);b++){
                int k=flip?ix(b,int(x0)+i):ix(int(x0)+i,b);
                float d=(b-y)*fabsf(dx)/w;
                float valley=1/(1+d*d),ridge=1/(1+.4f*sq(fabsf(d)-2.5f));
                low[k]+=e*(-226*valley+78*ridge-101/(1+.037f*d*d));
                float damage=e*valley;
                p.pigment[k]+=(25*valley-6*ridge)*e;
                p.wear[k]+=damage*1.52f;
                p.pulp[k]*=1+damage*1.32f;
            }
        }
    }
}
void build(Paper& p,V& low,V& rough){
    int id=p.id;auto c=p.c;int seed=(id+2)*532;
    Grid shape(5,6,seed),size(17,14,seed+1),cluster(51,61,seed+2),
         clump(173,156,seed+3),flake(437,497,seed+4),pits(1421,1523,seed+5),
         wire(53,842,seed+6),wireY(815,41,seed+7),dust(160,216,seed+8),
         warp(9,10,seed+9),dye(11,18,seed+10);
    if(id==8)crush(low,p);
    rows(N,[&](int y){
        for(int x=0;x<N;x++){
            int i=ix(x,y);
            float a=shape(x,y),b=size(x,y),d=cluster(x,y),q=clump(x,y);
            float t=flake(x,y),u=pits(x,y),w=wire(x,y),v=wireY(x,y);
            float z=dust(x,y),j=warp(x,y),m=dye(x,y);
            float h=c.loft*(31*a+17*b+13*d+8*q+4*t);
            float col=c.cloud*(4.5f*m+5*b+6*d+7*z+6*q+7*t+5*u);
            float rw=(.036f*m+.029f*d+.042f*z+.035f*t+.029f*u)*c.roughVar;
            float sub=(3.9f*u+3.3f*t+1.6f*q)*c.loft;
            float X=(x+2.8f*j+.52f*d+.13f*z)*(2*pi/N);
            float Y=(y+2.2f*a+.43f*b+.14f*q)*(2*pi/N);
            if(id==0){h+=w*3;sub+=w*2.2f;col+=w*3.5f;}
            if(id==1){h+=w*2;sub+=w*1.4f;col+=w*5.1f+1.9f*cosf(Y*292);}
            if(id==2){h+=15*z+9*w;sub+=w*4;col+=8*q+5.5f*v+4*a;}
            if(id==3){h+=11*q+9*t;sub+=q*3;col+=6*u+4*m+5*d;}
            if(id==4){h+=1.3f*w;sub+=.38f*w;col+=w*1.7f;rw-=.035f*z;}
            if(id==5){
                float k=.5f+.5f*cosf(60*X);
                float valley=k*k*k;
                h+=69-169*valley+6*v;
                rw+=.052f-.137f*valley;
                col+=4-12*valley+4*v;sub+=2.1f*v;
            }
            if(id==6){h+=4*q+7*j;col+=3*d+4*v;}
            if(id==7){
                float f=.5f+.5f*cosf(19*(X+Y)),g=.5f+.5f*cosf(19*(X-Y));
                float valley=1-(1-sq(sq(f))*f)*(1-sq(sq(g))*g);
                h+=68-282*valley+12*(2-f-g);
                rw+=.018f-.144f*valley;
                col+=4-10*valley;
                sub*=1-.44f*valley;
            }
            if(id==8){h+=67*j+32*m+27*d;col+=8*a+7*d+4*v;sub+=2.6f*w;}
            if(id==9){
                float g=.5f+.5f*cosf(Y*167);
                h+=24-58*g*g+3*w;rw-=.066f*g;col+=4*w-6*g+2;sub+=2*w;
            }
            if(id==10){
                float s=X*66,f=Y*72;
                float ax=sq(cosf(s)),ay=sq(cosf(f)),above=cosf(s)*cosf(f);
                float weave=above*(.49f+.07f*z);
                h+=87*((.5f+weave)*ax+(.5f-weave)*ay-.52f)+12*(ax+ay-1);
                float strand=(.5f+weave)*v+(.5f-weave)*w;
                sub+=4.6f*strand;rw+=.046f*strand-.043f*above;
                col+=7*above+7*strand+3*(ax+ay-1);
            }
            if(id==11){
                float wave=cosf(129*(X+Y)+.32f*a);
                h+=12*wave;sub+=1.8f*wave;col+=5*wave+4*z;rw-=.03f*wave;
            }
            if(id==12){
                float g=.5f+.5f*cosf(X*189),f=.5f+.5f*cosf(Y*189);
                float stamp=1-(1-g*g)*(1-f*f);
                h+=27*(stamp-.6f);rw-=.105f*stamp;col+=5*(stamp-.6f);
            }
            if(id==13){h+=9*w+4*q;sub+=6*w;col+=8*w+6*z;}
            if(id==14){h+=8*v+4*j;sub+=3*v;col+=6*v+3*z;}
            float wear=p.wear[i];
            low[i]+=h;
            // Avoid clipping where multiple crush lines meet, keeping the
            // micro band separate and a continuous first derivative.
            if(id==8 && low[i]<-391.f){
                float a=(-391.f-low[i])/66.f;
                low[i]=-391.f-66.f*a/sqrtf(1.f+a*a);
            }
            rough[i]=std::clamp(c.rough+rw+.076f*wear-.019f*p.pulp[i]/10,.31f,.986f);
            p.pulp[i]+=sub;
            if(id==8 && low[i]+p.pulp[i]<-470.f){
                float a=(-470.f-low[i]-p.pulp[i])/38.f;
                p.pulp[i]=-470.f-38.f*a/sqrtf(1.f+a*a)-low[i];
            }
            p.pigment[i]+=col;
            p.tint[i]+=3.3f*m+3*z;
        }
    });
}
inline void tangent(Byte *b,float gx,float gy){
    float len=127.5f/sqrtf(1.f+gx*gx+gy*gy);
    b[0]=byte(127.5f-len*gx);b[1]=byte(127.5f+len*gy);b[2]=byte(127.5f+len);
}
inline void height(Byte *b,float um){
    unsigned h=unsigned(sat(.5f+um/1024)*65535+.5f);
    b[0]=Byte(h>>8);b[1]=Byte(h&255);
}
// File rows run top to bottom. +V runs up, so dH/drow has a positive
// green contribution in the OpenGL tangent frame. Low and high slopes
// are independent. The complete surface is also emitted for game use.
void encode(Paper &p,V& low,V& rough,int n,Byte *out,int full){
    int block=N/n,nn=n*n;float pitch=p.um*block;
    auto c=p.c;
    V micro(nn),large(nn);
    rows(n,[&](int y){
        for(int x=0;x<n;x++){
            float b=0,t=0,r=0,h=0,m=0,energy=0;
            for(int j=0;j<block;j++)for(int a=0;a<block;a++){
                int k=ix(x*block+a,y*block+j);
                b+=p.pigment[k];t+=p.tint[k];r+=rough[k];h+=low[k];m+=p.pulp[k];
                energy+=sq(p.pulp[k]);
            }
            int i=y*n+x;float scale=1.f/(block*block);
            b*=scale;t*=scale;m*=scale;h*=scale;r*=scale;
            b=std::clamp(b,-95.f,103.f);
            out[i*3]=byte(c.r+b+t*.82f);
            out[i*3+1]=byte(c.g+b*.94f-t*.24f);
            out[i*3+2]=byte(c.b+b*.88f-t*.98f);
            out[nn*6+i]=byte(255*std::min(.986f,r+.030f*sat((energy*scale-m*m)/34)));
            height(out+nn*7+i*2,h);
            micro[i]=m;large[i]=h;
        }
    });
    rows(n,[&](int y){
        for(int x=0;x<n;x++){
            auto k=[&](int a,int b){return ((y+b)&(n-1))*n+((x+a)&(n-1));};
            int i=k(0,0);float s=.5f/pitch;
            int l=k(-1,0),r=k(1,0),d=k(0,1),u=k(0,-1);
            float gx=(micro[r]-micro[l])*s,gy=(micro[d]-micro[u])*s;
            tangent(out+nn*3+i*3,gx,gy);
            if(!full)continue;
            tangent(out+nn*9+i*3,gx+(large[r]-large[l])*s,gy+(large[d]-large[u])*s);
            height(out+nn*12+i*2,large[i]+micro[i]);
            auto z=[&](int a,int b){int j=k(a,b);return large[j]+micro[j];};
            float occ=0;
            for(int a=-1;a<=1;a++)for(int b=-1;b<=1;b++)if(a||b){
                float w=0;
                for(int step=1;step<64;step*=3)
                    w=std::max(w,(z(a*step,b*step)-z(0,0))/(step*pitch));
                occ+=sat(w*(a&&b?.7071f:1.f));
            }
            out[14*nn+i]=byte(255*(1-.5f*occ*.125f));
        }
    });
}
}
extern "C" __declspec(dllexport) int cb_bake(int id,int n,float mm,Byte *dst,int full,size_t length){
    if(!dst||id<0||id>14||!(n==1024||n==2048||n==4096)||mm<8||mm>1024||
       length<size_t(n)*n*(full?15:9))return 1;
    try{
        Paper p(id,mm*1000/N);p.mat();V low(NN),rough(NN);
        build(p,low,rough);encode(p,low,rough,n,dst,full);return 0;
    }catch(...){return 2;}
}
