"""One recoverable, spatially compact PNG index per publication job.

Raw Blender files remain the recovery authority during this rollout. Derivatives
are optional, content-verified, and independent of destination trimming policy.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import hashlib
import json
import os
import tempfile
import re
import time
from collections import defaultdict

_active = ContextVar('compact_cache', default=None)


def _stamp(path):
    st = path.stat()
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def digest(path):
    """Verify bytes once per unchanged file per publication context.

    No cross-process stat-only trust: each worker verifies its inputs on first
    access. In-place writes, replacement and restored mtimes invalidate hits.
    """
    path = Path(path)
    state = _active.get()
    memo = state[7]['digests'] if state else None
    before = _stamp(path)
    if memo is not None and path in memo and memo[path][0] == before:
        state[7]['metrics']['hash_hits'] += 1
        return memo[path][1]
    start = time.perf_counter()
    with path.open('rb') as stream:
        sha = hashlib.file_digest(stream, 'sha256').hexdigest()
    if _stamp(path) != before:
        raise ValueError('Cache resource changed during verification: ' + str(path))
    if memo is not None:
        memo[path] = (before, sha)
        metrics = state[7]['metrics']
        metrics['hash_reads'] += 1
        metrics['hash_bytes'] += before[2]
        metrics['hash_seconds'] += time.perf_counter() - start
    return sha


def safe_resource(folder, path):
    """Allow legacy flat and new generic nested paths, never symlink escapes."""
    path = Path(path)
    return path.is_relative_to(folder) and path.resolve() == path and not path.is_symlink()


def layer_folder(folder, key, source_sha):
    state = _active.get()
    if state is None:
        return folder,key
    info = state[7]
    old = state[3]['resources'].get(key,{})
    if not isinstance(old,dict):old={}
    # A retry can refresh display names or hierarchy but the captured file
    # still belongs to the same source. Preserve its original logical key.
    identity = (old.get('source_key') if old.get('source_sha256')==source_sha else None) or info['source_layers'].get(key)
    if not identity:
        # Legacy/external files have no stable manifest source ID. Keep their
        # original capture namespace; never infer identity from display names.
        path = Path(key)
        identity = 'legacy:' + str(path.parent / re.sub(r'[-_]?\d+\.png$', '', path.name))
    layers = state[3].setdefault('layers', {})
    if not isinstance(layers,dict):raise ValueError('Invalid cache layer index')
    layer = layers.get(identity)
    if not isinstance(layer,str) or not re.fullmatch(r'Layer_\d{4,}', layer):
        used = set(layers.values()) | {p.name for p in folder.glob('Layer_*')}
        n = 1
        while f'Layer_{n:04d}' in used:
            n += 1
        layer = layers[identity] = f'Layer_{n:04d}'
    target = folder / layer
    if not safe_resource(folder,target):
        raise ValueError('Unsafe layer cache directory')
    target.mkdir(exist_ok=True)
    return target,identity


def canonical_resource(folder, path, sha=None, *, share=False, suffix='.png'):
    """Short generic resource names; complete SHA-256 stays in the index.

    Whole-layer resources may refer to another layer's identical immutable
    resource. Parts stay within their layer folder for readable descriptors.
    """
    folder, path = Path(folder), Path(path)
    sha = sha or digest(path)
    state = _active.get()
    info = state[7] if state else None
    index = info['encoded'] if info else {}
    key = (None if share else folder, sha, suffix)
    for candidate in index.get(key, ()):
        if (safe_resource(state[1] if state else folder,candidate)
                and candidate.is_file() and digest(candidate) == sha):
            if info: info['metrics']['resource_reuses'] += 1
            return candidate
    # On legacy descriptor-only part reuse, the short content suffix is a
    # stable local lookup. Verify full hash; a prefix collision never aliases.
    prefix = sha[:12]
    n = 0
    while True:
        target = folder / (f'r{prefix}' + (f'_{n}' if n else '') + suffix)
        if not safe_resource(folder,target):
            raise ValueError('Unsafe compact resource target')
        if not target.exists() or digest(target)==sha:
            break
        n += 1
    if target != path and not target.exists():
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as stream:
            temp = Path(stream.name)
        try:
            import shutil
            temp.unlink()
            try:
                os.link(path,temp)
            except OSError:
                shutil.copyfile(path,temp)
            if digest(temp) != sha:
                raise ValueError('Compact cache changed during deduplication')
            os.replace(temp,target)
        finally:
            temp.unlink(missing_ok=True)
    index.setdefault(key,[]).append(target)
    return target


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(data)
        temp = Path(stream.name)
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


@contextmanager
def compact_cache(root, jobs=(), *, enable_islands=None):
    root = Path(root).resolve()
    folder = root / 'compact-raster'
    folder.mkdir(exist_ok=True)
    if folder.resolve()!=folder:raise ValueError('Unsafe compact cache directory')
    manifest = folder / 'manifest.json'
    if manifest.is_symlink():raise ValueError('Unsafe compact manifest')
    try:
        data = json.loads(manifest.read_text())
        if data.get('schema') != 1 or not isinstance(data.get('resources'), dict):
            raise ValueError('unsupported cache index')
    except (OSError, ValueError, AttributeError):
        data = {'schema': 1, 'resources': {}}
    # Only native straight-alpha colour captures from a HandOff manifest.
    # Older manifests lack socket typing; PNG companions explicitly store RGBA.
    # Preserve exact raw data for untyped external resources and explicit data sockets.
    colour = set()
    conservative = set()
    source_layers = {}
    scanned = set()
    for job in jobs:
        for row in [job, *job.get('oca_frames', ())]:
            # The repair flag authorizes GP rendering, not raster semantics.
            # Metadata-only retry disables GP repair but still owns the same
            # explicitly typed native PNG captures. Legacy untyped jobs keep
            # their previous conservative retry behavior.
            legacy_native = bool(row.get('allow_gp_cache_repair', job.get('allow_gp_cache_repair', False)))
            if row.get('cache_kind', job.get('cache_kind')) not in ('PNG8', 'PNG16'):
                continue
            directory = Path(row.get('dir', job.get('dir', ''))).resolve()
            if not directory.is_relative_to(root):
                continue
            for entry in row.get('manifest', ()):
                slug = entry.get('slug', '')
                if not slug or not slug.startswith('layer_') or not slug.replace('_', '').isalnum():
                    continue
                is_colour=bool(entry.get('cache_colour_rgba',legacy_native))
                target = colour if is_colour else conservative
                source_id=entry.get('source_identity') or entry.get('oca_source_id')
                namespace=json.dumps(['source',str(source_id),slug] if source_id else ['legacy',job.get('source_scene'),job.get('node_name'),slug],separators=(',',':'))
                scan=(directory,slug,is_colour,namespace)
                if scan in scanned:continue
                scanned.add(scan)
                for p in directory.glob(slug + '*.png'):
                    p=p.resolve()
                    if not p.is_relative_to(root):continue
                    target.add(p)
                    # Source IDs are already captured by HandOff. Slug fallback
                    # is job-local; no cross-job identity is inferred.
                    key=p.relative_to(root).as_posix()
                    if key not in source_layers:source_layers[key]=namespace
    # Seed lookup by exact native bytes. Reuse matching bounds only when
    # the policy agrees. Validate the resource before every new path is used.
    by_source = {}
    for row in data['resources'].values():
        if isinstance(row, dict):
            by_source.setdefault((row.get('source_sha256'), row.get('policy')), row)
    initial = json.dumps(data,sort_keys=True)
    initial_rows=dict(data['resources'])
    initial_layers=dict(data.get('layers',{}))
    info = dict(source_layers=source_layers,digests={},encoded={},metrics=defaultdict(float),
                enable_islands=(os.environ.get('HANDOFF_CACHE_ISLANDS')=='1' if enable_islands is None else bool(enable_islands)), materialized={})
    for row in data['resources'].values():
        if isinstance(row,dict) and not row.get('segmented') and row.get('sha256') and row.get('resource'):
            candidate=root/row['resource']
            if safe_resource(folder,candidate):info['encoded'].setdefault((None,row['sha256'],'.png'),[]).append(candidate)
    scratch = tempfile.TemporaryDirectory(prefix="materialized-", dir=folder)
    token = _active.set((root, folder, manifest, data, colour - conservative, by_source, Path(scratch.name), info))
    try:
        yield data
        # Derivatives are disposable and native captures remain authoritative.
        # Commit once per completed context, only if the index has changed.
        if not manifest.is_file() or json.dumps(data,sort_keys=True)!=initial:
            # Nested consumers may have committed unrelated rows while this
            # context was open. Merge only our changed entries. Publication
            # processes remain serialized by the existing conversion lock.
            try:
                disk=json.loads(manifest.read_text())
                if disk.get('schema')!=1 or not isinstance(disk.get('resources'),dict):raise ValueError('Invalid index')
            except (OSError,ValueError,AttributeError):disk={'schema':1,'resources':{}}
            disk['resources'].update({k:v for k,v in data['resources'].items() if initial_rows.get(k)!=v})
            layers=disk.setdefault('layers',{})
            layers.update({k:v for k,v in data.get('layers',{}).items() if initial_layers.get(k)!=v})
            data.update(disk)
            atomic(manifest,json.dumps(data,indent=2,sort_keys=True).encode())
            info['metrics']['manifest_writes'] += 1
        print('[HandOff] Compact cache operations:',json.dumps(dict(info['metrics']),sort_keys=True),flush=True)
        rows=list(data['resources'].values())
        if rows:
            total=sum(x['canvas'][0]*x['canvas'][1] for x in rows)
            stored=sum(x['bounds'][2]*x['bounds'][3] for x in rows)
            unique = {x['resource']: x for x in rows}
            unique_pixels = sum(x.get('stored_pixels',x['bounds'][2]*x['bounds'][3]) for x in unique.values())
            segmented = sum(bool(x.get('segmented')) for x in rows)
            print(f'[HandOff] Island cache: {segmented} segmented inputs; {stored-sum(x.get("stored_pixels",x["bounds"][2]*x["bounds"][3]) for x in rows)} additional omitted pixels',flush=True)
            logical_bytes=sum(x['resource_bytes'] for x in rows)
            unique_bytes=sum(x['resource_bytes'] for x in unique.values())
            print(f'[HandOff] Compact raster cache: {len(rows)} inputs, {total} -> {stored} pixels; '
                  f'{len(unique)} distinct stored paths, {unique_pixels} unique-path pixels, '
                  f'{logical_bytes} -> {unique_bytes} indexed resource bytes; native captures retained; {manifest}',flush=True)
    finally:
        _active.reset(token)
        scratch.cleanup()


def compact(path, *, want_pixels=False):
    """Return (compact path, [left,top,width,height], canvas, optional float pixels).

    Native colour captures use alpha bounds; other resources preserve all RGBA samples.
    Raw captures remain the recovery authority, including invisible RGB.
    Unsupported sources use the original pipeline. Native output is never edited.
    """
    state = _active.get()
    if state is None or path is None:
        return None
    path = Path(path).resolve()
    root, folder, manifest, data, colour, by_source, scratch, info = state
    if path in info.get("runtime_exr_aliases", {}):
        return info["runtime_exr_aliases"][path]
    policy = "visible-alpha-v1" if path in colour else "exact-rgba-v1"
    if not path.is_relative_to(root) or path.is_relative_to(folder) or path.suffix.lower() != '.png':
        return None
    from PIL import Image
    import numpy as np
    from ..images.bounds import crop_rgba
    from ..images.png16 import read_png16_rgba, read_png16_samples
    with path.open('rb') as f:
        header = f.read(29)
    if len(header) != 29 or header[:8] != b'\x89PNG\r\n\x1a\n' or header[24] not in (8,16) or header[25] != 6 or header[28] != 0:
        return None
    depth = header[24]
    canvas = [int.from_bytes(header[16:20],'big'), int.from_bytes(header[20:24],'big')]
    key = path.relative_to(root).as_posix()
    sha = digest(path)
    layer,source_key=layer_folder(folder,key,sha)
    ownership=dict(layer=layer.name,source_key=source_key)
    if (depth == 16 and policy == 'visible-alpha-v1' and os.environ.get('HANDOFF_PRIVATE_PASS_SET')
            and os.environ.get('HANDOFF_PRIVATE_REPLAY_ROOT') == str(root)):
        from .exr_preparation import certified_compact
        certified = certified_compact(info,root,folder,layer,key,sha,canvas,ownership)
        if certified is not None:
            target,row = certified
            data['resources'][key]=row
            return target,row['bounds'],canvas,None
    previous = data['resources'].get(key, {})
    if not isinstance(previous,dict): previous = {}
    eligible_for_islands = policy=="visible-alpha-v1" and info["enable_islands"]
    if not eligible_for_islands:info["metrics"]["island_requests_disabled"]+=1
    if previous.get('policy') != policy or previous.get('source_sha256') != sha:
        previous = by_source.get((sha, policy), {})
    # Full-canvas resources retain their logical capture paths, since legacy
    # retry and profile readers still need these files to exist.
    if not previous.get('segmented') and previous.get('resource') != key and previous.get('bounds') == [0,0,*canvas]:
        previous = {}
    if previous.get('resource') == key and previous.get('source_sha256') == sha and previous.get('bounds') == [0,0,*canvas] and (not eligible_for_islands or previous.get('islands_checked')):
        info['metrics']['compact_hits']+=1
        data['resources'][key]=dict(previous,**ownership)
        if not want_pixels: return path, [0,0,*canvas], canvas, None
        if depth==16: pixels=read_png16_rgba(path)
        else:
            with Image.open(path) as im: pixels=np.asarray(im.convert('RGBA'),np.float32)/255
        return path,[0,0,*canvas],canvas,pixels
    if previous.get('segmented') and previous.get('source_sha256') == sha and previous.get('canvas') == canvas:
        from .island_cache import reconstruct, write_samples
        try:
            descriptor=root/previous['resource'];bounds=previous['bounds']
            x,y,w,h=bounds
            if not safe_resource(folder,descriptor) or min(x,y)<0 or min(w,h)<1 or x+w>canvas[0] or y+h>canvas[1]:raise ValueError('Invalid island bounds')
            pixels=reconstruct(descriptor,previous['sha256'],bounds,depth,floating=want_pixels)
            row=dict(previous,source_bytes=path.stat().st_size,**ownership)
            data['resources'][key]=row;by_source[(sha,policy)]=row
            if want_pixels:return path,bounds,canvas,pixels
            # Only consumers that require one PNG materialize a temporary ROI.
            materialized=info['materialized'].setdefault(previous['sha256'],scratch/f'r{len(info["materialized"])+1:06d}.png')
            if not materialized.exists():write_samples(materialized,pixels,depth,path)
            return materialized,bounds,canvas,None
        except (OSError,ValueError,KeyError,TypeError,RuntimeError) as exc:
            print('[HandOff] Rebuilding island cache from native capture:',exc,flush=True)
        previous={}
    if previous.get('source_sha256') == sha and previous.get('canvas') == canvas and (not eligible_for_islands or previous.get('islands_checked')):
        cached = root / str(previous.get('resource', ''))
        bounds = previous.get('bounds')
        if (safe_resource(folder,cached) and cached.is_file() and
                previous.get('sha256') == digest(cached) and
                isinstance(bounds,list) and len(bounds) == 4 and all(isinstance(n,int) for n in bounds) and
                bounds[0]>=0 and bounds[1]>=0 and bounds[2]>0 and bounds[3]>0 and
                bounds[0]+bounds[2]<=canvas[0] and bounds[1]+bounds[3]<=canvas[1]):
            with Image.open(cached) as im:
                valid = list(im.size) == bounds[2:]
            if valid:
                canonical = cached
                info['metrics']['compact_hits']+=1
                row = dict(previous, resource=canonical.relative_to(root).as_posix(),
                           source_bytes=path.stat().st_size, resource_bytes=canonical.stat().st_size, **ownership)
                if data['resources'].get(key) != row:
                    data['resources'][key] = row
                    by_source[(sha, policy)] = row
                return canonical, bounds, canvas, None
    begin=time.perf_counter()
    if depth == 16:
        pixels = read_png16_samples(path)
    else:
        with Image.open(path) as im:
            pixels = np.asarray(im.convert('RGBA'))
    info['metrics']['native_decodes']+=1
    info['metrics']['native_decode_seconds']+=time.perf_counter()-begin
    if policy == 'visible-alpha-v1':
        occupied = pixels[...,3] != 0
        rows = np.flatnonzero(occupied.any(axis=1))
        cols = np.flatnonzero(occupied.any(axis=0))
        del occupied
        if len(rows):
            left,top=int(cols[0]),int(rows[0])
            cropped=pixels[top:int(rows[-1])+1,left:int(cols[-1])+1]
        else:
            left=top=0
            cropped=np.zeros((1,1,4),dtype=pixels.dtype)
    else:
        cropped, left, top = crop_rgba(pixels)
    h,w = cropped.shape[:2]
    bounds = [left,top,w,h]
    if eligible_for_islands:
        from .island_cache import create, write_samples
        try:
            info["metrics"]["island_analyses"]+=1
            segmented=create(layer,cropped,depth,path)
        except (OSError,ValueError,RuntimeError) as exc:
            print('[HandOff] Island cache unavailable; using single rectangle:',exc,flush=True)
            segmented=None
        if segmented:
            descriptor,encoded_sha,parts=segmented
            row=dict(policy=policy,source_sha256=sha,resource=descriptor.relative_to(root).as_posix(),sha256=encoded_sha,
                     canvas=canvas,bounds=bounds,depth=depth,source_bytes=path.stat().st_size,
                     resource_bytes=descriptor.stat().st_size+sum(v['bytes'] for v in {p['file']:p for p in parts}.values()),
                     stored_pixels=sum(p['bounds'][2]*p['bounds'][3] for p in parts),segmented=True,islands_checked=True,**ownership)
            data['resources'][key]=row;by_source[(sha,policy)]=row
            print(f'[HandOff] Island cache stored: {key} | {len(parts)} parts | {w*h} -> {row["stored_pixels"]} pixels',flush=True)
            if want_pixels:
                result=cropped.astype(np.float32);result/=65535 if depth==16 else 255
                return path,bounds,canvas,result
            materialized=info['materialized'].setdefault(encoded_sha,scratch/f'r{len(info["materialized"])+1:06d}.png');write_samples(materialized,cropped,depth,path)
            return materialized,bounds,canvas,None
    # Avoid re-encoding full bounds and avoid retaining a full-size backing array.
    if bounds == [0,0,*canvas]:
        data['resources'][key] = dict(policy=policy,source_sha256=sha,resource=key,sha256=sha,canvas=canvas,bounds=bounds,depth=depth,source_bytes=path.stat().st_size,resource_bytes=path.stat().st_size,islands_checked=eligible_for_islands,**ownership)
        return path, bounds, canvas, (pixels.astype(np.float32)/(65535 if depth==16 else 255)) if want_pixels else None
    cropped = cropped.copy()
    del pixels
    from .island_cache import write_samples
    from .cache_audit import samples
    with tempfile.NamedTemporaryFile(dir=layer,suffix='.png',delete=False) as f:
        temp = Path(f.name)
    try:
        begin=time.perf_counter()
        write_samples(temp,cropped,depth,path)
        info['metrics']['encode_seconds']+=time.perf_counter()-begin
        info['metrics']['encodes']+=1
        if not np.array_equal(samples(temp,depth),cropped):
            raise ValueError('Compact PNG round-trip differs')
        encoded_sha=digest(temp)
        target=canonical_resource(layer,temp,encoded_sha,share=True)
    finally:
        temp.unlink(missing_ok=True)
    data['resources'][key] = dict(policy=policy,source_sha256=sha,resource=target.relative_to(root).as_posix(),sha256=encoded_sha,
                                  canvas=canvas,bounds=bounds,depth=depth,source_bytes=path.stat().st_size,resource_bytes=target.stat().st_size,islands_checked=eligible_for_islands,**ownership)
    by_source[(sha, policy)] = data['resources'][key]

    pixels = None
    if want_pixels:
        pixels = cropped.astype(np.float32)
        pixels /= 65535 if depth == 16 else 255
    return target,bounds,canvas,pixels


def padded(pixels, left, top, padding):
    """Transparent padding for positioned PSD/SVG layers, including edge pixels."""
    import numpy as np
    n=max(0,int(padding))
    return (np.pad(pixels,((n,n),(n,n),(0,0))) if n else pixels,left-n,top-n)


def canvas_pixels(path, depth, loader):
    """Decode a compact resource and reconstruct only this consumer's canvas."""
    import numpy as np
    cached = compact(path, want_pixels=True)
    if cached is None:
        return loader(path, depth)
    source,bounds,canvas,pixels = cached
    if pixels is None:
        pixels = loader(source,depth)
    x,y,w,h = bounds
    if bounds == [0,0,*canvas]:
        return pixels
    out = np.zeros((canvas[1],canvas[0],4),np.float32)
    out[y:y+h,x:x+w] = pixels
    return out


def input_canvas(path):
    """Canvas for an input whose physical PNG may be a positioned ROI."""
    state = _active.get()
    if state is not None:
        alias = state[7].get('runtime_exr_aliases', {}).get(Path(path).resolve())
        if alias is not None: return tuple(alias[2])
    return None
