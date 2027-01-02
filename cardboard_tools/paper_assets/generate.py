# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline procedural paper tile generator. Run with Python and NumPy.
No source artwork, external textures, online services or runtime imports.
"""
from pathlib import Path
import struct
import zlib
import math
import numpy as np

ROOT=Path(__file__).resolve().parent
N=1024
X=np.arange(N,dtype=np.float32)[None,:]
Y=X.T
TAU=math.tau

def chunk(tag,data):
    return struct.pack('>I',len(data))+tag+data+struct.pack('>I',zlib.crc32(tag+data))

def save(path,data,palette=None):
    h,w=data.shape[:2]
    png=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>2I5B',w,h,8,3 if palette is not None else 2,0,0,0))
    if palette is not None:png+=chunk(b'PLTE',palette.tobytes())
    rows=b''.join(b'\0'+r.tobytes() for r in data)
    path.write_bytes(png+chunk(b'IDAT',zlib.compress(rows,9))+chunk(b'IEND',b''))

def noise(rng,n,m=None):
    m=m or n
    def ramp(count):
        u=X[0]*(count/N);i=u.astype('i');t=u-i
        return i,(i+1)%count,(t*t*(3-2*t)).astype('f')
    x,i,u=ramp(n);y,j,v=ramp(m)
    a=rng.standard_normal((m,n),dtype='f')
    f=a[:,x]*(1-u)+a[:,i]*u
    return (f[y]*(1-v[:,None])+f[j]*v[:,None])*1.33

def fiber(rng,count,length,thickness,angle=None):
    # Elliptic pulp fragments with wrapped coordinates on every boundary.
    out=np.zeros((N,N),'f')
    for start in range(0,count,1400):
        k=min(1400,count-start)
        a=rng.uniform(0,math.pi,k) if angle is None else rng.normal(angle,.13,k)
        size=rng.uniform(.18,1,k)*length
        width=rng.uniform(.2,1,k)*thickness
        x=rng.uniform(0,N,k);y=rng.uniform(0,N,k)
        depth=rng.uniform(.3,1.2,k)*rng.choice([-1.,1.],k,p=[.57,.43])
        cs=np.cos(a);sn=np.sin(a)
        for j in range(-int(thickness),int(thickness)+1):
            weight=np.maximum(0,1-(j/(width+.1))**2)
            for q in range(int(length)+1):
                t=q-length*.5
                w=weight*np.maximum(0,1-4*(t/size)**2)
                hit=w>0
                xx=x[hit]+cs[hit]*t-sn[hit]*j
                yy=y[hit]+sn[hit]*t+cs[hit]*j
                np.add.at(out,(np.floor(yy).astype(int)%N,np.floor(xx).astype(int)%N),depth[hit]*w[hit])
    return out

def crease(rng):
    x=X+noise(rng,5)*16+noise(rng,32)*2
    y=Y+noise(rng,6)*15+noise(rng,33)*2
    f=np.full((N,N),N*2.,'f');g=f.copy()
    for a,b in rng.uniform(0,N,(25,2)):
        d=np.hypot((x-a+N/2)%N-N/2,(y-b+N/2)%N-N/2)
        g=np.minimum(g,np.maximum(f,d))
        f=np.minimum(f,d)
    d=g-f
    return (-41*np.exp(-d/3.2)+18*np.exp(-((d-7)/4)**2)-9*np.exp(-d/24))*(.57+.42*noise(rng,8))

def build(key,seed,base):
    rng=np.random.default_rng(seed)
    low=noise(rng,6)*3.5+noise(rng,15)*2.4
    mid=noise(rng,54)*3.1+noise(rng,131)*3.3+noise(rng,290)*3.9
    grain=rng.standard_normal((N,N),dtype='f')
    f=low+mid+grain*6
    if key=='honey':
        f+=noise(rng,135,460)*4+fiber(rng,14500,14,1.1)*18
    if key=='cocoa':
        f+=mid*.45+noise(rng,9,200)*4+fiber(rng,29000,22,1.7)*33
    if key=='recycled':
        f+=low*.5+fiber(rng,33000,5,2.2)*42+fiber(rng,4600,12,3)*51
    if key=='ivory':
        f=f*.57+noise(rng,311,65)*2+fiber(rng,6200,12,1)*9
    if key=='ribbed':
        phase=(X+noise(rng,6)*.45+noise(rng,34)*.18)*TAU/32
        f=f*.82+np.sin(phase)*16+np.sin(phase*2)*6+noise(rng,420,14)*3
    if key=='oat':
        f+=fiber(rng,9500,16,1.6)*23+fiber(rng,1200,22,4.)*47
    if key=='diamond':
        a=(X+Y)*TAU/48;b=(X-Y)*TAU/48
        f=f*.73+17*(np.sin(a)*np.exp(2.2*np.cos(a)-1.2)+np.sin(b)*np.exp(2.2*np.cos(b)-1.2))
    if key=='worn':
        f+=crease(rng)+low*1.25+noise(rng,9,85)*4+fiber(rng,16000,12,1.9)*26
    if key=='brick':
        f+=np.cos(Y*TAU/8)*8+noise(rng,15,440)*6+fiber(rng,20000,10,1)*21
    if key=='sage':
        f=f*.83+np.cos(X*TAU/10)*7+np.cos(Y*TAU/9.846153846)*6+noise(rng,22,300)*4+noise(rng,300,20)*4
    if key=='denim':
        f+=fiber(rng,44000,27,1.25,.73)*23+noise(rng,60,10)*2
    if key=='coal':
        f=f*.7+noise(rng,116)*2+fiber(rng,21000,5,1.25)*30
        f+=9*np.sin((X+Y)*TAU/16)*np.cos((X-Y)*TAU/16)
    step=.65
    palette=np.clip(np.arange(-128,128)[:,None]*step+np.array(base),0,255).round().astype('uint8')
    idx=np.clip(np.rint((f-np.mean(f))/step+128),0,255).astype('uint8')
    save(ROOT/(key+'.png'),idx,palette)

if __name__=='__main__':
    for i,(key,base) in enumerate([
        ('honey',(203,151,91)),('cocoa',(125,79,52)),('recycled',(150,145,134)),
        ('ivory',(230,226,214)),('ribbed',(178,119,68)),('oat',(222,199,155)),
        ('diamond',(190,146,112)),('worn',(159,111,68)),('brick',(175,67,50)),
        ('sage',(107,140,113)),('denim',(54,87,119)),('coal',(53,51,52))]):
        build(key,6710+i,base)
        print(key,flush=True)
