"""Exact positioned PNG parts for native colour artwork. No authored layer splits.
Only split when the bounding rectangles are disjoint and all omitted samples
inside the original compact rectangle are zero. Native captures stay intact.
"""
import json
from pathlib import Path
import tempfile
import re


def write_samples(path, pixels, depth, source):
    from .compact_cache import atomic
    if depth==16:
        from ..images.png16 import encode_png16_samples
        atomic(path,encode_png16_samples(pixels,source_path=source))
    else:
        from PIL import Image
        from PIL.PngImagePlugin import PngInfo
        from ..formats.oca.images import colour_chunks
        info=PngInfo();profile={}
        for tag,payload in colour_chunks(source):
            if tag!=b'iCCP':info.add(tag,payload)
        with Image.open(source) as original:
            if original.info.get('icc_profile'):profile['icc_profile']=original.info['icc_profile']
        Image.fromarray(pixels,'RGBA').save(path,pnginfo=info,**profile)


def rectangles(pixels):
    import numpy as np
    from .cache_audit import islands
    h,w=pixels.shape[:2];area=h*w
    # Cap analysis cost for noisy effects and tiny resources; avoid splitting
    # densely filled artwork where the minimum saving is impossible.
    if area<4096 or np.count_nonzero(pixels[...,3])>area*.85:return None
    info=islands(pixels[...,3],padding=0,max_runs=100_000,max_parts=16)
    if info.get('status')!='ok' or info.get('count',0)<2:return None
    boxes=info['bounds']
    # Intersecting component bounding rectangles are not independent tiles.
    # Preserve their pixels together rather than duplicate overlapping content.
    while True:
        merged=False
        for i,(x,y,w1,h1) in enumerate(boxes):
            for j in range(i+1,len(boxes)):
                X,Y,W,H=boxes[j]
                if x<X+W and X<x+w1 and y<Y+H and Y<y+h1:
                    left,top=min(x,X),min(y,Y)
                    boxes[i]=[left,top,max(x+w1,X+W)-left,max(y+h1,Y+H)-top]
                    boxes.pop(j);merged=True;break
            if merged:break
        if not merged:break
    saved=area-sum(w1*h1 for x,y,w1,h1 in boxes)
    if len(boxes)<2 or saved<max(1024,area*.15):return None
    mask=np.zeros((h,w),bool)
    for x,y,w1,h1 in boxes:mask[y:y+h1,x:x+w1]=True
    # Preserve hidden RGB inside the compact rectangle, too. Never change
    # existing compact semantics just to obtain a smaller island cache.
    for start in range(0,h,64):
        if np.any(pixels[start:start+64][~mask[start:start+64]]):return None
    return sorted(boxes,key=lambda b:(b[1],b[0]))


def create(folder,pixels,depth,source):
    from .compact_cache import atomic, canonical_resource, digest
    from .cache_audit import samples
    import numpy as np
    boxes=rectangles(pixels)
    if boxes is None:return None
    records=[]
    for i,(x,y,w,h) in enumerate(boxes):
        part_folder=folder/("Part_"+chr(65+i))
        if part_folder.resolve()!=part_folder:raise ValueError("Unsafe part directory")
        part_folder.mkdir(exist_ok=True)
        part=pixels[y:y+h,x:x+w]
        with tempfile.NamedTemporaryFile(dir=part_folder,suffix='.png',delete=False) as f:temp=Path(f.name)
        try:
            write_samples(temp,part,depth,source)
            if not np.array_equal(samples(temp,depth),part):raise ValueError('Island samples differ')
            sha=digest(temp);target=canonical_resource(part_folder,temp,sha)
            records.append(dict(file=target.relative_to(folder).as_posix(),sha256=sha,bounds=[x,y,w,h],bytes=target.stat().st_size))
        finally:temp.unlink(missing_ok=True)
    import hashlib
    data=json.dumps(dict(schema=1,depth=depth,size=[pixels.shape[1],pixels.shape[0]],parts=records),sort_keys=True,separators=(',',':')).encode()
    sha=hashlib.sha256(data).hexdigest()
    with tempfile.NamedTemporaryFile(dir=folder,suffix='.parts.json',delete=False) as f:
        f.write(data);temp=Path(f.name)
    try:path=canonical_resource(folder,temp,sha,suffix='.parts.json')
    finally:temp.unlink(missing_ok=True)
    return path,sha,records


def read_descriptor(path,sha,bounds,depth):
    from .compact_cache import digest
    if path.is_symlink() or not path.is_file() or digest(path)!=sha:raise ValueError('Damaged island descriptor')
    data=json.loads(path.read_text());w,h=bounds[2:]
    if data['schema']!=1 or data['depth']!=depth or data['size']!=[w,h] or not 2<=len(data['parts'])<=16:raise ValueError('Invalid island descriptor')
    previous=[]
    for p in data['parts']:
        file=path.parent/p['file'];x,y,W,H=p['bounds']
        if (not file.is_relative_to(path.parent) or file.resolve()!=file or not file.is_file() or digest(file)!=p['sha256'] or file.stat().st_size!=p['bytes'] or
            min(x,y)<0 or min(W,H)<1 or x+W>w or y+H>h):raise ValueError('Damaged island resource')
        if any(x<X+WW and X<x+W and y<Y+HH and Y<y+H for X,Y,WW,HH in previous):raise ValueError('Overlapping island resources')
        previous.append(p['bounds'])
    return data['parts']


def reconstruct(path,sha,bounds,depth,*,floating=False):
    from .cache_audit import samples
    import numpy as np
    records=read_descriptor(path,sha,bounds,depth)
    w,h=bounds[2:];out=np.zeros((h,w,4),np.float32 if floating else np.uint16 if depth==16 else np.uint8)
    for p in records:
        x,y,W,H=p['bounds'];a=samples(path.parent/p['file'],depth)
        if a.shape!=(H,W,4):raise ValueError('Island dimensions differ')
        if floating:
            out[y:y+H,x:x+W]=a
            out[y:y+H,x:x+W]/=65535 if depth==16 else 255
        else:out[y:y+H,x:x+W]=a
    return out
