"""Offline layered artwork writer (PSD/PSB/OCA) for Blender 5.2/5.3.

The native File Output node writes cached PNG8/PNG16/EXR32 layers. This
background Blender worker reads that cache and builds all destinations.
All original render outputs are independent of this worker.
"""

import json
import math
import os
import re
import shutil
import sys
import time
import traceback
import uuid
from pathlib import Path
from ..runtime.paths import PACKAGE_ROOT

ROOT = PACKAGE_ROOT
from ..runtime.paths import PRIVATE_PREFIX
from ..branding import LOG_PREFIX
from ..images.pillow import ensure_pillow
from ..core.layers import prepared_entries, build_stack, leaf_names, psd_group_name, strip_tags, tags, image_file_name
from ..core.blends import promoted_blend, effective_layer_mode
from ..core.merge import collapse_merged_groups
from ..images.png16 import read_png16_rgba
from ..formats.psd.colour_profiles import attach_document_profile
from ..core.tags import effective_profile, translate_label, check as check_tag_registry
from ..runtime.disabled_layers import transparent_cache, notice, last_render
from ..runtime.performance import stage, timed, profile_export
from ..images.bounds import crop_rgba

BLENDS = {
    'normal': 'NORMAL', 'multiply': 'MULTIPLY', 'screen': 'SCREEN',
    'add': 'LINEAR_DODGE', 'additive': 'LINEAR_DODGE',
    'linear_dodge': 'LINEAR_DODGE', 'linear-dodge': 'LINEAR_DODGE',
    'overlay': 'OVERLAY', 'darken': 'DARKEN', 'lighten': 'LIGHTEN',
}
OCA_BLENDS = {
    'normal': 'normal', 'multiply': 'multiply', 'screen': 'screen',
    'add': 'add', 'additive': 'add', 'linear_dodge': 'add',
    'linear-dodge': 'add', 'overlay': 'overlay', 'darken': 'darken',
    'lighten': 'lighten',
}
SUFFIX = re.compile(r'(?:__|\.)(normal|multiply|screen|additive|add|linear_dodge|linear-dodge|overlay|darken|lighten)$', re.I)


def scheduled_oca_position(centre, offset=(0, 0)):
    """Apply a verified integer-pixel translation without resampling art."""
    if (not isinstance(offset, (list, tuple)) or len(offset) != 2 or
            any(not isinstance(value, (int, float)) or not math.isfinite(value) or
                abs(value - round(value)) > 1e-6 for value in offset)):
        raise ValueError('Scheduled OCA placement must be a finite integer-pixel offset')
    return (centre[0] + int(round(offset[0])), centre[1] + int(round(offset[1])))


def parse_layer(entry, groups):
    original = entry['name']
    m = SUFFIX.search(original)
    # The View Layer name tag sets the output blend; GP layer blends only compose inside the
    # View Layer. An untagged GP Add View Layer is Add (artist direction 2026-12-11).
    blend = (m.group(1).lower() if m else None) or entry.get('pass_blend') or entry.get('light_blend') or 'normal'
    clean = SUFFIX.sub('', original)
    parts = [x.strip() for x in clean.replace('\\', '/').split('/') if x.strip() and x.strip() not in ('.', '..')]
    if not parts:
        parts = ['Layer']
    auto = entry.get('collection_path', '')
    if groups and len(parts) == 1 and auto:
        ancestors = [x.strip() for x in auto.split('/') if x.strip() and x.strip() not in ('.', '..')]
        parts = ancestors + parts
    if not groups:
        parts = [' / '.join(parts)]
    return parts, blend


@timed('resolve_inputs')
def find_inputs(job):
    from ..runtime.publication_errors import CaptureInputError, MissingCaptureInput
    folder = Path(job['dir'])
    extension = job.get('extension', '.png')
    out = []
    size = job.get('canvas_size')
    found_size = not any(entry.get('render_disabled') for entry in job['manifest'])
    # Validate all enabled sources first. A disabled source must never conceal
    # an incomplete render, bad path or corrupt cache for an enabled layer.
    resolved = []
    for entry in job['manifest']:
        if entry.get('render_disabled'):
            resolved.append((entry, None))
            continue
        if entry.get('publication_compact_exr'):
            from .compact_exr import resolve
            resolved.append((entry, resolve(job, entry)))
            continue
        if entry.get('publication_exr'):
            from .raster_resources import raster_input
            resolved.append((entry, raster_input(job, entry)))
            continue
        matches = sorted(folder.glob(entry['slug'] + '*' + extension))
        # Pre-render scheduling is per output stream: a static cel can point
        # at an earlier cached frame while another socket in this same render
        # uses the current frame. Keep job-level cache_frame as the legacy
        # fallback for retries and existing manifests.
        cache_frame = entry.get('cache_frame', job.get('cache_frame'))
        if cache_frame is not None:
            matches=[path for path in matches if (match:=re.fullmatch(
                re.escape(entry['slug'])+r'(-?\d+)_?',path.stem)) and int(match[1])==int(cache_frame)]
            if entry.get('unnumbered_frame') == cache_frame:
                bare = folder / (entry['slug'] + extension)
                if bare.is_file():
                    matches.append(bare)
            if len(matches) > 1:
                raise CaptureInputError(f'Ambiguous files for {entry["name"]} at frame {cache_frame}')
        if not matches:
            raise MissingCaptureInput('Missing ' + extension + ' image for ' + entry['name'] + ' in ' + str(folder))
        if not matches[-1].stat().st_size:
            raise CaptureInputError(f'Empty retained image: {matches[-1]}')
        if digest := entry.get('cache_sha256'):
            from ..runtime.cache import verify_resource
            from ..runtime.additive_light import accepts_digest
            if not accepts_digest(matches[-1], digest):
                verify_resource(matches[-1], digest)
        # An Add-mode layer is captured as light over black; every reader gets it
        # as alpha from brightness (converted once, in place, digest recorded).
        from ..runtime.additive_light import prepare_input
        prepare_input(entry, matches[-1])
        resolved.append((entry, matches[-1]))
        if not found_size:
            pixels = read_rgba(matches[-1], source_depth=16 if job.get('cache_kind') == 'PNG16' else 8)
            size = [pixels.shape[1], pixels.shape[0]]
            found_size = True
    for index, (entry, path) in enumerate(resolved):
        if entry.get('render_disabled'):
            if size is None:
                raise ValueError('Disabled layers require saved canvas dimensions; use Retry Export from the open project')
            reused = last_render(job, entry, size)
            if reused is not None:
                out.append((dict(entry, vector_svg='', render_placeholder=False), reused))
                continue
            entry = dict(entry, vector_svg='', render_placeholder=True)
            notice(job, entry['name'] + ': no compatible previous render; blank placeholder used')
            path = folder / ('.handoff-disabled-' + str(index) + extension)
            if extension == '.png':
                transparent_cache(path, size, 16 if job.get('cache_kind') == 'PNG16' or job.get('depth') == 16 else 8)
            else:
                import numpy as np
                write_blender_image(path, np.zeros((size[1], size[0], 4), np.float32), 32, fmt='EXR')
        out.append((entry, path))
    if not out:
        raise ValueError('No exported image layers')
    return out


@timed('decode_pixels')
def read_rgba(path, source_depth=8):
    """Read 8-bit PNG or Blender-generated 32-bit OpenEXR as float RGBA.

    EXR is decoded with Blender itself, avoiding another binary dependency.
    The pixels are linear floats and preserve HDR values and fractional alpha.
    """
    ensure_pillow()
    import numpy as np
    if path.suffix.lower() == '.png' and source_depth == 16:
        return read_png16_rgba(path)
    if path.suffix.lower() == '.png':
        from PIL import Image
        with Image.open(path) as im:
            if im.mode not in ('RGBA', 'RGB'):
                im = im.convert('RGBA')
            pix = np.array(im, dtype=np.float32)
            if im.mode == 'RGB':
                alpha = np.ones((*pix.shape[:2], 1), dtype=np.float32) * 255
                pix = np.concatenate([pix, alpha], axis=-1)
            pix /= 255.0
        return pix
    if path.suffix.lower() == '.exr':
        from ..runtime.additive_light import exr_light
        data = exr_light(read_blender_pixels(path), path)
        # File Output EXR carries associated alpha; layer writers need straight.
        alpha = data[..., 3:4]
        data[..., :3] = np.where(alpha > 1e-6, data[..., :3] / np.maximum(alpha, 1e-6), 0)
        return data
    raise ValueError('Unsupported cache image: ' + str(path))


def cache_source_depth(job, path):
    """Read PNG source precision independently from destination precision."""
    kind = job.get('cache_kind')
    if kind == 'PNG16':
        return 16
    if kind == 'PNG8':
        return 8
    path = Path(path)
    if path.suffix.lower() == '.png':
        with path.open('rb') as stream:
            header = stream.read(26)
        if (len(header) >= 26 and header[:8] == b'\x89PNG\r\n\x1a\n' and
                header[12:16] == b'IHDR' and header[24] in (8, 16)):
            return int(header[24])
    return 8


def read_blender_pixels(path):
    """Blender reads floating-point EXR and native 16-bit PNG channels."""
    import bpy
    import numpy as np
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        width, height = map(int, image.size)
        count = int(image.channels)
        data = np.empty(width * height * count, dtype=np.float32)
        image.pixels.foreach_get(data)
        # Blender's Image.pixels uses bottom-left origin. PSD, PNG and
        # NumPy's normal image convention use the top-left origin.
        # The 8-bit Pillow reader already returns top-left-first rows.
        data = np.flip(data.reshape((height, width, count)), axis=0).copy()
        if count == 4:
            return data
        if count == 3:
            return np.concatenate([data, np.ones((height, width, 1), np.float32)], axis=2)
        raise ValueError(f'Image channel count {count} is not RGB/RGBA')
    finally:
        bpy.data.images.remove(image)


def write_blender_image(path, rgba, depth, fmt=None):
    """Export HDR/16-bit intermediate via Blender; no Pillow quantisation."""
    import bpy
    import numpy as np
    height, width = rgba.shape[:2]
    scene = bpy.data.scenes.new(PRIVATE_PREFIX + 'Export_Staging')
    image = bpy.data.images.new(PRIVATE_PREFIX + 'Export_Pixels', width=width, height=height,
                                alpha=True, float_buffer=True)
    try:
        fmt = fmt or ('EXR' if depth == 32 else 'PNG')
        scene.render.image_settings.file_format = {'EXR':'OPEN_EXR','PNG':'PNG','TIFF':'TIFF','JPEG':'JPEG'}[fmt]
        scene.render.image_settings.color_mode = 'RGB' if fmt == 'JPEG' else 'RGBA'
        scene.render.image_settings.color_depth = str(depth)
        if fmt == 'EXR':
            scene.render.image_settings.color_depth = str(depth)
        if fmt == 'EXR':
            scene.render.image_settings.exr_codec = 'ZIP'
        try:
            scene.view_settings.view_transform = 'Standard'
        except Exception:
            pass
        image.alpha_mode = 'PREMUL' if fmt == 'EXR' else 'STRAIGHT'
        pixels = np.ascontiguousarray(rgba, np.float32).copy()
        if fmt == 'EXR':
            pixels[..., :3] *= np.clip(pixels[..., 3:4], 0, 1)
        # Inverse conversion when writing arrays back through Blender.
        # Keep a single top-left-first convention throughout the worker.
        image.pixels.foreach_set(np.ascontiguousarray(pixels[::-1]).ravel())
        image.update()
        image.save_render(str(path), scene=scene)
        if not path.exists() or path.stat().st_size == 0:
            raise RuntimeError('High-depth flattened image was not written: ' + str(path))
    finally:
        bpy.data.images.remove(image)
        bpy.data.scenes.remove(scene)


@timed('flatten_pixels')
def merge_layers(inputs, depth=8, source_depth=8):
    """Blender-style over for supported paint blends. Stays float32 HDR.

    This is a practical flattening compositor for independent layers, not a
    byte-for-byte reproduction of Photoshop's colour-management pipeline.
    """
    import numpy as np
    from ..core.merge import composite_into
    # Hidden .ref image layers must not contaminate a flattened preview.
    inputs = [(entry, path) for entry, path in inputs
              if not ('ref' in prepared_entries([(entry, path)], False)[0]['flags']
                      or 'reference' in prepared_entries([(entry, path)], False)[0]['flags'])]
    if not inputs:
        raise ValueError('No visible image layers to flatten (.ref layers are hidden)')
    out = None
    # Native File Output order is top-to-bottom; composite bottom-to-top.
    for entry, path in reversed(inputs):
        from .compact_cache import canvas_pixels
        foreground = canvas_pixels(path, source_depth, read_rgba)
        if out is None:
            out = np.zeros(foreground.shape, dtype=np.float32)
        elif foreground.shape != out.shape:
            raise ValueError('Layer dimensions mismatch in Flatten Image')
        if entry.get('render_placeholder'):
            continue
        _, mode = parse_layer(entry, groups=False)
        composite_into(out, foreground, mode)
        del foreground
    return out


@timed('psd_build_and_save')
def assemble_psd(job, inputs):
    ensure_pillow()
    from PIL import Image
    from psd_tools import PSDImage
    from psd_tools.constants import BlendMode, SheetColorType, Compression, Tag
    import numpy as np

    dest = Path(job['dest'])
    depth = int(job.get('depth', 8))
    fmt = job.get('format', 'PSD')
    if depth not in (8, 16, 32):
        raise ValueError('PSD bit depth must be 8, 16 or 32')
    # For 8-bit PSD keep the proven Pillow PNG route unless flatten is on.
    if depth == 8 and job.get('extension', '.png') != '.png':
        raise ValueError('8-bit PSD requires PNG8 layer cache')
    if depth == 16 and job.get('extension') not in ('.png', '.exr'):
        raise ValueError('16-bit PSD needs a 16-bit PNG or full-float EXR cache')
    if depth == 32 and job.get('extension') != '.exr':
        raise ValueError('32-bit PSD requires a full-float EXR cache')
    from .compact_cache import input_canvas
    if input_canvas(inputs[0][1]) is not None:
        size = input_canvas(inputs[0][1])
    elif inputs[0][1].suffix.lower() == '.png':
        with Image.open(inputs[0][1]) as first:
            size = first.size
    else:
        rgba = read_rgba(inputs[0][1], source_depth=cache_source_depth(job, inputs[0][1]))
        size = (rgba.shape[1], rgba.shape[0])
        del rgba
    from ..formats.psd.compression import layer_compression
    compression = layer_compression(job)
    # Dolphin/KDE's PSD decoder accepts RAW/RLE merged previews, even when
    # individual layers use ZIP. Keep the large editable channels compressed
    # with the selected codec while retaining a portable document preview.
    psd = PSDImage.new('RGB', size, depth=depth, color=0.0, compression=Compression.RLE)
    attach_document_profile(psd, depth, job, inputs[0][1])
    profile = effective_profile(job.get('tag_profile', 'AUTO'), fmt)
    try:
        print('Tag profile:', profile, '| XML registry:', check_tag_registry(), flush=True)
    except Exception as exc:
        # The native File Output and established layered writer must survive
        # a missing/corrupt documentation registry. Export names fall back to
        # the pre-0.7.8 formatter instead of losing all image output.
        print('WARNING: Tag XML unavailable; using v0.7.7 group naming:', exc, flush=True)
        profile = 'LEGACY'
    from .compact_cache import canvas_pixels
    source_depth = cache_source_depth(job, inputs[0][1])
    stack = build_stack(prepared_entries(inputs, job['hierarchy'] == 'GROUPS'))
    collapse_merged_groups(stack,
                           lambda item: canvas_pixels(item['source'], source_depth, read_rgba),
                           size, keep_gp=not job.get('bake_svg_png'))
    count = 0

    def add_to_psd(container, node, parent_blend=None, inherited_color=''):
        nonlocal count
        for child in reversed(node['children']):
            if child['kind'] == 'group':
                group_label, notes = (psd_group_name(child['name']), []) if profile == 'LEGACY' else \
                    translate_label(child['name'], child.get('raw', child['name']), profile, 'group')
                for note in notes: print('TAG NOTICE group:', group_label, note, flush=True)
                group = container.create_group(name=group_label)
                sheet_color = child.get('sheet_color', '')
                if sheet_color:
                    group.sheet_color = SheetColorType['GRAY' if sheet_color=='NO_COLOR' else sheet_color]
                    print('PSD group colour:', group_label, sheet_color, flush=True)
                if '.ref' in child.get('raw', '').lower() or '.reference' in child.get('raw', '').lower():
                    try: group.visible = False
                    except Exception: pass
                # Match the effective mode of an authored Collection folder.
                # A folder with a dominant non-normal direct layer mode is
                # isolated and blended once against the layers below it.
                # Nested subgroups retain their own mode boundaries.
                group_mode = promoted_blend(child)
                try:
                    group.blend_mode = (getattr(BlendMode, BLENDS[group_mode])
                                        if group_mode else BlendMode.PASS_THROUGH)
                except (AttributeError, ValueError, TypeError):
                    pass
                add_to_psd(group, child, group_mode, sheet_color or inherited_color)
                continue
            item = child['item']
            entry, path = item['entry'], item['source']
            job['_publication_view_layer']=entry.get('source_view_layer','')
            job['_publication_collection_path']=entry.get('collection_path','')
            job['_publication_source_svg']=entry.get('vector_svg','')
            source_sidecar=None
            label, mode = child['name'], effective_layer_mode(item, parent_blend)
            raw_display = SUFFIX.sub('', entry['name'].replace('\\', '/').split('/')[-1])
            # A single paint-layer .merge has no container to flatten.
            # Remove the completed directive instead of re-emitting it as a tag.
            raw_display = re.sub(r'\.merge(?=\.|$)', '', raw_display, flags=re.I)
            label, notes = (label, []) if profile == 'LEGACY' else \
                translate_label(label, raw_display, profile, 'layer')
            for note in notes: print('TAG NOTICE layer:', label, note, flush=True)
            if entry.get('render_placeholder'):
                notice(job, entry['name'] + ': hidden blank PSD placeholder created')
            if (not job.get('bake_svg_png') and not item.get('merged') and entry.get('vector_svg')):
                from ..formats.psd.vectors import load_artwork, append_artwork
                job['_publication_view_layer']=entry.get('source_view_layer','')
                vector_group=None
                original_resources=dict(psd.image_resources)
                original_links={tag:(psd.tagged_blocks.get(tag) if psd.tagged_blocks else None)
                                for tag in (Tag.LINKED_LAYER2,Tag.LINKED_LAYER_EXTERNAL)}
                report_start=len(job.get('_publication',[]))
                try:
                    model=load_artwork(entry['vector_svg'])
                    if model is None:
                        raise ValueError('No shared artwork cache; use F12 to refresh vectors')
                    if (model['width'],model['height'])!=size:
                        raise ValueError('Vector source dimensions differ from the rendered cache')
                    families=[o.get('svg_instance',{}).get('key') for o in model['objects'] if o.get('svg_instance')]
                    shared_source=None
                    if len(families)!=len(set(families)):
                        from ..formats.psd.svg_links import svg_sidecar
                        shared_source=svg_sidecar(job,label,model['objects'],size)
                        notice(job,label+': shared SVG source saved beside the document')
                    vector_group=container.create_group(name=label)
                    # Keep supported neighbours native when a GP material
                    # needs its SVG source. Preview only the verified GP
                    # paint subset; unknown renderer features retain the
                    # established whole-source fallback below.
                    source_sidecar=shared_source;cached_visible=None
                    # A recovered GP raster is the layer display-converted on its own
                    # (e.g. Filmic greys white paint); it is not the authored look.
                    # Prefer the SVG-equivalent preview, as the Timeline writer does.
                    from ..runtime.grease_pencil_cache import recovered_render
                    recovered_gp=recovered_render(entry,path)
                    def object_fallback(parent,obj,reason):
                        nonlocal source_sidecar,cached_visible
                        from ..formats.psd.svg_links import svg_sidecar, preview, create_linked_svg
                        from ..core.policy import record
                        if not any(stroke.get('fill_gradient') for drawing in obj.get('layers',[]) for stroke in drawing['strokes']):
                            raise ValueError(reason)
                        if source_sidecar is None:source_sidecar=svg_sidecar(job,label,model['objects'],size)
                        if cached_visible is None:
                            cached=read_rgba(path,source_depth=cache_source_depth(job,path))
                            cached_visible=bool(np.any(cached[...,3]>0));del cached
                        if cached_visible and not recovered_gp:
                            record(job,obj,'RASTER_WITH_SOURCE',reason,source_svg=str(source_sidecar),
                                preview='original Blender render',validation='existing renderer')
                            notice(job,label+': rendered appearance retained; editable SVG source saved beside the document')
                            raise ValueError(reason)
                        pixels,left,top=preview([obj],size,depth,compact=True)
                        object_source=svg_sidecar(job,obj['name'],[obj],size)
                        try:
                            part=create_linked_svg(parent,pixels,object_source,dest,size,
                                left=left,top=top,compression=compression)
                            part.name=obj['name'];representation='LINKED_SMART_OBJECT'
                        except (OSError,ValueError,TypeError,KeyError,RuntimeError,NotImplementedError) as exc:
                            part=parent.create_pixel_layer_from_array(pixels,name=obj['name'],left=left,top=top,compression=compression)
                            representation='RASTER_WITH_SOURCE'
                            notice(job,obj['name']+': SVG link could not be written; visible pixels and SVG retained ('+str(exc)+')')
                        from ..formats.psd.vectors import bind_source, GP_PSD_BLENDS
                        drawings=obj.get('layers',[])
                        if len(drawings)==1 and not job.get('keep_gp_layer_groups'):
                            # Its preview holds this object alone; the layer blend reaches
                            # the artwork below in the PSD, as it does in Blender.
                            part.blend_mode=getattr(BlendMode,GP_PSD_BLENDS.get(
                                drawings[0].get('blend_mode','REGULAR'),'NORMAL'))
                        bound=bind_source(parent,obj,[part])
                        record(job,obj,representation,reason,source_svg=str(object_source),layer_ids=bound,
                            preview='SVG-equivalent GP renderer',validation='source renderer fixtures; target editor unverified',
                            features_approximated=['SVG gradient interpolation may differ from Blender'])
                        notice(job,obj['name']+': native PSD gradient unavailable; SVG source saved and linked automatically'
                               if representation=='LINKED_SMART_OBJECT' else obj['name']+': SVG source saved beside visible pixels')
                        return 1
                    # Keep a contiguous shared GP source together when every
                    # member needs fallback. The SVG retains its clone graph;
                    # Photoshop sees one logical linked layer, not independent
                    # copies of each sprite. Nested collection boundaries keep
                    # the existing per-object conversion path.
                    from ..core.policy import automatic_eligible
                    collapse_shared=(len(families)>1 and len(families)==len(model['objects']) and
                        len(set(families))==1 and len({o['svg_instance']['config'] for o in model['objects']})==1 and
                        not any(automatic_eligible(feature) for feature in ('linear_gradient','radial_gradient')) and
                        all(not o.get('collection_parts') and o.get('svg_kind') in (None,'GP') and
                            any(s.get('fill_gradient') for drawing in o.get('layers',[]) for s in drawing['strokes'])
                            for o in model['objects']))
                    if collapse_shared:
                        try:vector_count=append_artwork(vector_group,model,depth,job=job)
                        except (ValueError,NotImplementedError) as exc:
                            for part in list(vector_group):vector_group.remove(part)
                            psd.image_resources.clear();psd.image_resources.update(original_resources)
                            del job.setdefault('_publication',[])[report_start:]
                            from ..formats.psd.svg_links import preview, create_linked_svg
                            from ..formats.psd.vectors import bind_source
                            from ..core.policy import record
                            cached=read_rgba(path,source_depth=cache_source_depth(job,path))
                            if np.any(cached[...,3]>0) and not recovered_gp:
                                pixels,left,top=cached,0,0;origin='original Blender render'
                            else:
                                pixels,left,top=preview(model['objects'],size,depth,compact=True)
                                origin='SVG-equivalent GP renderer'
                            del cached
                            part=create_linked_svg(vector_group,pixels,shared_source,dest,size,
                                left=left,top=top,compression=compression);part.name=label
                            members=[o.get('source_metadata',{}) for o in model['objects']]
                            identities=[o.get('source_metadata',{}).get('object_id') or o['name'] for o in model['objects']]
                            composition=dict(name=label,source_metadata=dict(schema=1,object_name=label,
                                object_id=str(uuid.uuid5(uuid.NAMESPACE_URL,'svg-composition:'+str(identities))),members=members))
                            bound=bind_source(vector_group,composition,[part])
                            for obj in model['objects']:
                                record(job,obj,'LINKED_SMART_OBJECT',str(exc),source_svg=str(shared_source),
                                    destination_layer=label,layer_ids=bound,preview=origin,
                                    features_preserved=['SVG clone relationships','source geometry','source identities'],
                                    features_approximated=['SVG interpolation may differ from Blender'],
                                    validation='linked records and preview tested; editor editing unverified')
                            notice(job,label+': native PSD conversion unavailable; shared SVG linked automatically')
                            vector_count=1
                    else:
                        vector_count=append_artwork(vector_group,model,depth,job=job,fallback=object_fallback)
                    vector_group.blend_mode=getattr(BlendMode,BLENDS[mode])
                    paint_color=item.get('inherited_color') or inherited_color
                    if paint_color:
                        vector_group.sheet_color=SheetColorType['GRAY' if paint_color=='NO_COLOR' else paint_color]
                        for child_layer in vector_group.descendants():child_layer.sheet_color=SheetColorType['GRAY' if paint_color=='NO_COLOR' else paint_color]
                    if 'ref' in item.get('flags',set()) or 'reference' in item.get('flags',set()):vector_group.visible=False
                    # A wrapper around one published leaf part is not authored structure (authored
                    # sub-collections are groups and stay): publish the part itself, so No Groups stays flat and the blend stays on the artwork layer.
                    parts=list(vector_group)
                    if len(parts)==1 and not parts[0].is_group() and parts[0].blend_mode in (BlendMode.NORMAL,BlendMode.PASS_THROUGH,vector_group.blend_mode):
                        part=parts[0];position=list(container).index(vector_group)
                        vector_group.remove(part);container.remove(vector_group);container.insert(position,part)
                        part.name=label;part.blend_mode=vector_group.blend_mode;part.visible=vector_group.visible
                        if paint_color:part.sheet_color=vector_group.sheet_color
                    count+=vector_count
                    print('PSD vector source:',label,'|',vector_count,'published parts; depth:',depth,flush=True)
                    continue
                except (OSError,ValueError,TypeError,KeyError,RuntimeError,NotImplementedError) as exc:
                    if vector_group is not None:container.remove(vector_group)
                    psd.image_resources.clear()
                    psd.image_resources.update(original_resources)
                    if psd.tagged_blocks is not None:
                        for tag,block in original_links.items():
                            if block is None:psd.tagged_blocks.pop(tag,None)
                            else:psd.tagged_blocks[tag]=block
                    del job.setdefault('_publication',[])[report_start:]
                    if source_sidecar is None:
                        from ..formats.psd.svg_links import preserve_source_file
                        try:source_sidecar=preserve_source_file(job,label,entry['vector_svg'])
                        except (OSError,ValueError):pass
                    print(f'{LOG_PREFIX} PSD VECTOR FALLBACK:',label,'|',exc,'| keeping rendered source pixels',flush=True)
            from .compact_cache import compact, padded
            trim = job.get('trim_empty_pixels', True)
            compacted = compact(path, want_pixels=True) if item.get('pixels') is None and trim else None
            padding = job.get('artwork_padding', 0) if trim else 0
            left = top = 0
            if compacted and trim:
                cached_path, bounds, canvas, rgba = compacted
                if tuple(canvas) != size: raise ValueError('PSD layer dimensions mismatch')
                left, top = bounds[:2]
                if rgba is None:
                    rgba = read_rgba(cached_path, source_depth=cache_source_depth(job,cached_path))
            else:
                rgba = item.get('pixels')
                if rgba is None:
                    rgba = canvas_pixels(path, cache_source_depth(job,path), read_rgba)
                if (rgba.shape[1], rgba.shape[0]) != size:
                    raise ValueError('PSD layer dimensions mismatch')
                if trim:
                    with stage('crop_raster'):
                        rgba, left, top = crop_rgba(rgba)
            rgba, left, top = padded(rgba, left, top, padding)
            if depth == 8:
                rgba = Image.fromarray((np.clip(rgba,0,1)*255+.5).astype(np.uint8),'RGBA')
                layer = container.create_pixel_layer(rgba, name=label, left=left, top=top, compression=compression)
            else:
                layer = container.create_pixel_layer_from_array(rgba, name=label, left=left, top=top, compression=compression)
            if (entry.get('vector_svg') and not job.get('bake_svg_png') and not item.get('merged')
                    and not entry.get('render_placeholder')):
                maximum_alpha = (rgba.getchannel('A').getextrema()[1] if depth == 8
                                 else float(np.max(rgba[..., 3])))
                if maximum_alpha == 0:
                    notice(job, label + ': PSD rendered fallback is fully transparent (zero alpha). '
                           'The SVG vectors are separate; this cache has no visible paint. '
                           'Check the source View Layer Grease Pencil filter, render visibility, '
                           'lighting and holdout settings, then render again to refresh its pixels.')
                    from ..formats.psd.svg_links import preserve_source_file
                    from ..core.policy import record
                    try:preserved=str(preserve_source_file(job,label,entry['vector_svg']))
                    except (OSError,ValueError):preserved=''
                    container.remove(layer)
                    record(job,dict(name=label),'FAILED','No verified visible raster fallback; empty substitute omitted',
                        source_svg=preserved,destination_layer=label)
                    job['_partial']=True
                    continue
                if source_sidecar:
                    from ..formats.psd.svg_links import attach_svg_link
                    try:
                        attach_svg_link(layer,source_sidecar,dest,size)
                        notice(job,label+': native PSD conversion unavailable; SVG linked automatically with rendered preview')
                    except (OSError,ValueError,TypeError,KeyError,RuntimeError,NotImplementedError) as exc:
                        notice(job,label+': SVG link could not be written; visible pixels and SVG retained ('+str(exc)+')')
            layer.blend_mode = getattr(BlendMode, BLENDS[mode])
            # Blender colours the entire Collection branch in the Outliner.
            # Carry that cue down to paint layers, including .merge output.
            paint_color = item.get('inherited_color') or inherited_color
            if paint_color:
                layer.sheet_color = SheetColorType['GRAY' if paint_color=='NO_COLOR' else paint_color]
            from ..core.policy import record
            record(job,dict(name='',collection_parts=entry.get('collection_path','').split('/')),
                'SKIPPED' if entry.get('render_placeholder') else ('LINKED_SMART_OBJECT'
                    if layer.tagged_blocks.get(Tag.SMART_OBJECT_LAYER_DATA1) else
                    ('RASTER_WITH_SOURCE' if entry.get('vector_svg') else 'NATIVE_EDITABLE')),
                source_feature='raster',destination_layer=label,
                source_svg=str(source_sidecar) if source_sidecar else entry.get('vector_svg',''))
            if item.get('flags', set()) & {'ref', 'reference', 'disabled'}:
                try:
                    layer.visible = False
                except Exception:
                    pass
            count += 1
            print('PSD layer:', label, 'depth:', depth, 'blend:', mode, flush=True)

    if not job.get('flatten'):
        add_to_psd(psd, stack)
        if count == 0:
            if job.get('_partial'):raise ValueError('No verified visible artwork to publish; source and failure diagnostics retained')
            raise ValueError('Every output layer was excluded by .ignore tags')

    if job.get('flatten'):
        array = merge_layers(inputs, depth=depth,
                             source_depth=cache_source_depth(job, inputs[0][1]))
        if depth == 8:
            from PIL import Image
            layer_pixels = Image.fromarray((np.clip(array, 0, 1) * 255 + .5).astype(np.uint8), 'RGBA')
            psd.create_pixel_layer(layer_pixels, name='Flattened Artwork', compression=compression)
        else:
            psd.create_pixel_layer_from_array(array, name='Flattened Artwork', compression=compression)
        print('Flatten Image: one raster layer at', depth, 'bit', flush=True)

    # PSD is automatically upgraded to PSB for >30k dimensions by psd-tools.
    # Also conservatively upgrade if raw layer data is likely >2GB.
    est_bytes = size[0] * size[1] * 4 * (depth // 8) * len(inputs)
    use_psb = fmt == 'PSB' or psd.version == 2 or est_bytes > 2_000_000_000
    if use_psb:
        psd._record.header.version = 2
    if use_psb and dest.suffix.lower() != '.psb':
        dest = dest.with_suffix('.psb')
    if not use_psb and dest.suffix.lower() != '.psd':
        dest = dest.with_suffix('.psd')
    if dest.exists() and not job['overwrite']:
        raise FileExistsError('Overwrite disabled for ' + str(dest))
    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = dest.with_name(dest.stem + '.writing' + dest.suffix)
    try:
        with stage('psd_save'):
            psd.save(str(staging))
        if not staging.exists() or staging.stat().st_size < 128:
            raise RuntimeError('PSD/PSB writer produced no valid file')
        with staging.open('rb') as f:
            magic = f.read(6)
        if magic[:4] != b'8BPS' or int.from_bytes(magic[4:6], 'big') != (2 if use_psb else 1):
            raise RuntimeError('PSD/PSB header validation failed')
        # SVG files are copied and checked before the PSD replaces the delivered one.
        from ..formats.psd.svg_links import prepare_assets
        delivery = prepare_assets(job, psd)
        delivery.publish(staging, dest)
    finally:
        staging.unlink(missing_ok=True)
    print('COMPLETE:', dest, 'bytes:', dest.stat().st_size, flush=True)
    return str(dest)


def safe_component(text):
    text = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '_', text.strip())
    text = text.strip('. ')[:96]
    return text or 'Layer'


# OCA stores application-defined label indices, not hexadecimal colours.
# We preserve the eight conventional Blender/PSD colour names as indices 1..8;
# importers can interpret their own palettes differently (per OCA spec).
_OCA_COLOUR_LABELS = {
    'RED': 1, 'ORANGE': 2, 'YELLOW': 3, 'GREEN': 4,
    'BLUE': 5, 'VIOLET': 6, 'MAGENTA': 7, 'GRAY': 8,
}


def oca_label(colour):
    """OCA -1 is unlabelled; group and paint layers use the same mapping."""
    return _OCA_COLOUR_LABELS.get(str(colour or '').upper(), -1)


def make_oca_layer(parts, mode, path_relative, width, height, depth, frame, idx, reference=False, label=-1):
    identifier = str(uuid.uuid5(uuid.NAMESPACE_URL, '/'.join(parts) + ':' + str(idx)))
    return {
        'name': parts[-1], 'id': identifier, 'type': 'paintlayer',
        'animated': False, 'fileType': 'exr' if depth == 32 else 'png',
        'frames': [{
            'name': safe_component(parts[-1]) + '_' + str(frame),
            'id': str(uuid.uuid5(uuid.NAMESPACE_URL, identifier + ':' + str(frame))),
            'fileName': path_relative, 'frameNumber': frame,
            'opacity': 1.0, 'position': [width / 2, height / 2],
            'width': width, 'height': height, 'duration': 1, 'meta': {},
        }],
        'childLayers': [], 'blendingMode': OCA_BLENDS.get(mode, 'normal'),
        'inheritAlpha': False, 'position': [width / 2, height / 2],
        'width': width, 'height': height, 'label': label, 'opacity': 1.0,
        'visible': not reference, 'passThrough': False, 'reference': bool(reference), 'meta': {},
    }



def assemble_oca(job, inputs):
    import numpy as np
    ensure_pillow()
    from PIL import Image
    from handoff.formats.oca.controls import options, annotate_stack, check_merge_visibility, merged_visibility
    from handoff.formats.oca.images import load as load_oca, process, save as save_oca, dimensions
    from handoff.formats.oca.companions import write_companions, composite_stack
    settings = options(job)
    from handoff.formats.oca.project import component as oca_component
    dest = Path(job['dest'])
    if dest.suffix.lower() != '.oca':
        dest = dest.with_suffix('.oca')
    depth = int(job.get('depth', 8))
    source_depth = cache_source_depth(job, inputs[0][1]) if inputs else depth
    ext = job['extension']
    if (depth in (8, 16) and ext != '.png') or (depth == 32 and ext != '.exr'):
        raise ValueError('OCA cache must be PNG for U8/U16 or EXR for F32')
    if dest.exists() and not job['overwrite']:
        raise FileExistsError('Overwrite disabled for ' + str(dest))
    from .compact_cache import input_canvas
    if not inputs:
        width, height = map(int, job['canvas_size'])
    elif input_canvas(inputs[0][1]) is not None:
        width, height = input_canvas(inputs[0][1])
    elif depth == 32:
        rgba = read_rgba(inputs[0][1])
        height, width = rgba.shape[:2]
        del rgba
    else:
        with Image.open(inputs[0][1]) as img:
            width, height = img.size
    frame = int(job.get('frame', 0))
    name = dest.stem
    sequence_asset_root = job.get('_oca_sequence_asset_root')
    sequence_frame = bool(sequence_asset_root)
    assets = Path(sequence_asset_root) if sequence_frame else dest.parent / name
    if assets.exists() and not job['overwrite']:
        raise FileExistsError('Overwrite disabled for existing OCA assets ' + str(assets))
    staging = assets if sequence_frame else dest.parent / ('.' + name + '.oca-staging-' + uuid.uuid4().hex[:7])
    document_width, document_height = dimensions(width, height, settings['scale'])
    root_layers = []
    dest.parent.mkdir(parents=True, exist_ok=True)
    staging.mkdir(parents=True, exist_ok=True)
    path_taken = set()
    try:
        stack = annotate_stack(build_stack(prepared_entries(inputs, job['hierarchy'] == 'GROUPS')), settings)
        if job.get('flatten'):
            if any(not entry.get('oca_visible', True) for entry, _ in inputs):
                notice(job, 'OCA Flatten Image composes visible artwork only; hidden sources are not revealed')
            flat = composite_stack(stack, (width, height), source_depth)
            stack['children'] = [dict(kind='layer', name='Flattened', oca_visible=True,
                item=dict(entry=dict(name='Flattened'), pixels=flat, source=inputs[0][1] if inputs else None,
                          parts=['Flattened'], flags=set(), mode='normal'))]
        else:
            import copy
            check_merge_visibility(stack)
            before = copy.deepcopy(stack)
            from .compact_cache import canvas_pixels
            collapse_merged_groups(stack, lambda item: canvas_pixels(item['source'], source_depth, load_oca), (width, height), keep_gp=False)
            merged_visibility(before, stack)
        source_slugs={}
        # Merged leaves have lost their original entries; keep the existing
        # filtering diagnostics connected to every contributing cache input.
        before_stack=build_stack(prepared_entries(inputs,job['hierarchy']=='GROUPS'))
        def record_sources(branch,folder=()):
            values=[]
            for child in branch['children']:
                name=strip_tags(child['name']) if child['kind']=='group' and 'merge' in tags(child['raw']) else child['name']
                path=folder+(name,)
                slugs=record_sources(child,path) if child['kind']=='group' else [child['item']['entry'].get('slug','')]
                source_slugs[path]=[v for v in slugs if v];values.extend(slugs)
            return values
        record_sources(before_stack)
        job['_oca_layer_sources']={}
        leaf_counter = 0
        def add_oca_children(branch, dest_list, current_folder=(), parent_blend=None, media_folder=()):
            nonlocal leaf_counter
            # OCA was previously stored bottom -> top. Retain that convention
            # while ensuring contiguous groups are not merged across gaps.
            for child in reversed(branch['children']):
                if child['kind'] == 'group':
                    path = current_folder + (child['name'],)
                    group_mode = promoted_blend(child)
                    obj = {
                        'name': child['name'],
                        'id': str(uuid.uuid5(uuid.NAMESPACE_URL, 'group:'+ '/'.join(path) + ':' + str(leaf_counter))),
                        'type': 'grouplayer', 'animated': False, 'fileType': 'png',
                        'frames': [], 'childLayers': [], 'blendingMode': OCA_BLENDS[group_mode] if group_mode else 'normal',
                        'passThrough': not bool(group_mode), 'inheritAlpha': False,
                        'position': [document_width/2, document_height/2],
                        'width': document_width, 'height': document_height, 'label': oca_label(child.get('sheet_color')), 'opacity': 1.,
                        'visible': child.get('oca_visible', True) and not bool(tags(child['raw']) & {'ref','reference'}),
                        'reference': bool(tags(child['raw']) & {'ref','reference'}), 'meta': {},
                    }
                    obj['meta']['handoff']={'sourceIdentity':'group:'+ '/'.join(child.get('path',path)),
                        'autoPromotedBlend':group_mode or ''}
                    dest_list.append(obj)
                    # Media folders follow the authored groups even where OCA stacking
                    # splits one group into several (core.media_names, shared with BLEND).
                    add_oca_children(child, obj['childLayers'], path, group_mode,
                                     tuple(child.get('path', media_folder + (child['name'],))))
                    continue
                item = child['item']
                entry, source = item['entry'], item['source']
                name_base = child['name']
                leaf_counter += 1
                # Array order owns stacking. Only the animation frame belongs in the name.
                from ..core.media_names import collision_label
                folder = [oca_component(x) for x in media_folder]
                stem = oca_component(name_base); duplicate = 1
                while True:
                    label = collision_label(stem, duplicate)
                    candidate = '/'.join([*folder, f'{label}_{str(frame).zfill(5)}{ext}'])
                    key = candidate.casefold()
                    if key not in path_taken:
                        path_taken.add(key); break
                    duplicate += 1
                target = staging / candidate
                target.parent.mkdir(parents=True, exist_ok=True)
                pixels = item.get('pixels')
                from .compact_cache import compact, canvas_pixels
                cached = compact(source, want_pixels=True) if pixels is None and not entry.get('oca_vector_only') and settings['trimWhitespace'] else None
                offset = (0,0)
                if pixels is None:
                    if cached and settings['trimWhitespace']:
                        cache_path, bounds, canvas, pixels = cached
                        if tuple(canvas) != (width,height): raise ValueError('OCA cache canvas mismatch')
                        offset = bounds[:2]
                        if pixels is None: pixels = load_oca(cache_path, source_depth)
                    else:
                        pixels = load_oca(source,source_depth) if entry.get('oca_vector_only') else canvas_pixels(source, source_depth, load_oca)
                processed, centre = process(pixels, settings)
                if processed is not None:
                    centre = tuple(v+o*settings['scale']/100 for v,o in zip(centre,offset))
                # Scheduler-proven integer translation is represented as OCA
                # placement metadata. Never resample the source artwork here.
                centre = scheduled_oca_position(centre, entry.get('scheduled_offset_px', (0, 0)))
                if processed is not None:
                    deferred = job.get('_oca_deferred_rasters')
                    # Vector publishing can consume its preview immediately. Keep
                    # vector, merged, flattened and placeholder paths unchanged.
                    if not (deferred is not None and not entry.get('vector_svg')
                            and not entry.get('oca_vector_only') and not item.get('merged')
                            and not job.get('flatten') and not entry.get('render_placeholder')
                            and deferred.add(target,processed,depth,source)):
                        save_oca(target, processed, depth, source,half_float=bool(job.get('oca_half_float',False)))
                elif entry.get('oca_vector_only'):
                    # Reserve the stem even though no PNG is published. The
                    # SVG writer uses this same basename; releasing it would
                    # let duplicate vector layers overwrite one another.
                    pass
                else:
                    path_taken.remove(key)
                rel = (Path(name) / candidate).as_posix()
                parts = [*current_folder, name_base]
                is_ref = bool(item.get('flags', set()) & {'ref', 'reference'})
                layer = make_oca_layer(parts, effective_layer_mode(item, parent_blend), rel,
                                       document_width, document_height, depth, frame, leaf_counter, reference=is_ref,
                                       label=oca_label(item.get('inherited_color')))
                job['_oca_layer_sources'][layer['id']]=source_slugs.get(tuple(current_folder)+(child['name'],),[])
                cel = layer['frames'][0]
                # Keep frame-only opacity state visible to sequence filtering;
                # the final authoring pass assigns it, rather than multiplying.
                cel['opacity']=float(entry.get('oca_authored',{}).get('frameOpacity',1))
                layer['meta']['handoff']={'sourceIdentity':str(entry.get('oca_source_id') or entry.get('source_identity') or
                    (('merged:'+ '/'.join((*current_folder,name_base))) if item.get('merged') else
                     entry.get('source_view_layer','')+'|'+entry.get('collection_path','')+'|'+entry.get('name',name_base))),
                    'sourceName':entry.get('name',name_base),'sourceBlend':item.get('mode','normal')}
                if processed is None:
                    cel.update(name='_blank', fileName='', width=0, height=0, position=[0,0])
                else:
                    cel.update(width=processed.shape[1], height=processed.shape[0], position=list(centre))
                if entry.get('vector_svg') and not item.get('merged'):
                    from handoff.formats.oca.vectors import publish
                    publish(job, entry, layer, target, staging, processed, centre, (width, height))
                elif entry.get('vector_reason') and not job.get('flatten'):
                    print('OCA RASTER:', entry['name'], '|', entry['vector_reason'], flush=True)
                layer['visible'] = child.get('oca_visible', True) and not is_ref
                if entry.get('render_placeholder'):
                    layer['visible'] = False
                dest_list.append(layer)
        add_oca_children(stack, root_layers)
        data = {
            'name': name, 'frameRate': float(job.get('frame_rate', 24.)),
            'width': document_width, 'height': document_height, 'startTime': frame,
            'endTime': frame+1, 'colorDepth': 'F16' if depth==32 and job.get('oca_half_float') else {8:'U8',16:'U16',32:'F32'}[depth],
            'backgroundColor': [0,0,0,0], 'layers': root_layers, 'ocaVersion': '1.3.0',
        }
        if not sequence_frame:
            from ..core.media_names import arrange_oca_media
            arrange_oca_media(root_layers, staging, name,
                              number_single=bool(job.get('number_single_drawings', False)))
        write_companions(job, data, staging)
        manifest = dest.with_name(dest.name + '.writing')
        manifest.write_text(json.dumps(data, indent=4, ensure_ascii=False), encoding='utf-8')
        # Validation catches out-of-sync paths before touching prior deliverables.
        test = json.loads(manifest.read_text(encoding='utf-8'))
        if not test['layers']:
            notice(job, 'OCA has no eligible layers after destination visibility/background filtering')
        if sequence_frame:
            # The sequence assembler owns this private asset staging folder.
            # Keep it in place between frames instead of swapping the whole
            # directory after each temporary one-frame document.
            manifest.replace(dest)
        else:
            old_assets = assets.with_name(assets.name + '.old-' + uuid.uuid4().hex[:7])
            if assets.exists():
                assets.rename(old_assets)
            try:
                staging.rename(assets)
                manifest.replace(dest)
            except Exception:
                if assets.exists():
                    shutil.rmtree(assets, ignore_errors=True)
                if old_assets.exists():
                    old_assets.rename(assets)
                raise
            if old_assets.exists():
                shutil.rmtree(old_assets, ignore_errors=True)
        if sequence_frame:
            print('OCA FRAME ASSETS READY:', frame, 'layer files:', len(path_taken), flush=True)
        else:
            print('OCA COMPLETE:', dest, 'layer files:', len(path_taken), flush=True)
        return str(dest)
    finally:
        if not sequence_frame and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        manifest = dest.with_name(dest.name + '.writing')
        manifest.unlink(missing_ok=True)



@timed('still_build_and_save')
def assemble_stills(job, inputs):
    """Per-destination additional stills. Individual = one per socket;
    Flatten = one composite. Leaves ordinary native File Output untouched.
    """
    ensure_pillow()
    import numpy as np
    from PIL import Image
    from .compact_cache import canvas_pixels
    fmt = job['format']
    depth = int(job.get('depth', 8))
    allowed = {'PNG':(8,16),'EXR':(16,32),'TIFF':(8,16),'JPEG':(8,)}
    if depth not in allowed[fmt]:
        raise ValueError(f'{fmt} does not support {depth}-bit output in this build')
    destination = Path(job['dest'])
    destination.parent.mkdir(parents=True, exist_ok=True)
    if job.get('flatten'):
        entries = [('Flattened', merge_layers(inputs, depth=depth,
                                               source_depth=cache_source_depth(job, inputs[0][1])))]
    else:
        source_depth = cache_source_depth(job, inputs[0][1]) if inputs else 8
        def load(path):
            return canvas_pixels(path, source_depth, read_rgba) if path.suffix.lower() == '.png' else read_rgba(path)
        items = prepared_entries(inputs, False)
        if any(len(item['parts']) > 1 for item in items):
            # A .merge Collection is one image file, like one layer in a PSD.
            stack = build_stack(items)
            from .compact_cache import input_canvas
            size = input_canvas(inputs[0][1]) or tuple(map(int, job['canvas_size']))
            collapse_merged_groups(stack, lambda item: load(item['source']), size, keep_gp=False)

            def files(node):
                for child in node['children']:
                    if child['kind'] == 'group':
                        yield from files(child)
                    elif child['item'].get('merged'):
                        yield child['name'], child['item']['pixels']
                    else:
                        entry = child['item']['entry']
                        yield entry.get('pass_file_label') or entry['name'], load(child['item']['source'])
            entries = files(stack)
        else:
            entries = ((entry.get('pass_file_label') or entry['name'], load(path)) for entry, path in inputs)
    completed = []
    from collections import Counter
    collisions = Counter()
    profile = effective_profile(job.get('tag_profile', 'PASSTHROUGH'), fmt)
    for layer_name, rgba in entries:
        if fmt in ('PNG','JPEG','TIFF') and not job.get('use_document_resolution',True) and job.get('trim_empty_pixels',True):
            from .compact_cache import padded
            rgba,left,top=crop_rgba(rgba)
            rgba,_,_=padded(rgba,left,top,job.get('artwork_padding',0))
        if job.get('flatten'):
            path = destination
        else:
            # Images cannot store a blend mode, so the blend tag is dropped like every other tag.
            from ..core.layers import image_layer_label
            base_label = image_layer_label(layer_name)
            try:
                base_label, tag_warnings = translate_label(base_label, layer_name, profile, 'layer')
                for warning in tag_warnings:
                    print('TAG NOTICE image series:', warning, flush=True)
            except Exception as exc:
                print('TAG WARNING image series registry unavailable:', exc, flush=True)
            label = safe_component(base_label)
            collisions[label] += 1
            suffix = '' if collisions[label] == 1 else f'-{collisions[label]}'
            path = destination.with_name(image_file_name(destination.stem, label + suffix, job.get('frame_number'))
                                         + destination.suffix)
        if path.exists() and not job['overwrite']:
            raise FileExistsError('Overwrite disabled for ' + str(path))
        stage = path.with_name(path.stem + '.writing' + path.suffix)
        try:
            if fmt == 'PNG' and depth == 8:
                pixels = (np.clip(rgba, 0, 1) * 255 + 0.5).astype('uint8')
                Image.fromarray(pixels, 'RGBA').save(str(stage))
            else:
                write_blender_image(stage, rgba, depth, fmt=fmt)
            if not stage.exists() or stage.stat().st_size < 16:
                raise RuntimeError('Still image writer failed: ' + str(stage))
            stage.replace(path)
            completed.append(str(path))
        finally:
            stage.unlink(missing_ok=True)
    print('STILLS COMPLETE:', len(completed), fmt, flush=True)
    return completed[0] if len(completed) == 1 else f'{len(completed)} files in {destination.parent}'


def assemble_rig(job, inputs):
    """2D Rig: each layer picture on its own bone, each group a parent bone, written for the chosen app.

    Hidden layers, the background layer, document resolution, scale, trimming and padding are
    OCA's controls (formats.oca.controls and formats.oca.images), used here unchanged.
    """
    ensure_pillow()
    import copy
    import tempfile
    from .compact_cache import canvas_pixels, input_canvas
    from ..core.blends import canonical_mode
    from ..formats.oca.controls import options, annotate_stack, check_merge_visibility, merged_visibility
    from ..formats.oca.images import load as load_layer, process, save as save_layer, dimensions
    from ..formats.rig import layers as rig_layers
    settings = options(job)
    target = job.get('rig_target', 'RIGBY2D')
    destination = Path(job['dest'])
    destination.parent.mkdir(parents=True, exist_ok=True)
    depth = cache_source_depth(job, inputs[0][1])
    width, height = input_canvas(inputs[0][1]) or tuple(map(int, job['canvas_size']))
    stack = annotate_stack(build_stack(prepared_entries(inputs, job.get('hierarchy') == 'GROUPS')), settings)
    check_merge_visibility(stack)
    before = copy.deepcopy(stack)
    collapse_merged_groups(stack, lambda item: canvas_pixels(item['source'], depth, load_layer), (width, height), keep_gp=False)
    merged_visibility(before, stack)
    collect = job.get('_rig_collect')
    with tempfile.TemporaryDirectory(prefix='handoff-rig-') as temporary:
        directory = collect['directory'] if collect is not None else temporary
        rows = []
        def walk(branch, groups=()):
            for child in reversed(branch['children']):               # bottom layer first: slots draw in order
                if child['kind'] == 'group':
                    walk(child, groups + (safe_component(child['name']),))
                    continue
                item = child['item']
                pixels = item.get('pixels')
                if pixels is None:
                    pixels = canvas_pixels(item['source'], depth, load_layer)
                processed, centre = process(pixels, settings)
                empty = processed is None or not float(processed[..., 3].max()) > 0
                if empty and collect is None:
                    notice(job, f"2D Rig: layer '{child['name']}' is empty and was left out.")
                    continue
                mode = canonical_mode(item.get('mode'))
                if mode not in rig_layers.BLEND:
                    notice(job, f"2D Rig: blend mode '{mode}' on '{child['name']}' is drawn as Normal.")
                row = dict(label=safe_component(child['name']), blend=rig_layers.BLEND.get(mode, 'normal'), groups=groups,
                           visible=bool(child.get('oca_visible', True)) and not item['entry'].get('pass_hidden'), empty=empty)
                if not empty:
                    import hashlib
                    row.update(centre=tuple(centre), width=processed.shape[1], height=processed.shape[0])
                    row['key'] = hashlib.sha1(repr((row['centre'], processed.shape)).encode() + processed.tobytes()).hexdigest()
                    known = collect['files'].get(row['key']) if collect is not None else None
                    if known is None:
                        known = Path(directory) / (f"{len(collect['files']):05d}.png" if collect is not None else f'{len(rows):03d}.png')
                        save_layer(known, processed, 8)
                        if collect is not None:
                            collect['files'][row['key']] = known
                    row['file'] = known
                rows.append(row)
        walk(stack)
        canvas = dimensions(width, height, settings['scale'])
        if collect is not None:
            collect['frames'].append((int(job.get('frame', 0)), rows))
            collect['canvas'] = canvas
            return None
        if not rows:
            raise ValueError('2D Rig: every layer is empty; nothing was written.')
        if job.get('rig_automesh'):
            rig = _automesh_rig(job, dict(frames=[(int(job.get('frame', 0)), rows)], canvas=canvas), directory)
            job.pop('_rig_limbs', None)          # one frame: nothing moves, so no IK to fit
            job.pop('_rig_unmoved', None)
        else:
            rig = rig_layers.build(destination.stem, canvas, rows, float(job.get('frame_rate', 30.0)))
        _rig_target_notes(job, rig, target)
        rig.atlas_padding = int(job.get('rig_atlas_padding', 2))
        written = rig_layers.write(rig, destination, target, job.get('rig_spine_version', '4.2'),
                                   bool(job.get('rig_spine_atlas')))
    print('RIG COMPLETE:', len(rows), 'layers', target, written, flush=True)
    return str(written)


def _rig_target_notes(job, rig, target):
    """Say what the chosen document type cannot hold, before it is written."""
    if target != 'CREATURE':
        return
    hidden = [slot.name for slot in rig.slots if slot.shown is None]
    if hidden:
        notice(job, 'Creature has no hidden regions: ' + ', '.join(hidden[:6]) + (' and more' if len(hidden) > 6 else '') + ' left out.')
    blends = sorted({slot.blend for slot in rig.slots if slot.blend != 'normal' and slot.shown is not None})
    if blends:
        notice(job, 'Creature regions have no blend mode: ' + ', '.join(blends) + ' drawn as Normal.')


def _automesh_rig(job, collect, directory):
    """Meshed rig from the collected frames and the scene copy made at render time."""
    from ..formats.rig import automesh
    scene_file = job.get('rig_scene')
    if not scene_file or not Path(scene_file).exists():
        raise ValueError('2D Rig AutoMesh needs the scene copy made at render time, and it is missing. Render again with AutoMesh on.')
    destination = Path(job['dest'])
    rig, report, limbs, unmoved = automesh.build(destination.stem, collect['frames'], collect['canvas'], scene_file, job['rig_blender'],
                                 job.get('rig_automesh_mode', 'MOVEMENT'), int(job.get('rig_automesh_spacing', 24)),
                                 Path(directory) / 'automesh', log=Path(scene_file).with_suffix('.log'), node=job.get('rig_node', ''),
                                 fps=float(job.get('frame_rate', 30.0)) or 30.0, step=int(job.get('rig_automesh_step', 1)))
    for line in report:
        if line.startswith(('POSES', 'WROTE')):
            print('RIG AUTOMESH:', line, flush=True)
        if line.startswith('NOPICTURE') or line.startswith('SKIP'):
            notice(job, '2D Rig AutoMesh: ' + line)
        if line.startswith('CUT '):
            label, _, span = line[4:].partition(' ')
            notice(job, f'2D Rig AutoMesh: {label} leaves the frame on frames {span}. The render has no picture of the part outside, '
                        'so the mesh can tear or ghost there. Keep it inside the frame, or widen the camera, for a clean mesh.')
    poses = next((line for line in report if line.startswith('POSES')), '')
    if poses:
        notice(job, '2D Rig AutoMesh pictures kept at frames ' + poses[6:])
    for line in report:
        if line.startswith('IK-SKIP'):
            notice(job, '2D Rig IK: ' + line[8:])
    job['_rig_limbs'] = limbs
    job['_rig_unmoved'] = unmoved
    return rig


def _rig_finish(job, rig, first_frame, fps):
    """Shared last steps for an animated rig: still bones, IK, fewer keys, named animations and events."""
    from ..formats.rig import actions, refine
    ranges, events = actions.in_seconds(job.get('rig_actions_found') or {}, first_frame, fps)
    if not job.get('rig_events', True):
        events = []
    meshed = bool(job.get('rig_automesh'))
    lines = refine.finish(rig, simplify=meshed and bool(job.get('rig_simplify', True)), threshold=float(job.get('rig_simplify_threshold', 0.5)),
                          chains=bool(job.get('rig_simplify_chains', True)), ik=meshed and bool(job.get('rig_ik', True)),
                          ik_switch=bool(job.get('rig_ik_switch', True)), limbs=job.pop('_rig_limbs', ()), unmoved=job.pop('_rig_unmoved', ()),
                          key_tolerance=float(job.get('rig_key_tolerance', 0.25)) if meshed else 0.0, ranges=ranges, events=events)
    for line in lines:
        notice(job, '2D Rig: ' + line)


def assemble_rig_animation(job, frames, assemble_one):
    """2D Rig from an animation render: every layer keeps each different picture it shows.

    Frames are prepared one at a time by the still writer, so every layer control behaves as it
    does for one frame. A layer's repeated pictures are stored once; the rig gets one animation
    that switches pictures in steps at the rendered frame rate.
    """
    import tempfile
    from ..formats.rig import layers as rig_layers
    destination = Path(job['dest'])
    fps = float(job.get('frame_rate', 30.0)) or 30.0
    with tempfile.TemporaryDirectory(prefix='handoff-rig-frames-') as directory:
        collect = dict(directory=directory, files={}, frames=[], canvas=None)
        for frame in frames:
            one = dict(job, manifest=frame['manifest'], frame=frame['frame'], cache_frame=frame['cache_frame'],
                       dir=frame['dir'], _rig_collect=collect)
            one.pop('oca_frames')
            assemble_one(one)
            for key in ('_notices',):
                for text in one.get(key, []):
                    if text not in job[key]:
                        job[key].append(text)
        numbers = [number for number, _ in collect['frames']]
        step = min((b - a for a, b in zip(numbers, numbers[1:]) if b > a), default=1)
        layers, order = {}, []
        for position, (number, rows) in enumerate(collect['frames']):
            seen = {}
            for row in rows:
                base = (row['groups'], row['label'])
                seen[base] = seen.get(base, 0) + 1
                identity = base + (seen[base],)
                layer = layers.get(identity)
                if layer is None:
                    layer = layers[identity] = dict(row, pictures=[], indices={}, shown=[None] * len(collect['frames']), first=position)
                    order.append(identity)
                if row['empty']:
                    continue
                if row['key'] not in layer['indices']:
                    layer['indices'][row['key']] = len(layer['pictures'])
                    layer['pictures'].append(dict(file=row['file'], centre=row['centre'], width=row['width'], height=row['height']))
                layer['shown'][position] = layer['indices'][row['key']]
        # Keep the drawing order of the first frame; layers that only appear later go on top in order of arrival.
        result = []
        for identity in order:
            layer = layers[identity]
            if not layer['pictures']:
                notice(job, f"2D Rig: layer '{layer['label']}' is empty on every frame and was left out.")
                continue
            top = layer['pictures'][0]
            layer.update(file=top['file'], centre=top['centre'], width=top['width'], height=top['height'])
            layer['timeline'] = [((numbers[i] - numbers[0]) / fps, index) for i, index in enumerate(layer['shown'])]
            result.append(layer)
        if not result:
            raise ValueError('2D Rig: every layer is empty; nothing was written.')
        duration = (numbers[-1] - numbers[0] + step) / fps
        if job.get('rig_automesh'):
            rig = _automesh_rig(job, collect, directory)
        else:
            rig = rig_layers.build(destination.stem, collect['canvas'], result, fps, duration)
        _rig_finish(job, rig, numbers[0], fps)
        _rig_target_notes(job, rig, job.get('rig_target', 'RIGBY2D'))
        rig.atlas_padding = int(job.get('rig_atlas_padding', 2))
        written = rig_layers.write(rig, destination, job.get('rig_target', 'RIGBY2D'), job.get('rig_spine_version', '4.2'),
                                   bool(job.get('rig_spine_atlas')))
    pictures = sum(len(layer['pictures']) for layer in result)
    print('RIG COMPLETE:', len(result), 'layers', pictures, 'pictures', len(numbers), 'frames', written, flush=True)
    return str(written)


@timed('svg_build_and_save')
def assemble_svg(job, inputs):
    """Write one self-contained, grouped SVG document."""
    ensure_pillow()
    from ..formats.svg.document import write_svg_document
    return write_svg_document(job, inputs)


def _assemble_animated_svg(job, frames, path):
    """One layered SVG holding every frame (default for animated SVG output)."""
    import tempfile
    from ..formats.svg.animation import merge_frames
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.handoff-svg-frames-', dir=str(path.parent)) as folder:
        rendered = []
        for frame in frames:
            # Same file name for every frame, one folder each: names derived from the file
            # (Flatten Image, an unnamed Custom Root) match between frames.
            target = Path(folder) / f'{frame["frame"]:04d}' / path.name
            target.parent.mkdir()
            one = dict(job, manifest=frame['manifest'], frame=frame['frame'],
                       cache_frame=frame['cache_frame'], dir=frame['dir'], dest=str(target),
                       passes=False, deconstruct=False)
            one.pop('oca_frames')
            assemble(one)
            for key in ('_notices', '_publication'):
                for value in one.get(key, ()):
                    if value not in job.setdefault(key, []):
                        job[key].append(value)
            rendered.append(target)
        if path.exists() and not job.get('overwrite', True):
            raise FileExistsError('Overwrite disabled: ' + str(path))
        summary = merge_frames(rendered, [int(f['frame']) for f in frames],
                               job.get('frame_rate', 24), path)
    # Reports name the delivered file, not the deleted per-frame documents.
    for report in job.get('_publication', ()):
        for key, value in list(report.items()):
            if isinstance(value, str) and str(Path(folder)) in value:
                report[key] = str(path)
    if summary.get('outer_changed'):
        from ..runtime.disabled_layers import notice
        notice(job, 'Animated SVG: layer order, visibility or blend changes between frames are not stored; '
                    'the file uses the first frame. Enable One SVG Per Frame to keep them.')
    print(f'[HandOff] SVG ANIMATION: {path} | frames: {summary["frames"]} | stored drawings: '
          f'{summary["drawings"]} ({summary["unique"]} unique)', flush=True)
    return str(path)


@profile_export
def assemble(job):
    starts = job.get('format') in ('PSD', 'PSB') and not job.get('_svg_names_started')
    if starts:
        # SVG source names are assigned afresh for each publication of a document; the
        # marker never outlives it, so a reused job dict starts afresh too.
        from ..formats.psd.svg_links import reset_asset_names
        reset_asset_names(job['dest']); job['_svg_names_started'] = True
    try:
        return _assemble(job)
    finally:
        if starts:
            job.pop('_svg_names_started', None)
            # A publication that failed before its SVG sources were delivered leaves
            # no private staging behind (a delivery failure has already kept it).
            from ..formats.psd.svg_links import discard_staging
            discard_staging(job['dest'])


def _assemble(job):
    job['_notices'] = []
    job['_publication'] = []
    job['_partial'] = False
    if job.get('still_frame') and not job.get('_oca_internal'):
        from ..animation.frame_selection import select_still
        select_still(job)
    kind = job.get('publication_kind', '')
    if job.get('cache_kind') == 'EXR32' and kind.startswith('PNG'):
        import tempfile
        from .raster_resources import display_derivatives, publication_rasters
        with tempfile.TemporaryDirectory(prefix='handoff-raster-') as directory:
            derived = display_derivatives(job, directory, kind)
            with publication_rasters([derived]):
                result = assemble(derived)
            for key in ('_notices', '_publication', '_partial', '_native_publication'):
                if key in derived:
                    job[key] = derived[key]
            return result
    if (job.get('passes') or job.get('deconstruct')) and not job.get('flatten'):
        from .passes import has_records
        animated_document = len(job.get('oca_frames', ())) > 1 and (
            job.get('format') in ('PSD', 'PSB') or (job.get('format') == 'SVG' and not job.get('svg_frame_files')))
        if job.get('passes') and job.get('passes_only') and animated_document:
            raise ValueError('Passes Only: an animated document holds layers, not render passes. Send the passes '
                             'to an image sequence output (PNG, TIFF or EXR), or tick Still Frame on this output.')
        if has_records(job) and (animated_document or job.get('format') in ('OCA', 'BLEND')):
            notice(job, 'Render passes are added to still documents and image sequences. '
                        'This animated or project output has its layers only.')
    if job.get('format') in ('PSD', 'PSB') and len(job.get('oca_frames', ())) > 1 and not job.get('flatten'):
        from ..formats.psd.timeline import publish_capture
        return publish_capture(job)
    if job.get('format') in ('SVG','PNG','TIFF','EXR','JPEG','PSD','PSB') and job.get('oca_frames'):
        from ..animation.sequencing import validate_inclusive_samples
        frames = job['oca_frames']
        validate_inclusive_samples([int(frame['frame']) for frame in frames], *job['oca_range'])
        path = Path(job['dest'])
        if job.get('format') == 'SVG' and not job.get('svg_frame_files'):
            return _assemble_animated_svg(job, frames, path)
        for frame in frames:
            if job.get('format') in ('PNG', 'TIFF', 'EXR', 'JPEG') and not job.get('flatten'):
                # One file per layer: the layer name goes before the frame number, as in
                # Blender's own File Output, so image-sequence importers see a sequence.
                target, numbered = path, frame['frame']
            else:
                target, numbered = path.with_name(f'{path.stem}_{frame["frame"]:04d}{path.suffix}'), None
            one = dict(job, manifest=frame['manifest'], frame=frame['frame'],
                       cache_frame=frame['cache_frame'], dir=frame['dir'], dest=str(target),
                       frame_number=numbered)
            one.pop('oca_frames')
            assemble(one)
        return str(path.parent)
    if job.get('format') == 'RIG' and job.get('oca_frames'):
        from ..animation.sequencing import validate_inclusive_samples
        frames = job['oca_frames']
        validate_inclusive_samples([int(frame['frame']) for frame in frames], *job['oca_range'])
        if len(frames) == 1 and not job.get('rig_automesh'):
            one = dict(job, manifest=frames[0]['manifest'], frame=frames[0]['frame'], cache_frame=frames[0]['cache_frame'], dir=frames[0]['dir'])
            one.pop('oca_frames')
            return assemble(one)
        return assemble_rig_animation(job, frames, assemble)
    if job.get('format') == 'BLEND':
        from ..animation.native_destination import assemble_native
        return assemble_native(job)
    if job.get('format') == 'FONTS':
        from ..fonts.delivery import write_font_output
        return write_font_output(job)
    if job.get('format')=='OCA' and not job.get('_oca_internal'):
        from ..formats.oca.project import publish
        return publish(job,assemble)
    if job.get('format')=='OCA' and job.get('oca_frames'):
        from ..formats.oca.sequence import assemble_oca_sequence
        return assemble_oca_sequence(job,assemble)
    if job.get('format') in ('OCA', 'RIG'):
        from ..formats.oca.controls import options, eligible
        settings=options(job)
        source_job=dict(job,manifest=[entry for entry in job['manifest'] if eligible(entry,settings)])
        source_inputs=find_inputs(source_job) if source_job['manifest'] else []
    else:
        source_inputs=find_inputs(job)
    from ..runtime.grease_pencil_cache import repair
    repair(job,source_inputs)
    if job.get('format') != 'OCA':
        from .passes import expand
        source_inputs = expand(job, source_inputs, lambda text: notice(job, text))
    # Apply .ignore to the actual pixel-layer selection BEFORE every writer,
    # including flattened images and files with Use Groups disabled.
    keep = prepared_entries(source_inputs, use_groups=False)
    inputs = [(x['entry'], x['source']) for x in keep]
    if not inputs and job.get('format')!='OCA':
        raise ValueError('Every layer was excluded by .ignore; no additional output was overwritten. Change the collection tag or choose other inputs.')
    print(f'Included {len(inputs)}/{len(source_inputs)} image layers after .ignore filtering', flush=True)
    fmt = job.get('format', 'PSD')
    if fmt == 'OCA':
        return assemble_oca(job, inputs)
    if fmt in ('PSD', 'PSB'):
        return assemble_psd(job, inputs)
    if fmt == 'SVG':
        return assemble_svg(job, inputs)
    if fmt in ('PNG','EXR','TIFF','JPEG'):
        return assemble_stills(job, inputs)
    if fmt == 'RIG':
        return assemble_rig(job, inputs)
    raise ValueError('No writer available for ' + fmt)


def run(jobfile, destination_index=None, result_path=None):
    from .raster_resources import publication_rasters
    data = json.loads(jobfile.read_text(encoding='utf-8'))
    from .compact_cache import compact_cache
    all_jobs=data['jobs']
    if 'retained_gp_donors' not in data:
        data['retained_gp_donors'] = [j for j in all_jobs if j.get('format') == 'BLEND'
                                      and j.get('cache_kind') == 'EXR32']
    if destination_index is not None:
        import os
        data['jobs']=[all_jobs[destination_index]]
        if shared_media := os.environ.get('HANDOFF_SHARED_NATIVE_MEDIA'):
            shared = Path(shared_media).resolve()
            if not shared.is_dir() or shared.parent.parent != jobfile.parent.resolve():
                raise ValueError('Invalid shared native media staging directory')
            data['_shared_native_media'] = str(shared)
    with compact_cache(jobfile.parent, all_jobs), publication_rasters(data['jobs']) as counts:
        return _publish_jobs(jobfile, data, counts, result_path=result_path)


def _publish_jobs(jobfile, data, counts, result_path=None):
    import gc
    from ..runtime.lifecycle import worker_event
    from ..runtime.memory import snapshot
    worker_event(jobfile.parent, 'worker.started', details={'manifest': str(jobfile),
                  'jobs': len(data.get('jobs', [])), 'memory': snapshot()})
    for path in reversed(data.get('python_paths', [])):
        if isinstance(path, str) and path and Path(path).is_dir() and path not in sys.path:
            sys.path.insert(0, path)
    succeeded = failed = 0
    details = []
    for job in data['jobs']:
        # PSD layer trees contain parent/child cycles. Reclaim finished document
        # graphs before opening another destination in the same worker.
        gc.collect()
        job_started = time.perf_counter()
        worker_event(jobfile.parent, 'worker.job.started',
                     details={'format': job.get('format'), 'destination': job.get('dest'),
                              'node': job.get('node_name'), 'export_index': job.get('export_index'),
                              'memory': snapshot()})
        try:
            print('Assembling:', job['dest'], flush=True)
            job['_publication_directory'] = str(jobfile.parent)
            if job.get('format') == 'BLEND' and data.get('_shared_native_media'):
                job['_shared_native_media'] = data['_shared_native_media']
            if job.get('format') in ('BLEND', 'PSD', 'PSB') and data.get('_shared_native_media'):
                # Content-keyed tolerant sequencing decisions (animation/shared_sequence.py).
                job['_shared_sequence'] = str(Path(data['_shared_native_media']) / 'sequence')
            from .gp_raster_derivatives import bind
            from .raster_resources import publication_rasters
            donors = data.get('retained_gp_donors', ())
            capture_root = jobfile.parent.resolve()
            if (capture_root.name.startswith('publication-') and
                    (capture_root.parent / 'jobs.json').is_file()):
                capture_root = capture_root.parent
            if donors and bind(job, donors, capture_root):
                with publication_rasters([job]) as job_counts:
                    resolved = assemble(job)
                for key, value in job_counts.items():
                    counts[key] = counts.get(key, 0) + value
            else:
                resolved = assemble(job)
            succeeded += 1
            details.append({'dest': resolved, 'success': True, 'notices': job.get('_notices', []),
                            'partial':bool(job.get('_partial')),
                            'publication':job.get('_publication',[]),
                            'sequence_report':job.get('_sequence_report'),
                            'performance': job.get('_performance', {})})
            worker_event(jobfile.parent, 'worker.job.succeeded',
                         details={'format': job.get('format'), 'destination': resolved,
                                  'elapsed_seconds': round(time.perf_counter()-job_started, 6),
                                  'performance': job.get('_performance', {}), 'memory': snapshot(),
                                  'sequence_report': job.get('_sequence_report')})
        except Exception as exc:
            import errno
            from ..runtime.publication_errors import CaptureInputError, PublicationSafetyError
            failed += 1
            unsafe = (isinstance(exc, (CaptureInputError, PublicationSafetyError, MemoryError, TimeoutError))
                      or getattr(exc, 'errno', None) in (errno.ENOSPC, errno.ENOMEM, errno.EIO)
                      or type(exc).__name__ == 'UnidentifiedImageError')
            details.append({'dest': job.get('dest'), 'success': False, 'error': str(exc),
                            'failure_scope': 'unsafe' if unsafe else 'destination', 'notices': job.get('_notices', []),
                            'publication':job.get('_publication',[]),
                            'sequence_report':job.get('_sequence_report'),
                            'performance': job.get('_performance', {})})
            traceback.print_exc()
            worker_event(jobfile.parent, 'worker.job.failed',
                         details={'format': job.get('format'), 'destination': job.get('dest'),
                                  'elapsed_seconds': round(time.perf_counter()-job_started, 6), 'memory': snapshot()},
                         exception=traceback.format_exc())
    result = {'succeeded': succeeded, 'failed': failed, 'details': details,
              'render_performance': data.get('render_performance', {}), 'raster_conversions': counts}
    from ..runtime.ownership import remove_completed_snapshots
    removed = remove_completed_snapshots(jobfile.parent) if result_path is None and not failed else 0
    if removed:
        print('Removed completed temporary scene snapshots:', removed, flush=True)
    from .compact_cache import atomic
    report_path=Path(result_path) if result_path is not None else jobfile.parent/'result.json'
    atomic(report_path,json.dumps(result,indent=2).encode())
    print('RETAINED JOB:', jobfile.parent, flush=True)
    partial_count=sum(bool(detail.get('partial')) for detail in details)
    message=(f'ERROR: {failed} export(s) failed.' if failed else
             f'PARTIAL: {partial_count} export(s) contain omitted artwork; inspect publication diagnostics.' if partial_count else
             'SUCCESS: All export jobs completed.')
    worker_event(jobfile.parent, 'worker.completed',
                 details={'succeeded': succeeded, 'failed': failed, 'return_code': 0 if not failed else 1,
                          'result': str(report_path), 'memory': snapshot()})
    print(message,flush=True)
    return 0 if not failed else 1


if __name__ == '__main__':
    try:
        index = sys.argv.index('--')
        sys.exit(run(Path(sys.argv[index + 1])))
    except Exception:
        traceback.print_exc()
        sys.exit(1)
