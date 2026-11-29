"""Private retained-source conversion. Never request a render or edit a source image."""
from dataclasses import asdict
from pathlib import Path
from time import perf_counter

from ..images.bounds import destination_bounds
from ..images.colour_context import ColourContext, source_pixel_id, view_parameters
from ..runtime.cache import resource_digest


def context_for(scene, image, item, node, build, config_digest):
    fmt = item.format if item.override_node_format else node.format
    return ColourContext(
        image.colorspace_settings.name, 'scene-linear', image.alpha_mode, 32, 'colour',
        config_digest, build, scene.display_settings.display_device, scene.display_settings.emulation,
        view_parameters(scene.view_settings), scene.view_settings.use_curve_mapping,
        scene.view_settings.is_hdr, 'OVERRIDE' if item.override_node_format else fmt.color_management,
        bool(scene.animation_data or node.id_data.animation_data), scene.render.dither_intensity,
        16, 'Blender save_render; verify PNG colour chunks')


def prepare(scene, exr, target, item, node, build, config_digest, canvas):
    """Return top-left placement and provenance. No reference PNG is an input."""
    return prepare_linear(scene, exr, target, canvas,
                          lambda image: context_for(scene,image,item,node,build,config_digest))


def prepare_linear(scene, exr, target, canvas, resolve_context, *, allow_empty=False):
    """Decode and encode one ROI, independently of any native PNG reference."""
    import bpy
    import numpy as np
    if target.exists():
        raise FileExistsError(target)
    timings = {}
    def measure(name, fn):
        start = perf_counter()
        value = fn()
        timings[name] = perf_counter()-start
        return value
    source_sha = measure('exr_hash',lambda: resource_digest(exr))
    image = measure('exr_open',lambda: bpy.data.images.load(str(exr),check_existing=False))
    crop = None
    try:
        context = resolve_context(image)
        if context.unsupported():
            raise ValueError(context.unsupported())
        w,h = measure('lazy_image_size', lambda: tuple(image.size))
        if [w,h] != canvas or image.channels!=4 or not image.is_float:
            raise ValueError('EXR canvas or sample type mismatch')
        buffer = measure('buffer_allocation',lambda: np.empty((h,w,4),np.float32))
        measure('blender_decode_and_copy',lambda: image.pixels.foreach_get(buffer.ravel()))
        pixel_id=measure('decoded_source_hash',lambda: source_pixel_id(buffer,context))
        regions = measure('bounds',lambda: destination_bounds(buffer[::-1],16))
        if regions['reason'] != 'quantised-alpha':
            raise ValueError(regions['reason'])
        box = regions['visible']
        if box is None:
            if not allow_empty: raise ValueError('Empty destination: retain native empty-resource policy')
            box = [0,0,1,1]
        x,y,width,height=box
        if box == [0,0,w,h]:
            output = image
        else:
            crop = measure('crop_image_allocation',lambda: bpy.data.images.new(
                'HandOff compact colour',width=width,height=height,alpha=True,float_buffer=True))
            crop.colorspace_settings.name=image.colorspace_settings.name
            crop.alpha_mode=image.alpha_mode
            def upload():
                crop.pixels.foreach_set(np.ascontiguousarray(buffer[h-y-height:h-y,x:x+width]).ravel())
                crop.update()
            measure('roi_copy_and_upload',upload)
            output=crop
        del buffer
        if crop is not None:
            bpy.data.images.remove(image)
            image=None
        # The scene belongs to the private worker. Preserve its display/view
        # configuration. save_render applies the view exactly once on linear floats.
        settings=scene.render.image_settings
        settings.media_type='IMAGE'
        settings.file_format='PNG'
        settings.color_mode='RGBA'
        settings.color_depth='16'
        settings.color_management='FOLLOW_SCENE'
        measure('colour_quantise_encode',lambda: output.save_render(str(target),scene=scene))
        derivative=context.derivative_id(source_sha,box)
        return dict(source_sha256=source_sha,source_pixel_id=pixel_id,
                    converted_pixel_key=context.derivative_id(pixel_id,box), context=asdict(context), derivative_id=derivative,
                    exact_bounds=regions['exact'],bounds=box, canvas=canvas,
                    sha256=measure('output_hash',lambda: resource_digest(target)),
                    timings=timings,full_numpy_rgba_allocations=1)
    finally:
        if crop is not None:bpy.data.images.remove(crop)
        if image is not None:bpy.data.images.remove(image)


def certified_compact(info, root, folder, layer, key, raw_sha, canvas, ownership):
    """Import an explicitly opted-in, pixel-certified resource into the normal cache."""
    import json
    import os
    from ..images.colour_context import ColourContext
    from .compact_cache import canonical_resource, digest, safe_resource
    evidence = Path(os.environ['HANDOFF_PRIVATE_PASS_SET']).resolve(strict=True)
    if 'pass_set' not in info:
        cert=json.loads(evidence.read_text())
        if cert.get('schema')!=1:
            raise ValueError('Unsupported private EXR evidence')
        info['pass_set']=cert['rows']
    row=info['pass_set'].get(key)
    if row is None:
        info['metrics']['exr_fallback_calls']+=1
        return None
    x,y,w,h=row['bounds']
    namespace=json.loads(ownership['source_key'])
    if (namespace[:2]!=['source',row['identity']] or row['reference_sha256']!=raw_sha
            or row['canvas']!=canvas or min(x,y)<0 or min(w,h)<1 or x+w>canvas[0] or y+h>canvas[1]
            or not row['validation']['exact'] or row['validation']['omitted_alpha_pixels']
            or not row['validation']['colour_metadata_equal']):
        raise ValueError('Stale EXR substitution certificate for '+key)
    ctx=ColourContext(**row['context'])
    if ctx.derivative_id(row['source_sha256'],row['bounds'])!=row['derivative_id']:
        raise ValueError('Changed conversion context for '+key)
    source=evidence.parent/row['resource']
    if not safe_resource(evidence.parent,source) or digest(source)!=row['sha256']:
        raise ValueError('Invalid certified resource for '+key)
    if digest(Path(row['exr']))!=row['source_sha256']:
        raise ValueError('Changed EXR for '+key)
    target=canonical_resource(layer,source,row['sha256'],share=True)
    info['metrics']['exr_compact_calls']+=1
    return target,dict(policy='visible-alpha-v1',source_sha256=raw_sha,
                       resource=target.relative_to(root).as_posix(),sha256=row['sha256'],
                       canvas=canvas,bounds=row['bounds'],depth=16,source_bytes=(root/key).stat().st_size,
                       resource_bytes=target.stat().st_size,exr_sha256=row['source_sha256'],
                       derivative_id=row['derivative_id'],
                       **{k:row[k] for k in ('source_pixel_id','converted_pixel_key') if k in row},
                       **ownership)
