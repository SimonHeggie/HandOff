"""Experimental reference-free publication from a job-owned, pinned linear EXR.

The private manifest is the authority; no environment certificate or PNG input
is consulted by the converter. Production native capture is not changed.
"""
import json
import os
from pathlib import Path
import re
import struct
import tempfile
from time import perf_counter

from ..images.colour_context import ColourContext, bundled_config_id, identity
from ..runtime.cache import resource_digest


def validate_header(path, canvas):
    """Strict single-part scanline ZIP, full-window, unit-sampled RGBA FLOAT."""
    def cstr(f):
        out=bytearray()
        while len(out)<256:
            b=f.read(1)
            if not b: raise ValueError('Truncated EXR header')
            if b==b'\0': return out.decode('ascii')
            out.extend(b)
        raise ValueError('Invalid EXR attribute name')
    attrs={}
    with Path(path).open('rb') as f:
        if f.read(8)!=struct.pack('<II',20000630,2):
            raise ValueError('Expected ordinary scanline EXR version 2')
        for _ in range(256):
            name=cstr(f)
            if not name: break
            typ=cstr(f); raw=f.read(4)
            if len(raw)!=4: raise ValueError('Truncated EXR attribute')
            n=struct.unpack('<I',raw)[0]
            if n>16*1024*1024 or name in attrs: raise ValueError('Invalid EXR attribute')
            payload=f.read(n)
            if len(payload)!=n: raise ValueError('Truncated EXR attribute payload')
            attrs[name]=(typ,payload)
        else: raise ValueError('Too many EXR attributes')
    window=struct.pack('<4i',0,0,canvas[0]-1,canvas[1]-1)
    if any(attrs.get(k)!=('box2i',window) for k in ('displayWindow','dataWindow')) or attrs.get('compression')!=('compression',b'\x03'):
        raise ValueError('EXR canvas/window or ZIP compression mismatch')
    typ,data=attrs.get('channels',('',b'')); channels=set(); at=0
    if typ!='chlist': raise ValueError('Missing EXR channels')
    while at<len(data) and data[at]:
        end=data.find(b'\0',at)
        if end<0 or end+17>len(data): raise ValueError('Invalid EXR channel list')
        name=data[at:end]; pixel,linear,x,y=struct.unpack_from('<iB3xii',data,end+1)
        if name in channels or pixel!=2 or (x,y)!=(1,1): raise ValueError('Non-FLOAT or sampled EXR channel')
        channels.add(name); at=end+17
    if channels!={b'R',b'G',b'B',b'A'} or data[at:]!=b'\0': raise ValueError('Expected RGBA EXR channels')


def context_for_runtime(ctx, memo):
    import bpy
    if ctx.unsupported(): raise ValueError(ctx.unsupported())
    cfg=Path(bpy.utils.system_resource('DATAFILES',path='colormanagement'))
    if not (cfg/'config.ocio').is_file(): cfg=Path(bpy.utils.resource_path('LOCAL'))/'datafiles/colormanagement'
    config=(cfg/'config.ocio').resolve()
    if Path(os.environ.get('OCIO') or config).resolve()!=config:
        raise ValueError('Unverified runtime OCIO override')
    if 'runtime_ocio' not in memo: memo['runtime_ocio']=bundled_config_id(cfg)
    if memo['runtime_ocio']!=ctx.ocio or bpy.app.build_hash.decode()!=ctx.blender_build:
        raise ValueError('EXR conversion requires matching OCIO and Blender build')


def convert(source, target, canvas, ctx):
    import bpy
    from .exr_preparation import prepare_linear
    from ..images.colour_context import view_parameters
    scene=bpy.data.scenes.new('HandOff compact EXR conversion')
    try:
        scene.display_settings.display_device=ctx.display
        scene.display_settings.emulation=ctx.emulation
        for k,v in ctx.view.items(): setattr(scene.view_settings,k,v)
        scene.render.dither_intensity=ctx.dither
        def resolve(image):
            if (image.colorspace_settings.name!=ctx.source_space or image.alpha_mode!=ctx.association or
                view_parameters(scene.view_settings)!=ctx.view):
                raise ValueError('Runtime EXR interpretation or view differs from captured context')
            return ctx
        prepared=prepare_linear(scene,source,target,canvas,resolve,allow_empty=True)
        # Match the established compact PNG policy exactly after integer
        # quantisation, including a genuinely blank 1x1 zero RGBA resource.
        # This scans only the predicted ROI, never a full native PNG.
        import numpy as np
        from ..images.png16 import read_png16_samples
        from .island_cache import write_samples
        started=perf_counter()
        pixels=read_png16_samples(target)
        ys,xs=np.nonzero(pixels[...,3]) if pixels.size<=4096 else (None,None)
        if ys is None:
            occupied=pixels[...,3]!=0
            ys=np.flatnonzero(occupied.any(axis=1));xs=np.flatnonzero(occupied.any(axis=0))
        x,y,w,h=prepared['bounds']
        if len(xs):
            x0,y0,x1,y1=int(xs.min()),int(ys.min()),int(xs.max())+1,int(ys.max())+1
            final=[x+x0,y+y0,x1-x0,y1-y0];samples=pixels[y0:y1,x0:x1]
        else:
            final=[0,0,1,1];samples=np.zeros((1,1,4),np.uint16)
        if final!=prepared['bounds'] or not len(xs):
            replacement=target.with_name('normalized.png')
            write_samples(replacement,samples,16,target)
            os.replace(replacement,target)
            prepared.update(bounds=final,sha256=resource_digest(target),
                            derivative_id=ctx.derivative_id(prepared['source_sha256'],final),
                            converted_pixel_key=ctx.derivative_id(prepared['source_pixel_id'],final))
        prepared['timings']['quantized_roi_normalization']=perf_counter()-started
        return prepared
    finally: bpy.data.scenes.remove(scene)


def check_consumer(entry, job):
    """Reject consumers that need native PNG, before any capture is omitted."""
    from ..exports.pipeline import parse_layer
    from ..core.layers import tags
    if (job.get('cache_kind')!='PNG16' or int(job.get('depth',0))!=16 or job.get('extension')!='.png' or job.get('format') not in ('PSD','PSB','OCA') or
        job.get('flatten') or not job.get('trim_empty_pixels',True) or not job.get('save_as_render',True) or
        not entry.get('cache_colour_rgba') or not entry.get('source_identity') or entry.get('render_disabled') or
        entry.get('gp_render_source') or entry.get('vector_svg') or entry.get('cache_sha256') or entry.get('publication_exr') or
        parse_layer(entry,False)[1] not in ('normal','multiply','overlay') or
        any('merge' in tags(p) for p in (entry.get('collection_path','')+'/'+entry['name']).split('/'))):
        raise ValueError('Unsupported compact EXR consumer; retain native capture')
    if job.get('format')=='OCA':
        from ..formats.oca.controls import options
        if not options(job)['trimWhitespace']: raise ValueError('Untrimmed OCA needs native representation')


def descriptor(entry, job, root):
    """Validate the manifest binding, never guess by filename or authored name."""
    check_consumer(entry,job)
    r=entry['publication_compact_exr']
    frame=entry.get('cache_frame',job.get('cache_frame',job.get('frame')))
    canvas=job.get('canvas_size')
    if (not isinstance(canvas,list) or len(canvas)!=2 or any(type(v)!=int or v<1 for v in canvas) or
        type(frame)!=int or not re.fullmatch(r'layer_[A-Za-z0-9_]+',entry['slug']) or
        r.get('schema')!=1 or r.get('identity')!=entry['source_identity'] or r.get('frame')!=frame or
        r.get('canvas')!=canvas or r.get('scene')!=job.get('source_scene') or r.get('node')!=job.get('node_name') or
        not re.fullmatch(r'[0-9a-f]{64}',r.get('sha256',''))):
        raise ValueError('Invalid compact EXR capture binding')
    folder=Path(job['dir']).resolve(); source=root/r['path']
    if (not folder.is_relative_to(root) or not source.is_relative_to(root/'authoritative-exr') or
        source.resolve()!=source or source.suffix!='.exr' or not source.is_file()):
        raise ValueError('Compact EXR source must be a pinned job-owned file')
    key=(folder/(entry['slug']+f'{frame:04d}.png')).relative_to(root).as_posix()
    ctx=ColourContext(**r['context'])
    if ctx.unsupported(): raise ValueError(ctx.unsupported())
    return key,source,ctx,canvas,r


def resolve(job, entry):
    """Resolve/cache a compact derivative; no native full-canvas PNG is read or written."""
    from .compact_cache import _active, digest, layer_folder, safe_resource
    from ..runtime.performance import stage
    state=_active.get()
    if state is None: raise ValueError('Compact EXR requires an active publication cache')
    root,folder,_,data,_,_,scratch,info=state
    key,source,ctx,canvas,r=descriptor(entry,job,root)
    if os.environ.get('HANDOFF_PRIVATE_COMPACT_EXR_ROOT')!=str(root):
        from ..runtime.native_exr import authorized
        if not authorized(root,key,r,info):
            raise ValueError('Compact EXR is an explicitly private experiment or needs a native capture receipt')
    context_for_runtime(ctx,info)
    with stage('compact_exr_integrity'):
        if digest(source)!=r['sha256']: raise ValueError('Changed authoritative EXR: '+key)
    binding=identity([key,r,canvas])
    info['source_layers'][key]=json.dumps(['source',entry['source_identity'],entry['slug']],separators=(',',':'))
    layer,source_key=layer_folder(folder,key,r['sha256'])
    prior=data['resources'].get(key,{})
    # Logical keys have distinct files even if encoded bytes happen to match:
    # consumers must not confuse identical artwork at different canvas offsets.
    target=layer/('e'+binding[:20]+'.png')
    if not safe_resource(folder,target): raise ValueError('Unsafe EXR derivative path')
    from ..runtime.grease_pencil_cache import _png_shape
    def png_shape(path):
        try:
            w,h,d,c=_png_shape(path)
            return (w,h) if (d,c)==(16,6) else None
        except (OSError,ValueError):return None
    def usable(row):
        box=row.get('bounds',[])
        return (row.get('runtime_exr_binding')==binding and row.get('canvas')==canvas and
                row.get('resource')==target.relative_to(root).as_posix() and
                row.get('exr_sha256')==r['sha256'] and len(box)==4 and
                all(type(x)==int for x in box) and min(box[:2])>=0 and min(box[2:])>0 and
                box[0]+box[2]<=canvas[0] and box[1]+box[3]<=canvas[1] and
                row.get('derivative_id')==ctx.derivative_id(r['sha256'],box) and
                target.is_file() and digest(target)==row.get('sha256') and png_shape(target)==tuple(box[2:]))
    if usable(prior):
        row=prior;info['metrics']['runtime_exr_hits']+=1
    else:
        if target.exists() and prior.get('runtime_exr_binding') not in (None,binding):
            raise ValueError('Compact EXR derivative name collision')
        validate_header(source,canvas)
        with tempfile.TemporaryDirectory(dir=scratch) as tmp:
            staging=Path(tmp)/'roi.png'
            with stage('compact_exr_conversion'):
                prepared=convert(source,staging,canvas,ctx)
            if prepared['source_sha256']!=r['sha256'] or digest(source)!=r['sha256']:
                raise ValueError('EXR changed during conversion')
            # Keep the exact placement in the indexed row; no reference PNG.
            os.replace(staging,target)
        row=dict(policy='visible-alpha-v1',source_sha256=r['sha256'],resource=target.relative_to(root).as_posix(),
                 sha256=prepared['sha256'],canvas=canvas,bounds=prepared['bounds'],depth=16,
                 source_bytes=source.stat().st_size,resource_bytes=target.stat().st_size,exr_sha256=r['sha256'],
                 derivative_id=prepared['derivative_id'],source_pixel_id=prepared['source_pixel_id'],
                 converted_pixel_key=prepared['converted_pixel_key'],runtime_exr_binding=binding,
                 layer=layer.name,source_key=source_key)
        if not usable(row): raise ValueError('Invalid compact EXR derivative')
        info['metrics']['runtime_exr_encodes']+=1
        info['metrics']['runtime_exr_full_canvas_allocations']+=prepared.get('full_numpy_rgba_allocations',0)
        for k,v in prepared['timings'].items(): info['metrics']['runtime_exr_'+k+'_seconds']+=v
        data['resources'][key]=row
    aliases=info.setdefault('runtime_exr_aliases',{})
    alias=(target,row['bounds'],canvas,None)
    if target in aliases and aliases[target]!=alias: raise ValueError('Ambiguous EXR placement')
    aliases[target]=alias
    info['metrics']['runtime_exr_inputs']+=1
    print('[HandOff] Compact EXR input:',key,'bounds:',row['bounds'],flush=True)
    return target
