# SPDX-License-Identifier: GPL-3.0-or-later
"""Native paper heightfield bake. Also runs without Blender for portable PNG sets."""
import ctypes as ct
import _ctypes
import os
import struct
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import NamedTemporaryFile
import numpy as np

ROOT=Path(__file__).parent/'surface'
# Repeat lengths in mm. IDs are stable and match the recipes in bake.cpp.
SIZES=dict(PLAIN=128,HONEY=122,COCOA=142,RECYCLED=148,IVORY=96,RIBBED=144,
           OAT=150,DIAMOND=158,WORN=192,BRICK=132,SAGE=108,DENIM=130,COAL=104,
           EDGE=58,CORE=104)
BANDS={'BaseColor':(0,3),'FiberGL':(3,3),'Roughness':(6,1),'Relief':(7,2),
       'NormalGL':(9,3),'Height':(12,2),'AO':(14,1)}
RUNTIME=tuple(BANDS)[:4]
PORTABLE=('BaseColor','NormalGL','Roughness','Height','AO')
def render(key,n,full=False):
    if n not in (1024,2048,4096) or key not in SIZES:raise ValueError('未知的纸纹或烘焙精度')
    raw=np.empty((15 if full else 9)*n*n,dtype=np.uint8)
    dll=ct.CDLL(str(ROOT/'cardboard_bake.dll'))
    try:
        bake=dll.cb_bake
        bake.restype=ct.c_int
        bake.argtypes=[ct.c_int,ct.c_int,ct.c_float,ct.c_void_p,ct.c_int,ct.c_size_t]
        if bake(list(SIZES).index(key),n,SIZES[key],raw.ctypes.data,int(full),raw.size):
            raise RuntimeError('纸纹生成失败，请检查可用内存')
    finally:_ctypes.FreeLibrary(dll._handle)
    return {name:raw[offset*n*n:(offset+channels)*n*n].reshape(n,n,channels)
            for name,(offset,channels) in BANDS.items() if full or name in RUNTIME}

def chunk(name,data):
    return struct.pack('>I',len(data))+name+data+struct.pack('>I',zlib.crc32(data,zlib.crc32(name)))

def encode(data):
    h,w,ch=data.shape
    header=struct.pack('>2I5B',w,h,16 if ch==2 else 8,2 if ch==3 else 0,0,0,0)
    # Sub filter decorrelates colour, normal and big endian 16-bit height data.
    rows=np.empty((h,1+w*ch),dtype='u1')
    rows[:,0]=1
    a=rows[:,1:].reshape(h,w,ch)
    a[:,0]=data[:,0]
    np.subtract(data[:,1:],data[:,:-1],out=a[:,1:])
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',header)+
            chunk(b'IDAT',zlib.compress(memoryview(rows),1))+chunk(b'IEND',b''))

def pixels(path):
    # Only for our own deterministic RGB8 single-IDAT files, bottom-to-top.
    data=path.read_bytes()
    size=struct.unpack_from('>I',data,16)[0]
    if size not in (128,256,384,512,640,768,1024,2048,4096):raise ValueError('纸纹缓存损坏')
    rows=np.frombuffer(zlib.decompress(data[41:]),'u1').reshape(size,1+size*3)
    return rows[:,1:].reshape(size,size,3).cumsum(axis=1,dtype='u1')[::-1]

def write(path,data):
    path.parent.mkdir(exist_ok=True,parents=True)
    with NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        f.write(encode(data))
    os.replace(tmp,path)

def files(root,key,n,portable=False):
    names=PORTABLE if portable else RUNTIME
    paths={name:root/key/('%s_%d_%s.png'%(key,n,name)) for name in names}
    todo=[k for k,p in paths.items() if not p.is_file() or p.stat().st_size<100]
    if todo:
        maps=render(key,n,portable or key=='EDGE')
        if key=='EDGE' and not portable:maps['Relief']=maps['Height']
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda key:write(paths[key],maps[key]),todo))
    return paths

if __name__=='__main__':
    import time,sys
    output=Path(sys.argv[1])
    for key in (sys.argv[3:] or list(SIZES)):
        start=time.perf_counter()
        paths=files(output,key,int(sys.argv[2]),True)
        print(key,round(time.perf_counter()-start,2),'s',sum(p.stat().st_size for p in paths.values())//1048576,'MiB',flush=True)
