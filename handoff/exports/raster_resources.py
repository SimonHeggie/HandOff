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


def publication_settings(scene, jobs):
    """Only defer conversions whose complete colour and pixel domain we can reproduce."""
    view, render = scene.view_settings, scene.render
    if (scene.animation_data or view.use_curve_mapping or render.use_multiview or
            render.use_border or view.is_hdr or
            render.image_settings.linear_colorspace_settings.name != 'Linear Rec.709' or any(job['cache_kind'] not in {'PNG8', 'PNG16'} for job in jobs)):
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


def _encode(source, settings, outputs):
    """Feed one linear EXR to every requested depth/colour sink, then free it."""
    import bpy
    from ..performance.layer_jobs import _INTERNAL_RENDER_SCENES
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
        if list(image.size) != [settings['width'], settings['height']]:
            raise ValueError(f'Unexpected publication EXR dimensions: {source}')
        input_node = tree.nodes.new('CompositorNodeImage')
        input_node.image = image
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
                tree.links.new(input_node.outputs['Image'], sink.inputs[0])
                variants[variant] = Path(staging) / (stem + '.png')
            if bpy.ops.render.render(scene=scene.name) != {'FINISHED'}:
                raise RuntimeError(f'Could not convert publication resource {source}')
            for variant, path in variants.items():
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
                key = resource['path'], resource['sha256'], json.dumps(row['publication_color'], sort_keys=True)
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
    return Path(job['dir']) / f"{entry['slug']}{entry['cache_frame']:04d}.png"


def record_derivative(path, source_digest, color, variant):
    """Track the exact delivered cache, including a verified native GP repair."""
    receipt = path.with_suffix('.png.json')
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as stream:
        json.dump(dict(source=source_digest, variant=variant, color=color, png=resource_digest(path)), stream)
    Path(stream.name).replace(receipt)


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
    missing = {}
    for path, variant in outputs.items():
        receipt = path.with_suffix('.png.json')
        if receipt.is_file() and path.is_file():
            try:
                saved = json.loads(receipt.read_text())
            except (ValueError, OSError):
                saved = {}
            if (isinstance(saved, dict) and saved.get('source') == resource['sha256'] and saved.get('color') == job['publication_color']
                    and saved.get('variant') == list(variant) and saved.get('png') == resource_digest(path)):
                continue
        missing[path] = variant
    if missing:
        _encode(source, job['publication_color'], missing)
        counts['decoded_exrs'] += 1
        counts['png_encodes'] += len(set(missing.values()))
        for path, variant in missing.items():
            record_derivative(path, resource['sha256'], job['publication_color'], variant)
    for path in outputs:
        pending.pop(path, None)
    return target
