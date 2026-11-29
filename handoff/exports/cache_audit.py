"""Bounded alpha-island analysis and reversible private-cache retirement.

No layer authoring changes. Retirement is intentionally limited to private
replay copies and strictly sample-equivalent native RGBA PNGs. PNG file bytes
may change on reconstruction; digest-bound captures are therefore excluded.
"""
import base64
import json
import os
from pathlib import Path
import struct
import tempfile
import zlib
from .compact_cache import atomic, digest


def islands(alpha, padding=1, max_runs=100_000, max_parts=64):
    """8-connected run-length labelling, capped for pathological particle FX."""
    import numpy as np
    h,w=alpha.shape
    parent=[]; boxes=[]; previous=[]
    def find(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]];i=parent[i]
        return i
    def union(a,b):
        a,b=find(a),find(b)
        if a!=b:
            parent[b]=a
            x,y,r,t=boxes[a];X,Y,R,T=boxes[b]
            boxes[a]=(min(x,X),min(y,Y),max(r,R),max(t,T))
    for y,row in enumerate(alpha):
        changes=np.flatnonzero(np.diff(np.r_[False,row!=0,False]))
        current=[];j=0
        for left,right in zip(changes[::2],changes[1::2]):
            left,right=int(left),int(right) # exclusive right
            if len(parent)>=max_runs:
                return dict(status='run-limit',width=w,height=h)
            i=len(parent);parent.append(i);boxes.append((left,y,right,y+1))
            while j<len(previous) and previous[j][1]<left:j+=1
            k=j
            while k<len(previous) and previous[k][0]<=right:
                union(i,previous[k][2]);k+=1
            current.append((left,right,i))
        previous=current
    roots=[boxes[i] for i in range(len(parent)) if parent[i]==i]
    if len(roots)>max_parts:
        return dict(status='part-limit',count=len(roots),width=w,height=h)
    # Keep diagonal pixels connected; include requested transparent padding.
    parts=sorted(roots,key=lambda p:(p[1],p[0]))
    area=sum((r-x+2*padding)*(b-y+2*padding) for x,y,r,b in parts)
    base=(w+2*padding)*(h+2*padding)
    return dict(status='ok',count=len(parts),bounds=[[x,y,r-x,b-y] for x,y,r,b in parts],
                current_pixels=base,segmented_pixels=area,
                estimated_saved_pixels=max(0,base-area) if len(parts)>1 else 0)


def samples(path, depth):
    import numpy as np
    if depth==16:
        from ..images.png16 import read_png16_samples
        return read_png16_samples(path)
    from PIL import Image
    with Image.open(path) as im:
        if im.mode!='RGBA':raise ValueError('Expected RGBA PNG8')
        return np.asarray(im)


def _safe(root, relative):
    p=root/relative
    if p.is_symlink() or not p.resolve().is_relative_to(root) or p.resolve()!=p:
        raise ValueError('Unsafe cache path: '+str(p))
    return p


def _record(root,key,row):
    raw=_safe(root,key);resource=_safe(root,row['resource'])
    if resource==raw or not resource.is_relative_to(root/'compact-raster'):
        raise ValueError('No separate compact resource')
    if digest(resource)!=row['sha256']:raise ValueError('Damaged compact resource')
    x,y,w,h=row['bounds'];W,H=row['canvas'];depth=row['depth']
    if depth not in (8,16) or min(w,h,W,H)<1 or min(x,y)<0 or x+w>W or y+h>H:
        raise ValueError('Invalid compact geometry')
    return raw,resource,(x,y,w,h,W,H,depth)


def metadata(path):
    """Retain exact non-IDAT chunks, including ICC, gAMA and text metadata.

    Accept only ordinary noninterlaced RGBA PNG. Reject animation, unknown
    critical chunks and invalid CRCs. Do not preserve unsafe-to-copy unknown
    ancillary chunks by guessing their semantics.
    """
    before=[];after=[];seen=False;ended=False
    allowed={b'IHDR',b'IEND',b'iCCP',b'sRGB',b'gAMA',b'cHRM',b'pHYs',b'tEXt',b'zTXt',b'iTXt',b'tIME',b'sBIT',b'bKGD',b'eXIf'}
    with path.open('rb') as f:
        if f.read(8)!=b'\x89PNG\r\n\x1a\n':raise ValueError('Invalid PNG')
        while True:
            head=f.read(8)
            if len(head)!=8:break
            n,tag=struct.unpack('>I4s',head)
            if n>256*1024*1024:raise ValueError('Oversized chunk')
            data=f.read(n);crc=f.read(4)
            if len(data)!=n or len(crc)!=4 or zlib.crc32(tag+data)&0xffffffff!=int.from_bytes(crc,'big'):
                raise ValueError('Damaged PNG chunk')
            if tag==b'IDAT':seen=True;continue
            if tag not in allowed:raise ValueError('Unsupported PNG metadata '+repr(tag))
            if tag==b'IHDR' and (len(data)!=13 or data[8] not in (8,16) or data[9:]!=bytes((6,0,0,0))):
                raise ValueError('Unsupported PNG representation')
            (after if seen else before).append(base64.b64encode(head+data+crc).decode('ascii'))
            if tag==b'IEND':ended=True;break
        if not ended or not seen or f.read(1):raise ValueError('Incomplete PNG')
    return dict(before=before,after=after)


def reconstruct(target, compact, geometry, chunks):
    """Stream full-canvas scanlines from compact integer samples."""
    import numpy as np
    x,y,w,h,W,H,depth=geometry
    a=samples(compact,depth)
    if a.shape!=(h,w,4):raise ValueError('Compact dimensions differ')
    dtype=np.dtype('>u2' if depth==16 else 'u1')
    row=np.zeros((W,4),dtype=dtype);blank=b'\0'+row.tobytes()
    def chunk(tag,payload):
        return struct.pack('>I',len(payload))+tag+payload+struct.pack('>I',zlib.crc32(tag+payload)&0xffffffff)
    encoder=zlib.compressobj();
    with target.open('wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n')
        for c in chunks['before']:f.write(base64.b64decode(c))
        for i in range(H):
            if y<=i<y+h:
                row[x:x+w]=a[i-y];data=b'\0'+row.tobytes()
            else:data=blank
            block=encoder.compress(data)
            if block:f.write(chunk(b'IDAT',block))
        tail=encoder.flush()
        if tail:f.write(chunk(b'IDAT',tail))
        for c in chunks['after']:f.write(base64.b64decode(c))
        f.flush();os.fsync(f.fileno())


def equal_reconstruction(raw, compact, geometry):
    """Check every sample, including hidden RGB outside the cropped bounds."""
    import numpy as np
    x,y,w,h,W,H,depth=geometry
    a=samples(raw,depth);b=samples(compact,depth)
    if a.shape!=(H,W,4) or b.shape!=(h,w,4):return False
    if not np.array_equal(a[y:y+h,x:x+w],b):return False
    return not any(np.any(v) for v in (a[:y],a[y+h:],a[y:y+h,:x],a[y:y+h,x+w:]))


def audit(root, mode='audit'):
    root=Path(root).resolve();folder=root/'compact-raster';index=folder/'manifest.json'
    if mode not in ('audit','retire','restore'):raise ValueError('Unknown audit mode')
    # Maintenance only on a private replay, never a production job.
    if mode!='audit' and (root.name!='cache-copy' or not root.parent.name.startswith('4k-replay-') or not (root/'original-publication-result.json').is_file()):
        raise ValueError('Retirement and restoration require a private 4K replay copy')
    data=json.loads(index.read_text());rows=data['resources']
    if data.get('schema')!=1:raise ValueError('Unknown compact cache schema')
    retired_path=folder/'retired-private.json'
    retired=json.loads(retired_path.read_text()) if retired_path.is_file() else {}
    if mode=='restore':
        for key,rec in list(retired.items()):
            raw,resource,geometry=_record(root,key,rec['row'])
            if raw.exists():
                if digest(raw) not in (rec['row']['source_sha256'],rec['restored_sha256']):raise ValueError('Refusing to overwrite changed capture '+key)
            else:
                with tempfile.NamedTemporaryFile(dir=raw.parent,delete=False) as f:tmp=Path(f.name)
                try:
                    reconstruct(tmp,resource,geometry,rec['metadata'])
                    if digest(tmp)!=rec['restored_sha256']:raise ValueError('Reconstruction digest differs '+key)
                    os.utime(tmp,ns=(rec['mtime_ns'],rec['mtime_ns']))
                    os.replace(tmp,raw)
                finally:tmp.unlink(missing_ok=True)
            del retired[key];atomic(retired_path,json.dumps(retired,indent=2).encode())
        print('[HandOff] Private retired captures restored.',flush=True);return 0
    protected=set()
    for manifest in (root/'jobs.json',root/'jobs-retry.json'):
        if not manifest.is_file():continue
        for job in json.loads(manifest.read_text())['jobs']:
            for row in [job,*job.get('oca_frames',())]:
                directory=Path(row.get('dir',job.get('dir',''))).resolve()
                for entry in row.get('manifest',()):
                    if entry.get('cache_sha256') or entry.get('gp_render_source') or entry.get('publication_exr') or not entry.get('cache_colour_rgba',True):
                        slug=entry.get('slug','')
                        if slug and directory.is_relative_to(root):
                            protected.update(p.relative_to(root).as_posix() for p in directory.glob(slug+'*.png'))
    result={};by_resource={};saved=0;total=0;eligible=0;retired_bytes=0
    for key,row in sorted(rows.items()):
        raw=_safe(root,key);resource=_safe(root,row['resource']);report={}
        if not resource.is_file() or digest(resource)!=row['sha256']:
            result[key]={'status':'missing-or-damaged'};continue
        if row.get('segmented'):
            from .island_cache import read_descriptor
            try:
                parts=read_descriptor(resource,row['sha256'],row['bounds'],row['depth'])
                report['islands']=dict(status='stored',count=len(parts),bounds=[p['bounds'] for p in parts],
                    current_pixels=row['stored_pixels'],estimated_saved_pixels=0)
                total+=row['stored_pixels']
                report['retirement']='segmented-working-cache; native source retained'
                result[key]=report
            except (OSError,ValueError,KeyError,TypeError) as exc:result[key]={'status':'missing-or-damaged','reason':str(exc)}
            continue
        # Analyse only known colour resources. Full-frame resources can be
        # scanned, but never allow their background to become a new layer.
        if row.get('policy')=='visible-alpha-v1':
            identity=(row['sha256'],row['depth'])
            if identity not in by_resource:
                by_resource[identity]=islands(samples(resource,row['depth'])[...,3])
            report['islands']=by_resource[identity]
            saved+=report['islands'].get('estimated_saved_pixels',0)
            total+=report['islands'].get('current_pixels',0)
        if key in retired:report['retirement']='already-retired'
        elif key in protected:report['retirement']='protected-source'
        elif row.get('policy')!='visible-alpha-v1' or not raw.is_file() or resource==raw:report['retirement']='not-eligible'
        else:
            try:
                _,_,geometry=_record(root,key,row)
                if digest(raw)!=row['source_sha256']:raise ValueError('source-changed')
                if not equal_reconstruction(raw,resource,geometry):raise ValueError('hidden-RGB-or-sample-difference')
                chunks=metadata(raw);size=raw.stat().st_size
                report['retirement']='eligible';eligible+=size
                if mode=='retire':
                    with tempfile.NamedTemporaryFile(dir=raw.parent,delete=False) as f:tmp=Path(f.name)
                    try:
                        reconstruct(tmp,resource,geometry,chunks)
                        import numpy as np
                        if not np.array_equal(samples(tmp,geometry[-1]),samples(raw,geometry[-1])) or metadata(tmp)!=chunks:
                            raise ValueError('reconstruction-validation-failed')
                        rec=dict(row=row,metadata=chunks,restored_sha256=digest(tmp),mtime_ns=raw.stat().st_mtime_ns)
                        # Commit recovery record before removing the capture.
                        retired[key]=rec;atomic(retired_path,json.dumps(retired,indent=2).encode())
                        if digest(raw)!=row['source_sha256']:raise ValueError('source-changed-before-retirement')
                        raw.unlink();retired_bytes+=size;report['retirement']='retired'
                    finally:tmp.unlink(missing_ok=True)
            except (OSError,ValueError,KeyError) as exc:report['retirement']=str(exc)
        result[key]=report
    unique={row['resource']:row for row in rows.values()}
    summary=dict(mode=mode,logical_inputs=len(rows),unique_resource_paths=len(unique),
                 logical_resource_bytes=sum(r['resource_bytes'] for r in rows.values()),
                 unique_resource_bytes=sum(r['resource_bytes'] for r in unique.values()),
                 unique_compact_pixels=sum(r.get('stored_pixels',r['bounds'][2]*r['bounds'][3]) for r in unique.values()),
                 island_analysis_pixels=total,island_estimated_saved_pixels=saved,
                 eligible_native_bytes=eligible,retired_native_bytes=retired_bytes,resources=result)
    atomic(folder/'audit.json',json.dumps(summary,indent=2).encode())
    print('[HandOff] Cache audit:',json.dumps({k:v for k,v in summary.items() if k!='resources'}),flush=True)
    return 0
