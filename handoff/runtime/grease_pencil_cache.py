"""Recover empty native GP Image caches using a captured direct source only.

The Hatshepsut multi-view export can yield zero GP alpha although rendering its
GP-only View Layer alone succeeds. Never bypass a compositor operation and never
render during Retry Export Without Rendering.
"""
import json
import os
import tempfile
import struct
from pathlib import Path


def source_plan(path):
    from xml.etree import ElementTree as ET
    try:
        root=ET.parse(path).getroot()
        from handoff.formats.svg.compat import normalize_metadata
        from handoff.formats.svg.hybrid import DEFERRED, PLAN
        normalize_metadata(root)
        raw=root.get(DEFERRED) or root.get(PLAN)
        return json.loads(raw) if raw else None
    except (OSError,ValueError,ET.ParseError):return None


def recovery_key(job, entry):
    """Identity of a direct native render, excluding output PNG precision.

    Only combine explicit colour captures of the same retained source.  Keep
    exact source/frame, socket identity, canvas and colour policy.  In
    particular a snapshot can be shared by *different* animation frames.
    """
    plan=entry.get('gp_render_source')
    if (not plan or not entry.get('vector_svg') or not job.get('allow_gp_cache_repair')
            or job.get('cache_kind') not in ('PNG8','PNG16')
            or job.get('extension','.png')!='.png' or entry.get('render_disabled')
            or entry.get('publication_exr') or entry.get('cache_sha256')
            or not entry.get('cache_colour_rgba',False)
            or not job.get('canvas_size') or not entry.get('slug')
            or not job.get('node_name') or not entry.get('source_identity')):
        return None
    try:
        frame=int(job.get('frame',plan['frame']))
        cache_frame=int(entry.get('cache_frame',job.get('cache_frame')))
        if frame!=cache_frame:return None
        policy=bool(job.get('save_as_render',True))
        if bool(plan.get('save_as_render',True))!=policy:return None
        return json.dumps([dict(plan,frame=frame),str(Path(entry['vector_svg']).resolve()),
            job['node_name'],entry['slug'],entry['source_identity'],job['canvas_size'],policy],sort_keys=True)
    except (KeyError,TypeError,ValueError):return None


def peer_targets(job, entry, path, jobs, root):
    """Find only verified job-owned, explicitly paired native PNG targets."""
    if os.environ.get('HANDOFF_SEPARATE_GP_RENDER')=='1' or os.environ.get('HANDOFF_NO_GP_RENDER')=='1':return []
    from ..exports.pipeline import find_inputs
    key=recovery_key(job,entry)
    if key is None:return []
    root=Path(root).resolve();seen={Path(path).resolve()};result=[]
    for other in jobs:
        if other.get('format') not in ('PSD','PSB','SVG'):continue
        for candidate in other.get('manifest',()):
            if recovery_key(other,candidate)!=key:continue
            directory=Path(other['dir']).resolve()
            if not directory.is_relative_to(root):continue
            # Do not make placeholders, decode EXRs or cross a checksum-bound capture.
            try:inputs=find_inputs(dict(other,manifest=[candidate]))
            except (OSError,ValueError,RuntimeError):continue
            for _,target in inputs:
                target=Path(target)
                if target.is_symlink() or not target.resolve().is_relative_to(root) or target.resolve() in seen:continue
                seen.add(target.resolve());result.append((other,candidate,target))
    return result


def _depth(job,path):
    return 32 if Path(path).suffix.lower()=='.exr' else (16 if job.get('cache_kind')=='PNG16' else int(job.get('depth',8)))


def _png_shape(path):
    with Path(path).open('rb') as stream:header=stream.read(29)
    if len(header)!=29 or header[:16]!=b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR':
        raise ValueError('Invalid PNG header: '+str(path))
    width,height,depth,color,_,_,_=struct.unpack('>IIBBBBB',header[16:])
    return width,height,depth,color


def _blank(path, depth):
    """Test alpha in native integer samples instead of allocating float RGBA."""
    import numpy as np
    if Path(path).suffix.lower()=='.png':
        if depth==16:
            from ..images.png16 import read_png16_samples
            return not np.any(read_png16_samples(path)[...,3])
        if depth==8:
            from PIL import Image
            with Image.open(path) as im:
                if im.mode!='RGBA':im=im.convert('RGBA')
                return im.getchannel('A').getbbox() is None
    from handoff.formats.oca.images import load
    return not np.any(load(path,depth)[...,3])


def _publish_result(scene, job, entry, path, depth, digest):
    """Native Blender encoder for each precision, from the same Render Result."""
    import bpy
    from handoff.runtime.disabled_layers import notice
    settings=scene.render.image_settings
    settings.color_depth=str(depth)
    path=Path(path);marker=Path(str(path)+'.gp-native-blank')
    with tempfile.NamedTemporaryFile(prefix='.gp-render-',suffix=path.suffix,dir=path.parent,delete=False) as f:
        target=Path(f.name)
    try:
        bpy.data.images['Render Result'].save_render(str(target),scene=scene)
        if path.suffix.lower()=='.png' and _png_shape(target)!=_png_shape(path):
            raise ValueError('GP recovery output changed capture dimensions, precision or channel layout')
        if _blank(target,depth):
            entry['gp_native_blank']=True
            marker.write_text(digest)
            notice(job,entry['name']+': isolated native GP render also confirms a blank frame')
            return False
        target.replace(path)
        marker.unlink(missing_ok=True)
        if resource := entry.get('publication_exr'):
            from ..exports.raster_resources import record_derivative
            record_derivative(path, resource['sha256'], job['publication_color'],
                              (depth, job['publication_save_as_render']))
        notice(job,entry['name']+': recovered empty multi-view GP cache using its isolated native Blender render')
        return True
    finally:target.unlink(missing_ok=True)


def repair(job, inputs, *, peers=()):
    from handoff.runtime.disabled_layers import notice
    from .cache import resource_digest
    for entry,path in inputs:
        if entry.get('render_disabled') or not entry.get('gp_render_source'):continue
        # A valid SVG cel is already the requested OCA artwork. If no raster
        # representation was requested, rendering an isolated GP-only PNG to
        # repair an empty compositor cache adds a full render without changing
        # the OCA output. Keep the repair for PSD/SVG raster exports, explicit
        # OCA rasterisation, requested raster companions, and unsupported SVGs.
        if job.get('format')=='OCA' and not job.get('bake_svg_png') and not job.get('oca_keep_png'):
            slug=entry.get('slug')
            if slug not in job.get('_oca_raster_slugs',[]):
                try:
                    from handoff.formats.oca.controls import options as oca_options
                    from handoff.formats.oca.vectors import candidate
                    controls=oca_options(job)
                    if not controls['writeJson'] and not controls['writeTemplate'] and candidate(entry,job) is not None:
                        entry['oca_vector_only']=True
                        continue
                except Exception:
                    pass
        depth=_depth(job,path)
        if not _blank(path,depth):continue
        marker=Path(str(path)+'.gp-native-blank')
        digest=resource_digest(Path(path))
        if marker.is_file() and marker.read_text()==digest:
            entry['gp_native_blank']=True
            continue
        if not job.get('allow_gp_cache_repair',False) or os.environ.get('HANDOFF_NO_GP_RENDER')=='1':
            notice(job,entry['name']+': empty GP raster cache requires a new render; retry performs no rendering')
            continue
        # Check peers before the large native scene is loaded. Never overwrite
        # existing nonblank artwork or an explicitly verified blank.
        pending=[]
        key=recovery_key(job,entry)
        for other,candidate,target in peers:
            if key is None or recovery_key(other,candidate)!=key:continue
            pd=_depth(other,target)
            try:
                if _png_shape(path)[:2]!=_png_shape(target)[:2] or _png_shape(target)[2:]!=(pd,6):continue
                if not _blank(target,pd):continue
                digest2=resource_digest(target)
                marker2=Path(str(target)+'.gp-native-blank')
                if marker2.is_file() and marker2.read_text()==digest2:continue
                pending.append((other,candidate,target,pd,digest2))
            except (OSError,ValueError,RuntimeError) as exc:
                print('[HandOff] GP peer unavailable; keep independent recovery:',exc,flush=True)
        plan=dict(entry['gp_render_source']);plan['frame']=int(job.get('frame',plan['frame']))
        import bpy
        from handoff.formats.svg.hybrid import _load_snapshot
        scene,view,_=_load_snapshot(Path(entry['vector_svg']),plan)
        # This path is eligible only for the direct GP-only source recorded at
        # preparation, never inferred from the name of a Collection or layer.
        objects=[o for o in view.objects if not o.hide_render and o.type not in ('CAMERA','LIGHT','LIGHT_PROBE','ARMATURE','EMPTY')]
        if not objects or any(o.type!='GREASEPENCIL' for o in objects):continue
        scene.render.use_compositing=False;scene.render.use_sequencer=False
        for layer in scene.view_layers:layer.use=layer==view
        if not job.get('save_as_render',True):
            scene.view_settings.view_transform='Standard';scene.view_settings.look='None'
            scene.view_settings.exposure=0;scene.view_settings.gamma=1;scene.view_settings.use_curve_mapping=False
        settings=scene.render.image_settings;settings.media_type='IMAGE'
        settings.file_format='OPEN_EXR' if depth==32 else 'PNG'
        settings.color_mode='RGBA';settings.color_depth=str(depth)
        from handoff.blender.render_nodes import ensure_render_tempdir
        ensure_render_tempdir(bpy.app.tempdir)
        from ..performance.memory import snapshot as memory_snapshot
        print("[HandOff] Before isolated GP render:",memory_snapshot(),flush=True)
        bpy.ops.render.render(scene=scene.name,layer=view.name,write_still=False)
        print("[HandOff] After isolated GP render:",memory_snapshot(),flush=True)
        _publish_result(scene,job,entry,path,depth,digest)
        for other,candidate,target,pd,digest2 in pending:
            # Independently recover this target later if its native save fails.
            # Primary publication is already committed; no original source is removed.
            try:
                if resource_digest(target)!=digest2:continue
                _publish_result(scene,other,candidate,target,pd,digest2)
                print(f'[HandOff] GP shared Render Result: {depth}-bit + {pd}-bit | {target.name}',flush=True)
            except (OSError,ValueError,RuntimeError) as exc:
                print('[HandOff] GP shared save failed; keep independent recovery:',exc,flush=True)
