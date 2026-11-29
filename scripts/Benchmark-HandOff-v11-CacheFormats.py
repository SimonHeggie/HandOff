#!/usr/bin/env python3
"""HandOff v0.7.70 diagnostic only. No renders, no writes to retained inputs.
Run with system python3; child Blender uses the v0.7.69 source checkout.
"""
import argparse, json, os, re, shutil, struct, subprocess, sys, time, tempfile, resource
from pathlib import Path

HOME=Path.home()
ROOT=HOME/'Documents/HandOff-Integration-v11'
DEFAULT_JOB=HOME/'.cache/asset-parts/jobs/layered_render_zj0et0rn'
DEFAULT_BLENDER=HOME/'.Applications/Blender/beta/blender/blender'

def dump(path,data):
    path.write_text(json.dumps(data,indent=2,allow_nan=False)+'\n')

def stamp(p):
    s=p.stat();return {'bytes':s.st_size,'mtime_ns':s.st_mtime_ns,'inode':s.st_ino}

def exr_header(path):
    """Inspect original header without decoding. First part only."""
    def cstr(f):
        b=bytearray()
        while len(b)<1024:
            c=f.read(1)
            if not c: raise ValueError('truncated EXR header')
            if c==b'\0':return b.decode('ascii')
            b.extend(c)
        raise ValueError('oversized EXR name')
    with path.open('rb') as f:
        magic,version=struct.unpack('<II',f.read(8))
        if magic!=20000630:raise ValueError('not EXR')
        out={'version_flags':version,'multipart':bool(version&0x1000)}
        while True:
            name=cstr(f)
            if not name:break
            typ=cstr(f); n=struct.unpack('<I',f.read(4))[0]
            if n>64*1024*1024:raise ValueError('oversized EXR attribute')
            if name in ('dataWindow','displayWindow','compression','channels'):
                v=f.read(n)
                if len(v)!=n:raise ValueError('truncated EXR attribute')
                if typ=='box2i':out[name]=list(struct.unpack('<4i',v))
                elif name=='compression':out[name]=v[0]
                elif name=='channels':
                    channels={};off=0
                    while off<len(v) and v[off]:
                        end=v.index(0,off);key=v[off:end].decode();off=end+1
                        channels[key]=struct.unpack_from('<i',v,off)[0];off+=16
                    out[name]=channels
            else:f.seek(n,1)
        return out

def discover(job,exr_root,names,frame,allow_stale=False):
    payload=json.loads((job/'jobs.json').read_text()); jobs=payload['jobs']
    def inside(p):
        p=Path(p).resolve()
        if not p.is_relative_to(job.resolve()):raise ValueError('capture path outside retained job: '+str(p))
        return p
    def rows(j):return j.get('oca_frames') or [j]
    captures={}; snapshots=[]
    for j in jobs:
        if j.get('cache_kind') not in ('PNG8','PNG16'):continue
        for row in rows(j):
            f=int(row.get('cache_frame',row.get('frame',-1)))
            for e in row.get('manifest',[]):
                plan=e.get('gp_render_source') or {}
                if plan.get('snapshot') and inside(plan['snapshot']).is_file():snapshots.append((inside(plan['snapshot']),plan['scene']))
                if f!=frame or e.get('render_disabled') or e.get('publication_exr') or e.get('gp_render_source') or not e.get('cache_colour_rgba',True):continue
                if not e.get('slug') or not e.get('source_identity'):continue
                key=(j.get('source_scene'),j.get('node_name'),e['name'],e['source_identity'])
                folder=inside(row.get('dir',j['dir']))
                p=inside(folder/(e['slug']+f'{f:04d}.png'))
                if p.is_file():
                    c=captures.setdefault(key,{'name':e['name'],'frame':f,'scene':key[0],'node':key[1],'identity':key[3],'canvas':j.get('canvas_size'),'pngs':{},'save_as_render':{}})
                    d=str(j.get('depth'));c['pngs'][d]=str(p);c['save_as_render'][d]=bool(j.get('save_as_render',True))
    if not snapshots:raise ValueError('No retained source snapshot available for colour settings')
    available=list(exr_root.rglob('*.exr')); selected=[]; skipped=[]
    for key,c in captures.items():
        if names and c['name'] not in names:continue
        scene,node,name,_=key
        # Native EXR convention verified in v0.7.66 render log; exact basename only.
        filename=f'{scene}{name}{frame:04d}.exr'
        matches=[p.resolve() for p in available if p.name==filename and any(re.sub(r'^\d+_','',part)==str(node).replace(' ','_') for part in p.parts)]
        if len(matches)!=1:
            skipped.append({'name':name,'reason':'no unique matching native EXR','matches':[str(p) for p in matches]});continue
        p=matches[0]; header=exr_header(p)
        if header.get('multipart') or set(header.get('channels',{}))!={'R','G','B','A'}:
            skipped.append({'name':name,'reason':'not single-part RGBA EXR','header':header});continue
        dw=header.get('displayWindow');data=header.get('dataWindow')
        if not dw or not data or dw!=data or dw[:2]!=[0,0] or [dw[2]+1,dw[3]+1]!=c['canvas']:
            skipped.append({'name':name,'reason':'unexpected source windows/canvas','header':header});continue
        age=max(abs(p.stat().st_mtime-Path(v).stat().st_mtime) for v in c['pngs'].values())
        if age>180 and not allow_stale:
            skipped.append({'name':name,'reason':'EXR/PNG modification times differ by >180s','seconds':age});continue
        c.update(exr=str(p),header=header,mtime_delta_s=age,provenance='filename, manifest socket identity, dimensions and mtime; pixel parity still required')
        selected.append(c)
    return selected,skipped,snapshots

def samples(p,depth):
    import numpy as np
    if depth==16:
        from handoff.images.png16 import read_png16_samples
        return read_png16_samples(p)
    from PIL import Image
    with Image.open(p) as im:return np.asarray(im.convert('RGBA')).copy()

def bounds(a,visible=False):
    import numpy as np
    mask=(a[...,3]!=0) if visible else np.any(a!=0,axis=2)
    xs=np.flatnonzero(mask.any(axis=0));ys=np.flatnonzero(mask.any(axis=1))
    return [int(xs[0]),int(ys[0]),int(xs[-1]+1),int(ys[-1]+1)] if len(xs) else [0,0,1,1]

def compare(a,b,offset=None):
    import numpy as np
    if a.shape!=b.shape:return {'shape_mismatch':[list(a.shape),list(b.shape)],'exact':False}
    count=visible=alpha=peak=0;total=0; rgbpeak=0
    for y in range(0,len(a),64):
        x=a[y:y+64];z=b[y:y+64];d=np.abs(x.astype('int32')-z.astype('int32')); m=(x[...,3]!=0)|(z[...,3]!=0)
        count+=int(np.count_nonzero(d));visible+=int(np.count_nonzero(np.any(d!=0,axis=2)&m));alpha+=int(np.count_nonzero(d[...,3]));peak=max(peak,int(d.max()));total+=int(m.sum())
        if m.any():rgbpeak=max(rgbpeak,int(d[...,:3][m].max()))
    return dict(exact=count==0,changed_samples=count,peak_integer_difference=peak,alpha_changed_pixels=alpha,visible_changed_pixels=visible,visible_pixels=total,visible_rgb_peak=rgbpeak)

def colour(p):
    import hashlib
    from handoff.images.png16 import iter_colour_chunks
    with p.open('rb') as f:return {k.decode():hashlib.sha256(v).hexdigest() for k,v in iter_colour_chunks(f)}

def quantized_alpha_metrics(alpha, reference, depth):
    """Diagnose a proposed destination alpha rule, not a production policy."""
    import numpy as np
    levels=65535 if depth==16 else 255
    H,W=alpha.shape
    mismatch=missing=extra=peak=0; left=W;top=H;right=bottom=0
    for y in range(0,H,64):
        z=np.rint(np.clip(alpha[y:y+64],0,1)*levels).astype(np.int32)
        r=reference[y:y+64].astype(np.int32)
        delta=np.abs(z-r);mismatch+=int(np.count_nonzero(delta));peak=max(peak,int(delta.max()))
        missing+=int(np.count_nonzero((z==0)&(r!=0)));extra+=int(np.count_nonzero((z!=0)&(r==0)))
        ys=np.flatnonzero((z!=0).any(axis=1));xs=np.flatnonzero((z!=0).any(axis=0))
        if len(xs):left=min(left,int(xs[0]));right=max(right,int(xs[-1])+1);top=min(top,y+int(ys[0]));bottom=max(bottom,y+int(ys[-1])+1)
    return dict(changed_alpha_samples=mismatch,peak_integer_difference=peak,missing_visible=missing,extra_visible=extra,
        candidate_bounds=[left,top,right,bottom] if right else [0,0,1,1])


def quantize16_to8(a):
    import numpy as np
    # Exact nearest-integer conversion between integer endpoint mappings. No
    # view transform or alpha operation. This is a candidate, not Blender's
    # promised dither rule; compare its result to both native paths.
    return ((a.astype(np.uint32)+128)//257).astype(np.uint8)


def precision_probe(c,scene,src,a,stats,out,configure,clock):
    import bpy,numpy as np
    original_dither=float(scene.render.dither_intensity)
    stats['precision_only']=True;stats['full_exr_codec_tests']=[]
    refs={}; full={}; source_bounds={}
    try:
        # Reference PNGs are never modified; all candidates are private files.
        for d,reference in c['pngs'].items():
            depth=int(d);ref=Path(reference);orig=samples(ref,depth);refs[d]=orig
            source_bounds[d]=bounds(orig,True)
            stats['reference_pngs'][d]=dict(native_bytes=ref.stat().st_size,visible_bounds=source_bounds[d],exact_bounds=bounds(orig))
            stats['reference_pngs'][d]['float_alpha_rule']=quantized_alpha_metrics(a[...,3],orig[...,3],depth)
            configure(depth,save=c['save_as_render'][d]);target=out/f'candidate-{d}.png'
            _,sec=clock(lambda:src.save_render(str(target),scene=scene));converted=samples(target,depth);full[d]=converted
            stats['parity'][d]=dict(compare(orig,converted),encode_seconds=sec,colour_metadata_equal=colour(ref)==colour(target))
            target.unlink(missing_ok=True)
        if '8' in refs:
            configure(8,save=c['save_as_render']['8']);target=out/'repeat-dither.png'
            src.save_render(str(target),scene=scene);repeat=samples(target,8);target.unlink(missing_ok=True)
            report=dict(repeat_at_original_dither=compare(full['8'],repeat));del repeat
            scene.render.dither_intensity=0
            target=out/'undithered.png';src.save_render(str(target),scene=scene);undithered=samples(target,8);target.unlink(missing_ok=True)
            report['undithered_vs_reference']=compare(refs['8'],undithered)
            report['dithered_vs_undithered']=compare(full['8'],undithered)
            if '16' in refs:
                # Quantization does not itself prove colour-space equivalence.
                derived=quantize16_to8(refs['16']);report['png16_to_png8_vs_native']=compare(refs['8'],derived)
                report['png16_to_png8_vs_undithered']=compare(undithered,derived);del derived
            stats['dither_probe']=report;del undithered
            scene.render.dither_intensity=original_dither
        # Crop at actual destination alpha bounds and compare to full-image
        # conversion. Hidden RGB and any zero-alpha HDR emission are counted,
        # never treated as universally disposable source data.
        for d,orig in refs.items():
            depth=int(d);x,y,X,Y=source_bounds[d];crop=np.ascontiguousarray(a[y:Y,x:X])
            im=bpy.data.images.new('HandOffPrecisionProbe',width=X-x,height=Y-y,alpha=True,float_buffer=True)
            try:
                im.alpha_mode=src.alpha_mode;im.colorspace_settings.name=src.colorspace_settings.name
                im.pixels.foreach_set(np.ascontiguousarray(crop[::-1]).ravel());im.update()
                configure(depth,save=c['save_as_render'][d]);target=out/f'crop-{d}.png'
                _,sec=clock(lambda:im.save_render(str(target),scene=scene));converted=samples(target,depth)
                before=full[d];r=compare(orig[y:Y,x:X],converted);r['against_full_exr_conversion']=compare(before[y:Y,x:X],converted)
                strips=(before[:y],before[Y:],before[y:Y,:x],before[y:Y,X:]);original_strips=(orig[:y],orig[Y:],orig[y:Y,:x],orig[y:Y,X:])
                r.update(encode_seconds=sec,colour_metadata_equal=colour(Path(c['pngs'][d]))==colour(target),
                    outside_candidate_alpha_nonzero=sum(int(np.count_nonzero(v[...,3])) for v in strips),
                    outside_reference_alpha_nonzero=sum(int(np.count_nonzero(v[...,3])) for v in original_strips),
                    outside_reference_nonzero_samples=sum(int(np.count_nonzero(v)) for v in original_strips),
                    crop_bounds=[x,y,X,Y],canvas_pixels=int(a.shape[0]*a.shape[1]),crop_pixels=(X-x)*(Y-y))
                stats['parity'][d]['destination_crop']=r;target.unlink(missing_ok=True);del converted
            finally:bpy.data.images.remove(im)
        stats['peak_process_rss_mib']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024
        dump(out/'metrics.json',stats)
    finally:
        scene.render.dither_intensity=original_dither
        bpy.data.images.remove(src)
    print('PASS: precision diagnostic completed; each parity gate is reported separately.',flush=True)


def worker(casefile):
    import bpy,numpy as np
    c=json.loads(casefile.read_text()); out=casefile.parent
    sys.path.insert(0,c['source_parent'])
    from handoff.images.pillow import ensure_pillow
    ensure_pillow()
    from handoff.images.png16 import encode_png16_samples
    from PIL import Image
    stats={'case':c,'blender':bpy.app.version_string,'reference_pngs':{},'parity':{},'codec_tests':[]}
    # No frame_set, dependency evaluation, render, or save of a .blend.
    bpy.ops.wm.open_mainfile(filepath=c['snapshot'],load_ui=False,use_scripts=False)
    scene=bpy.data.scenes[c['scene']]; settings=scene.render.image_settings
    stats['colour_context']={k:str(getattr(scene.view_settings,k,None)) for k in ('view_transform','look','exposure','gamma','use_curve_mapping')}
    stats['colour_context'].update(display_device=scene.display_settings.display_device,dither=scene.render.dither_intensity)
    stats['colour_context']['snapshot_frame']=scene.frame_current
    stats['colour_context']['note']='Snapshot settings; animated or per-socket overrides may differ. Parity is the gate.'
    def clock(fn):
        t=time.perf_counter(); v=fn();return v,time.perf_counter()-t
    def image_array(im):
        w,h=map(int,im.size); ch=int(im.channels)
        if ch!=4:raise ValueError(f'expected RGBA, got {ch}')
        arr=np.empty(w*h*ch,np.float32);im.pixels.foreach_get(arr)
        return arr.reshape(h,w,ch)[::-1].copy()
    src,loadtime=clock(lambda:bpy.data.images.load(c['exr'],check_existing=False)); a,readtime=clock(lambda:image_array(src))
    if not np.isfinite(a).all():raise ValueError('nonfinite samples: retain original EXR')
    if [a.shape[1],a.shape[0]]!=c['canvas']:raise ValueError('EXR Blender decode dimension mismatch')
    vb=bounds(a,True); eb=bounds(a);x0,y0,x1,y1=eb;
    crop=None if c.get('precision_only') else np.ascontiguousarray(a[y0:y1,x0:x1]);
    stats.update(source_exr_bytes=Path(c['exr']).stat().st_size,exr_load_seconds=loadtime,exr_pixels_seconds=readtime,exr_alpha_mode=src.alpha_mode,exr_colorspace=src.colorspace_settings.name,visible_bounds=vb,exact_bounds=eb,canvas_pixels=int(a.shape[0]*a.shape[1]),compact_pixels=(x1-x0)*(y1-y0),hidden_rgb_pixels=int(np.count_nonzero((a[...,3]==0)&np.any(a[...,:3]!=0,axis=2))))
    print('EXR bounds:',vb,'exact:',eb,'alpha:',src.alpha_mode,flush=True)
    def configure(depth,fmt='PNG',codec=None,save=True):
        settings.media_type='IMAGE';settings.file_format=fmt;settings.color_mode='RGBA';settings.color_depth=str(depth)
        if codec:settings.exr_codec=codec
        if hasattr(settings,'color_management'):settings.color_management='FOLLOW_SCENE'
        if not save:
            raise ValueError('non-render PNG policy is not equivalent to save_render; skipped')
    if c.get('precision_only'):
        return precision_probe(c,scene,src,a,stats,out,configure,clock)
    # Save full EXR directly using original snapshot scene settings, then compare.
    for d,p in c['pngs'].items():
        depth=int(d);ref=Path(p); orig,rt=clock(lambda:samples(ref,depth)); bb=bounds(orig,True); xx,yy,xx1,yy1=bb; cr=orig[yy:yy1,xx:xx1]
        dest=out/f'baseline-compact-{d}.png'
        def encode():
            if depth==16:dest.write_bytes(encode_png16_samples(cr,source_path=ref))
            else:
                with Image.open(ref) as im:icc=im.info.get('icc_profile')
                Image.fromarray(cr,'RGBA').save(dest,compress_level=6,**({'icc_profile':icc} if icc else {}))
        _,wt=clock(encode); back,rd=clock(lambda:samples(dest,depth))
        stats['reference_pngs'][d]=dict(native_bytes=ref.stat().st_size,native_decode_seconds=rt,compact_encode_seconds=wt,compact_decode_seconds=rd,compact_bytes=dest.stat().st_size,visible_bounds=bb,exact_bounds=bounds(orig),compact_exact=compare(cr,back)['exact'])
        del back
        try:
            configure(depth,save=c['save_as_render'][d]); full=out/f'from-exr-{d}.png'
            _,sec=clock(lambda:src.save_render(str(full),scene=scene)); candidate,dec=clock(lambda:samples(full,depth))
            result=compare(orig,candidate);result.update(encode_seconds=sec,decode_seconds=dec,bytes=full.stat().st_size,colour_metadata_equal=colour(ref)==colour(full),reference_colour=colour(ref),candidate_colour=colour(full));stats['parity'][d]=result
            # Crop encoded output only AFTER applying same native colour transform.
            # Separate test of cropped float save below detects coordinate-dependent dithering.
            del candidate
        except Exception as e:stats['parity'][d]={'exact':False,'error':str(e)}
        print('PNG'+d,'parity:',stats['parity'][d],flush=True)
        del orig,cr
    stats['full_exr_codec_tests']=[]
    for codec in ('NONE','ZIP'):
        dest=out/f'full-probe-{codec}.exr'
        try:
            configure(32,'OPEN_EXR',codec);_,wt=clock(lambda:src.save_render(str(dest),scene=scene));t=time.perf_counter();other=bpy.data.images.load(str(dest),check_existing=False)
            try:back=image_array(other)
            finally:bpy.data.images.remove(other)
            rd=time.perf_counter()-t;stats['full_exr_codec_tests'].append(dict(codec=codec,bytes=dest.stat().st_size,write_seconds=wt,read_seconds=rd,exact=bool(np.array_equal(back,a)),header=exr_header(dest)));del back
        except Exception as e:stats['full_exr_codec_tests'].append(dict(codec=codec,error=str(e)))
        finally:dest.unlink(missing_ok=True)
    bpy.data.images.remove(src);del a
    # Raw array representation, including complete read (not just mmap open).
    npy=out/'r0001.npy';_,wt=clock(lambda:np.save(npy,crop,allow_pickle=False)); arr,rd=clock(lambda:np.load(npy,allow_pickle=False)); exact=bool(np.array_equal(arr,crop));del arr
    def mmap_read():
        mm=np.load(npy,mmap_mode='r',allow_pickle=False);return np.array(mm,copy=True)
    arr,mt=clock(mmap_read);stats['codec_tests'].append(dict(codec='NPY float32',bytes=npy.stat().st_size,write_seconds=wt,read_seconds=rd,mmap_full_read_seconds=mt,exact=exact and bool(np.array_equal(arr,crop))));del arr
    # Generated image is a benchmark candidate, not certified source representation.
    im=bpy.data.images.new('CacheFormatProbe',width=crop.shape[1],height=crop.shape[0],alpha=True,float_buffer=True)
    im.alpha_mode=stats['exr_alpha_mode']; im.colorspace_settings.name=stats['exr_colorspace']; im.pixels.foreach_set(np.ascontiguousarray(crop[::-1]).ravel());im.update()
    for depth,codec in [(32,c) for c in ('NONE','ZIP','ZIPS','PIZ','RLE')]+[(16,'ZIP')]:
        p=out/f'r0001-{depth}-{codec}.exr'
        try:
            configure(depth,'OPEN_EXR',codec);_,wt=clock(lambda:im.save_render(str(p),scene=scene)); t=time.perf_counter(); other=bpy.data.images.load(str(p),check_existing=False)
            try:back=image_array(other)
            finally:bpy.data.images.remove(other)
            rd=time.perf_counter()-t; exact=bool(np.array_equal(back,crop));err=float(np.max(np.abs(back-crop))) if back.shape==crop.shape else None
            stats['codec_tests'].append(dict(codec=f'Blender EXR{depth} '+codec,bytes=p.stat().st_size,write_seconds=wt,read_seconds=rd,exact=exact,peak_float_difference=err,header=exr_header(p)));del back
        except Exception as e:stats['codec_tests'].append(dict(codec=codec,error=str(e)))
    for d,p in c['pngs'].items():
        try:
            configure(int(d),save=c['save_as_render'][d]);dest=out/f'crop-from-exr-{d}.png';_,sec=clock(lambda:im.save_render(str(dest),scene=scene)); back=samples(dest,int(d)); ref=samples(Path(p),int(d)); b=compare(ref[y0:y1,x0:x1],back); b.update(outside_reference_nonzero=bool(np.any(ref[:y0]) or np.any(ref[y1:]) or np.any(ref[y0:y1,:x0]) or np.any(ref[y0:y1,x1:])),encode_seconds=sec,colour_metadata_equal=colour(Path(p))==colour(dest)); stats['parity'][d]['crop_first']=b;del back,ref
        except Exception as e:stats['parity'][d]['crop_first']={'exact':False,'error':str(e)}
    bpy.data.images.remove(im)
    stats['peak_process_rss_mib']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024
    dump(out/'metrics.json',stats)
    print('PASS: diagnostic completed (individual parity gates reported separately)',flush=True)

def direct(run):
    """Optional OpenEXR Python 3.x binding: true data windows and multipart."""
    import OpenEXR as exr,numpy as np
    if not hasattr(exr,'File'):raise RuntimeError('Modern OpenEXR.File API required')
    cases=[]; metrics=[]
    for p in sorted(run.glob('Layer_*/metrics.json')):
        m=json.loads(p.read_text());c=m['case'];f=exr.File(c['exr']);parts=f.parts
        if len(parts)!=1:continue
        header=f.header();channels=f.channels()
        if 'RGBA' not in channels:continue
        a=channels['RGBA'].pixels; b=bounds(a);x,y,x1,y1=b;crop=np.ascontiguousarray(a[y:y1,x:x1]);display=header['displayWindow'];dw=(np.array([x,y],dtype=np.int32),np.array([x1-1,y1-1],dtype=np.int32))
        attrs={'type':exr.scanlineimage,'displayWindow':display,'dataWindow':dw}
        for k in ('pixelAspectRatio','chromaticities','screenWindowCenter','screenWindowWidth'):
            if k in header:attrs[k]=header[k]
        for codec in ('NO_COMPRESSION','ZIP_COMPRESSION','PIZ_COMPRESSION','ZIPS_COMPRESSION','RLE_COMPRESSION'):
            target=p.parent/('direct-'+codec+'.exr'); h=dict(attrs,compression=getattr(exr,codec));t=time.perf_counter();exr.File(h,{'RGBA':crop}).write(str(target));wt=time.perf_counter()-t;t=time.perf_counter();r=exr.File(str(target));back=r.channels()['RGBA'].pixels;rd=time.perf_counter()-t
            metrics.append(dict(case=c['name'],codec=codec,bytes=target.stat().st_size,write_seconds=wt,read_seconds=rd,exact=bool(np.array_equal(back,crop)),data_window=exr_header(target).get('dataWindow'),display_window=exr_header(target).get('displayWindow')))
        cases.append((c['name'],dict(attrs,compression=exr.ZIP_COMPRESSION),crop))
        del a,f,channels
    multipart=None
    if len(cases)>=2:
        # Two differently cropped real layers, same display window. Do not mix canvases.
        cases=cases[:2]; a,b=cases
        if np.array_equal(a[1]['displayWindow'],b[1]['displayWindow']):
            dest=run/'multipart-probe.exr';t=time.perf_counter();exr.File([exr.Part(h,{'RGBA':arr},f'part{i}') for i,(_,h,arr) in enumerate(cases)]).write(str(dest));wt=time.perf_counter()-t;t=time.perf_counter();r=exr.File(str(dest));rd=time.perf_counter()-t
            multipart=dict(bytes=dest.stat().st_size,write_seconds=wt,read_seconds=rd,parts=[dict(name=n,exact=bool(np.array_equal(part.channels['RGBA'].pixels,arr)),data_window=[v.tolist() for v in part.header['dataWindow']]) for part,(n,h,arr) in zip(r.parts,cases)])
    dump(run/'direct-openexr.json',dict(codec_tests=metrics,multipart=multipart,peak_process_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024))

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--root',type=Path,default=ROOT);ap.add_argument('--job',type=Path,default=DEFAULT_JOB);ap.add_argument('--blender',type=Path,default=DEFAULT_BLENDER);ap.add_argument('--exr-root',type=Path);ap.add_argument('--frame',type=int,default=2);ap.add_argument('--layers',nargs='+',default=['Combined','Arms_Upper','Eyes_Base','Neck','Hood_FG']);ap.add_argument('--all-layers',action='store_true');ap.add_argument('--allow-stale',action='store_true',help='Diagnostic only; accept older EXR candidates, still require parity');ap.add_argument('--openexr-python',type=Path,help='Optional existing Python interpreter with NumPy and modern OpenEXR binding');ap.add_argument('--timeout',type=int,default=600);ap.add_argument('--precision-only',action='store_true',help='Skip codecs; isolate dither, quantized alpha and destination crop parity');a=ap.parse_args()
    root=a.root.expanduser().resolve();job=a.job.expanduser().resolve();blender=a.blender.expanduser().resolve();source=root/'src/handoff';exrroot=(a.exr_root or root/'exports/NATIVE_EXR').expanduser().resolve()
    for p in (job/'jobs.json',blender,source/'images/png16.py',exrroot):
        if not p.exists():ap.error('missing '+str(p))
    cases,skipped,snapshots=discover(job,exrroot,None if a.all_layers else a.layers,a.frame,a.allow_stale)
    if not cases:raise SystemExit('No matched captures. Details: '+json.dumps(skipped,indent=2))
    runs=root/'runs';runs.mkdir(exist_ok=True);run=Path(tempfile.mkdtemp(prefix='cache-precision-v070-' if a.precision_only else 'cache-formats-v070-',dir=runs));print('Private diagnostics:',run,flush=True)
    snapdir=run/'snapshots';snapdir.mkdir();copies={};inputs={job/'jobs.json'}
    for c in cases:
        choices=[p for p,s in snapshots if s==c['scene']]
        if not choices:raise ValueError('no matching scene snapshot '+str(c['scene']))
        snap=choices[0];inputs.add(snap)
        if snap not in copies:
            dest=snapdir/f's{len(copies):03d}.blend';shutil.copy2(snap,dest);copies[snap]=dest
        c.update(snapshot=str(copies[snap]),source_parent=str(source.parent),precision_only=a.precision_only);inputs.update([Path(c['exr']),*map(Path,c['pngs'].values())])
    before={str(p):stamp(p) for p in inputs};dump(run/'input-manifest.json',dict(cases=cases,skipped=skipped,source_stamps=before))
    env=dict(os.environ);env.setdefault('HANDOFF_CACHE',str(root/'pillow-cache'))
    for k in ('CONFIG','SCRIPTS','DATAFILES'):
        p=run/('blender-'+k.lower());p.mkdir();env['BLENDER_USER_'+k]=str(p)
    results=[]; failures=[]
    for i,c in enumerate(cases):
        mem=Path('/proc/meminfo')
        if mem.is_file():
            match=re.search(r'^MemAvailable:\s+(\d+)',mem.read_text(),re.M)
            if match and int(match.group(1))<8*1024*1024:
                failures.append({'case':c['name'],'error':'less than 8 GiB available RAM; benchmark stopped before starting a worker'})
                print('Stopping: insufficient available RAM. Close Blender and retry.',flush=True);break
        d=run/f'Layer_{i+1:04d}';d.mkdir();cf=d/'layer.json';dump(cf,c)
        print(f"[{i+1}/{len(cases)}] {c['name']} frame {a.frame}",flush=True)
        cmd=[str(blender),'-b','--factory-startup','-noaudio','--disable-autoexec','--python-exit-code','1','--python',str(Path(__file__).resolve()),'--','--worker',str(cf)]
        try:
            with (d/'blender.log').open('w') as log:r=subprocess.run(cmd,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=a.timeout)
            if r.returncode or not (d/'metrics.json').is_file():raise RuntimeError(f'worker exit {r.returncode}, see {d}/blender.log')
            m=json.loads((d/'metrics.json').read_text());results.append(m)
            print('  bounds:',m['visible_bounds'],'exact:',m['exact_bounds'],'peak MiB:',round(m['peak_process_rss_mib'],1),flush=True)
            for depth,p in m['parity'].items():print('  PNG'+depth,'exact:',p.get('exact'),'visible changed:',p.get('visible_changed_pixels'),'alpha changed:',p.get('alpha_changed_pixels'),'colour tags equal:',p.get('colour_metadata_equal'),flush=True)
            for x in m['full_exr_codec_tests']+m['codec_tests']:print(' ',x['codec'],x.get('bytes'),x.get('write_seconds'),x.get('read_seconds'),'exact:',x.get('exact'),flush=True)
        except (RuntimeError,subprocess.TimeoutExpired) as e:failures.append({'case':c['name'],'error':str(e)});print('  FAILED:',e,flush=True)
    # Optional binding, no install or network access. Run in separate process.
    direct_status='not run: modern OpenEXR binding unavailable or not selected'
    py=str(a.openexr_python or sys.executable)
    probe=None
    try:probe=subprocess.run([py,'-c','import OpenEXR,numpy; assert hasattr(OpenEXR,"File")'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=20)
    except (OSError,subprocess.TimeoutExpired):pass
    if not a.precision_only and probe is not None and probe.returncode==0 and results:
        with (run/'direct-openexr.log').open('w') as log:
            try:r=subprocess.run([py,str(Path(__file__).resolve()),'--direct',str(run)],stdout=log,stderr=subprocess.STDOUT,timeout=a.timeout);direct_status='completed' if r.returncode==0 else 'failed: see direct-openexr.log'
            except subprocess.TimeoutExpired:direct_status='timed out'
    after={str(p):stamp(p) for p in inputs};unchanged=before==after
    dump(run/'report.json',dict(results=results,failures=failures,skipped=skipped,direct_openexr=direct_status,input_stat_unchanged=unchanged,limitations=['Timing is buffered filesystem I/O, not native render/write timing or durable fsync. Worker peak includes snapshot and all codecs.','Blender decoded float fidelity does not certify raw EXR sample identity. Direct binding results are separate.','EXR provenance inferred from path and mtime; parity required. Snapshot colour settings may not represent animated/per-socket overrides.','Colour mismatch blocks replacing native PNG; no production changes.','Precision-only crop candidates use measured destination alpha bounds, not a certified float-alpha rule.']))
    print('Report:',run/'report.json','\nOriginal input file stats unchanged:',unchanged,'\nDirect OpenEXR:',direct_status,flush=True)
    if failures or not unchanged:raise SystemExit(1)

if __name__=='__main__':
    if '--worker' in sys.argv:
        try:worker(Path(sys.argv[sys.argv.index('--worker')+1]));sys.stdout.flush();sys.stderr.flush();os._exit(0)
        except Exception:
            import traceback;traceback.print_exc();sys.stdout.flush();sys.stderr.flush();os._exit(1)
    elif len(sys.argv)==3 and sys.argv[1]=='--direct':direct(Path(sys.argv[2]))
    else:main()
