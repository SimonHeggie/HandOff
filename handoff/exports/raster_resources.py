"""Publication of scheduled linear RGBA resources through Blender's File Output."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from ..images.colour_context import view_parameters
from ..runtime.cache import resource_digest, verify_resource
from ..runtime.performance import timed


def publication_settings(scene, jobs, *, source_space=None):
    """Only defer conversions whose complete colour and pixel domain we can reproduce."""
    view, render = scene.view_settings, scene.render
    if (scene.animation_data or view.use_curve_mapping or render.use_multiview or
            render.use_border or view.is_hdr or
            (source_space or render.image_settings.linear_colorspace_settings.name) != 'Linear Rec.709' or any(job['cache_kind'] not in {'PNG8', 'PNG16'} for job in jobs)):
        return None
    return dict(display=scene.display_settings.display_device, emulation=scene.display_settings.emulation,
                precision=render.compositor_precision, device=render.compositor_device,
                view=view_parameters(view),
                width=render.resolution_x * render.resolution_percentage // 100,
                height=render.resolution_y * render.resolution_percentage // 100,
                dither=render.dither_intensity, aspect=[render.pixel_aspect_x, render.pixel_aspect_y])


def authored_exr_stems(tree, jobs, temporary_names):
    """Resolve only native, single-part, lossless scene-linear RGBA32 outputs."""
    import bpy
    stems = {}
    for job in jobs:
        node = tree.nodes[job['node_name']]
        for entry in job['manifest']:
            if entry['_scheduler_layer']:
                continue  # Already owned by the flat pass cache.
            name = entry['name']
            item = node.file_output_items.get(name)
            fmt = node.format
            directory = bpy.path.abspath(node.directory, library=tree.library)
            if (not item or node.mute or tree.animation_data or item.override_node_format or
                    node.inputs[name].type != 'RGBA' or fmt.file_format != 'OPEN_EXR' or
                    fmt.color_mode != 'RGBA' or fmt.color_depth != '32' or
                    fmt.color_management != 'FOLLOW_SCENE' or
                    fmt.linear_colorspace_settings.name != 'Linear Rec.709' or
                    fmt.exr_codec not in {'NONE', 'ZIP', 'ZIPS', 'PIZ', 'RLE'} or
                    not Path(directory).is_absolute() or any(c in directory for c in '#{}<>') or
                    not re.fullmatch(r'[\w. -]*', node.file_name) or
                    not re.fullmatch(r'[\w. -]+', name)):
                return None
            stems[node.name, name] = Path(directory) / (node.file_name + name)
    if stems:
        # Another File Output can expand arbitrary path templates onto the
        # same name. Use native cache sinks when ownership is ambiguous.
        outputs = [node for node in tree.nodes if node.bl_idname == 'CompositorNodeOutputFile'
                   and not node.mute and node.name not in temporary_names]
        if len(outputs) != 1 or not _unique_output_paths(outputs[0]):
            return None
    # Ambiguous authored destinations cannot identify canonical images.
    if len(set(stems.values())) != len(stems):
        return None
    return stems


def _unique_output_paths(node):
    return all(re.fullmatch(r'[\w. -]+', item.name) and not item.override_node_format
               for item in node.file_output_items)


def retain_exr(source, target):
    """Pin a private snapshot. Later overwrites of an authored file must be harmless."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open('rb') as src, target.open('xb') as dst:
        try:
            import fcntl
            fcntl.ioctl(dst.fileno(), 0x40049409, src.fileno())  # Linux FICLONE
        except (ImportError, OSError):
            shutil.copyfileobj(src, dst, 1 << 20)
    return dict(path=str(target), sha256=resource_digest(target))


@timed("convert_display_artwork")
def _encode(source, settings, outputs, *, association=None, additive=False):
    """Feed one linear EXR to every requested depth/colour sink, then free it."""
    import bpy
    from ..runtime.internal_render import _INTERNAL_RENDER_SCENES
    scene = bpy.data.scenes.new('HandOff raster publication')
    tree = image = None
    _INTERNAL_RENDER_SCENES.add(scene.as_pointer())
    try:
        scene.render.engine = 'CYCLES'
        scene.render.resolution_x, scene.render.resolution_y = settings['width'], settings['height']
        scene.render.resolution_percentage = 100
        scene.render.pixel_aspect_x, scene.render.pixel_aspect_y = settings['aspect']
        scene.render.dither_intensity = settings['dither']
        scene.render.compositor_precision = settings['precision']
        scene.render.compositor_device = settings['device']
        scene.display_settings.display_device = settings['display']
        scene.display_settings.emulation = settings['emulation']
        for key, value in settings['view'].items():
            setattr(scene.view_settings, key, value)
        tree = bpy.data.node_groups.new('HandOff raster conversion', 'CompositorNodeTree')
        scene.compositing_node_group = tree
        image = bpy.data.images.load(str(source), check_existing=False)
        image.colorspace_settings.name = 'Linear Rec.709'
        if association:
            image.alpha_mode = 'STRAIGHT' if association == 'straight' else 'PREMUL'
        if list(image.size) != [settings['width'], settings['height']]:
            raise ValueError(f'Unexpected publication EXR dimensions: {source}')
        input_node = tree.nodes.new('CompositorNodeImage')
        input_node.image = image
        source_socket = input_node.outputs['Image']
        if additive:
            # Add-mode layer: light over black where lit, then alpha from brightness.
            from ..runtime.additive_light import light_nodes
            source_socket, _ = light_nodes(tree, source_socket)
        with tempfile.TemporaryDirectory(dir=next(iter(outputs)).parent) as staging:
            variants = {}
            for variant in dict.fromkeys(outputs.values()):
                depth, save_as_render = variant
                stem = f'depth{depth}_{int(save_as_render)}'
                sink = tree.nodes.new('CompositorNodeOutputFile')
                sink.directory = staging
                sink.file_name = ''
                sink.format.media_type = 'IMAGE'
                sink.format.file_format = 'PNG'
                sink.format.color_mode = 'RGBA'
                sink.format.color_depth = str(depth)
                sink.file_output_items.clear()
                item = sink.file_output_items.new('RGBA', stem)
                item.save_as_render = save_as_render
                tree.links.new(source_socket, sink.inputs[0])
                variants[variant] = Path(staging) / (stem + '.png')
            if bpy.ops.render.render(scene=scene.name) != {'FINISHED'}:
                raise RuntimeError(f'Could not convert publication resource {source}')
            for variant, path in variants.items():
                if additive:
                    from ..runtime.additive_light import alpha_from_brightness, _read, _encode as _encode_png
                    samples, sample_depth = _read(path)
                    converted, _ = alpha_from_brightness(samples, sample_depth)
                    path.write_bytes(_encode_png(converted, sample_depth, path))
                targets = [target for target in outputs if outputs[target] == variant]
                for target in targets[:-1]:
                    shutil.copyfile(path, target)
                os.replace(path, targets[-1])
    finally:
        _INTERNAL_RENDER_SCENES.discard(scene.as_pointer())
        bpy.data.scenes.remove(scene)
        if tree is not None:
            bpy.data.node_groups.remove(tree)
        if image is not None:
            bpy.data.images.remove(image)


_pending = ContextVar('handoff_publication_rasters', default=None)


@contextmanager
def publication_rasters(jobs):
    """Index requested exposures, sharing conversions across format consumers."""
    groups = {}
    targets = {}
    for job in jobs:
        for row in [job, *job.get('oca_frames', ())]:
            for entry in row.get('manifest', ()):
                resource = entry.get('publication_exr')
                if not resource:
                    continue
                if entry.get('light_blend') == 'add':
                    resource['additive_light'] = True
                key = (resource['path'], resource['sha256'], resource.get('alpha_association'),
                       json.dumps(row['publication_color'], sort_keys=True), bool(resource.get('additive_light')))
                target = _target(row, entry)
                outputs = groups.setdefault(key, {})
                outputs[target] = (int(row['cache_kind'][3:]), row['publication_save_as_render'])
                targets[target] = outputs
    counts = dict(decoded_exrs=0, png_encodes=0)
    token = _pending.set((targets, counts))
    try:
        yield counts
    finally:
        _pending.reset(token)


def _target(job, entry):
    if entry.get('publication_exr', {}).get('target'):
        return Path(entry['publication_exr']['target'])
    return Path(job['dir']) / f"{entry['slug']}{entry['cache_frame']:04d}.png"


def record_derivative(path, source_digest, color, variant):
    """Track the exact delivered cache, including a verified native GP repair."""
    receipt = path.with_suffix('.png.json')
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as stream:
        json.dump(dict(source=source_digest, variant=variant, color=color, png=resource_digest(path)), stream)
    Path(stream.name).replace(receipt)


def receipt_context(job, resource):
    """The colour context a derivative receipt records, shared by encoding and GP recovery."""
    settings = job['publication_color']
    association = resource.get('alpha_association')
    context = dict(settings, alpha_association=association) if association else settings
    if resource.get('additive_light'):
        context = dict(context, additive_light='alpha-from-brightness-v1')
    return context


def raster_input(job, entry):
    """Materialise on first use, and validate retained derivatives on retry."""
    resource = entry['publication_exr']
    target = _target(job, entry)
    active = _pending.get()
    if active is None:
        with publication_rasters([job]):
            return raster_input(job, entry)
    pending, counts = active
    outputs = pending.get(target)
    if outputs is None:
        return target
    source = Path(resource['path'])
    verify_resource(source, resource['sha256'])
    settings = job['publication_color']
    association = resource.get('alpha_association')
    additive = bool(resource.get('additive_light'))
    context = receipt_context(job, resource)
    missing = {}
    for path, variant in outputs.items():
        receipt = path.with_suffix('.png.json')
        if receipt.is_file() and path.is_file():
            try:
                saved = json.loads(receipt.read_text())
            except (ValueError, OSError):
                saved = {}
            if (isinstance(saved, dict) and saved.get('source') == resource['sha256'] and saved.get('color') == context
                    and saved.get('variant') == list(variant) and saved.get('png') == resource_digest(path)):
                continue
        missing[path] = variant
    if missing:
        if association or additive:
            _encode(source, settings, missing, association=association, additive=additive)
        else:
            _encode(source, settings, missing)
        counts['decoded_exrs'] += 1
        counts['png_encodes'] += len(set(missing.values()))
        for path, variant in missing.items():
            record_derivative(path, resource['sha256'], context, variant)
    for path in outputs:
        pending.pop(path, None)
    return target


def display_derivatives(job, directory, kind):
    """Bind linear captures to controlled File Output derivatives for this publication."""
    from .pipeline import find_inputs
    colour = job.get('publication_color')
    if not colour:
        raise ValueError('This EXR capture has no reproducible source display settings for PNG conversion')
    memo = {}
    def convert(row):
        entries = []
        frame = int(row.get('cache_frame', row['frame']))
        for entry, path in find_inputs(dict(row, cache_frame=frame)):
            if path not in memo:
                memo[path] = resource_digest(path)
            entries.append(dict(entry, cache_frame=int(entry.get('cache_frame', frame)),
                                publication_exr=dict(path=str(path), sha256=memo[path],
                                                     alpha_association=entry.get('exr_alpha_association'),
                                                     **({'additive_light': True}
                                                        if entry.get('light_blend') == 'add' else {}))))
        return dict(row, cache_kind=kind, dir=str(directory), extension='.png', manifest=entries,
                    publication_color=colour, publication_save_as_render=bool(job.get('save_as_render', True)))
    frames = [convert(row) for row in job.get('oca_frames', ())]
    if frames:
        return dict(job, **{key:frames[-1][key] for key in ('dir','manifest','cache_kind','extension',
                         'publication_color','publication_save_as_render')}, oca_frames=frames)
    return convert(job)
