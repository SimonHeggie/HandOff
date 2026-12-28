"""Isolated Blender-native consumers for :mod:`handoff.animation.model`.

The VSE backend is the initial production-independent representation. The
image-plane backend is deliberately a restricted reconstruction prototype and
rejects unsupported blend modes rather than silently changing their meaning.
Call these functions in a disposable Blender authoring process.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
from dataclasses import replace
import hashlib
import json
import os
import re
import shutil
import uuid

from .model import AnimationDocument
from .canvas_layout import canvas_camera, artwork_location, artwork_vertices
from .native_presentation import default_png_depth, group_tag, layer_tag, decorate_strip
from .native_routes import plan_native_routes


NATIVE_TYPES = ('GREASEPENCIL', 'FONT')   # objects a BLEND output brings in as themselves


def _media_component(value):
    """Filesystem-safe artist label; retain readable Unicode and spacing."""
    value = str(value or '').strip()
    value = re.sub(r'[\\/\x00-\x1f<>:"|?*]+', '_', value).strip(' .')
    return value if value and value not in {'.', '..'} else 'Artwork'


def _layer_media_folder(root, document, layer):
    from .native_presentation import group_path
    from ..core.layers import strip_tags
    path = layer.metadata.get('media_groups', group_path(document, layer))
    return Path(root).joinpath(*(_media_component(strip_tags(part)) for part in path))



def _bpy():
    try:
        import bpy
    except ImportError as exc:
        raise RuntimeError("Blender authoring requires Blender's Python runtime") from exc
    return bpy


def _resource_path(resource, base_directory):
    path = Path(resource.uri).expanduser()
    if not path.is_absolute():
        if base_directory is None:
            raise ValueError(f"Relative resource URI has no base directory: {resource.uri}")
        path = Path(base_directory) / path
    path = path.resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Missing animation resource {resource.id}: {path}")
    return path


def _sha256(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.digest()


def stage_portable_resources(document: AnimationDocument, blend_path, *, base_directory=None,
                             exclude_layer_ids=(), use_folders=True, number_single=False):
    """Copy/deduplicate referenced artwork into a readable portable hierarchy.

    Physical names are artist-facing labels and numbered drawings. Resource
    hashes and IDs remain internal. A byte-identical file is stored once even
    when several tracks refer to it. ``use_folders`` changes only the physical
    media hierarchy, not the document's Collection/group semantics. Existing
    capture files remain untouched.
    """
    blend = Path(blend_path).expanduser().resolve()
    media = blend.with_name(_media_component(document.provenance.get('media_root', 'Textures')))
    media.mkdir(parents=True, exist_ok=True)
    layers = {layer.id: layer for layer in document.layers}
    tracks = {track.layer_id: track for track in document.tracks}
    excluded = set(exclude_layer_ids)
    excluded.update(layer.id for layer in document.layers
                    if layer.metadata.get('reference'))
    referenced = {exposure.resource_id for track in document.tracks
                  if track.layer_id not in excluded
                  for exposure in track.exposures if exposure.resource_id is not None}
    resource_owner = {}
    resource_number = {}
    layer_counts = {}
    allocated = set()
    prefixes = {}
    for layer in sorted(document.layers, key=lambda row: row.order):
        if layer.id in excluded:
            continue
        index = 0
        track = tracks.get(layer.id)
        if track is None:
            continue
        for exposure in sorted(track.exposures, key=lambda row: (row.start, row.end)):
            resource_id = exposure.resource_id
            if resource_id is None or resource_id in resource_number:
                continue
            index += 1
            resource_number[resource_id] = index
            resource_owner[resource_id] = layer
        layer_counts[layer.id] = index
        folder = _layer_media_folder(media, document, layer) if use_folders else media
        base = _media_component(layer.name)
        from ..core.media_names import collision_label, layer_folder
        if use_folders:
            folder = media.joinpath(*layer_folder(folder.relative_to(media).parts, base, index))
        prefix = base
        suffix = 2
        while (folder, prefix.casefold()) in allocated:
            prefix = collision_label(base, suffix)
            suffix += 1
        allocated.add((folder, prefix.casefold()))
        prefixes[layer.id] = folder, prefix
    updated = []
    # A native sequence has one source directory. Deduplicate only within
    # that directory for animated tracks; single-resource tracks can safely
    # reference an identical file in another folder.
    staged_by_identity = {}
    for resource in document.resources:
        if resource.id not in referenced:
            continue
        source = _resource_path(resource, base_directory)
        suffix = source.suffix.lower()
        owner = resource_owner.get(resource.id)
        if owner is None:
            raise ValueError(f'No artist-facing track owns resource {resource.id}')
        folder, prefix = prefixes[owner.id]
        from ..core.media_names import BLEND_DIGITS, drawing_stem
        filename = drawing_stem(prefix, resource_number[resource.id], layer_counts[owner.id],
                                digits=BLEND_DIGITS, number_single=number_single) + suffix
        target = folder / filename
        source_hash = _sha256(source)
        key = (source_hash, suffix, resource.precision,
               json.dumps(resource.colour, sort_keys=True), resource.width, resource.height)
        existing = staged_by_identity.get(key, [])
        shared = next((p for p in existing if p.parent == folder or layer_counts[owner.id] == 1), None)
        if shared is not None:
            updated.append(replace(resource, uri=str(shared.relative_to(blend.parent))))
            continue
        if target.exists():
            if _sha256(target) != source_hash:
                raise ValueError(f'Portable media collision: {target}')
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = media / ('.' + filename + '.' + uuid.uuid4().hex + '.tmp')
            try:
                shutil.copyfile(source, temporary)
                if _sha256(temporary) != source_hash:
                    raise OSError(f'Portable media copy verification failed: {source}')
                os.replace(temporary, target)
            finally:
                temporary.unlink(missing_ok=True)
        staged_by_identity.setdefault(key, []).append(target)
        updated.append(replace(resource, uri=str(target.relative_to(blend.parent))))
    normalized_tracks = tuple(
        replace(track, exposures=tuple(replace(exposure, resource_id=None)
                                      for exposure in track.exposures))
        if track.layer_id in excluded else track
        for track in document.tracks)
    return replace(document, tracks=normalized_tracks, resources=tuple(updated))


def _frame_settings(scene, document):
    scene.render.resolution_x = document.width
    scene.render.resolution_y = document.height
    scene.render.resolution_percentage = 100
    if document.blender_fps is not None:
        scene.render.fps = int(document.blender_fps)
        scene.render.fps_base = float(document.blender_fps_base)
    else:
        scene.render.fps = document.fps.numerator
        scene.render.fps_base = float(document.fps.denominator)
    if hasattr(scene, "frame_step"):
        scene.frame_step = document.frame_step
    # Blender scene frame_start is nonnegative in this API. Keep original
    # source/local numbering in the model and shift its playback time axis.
    offset = max(0, -document.playback_range.start)
    scene["handoff_frame_offset"] = offset
    scene["handoff_original_start"] = document.playback_range.start
    scene.frame_start = document.playback_range.start + offset
    scene.frame_end = max(scene.frame_start, document.playback_range.end - 1 + offset)
    scene["handoff_animation_schema"] = "handoff.animation/1"
    scene["handoff_animation_document"] = document.to_json(indent=0)


def create_vse_scene(document: AnimationDocument, *, scene=None,
                     base_directory=None, track_ids=None, channel_map=None, scene_inputs=None):
    """Create conventional native VSE strips organized by authored groups.

    Non-normal layer and group modes are assigned to Blender's native strip
    ``blend_type`` properties. Empty exposure intervals are left as genuine
    timeline gaps. Collection groups become Meta Strips; ungrouped single
    artwork remains an ordinary Image or Scene Strip.
    """
    bpy = _bpy()
    from collections import defaultdict
    from .native_vse_blends import blender_vse_blend
    scene_inputs = scene_inputs or {}
    if channel_map is not None:
        raise ValueError('Native hierarchy authoring assigns channels from authored stack order')
    scene = scene or bpy.context.scene
    _frame_settings(scene, document)
    scene.render.use_sequencer = True
    editor = scene.sequence_editor or scene.sequence_editor_create()
    if len(editor.strips) and track_ids is None:
        raise ValueError("Target scene already contains VSE strips")
    resource_by_id = {resource.id: resource for resource in document.resources}
    layers = {layer.id: layer for layer in document.layers}
    tracks = {track.layer_id: track for track in document.tracks}
    if len(tracks) != len(document.tracks):
        raise ValueError('Native VSE authoring needs one logical track per layer')
    groups = {group.id: group for group in document.groups}
    children = defaultdict(list)
    used_native_names = set()
    for group in document.groups:
        children[group.parent_id].append(group)
    for layer in document.layers:
        children[layer.group_id].append(layer)

    offset = int(scene.get('handoff_frame_offset', 0))
    start = document.playback_range.start + offset
    document_end = document.playback_range.end + offset

    def native_name(base, detail=None):
        candidate = str(base).strip() or 'Artwork'
        if detail:
            candidate = f'{candidate} ({detail})'
        if candidate.casefold() in used_native_names:
            stem = candidate
            suffix = detail or 'Artwork'
            candidate = f'{base} ({suffix})'
            index = 2
            while candidate.casefold() in used_native_names:
                candidate = f'{base} ({suffix} {index})'
                index += 1
        used_native_names.add(candidate.casefold())
        return candidate

    # Blender Meta Strips isolate their contents. A native non-normal child
    # inside a normal/pass-through collection would then blend against the
    # Meta's transparent canvas rather than the lower document artwork. Expand
    # only those normal ancestor groups so native strip blending sees the real
    # backdrop. Non-normal group modes remain isolated Meta Strips.
    expanded_groups = set()
    for layer in document.layers:
        if layer.blend_mode.lower() in ('normal', 'alpha_over'):
            continue
        parent_id = layer.group_id
        while parent_id is not None:
            group = groups[parent_id]
            if group.blend_mode.lower() not in ('normal', 'alpha_over'):
                break
            if group.opacity != 1.0 or not group.visible:
                raise ValueError(f'Cannot expand pass-through group with authored state: {group.name}')
            expanded_groups.add(parent_id)
            parent_id = group.parent_id

    def direct_items(parent_id):
        result = []
        for item in children.get(parent_id, ()):
            directives = set(item.metadata.get('directives', ())) if item.id in groups else set()
            merge_as_pixels = ('merge' in directives and
                               item.blend_mode.lower() in ('normal', 'alpha_over'))
            if item.id in expanded_groups or merge_as_pixels:
                result.extend(direct_items(item.id))
            else:
                result.append(item)
        return result

    def item_order(item):
        if item.id not in groups:
            return item.order
        descendants = [item_order(child) for child in children.get(item.id, ())]
        return min(descendants, default=item.order)

    def extent(item):
        if item.id not in groups:
            track = tracks.get(item.id)
            if track_ids is not None and track and track.id not in track_ids:
                return None
            if track is None or item.metadata.get('reference'):
                return None
            if track.id in scene_inputs:
                return start, document_end
            intervals = [(max(start, e.start + offset), min(document_end, e.end + offset))
                         for e in track.exposures if e.resource_id is not None or item.metadata.get('text_strip_fit')]
            intervals = [(a, b) for a, b in intervals if b > a]
            return (min(a for a, _ in intervals), max(b for _, b in intervals)) if intervals else None
        intervals = [extent(child) for child in children.get(item.id, ())]
        intervals = [row for row in intervals if row is not None]
        return (min(a for a, _ in intervals), max(b for _, b in intervals)) if intervals else None

    def create_layer(layer, owner, channel):
        if layer.metadata.get('reference'):
            return []
        track = tracks.get(layer.id)
        if track is None or (track_ids is not None and track.id not in track_ids):
            return []
        created = []
        source = scene_inputs.get(track.id) if scene_inputs else None
        if source is None and layer.metadata.get('text_strip_fit'):
            # One plain Text object: a Text strip, fitted to the rendered picture (text_strips.py).
            from .text_strips import apply as apply_text
            first = max(start, min(e.start for e in track.exposures) + offset)
            last = min(document_end, max(e.end for e in track.exposures) + offset)
            strip = owner.new_effect(name=native_name(layer.name), type='TEXT', channel=channel,
                                     frame_start=first, length=last - first)
            apply_text(bpy, strip, layer.metadata['text_strip_fit'])
            strip.blend_type = blender_vse_blend(layer.blend_mode)
            strip.blend_alpha = float(layer.opacity)
            strip.mute = not layer.visible
            decorate_strip(strip, document, layer, track=track)
            return [strip]
        if source is not None:
            input_scene, *input_mode = source if isinstance(source, tuple) else (source,)
            strip = owner.new_scene(name=native_name(layer.name), scene=input_scene, channel=channel,
                                    frame_start=start)
            if input_mode and hasattr(strip, 'scene_input'):
                strip.scene_input = input_mode[0]
            if len(input_mode) > 1:
                strip.view_layer = input_mode[1]
                if strip.view_layer != input_mode[1]:
                    raise RuntimeError(f'Cannot select the artwork View Layer for {layer.name}')
            strip.frame_final_duration = document_end - start
            strip.blend_type = blender_vse_blend(
                layer.blend_mode, native_gp=bool(layer.metadata.get("native_gp_candidate")))
            strip.blend_alpha = float(layer.opacity)
            strip.mute = not layer.visible
            decorate_strip(strip, document, layer, track=track)
            return [strip]

        # Use one native Image Strip for each continuous, compatible run. Blender
        # advances one ImageStrip element per timeline frame, so held drawings
        # are represented by repeating the same filename in the element list.
        # This keeps changing drawings and held opacity/placement on one editable
        # strip instead of creating a strip at every exposure boundary. True
        # empty intervals, representation changes and directory changes remain
        # separate runs because an Image Strip has one directory and no empty
        # sequence element.
        ordered_exposures = sorted(track.exposures, key=lambda row: (row.start, row.end))
        runs = []
        for exposure in ordered_exposures:
            compatible = False
            if runs and runs[-1][-1].end == exposure.start and exposure.resource_id is not None:
                previous = runs[-1][-1]
                if previous.resource_id is not None:
                    previous_resource = resource_by_id[previous.resource_id]
                    current_resource = resource_by_id[exposure.resource_id]
                    if previous_resource.kind != 'raster' or current_resource.kind != 'raster':
                        raise ValueError(f'Native VSE image strips require raster resources: {layer.name}')
                    previous_path = _resource_path(previous_resource, base_directory)
                    current_path = _resource_path(current_resource, base_directory)
                    compatible = (
                        previous_path.parent == current_path.parent and
                        previous_resource.precision == current_resource.precision and
                        json.dumps(previous_resource.colour, sort_keys=True, default=str) ==
                        json.dumps(current_resource.colour, sort_keys=True, default=str)
                    )
            if compatible:
                runs[-1].append(exposure)
            else:
                runs.append([exposure])
        for exposure_index, run in enumerate(runs, 1):
            exposure = run[0]
            if exposure.resource_id is None:
                continue  # true timeline gap: no placeholder image or strip
            for row in run:
                if any(float(value) != round(float(value)) for value in row.position):
                    raise ValueError(f'Native VSE requires integer-pixel placement: {layer.name}')
            clip_start = max(start, run[0].start + offset)
            clip_end = min(document_end, run[-1].end + offset)
            if clip_end <= clip_start:
                continue
            sequence = []
            for row in run:
                row_start = max(clip_start, row.start + offset)
                row_end = min(clip_end, row.end + offset)
                row_resource = resource_by_id[row.resource_id]
                row_path = _resource_path(row_resource, base_directory)
                sequence.extend((row, row_resource, row_path) for _frame in range(row_start, row_end))
            if len(sequence) != clip_end - clip_start:
                raise ValueError(f'VSE image sequence has an exposure gap: {layer.name}')
            path = sequence[0][2]
            detail = 'Sequence' if len(run) > 1 else 'Image'
            if len(runs) > 1:
                detail = f'{detail} {exposure_index:02d}'
            label = native_name(layer.name, detail if len(runs) > 1 or
                                layer.name.casefold() in used_native_names else None)
            strip = owner.new_image(name=label, filepath=str(path), channel=channel,
                                    frame_start=clip_start)
            # Image strips resolve all sequence elements relative to one common
            # directory. The compatibility check above guarantees that each
            # resource in this run is in that directory.
            if base_directory is not None:
                strip.directory = '//' + os.path.relpath(path.parent, Path(base_directory)).replace(os.sep, '/') + '/'
            else:
                strip.directory = str(path.parent)
            for _row, _resource, frame_path in sequence[1:]:
                if frame_path.parent != path.parent:
                    raise ValueError(f'VSE sequence resources do not share a directory: {layer.name}')
                strip.elements.append(frame_path.name)
            strip.frame_final_duration = clip_end - clip_start
            strip.transform.filter = 'NEAREST'
            # Add-mode light baked to images carries alpha from brightness: a native Add
            # strip adds it (no Alpha Over coverage fallback, artist decision 2026-12-11).
            strip.blend_type = blender_vse_blend(
                layer.blend_mode, native_gp=bool(layer.metadata.get('native_gp_candidate'))
                and layer.metadata.get('light_blend') != 'add')
            strip.blend_alpha = (float(layer.opacity) * float(sequence[0][0].opacity)
                                 if sequence[0][0].visible else 0.0)
            strip.mute = not layer.visible
            alpha_mode = str(sequence[0][1].colour.get('alpha_association', 'straight')).lower()
            strip.alpha_mode = 'PREMUL' if alpha_mode in {'premultiplied', 'premul', 'associated'} else 'STRAIGHT'
            def strip_offset(row, row_resource):
                x = float(row.position[0]) + row_resource.width / 2.0 - document.width / 2.0
                y = document.height / 2.0 - float(row.position[1]) - row_resource.height / 2.0
                # Nearest resolves exact half-pixel ties toward the
                # negative side. Bias ties for registered odd crop sizes.
                if abs(x * 2 - round(x * 2)) < 1e-8 and int(round(x * 2)) % 2:
                    x += 1e-4
                if abs(y * 2 - round(y * 2)) < 1e-8 and int(round(y * 2)) % 2:
                    y += 1e-4
                return x, y
            row_values = []
            seen_rows = set()
            for row, row_resource, _row_path in sequence:
                if row.start in seen_rows:
                    continue
                seen_rows.add(row.start)
                row_values.append((max(clip_start, row.start + offset), row, row_resource))
            row_values.sort(key=lambda value: value[0])
            placement_values = [(frame, *strip_offset(row, row_resource))
                                for frame, row, row_resource in row_values]
            strip.transform.offset_x, strip.transform.offset_y = placement_values[0][1:]
            for property_name, column in (('offset_x', 1), ('offset_y', 2)):
                values = [entry[column] for entry in placement_values]
                if len(set(values)) <= 1:
                    continue
                previous = None
                for frame, value in ((entry[0], entry[column]) for entry in placement_values):
                    if previous is None or value != previous:
                        setattr(strip.transform, property_name, value)
                        if not strip.transform.keyframe_insert(data_path=property_name, frame=frame):
                            raise RuntimeError(f'Could not keyframe VSE placement for {layer.name}')
                    previous = value
                _set_constant_strip_curve(scene, strip, f'transform.{property_name}')
            alpha_by_frame = [(frame, float(layer.opacity) * float(row.opacity) if row.visible else 0.0)
                              for frame, row, _row_resource in row_values]
            if len({value for _frame, value in alpha_by_frame}) > 1:
                previous = None
                for key_frame, alpha in alpha_by_frame:
                    if previous is not None and alpha == previous:
                        continue
                    strip.blend_alpha = alpha
                    if not strip.keyframe_insert(data_path='blend_alpha', frame=key_frame):
                        raise RuntimeError(f'Could not keyframe VSE opacity for {layer.name}')
                    previous = alpha
                _set_constant_strip_curve(scene, strip, 'blend_alpha')
                # Restore the value at the first frame for deterministic saved
                # state; frame evaluation will apply the native scene F-curve.
                strip.blend_alpha = alpha_by_frame[0][1]
            decorate_strip(strip, document, layer, track=track)
            created.append(strip)
        return created

    def create_children(parent_id, owner):
        items = [item for item in direct_items(parent_id) if extent(item) is not None]
        items.sort(key=lambda item: (item_order(item), item.order))
        if len(items) > 127:
            raise ValueError('Native VSE hierarchy exceeds Blender channel limit in one group')
        created = []
        for index, item in enumerate(items):
            channel = len(items) - index
            if item.id not in groups:
                created.extend(create_layer(item, owner.strips, channel))
                continue
            bounds = extent(item)
            meta = owner.strips.new_meta(name=native_name(item.name, 'Collection'
                                                   if item.name.casefold() in used_native_names else None), channel=channel,
                                         frame_start=bounds[0])
            meta.blend_type = blender_vse_blend(item.blend_mode)
            meta.blend_alpha = float(item.opacity)
            meta.mute = not item.visible
            meta.color_tag = group_tag(document, item)
            # Preserve collection color and meaning in the native Meta name;
            # no HandOff-only IDs are required for playback.
            children_created = create_children(item.id, meta)
            if not children_created:
                owner.strips.remove(meta)
                continue
            meta.frame_final_start = bounds[0]
            # Match the occupied interval exactly. Extending an empty tail can
            # make Blender hold a Meta's last image past its authored exposure.
            meta.frame_final_duration = bounds[1] - bounds[0]
            created.append(meta)
        return created

    create_children(None, editor)
    scene['handoff_native_vse_expanded_groups'] = json.dumps([
        {'id': group.id, 'name': group.name,
         'reason': 'Native VSE strips need the document backdrop; Meta Strip isolation would change blend interaction.'}
        for group in document.groups if group.id in expanded_groups], sort_keys=True)
    scene.frame_set(document.playback_range.start + scene["handoff_frame_offset"])
    return scene


def _image_material(bpy, image, name, opacity=1.0, blend='normal', layer_opacity=None):
    """Image plane material: straight texture colour, opacity-scaled alpha and a shader blend.

    ``blend`` must be an exact Scene Contents material mode (see native_material_blends).
    EEVEE uses the Blended render method so tinted transparency composites in order.
    """
    from .native_material_blends import build_material_blend
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    if hasattr(material, 'surface_render_method'):
        material.surface_render_method = 'BLENDED'
    nodes = material.node_tree.nodes
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    output.location = (260, 170)
    texture = nodes.new("ShaderNodeTexImage")
    texture.image = image
    texture.interpolation = "Closest"
    texture.location = (-1250, 240)
    alpha_scale = nodes.new("ShaderNodeMath")
    alpha_scale.name = alpha_scale.label = "Opacity"
    alpha_scale.operation = "MULTIPLY"
    alpha_scale.location = (-900, 240)
    links = material.node_tree.links
    links.new(texture.outputs["Alpha"], alpha_scale.inputs[0])
    alpha_scale.inputs[1].default_value = float(opacity)
    if layer_opacity is None:
        build_material_blend(bpy, material, texture.outputs["Color"], alpha_scale.outputs[0], blend)
        return material
    # Isolatable (Scene Strips document): layer opacity and blend apply only in the Combined
    # View Layer; isolated per-layer View Layers leave both to the VSE strip.
    from .native_material_blends import gate_isolated_surface, isolation_factor
    factor = nodes.new("ShaderNodeMath")
    factor.operation = "MULTIPLY_ADD"     # isolated * (1 - opacity) + opacity
    factor.name = factor.label = "Layer Opacity"
    factor.location = (-900, 60)
    links.new(isolation_factor(bpy, material), factor.inputs[0])
    factor.inputs[1].default_value = 1.0 - float(layer_opacity)
    factor.inputs[2].default_value = float(layer_opacity)
    combined = nodes.new("ShaderNodeMath")
    combined.operation = "MULTIPLY"
    combined.location = (-720, 160)
    links.new(alpha_scale.outputs[0], combined.inputs[0])
    links.new(factor.outputs[0], combined.inputs[1])
    build_material_blend(bpy, material, texture.outputs["Color"], combined.outputs[0], blend)
    if blend != 'normal':
        gate_isolated_surface(bpy, material, texture.outputs["Color"], alpha_scale.outputs[0])
    return material


def configure_receiving_eevee(scene):
    """EEVEE settings for HandOff's flat, pixel-registered artwork.

    Planes use unlit Blended materials and GP draws through its own engine, so
    shadows, ray tracing, motion blur, volumes and extra samples cost time and add
    nothing. One sample keeps pixel-aligned planes exact. Settings an artist may
    want for added 3D content are left at Blender's defaults.
    """
    scene.render.engine = 'BLENDER_EEVEE'
    eevee = scene.eevee
    for name, value in (('taa_render_samples', 1), ('taa_samples', 1),
                        ('use_shadows', False), ('use_raytracing', False),
                        ('use_volumetric_shadows', False), ('use_gtao', False),
                        ('use_bloom', False), ('use_ssr', False),
                        # Viewport reprojection smears pixel-registered planes while zooming.
                        ('use_taa_reprojection', False)):
        if hasattr(eevee, name):
            try:
                setattr(eevee, name, value)
            except (AttributeError, TypeError, ValueError):
                pass
    scene.render.use_motion_blur = False
    scene.render.film_transparent = True
    scene.render.filter_size = 1.0        # Pixel-registered artwork: no extra reconstruction blur.
    if getattr(scene, 'compositing_node_group', None) is None:
        scene.render.use_compositing = False
    trim_render_passes(scene)


def trim_render_passes(scene):
    """Only the Combined pass: flat artwork needs no depth or other passes."""
    for view in scene.view_layers:
        for name in ('use_pass_z', 'use_pass_mist', 'use_pass_normal', 'use_pass_position'):
            if hasattr(view, name):
                setattr(view, name, False)


def create_image_plane_scene(document: AnimationDocument, *, scene=None,
                             base_directory=None):
    """Create an editable orthographic image-plane scene for normal blending.

    This prototype preserves collection hierarchy and artwork placements, but
    only normal blend mode is currently supported. Unsupported layers fail
    explicitly. Visibility keys represent exposure boundaries; no rigging or
    arbitrary transforms are inferred.
    """
    bpy = _bpy()
    for group in document.groups:
        if group.opacity != 1 or not group.visible:
            raise ValueError(f'Image-plane scene cannot preserve group compositing: {group.name}')
    scene = scene or bpy.context.scene
    _frame_settings(scene, document)
    if scene.objects or scene.collection.children:
        raise ValueError("Image-plane prototype requires an empty target scene")
    scene.render.engine = "CYCLES"
    scene.render.film_transparent = True
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "8"
    scene.render.dither_intensity = 0.0
    scene.view_settings.view_transform = "Standard"

    groups = {group.id: group for group in document.groups}
    collections = {}
    def ensure_group(group_id):
        if group_id in collections:
            return collections[group_id]
        group = groups[group_id]
        collection = bpy.data.collections.new(f"Group_{group.id}_{group.name}")
        collection["handoff_group_id"] = group.id
        parent = (ensure_group(group.parent_id) if group.parent_id is not None
                  else scene.collection)
        parent.children.link(collection)
        collections[group.id] = collection
        return collection
    for group in sorted(document.groups, key=lambda item: (item.order, item.id)):
        ensure_group(group.id)
    layer_collections = {}
    for layer in sorted(document.layers, key=lambda item: (item.order, item.id)):
        collection = bpy.data.collections.new(f"Layer_{layer.id}_{layer.name}")
        collection["handoff_layer_id"] = layer.id
        parent = collections.get(layer.group_id, scene.collection)
        parent.children.link(collection)
        layer_collections[layer.id] = collection

    resource_by_id = {resource.id: resource for resource in document.resources}
    images = {}
    for resource in document.resources:
        if resource.kind != "raster":
            continue
        image = bpy.data.images.load(str(_resource_path(resource, base_directory)), check_existing=True)
        image.name = f"Resource_{resource.id}"
        image["handoff_resource_id"] = resource.id
        color_space = resource.colour.get("colorspace")
        if color_space:
            try:
                image.colorspace_settings.name = str(color_space)
            except TypeError as exc:
                raise ValueError(f"Unknown Blender image color space {color_space!r}") from exc
        images[resource.id] = image

    camera_data = bpy.data.cameras.new("HandOff Canvas Camera")
    camera_data.type = "ORTHO"
    # Blender defines orthographic scale as camera width; height follows the
    # render aspect ratio. This keeps one model pixel equal to one render pixel.
    camera_data.ortho_scale = float(document.width)
    camera = bpy.data.objects.new("HandOff Canvas Camera", camera_data)
    scene.collection.objects.link(camera)
    camera.location = (document.width / 2.0, document.height / 2.0, 100.0)
    scene.camera = camera

    layers = {layer.id: layer for layer in document.layers}
    for track in document.tracks:
        layer = layers[track.layer_id]
        if layer.blend_mode.lower() not in {"normal", "alpha_over"}:
            raise ValueError(f"Image-plane prototype does not implement blend mode {layer.blend_mode!r}")
        for index, exposure in enumerate(track.exposures):
            if exposure.resource_id is None or not exposure.visible or not layer.visible:
                continue
            resource = resource_by_id[exposure.resource_id]
            if resource.kind != "raster":
                raise ValueError(f"Image-plane prototype requires raster resource: {resource.id}")
            mesh = bpy.data.meshes.new(f"Artwork_{layer.id}_{index}")
            w, h = resource.width, resource.height
            mesh.from_pydata([(-w/2, -h/2, 0), (w/2, -h/2, 0),
                              (w/2, h/2, 0), (-w/2, h/2, 0)], [], [(0, 1, 2, 3)])
            uv = mesh.uv_layers.new(name="UVMap")
            for poly in mesh.polygons:
                for loop_index, uv_coord in zip(poly.loop_indices,
                    ((0, 0), (1, 0), (1, 1), (0, 1))):
                    uv.data[loop_index].uv = uv_coord
            obj = bpy.data.objects.new(f"Exposure_{layer.id}_{exposure.start}_{exposure.end}", mesh)
            obj["handoff_layer_id"] = layer.id
            obj["handoff_resource_id"] = resource.id
            obj["handoff_interval"] = [exposure.start, exposure.end]
            layer_collections[layer.id].objects.link(obj)
            obj.location = (float(exposure.position[0]) + w/2.0,
                            document.height - float(exposure.position[1]) - h/2.0,
                            float(len(document.layers) - layer.order))
            obj.data.materials.append(_image_material(bpy, images[resource.id],
                f"Material_{layer.id}_{index}", float(layer.opacity) * float(exposure.opacity)))
            # Step visibility at both half-open boundaries.
            obj.hide_render = True
            offset = scene["handoff_frame_offset"]
            obj.keyframe_insert("hide_render", frame=exposure.start - 1 + offset)
            obj.hide_render = False
            obj.keyframe_insert("hide_render", frame=exposure.start + offset)
            obj.hide_render = False
            obj.keyframe_insert("hide_render", frame=exposure.end - 1 + offset)
            obj.hide_render = True
            obj.keyframe_insert("hide_render", frame=exposure.end + offset)
            # Blender 5.3 creates constant-interpolation F-curves for boolean
            # hide_render keys; older Action.fcurves APIs are not present in the
            # current layered Action model.
    scene.frame_set(document.playback_range.start + scene["handoff_frame_offset"])
    return scene


def save_generated_blend(path):
    """Save the currently authored disposable Blender document."""
    bpy = _bpy()
    target = Path(path).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(target))
    return target


def _constant_keys(owner):
    """Set authored drawing/visibility keys to held exposures on Blender 5.3."""
    animation = getattr(owner, 'animation_data', None)
    action = getattr(animation, 'action', None) if animation else None
    if action is None:
        return
    if hasattr(action, 'layers') and action.layers:
        curves = (curve for layer in action.layers for strip in layer.strips
                  for bag in getattr(strip, 'channelbags', ())
                  if bag.slot_handle == animation.action_slot.handle
                  for curve in bag.fcurves)
    else:
        curves = getattr(action, 'fcurves', ())
    for curve in curves:
        for point in curve.keyframe_points:
            point.interpolation = 'CONSTANT'
        curve.update()


def _set_constant_strip_curve(scene, strip, property_name):
    """Use held interpolation for discrete exposure-state changes on a strip."""
    animation = getattr(scene, 'animation_data', None)
    action = getattr(animation, 'action', None) if animation else None
    if action is None:
        raise RuntimeError('Strip opacity keyframes were not attached to the scene action')
    try:
        if property_name.startswith('transform.'):
            target_path = strip.transform.path_from_id(property_name.split('.', 1)[1])
        else:
            target_path = strip.path_from_id(property_name)
    except (AttributeError, TypeError):
        target_path = None
    if not target_path:
        target_path = f'sequence_editor.strips_all[{strip.name!r}].{property_name}'
    if hasattr(action, 'layers') and action.layers:
        slot = getattr(animation, 'action_slot', None)
        slot_handle = getattr(slot, 'handle', None)
        curves = (curve for layer in action.layers for action_strip in layer.strips
                  for bag in getattr(action_strip, 'channelbags', ())
                  if slot_handle is None or bag.slot_handle == slot_handle
                  for curve in bag.fcurves)
    else:
        curves = iter(getattr(action, 'fcurves', ()))
    matched = [curve for curve in curves if curve.data_path == target_path]
    if not matched:
        raise RuntimeError(f'No scene F-curve found for VSE strip property {target_path}')
    for curve in matched:
        for point in curve.keyframe_points:
            point.interpolation = 'CONSTANT'
        curve.update()


def _append_gp_collection(bpy, layer, parent, document):
    """Append local GP data into a scene using its verified source camera."""
    from ..core.layers import strip_tags
    from mathutils import Matrix
    snapshot = Path(layer.metadata.get('gp_snapshot', '')).expanduser().resolve()
    raw = layer.metadata.get('gp_collection_root', '')
    name = raw.split('/')[-1]
    if not snapshot.is_file() or not name:
        raise ValueError(f'Native GP transfer needs a retained collection snapshot: {layer.name}')
    contract = layer.metadata.get('gp_transfer_contract') or {}
    source_range=contract.get('source_range')
    if (contract.get('projection') != 'ORTHO' or
            contract.get('source_canvas') != [document.width, document.height] or
            not isinstance(source_range,list) or len(source_range)!=2 or
            int(source_range[0])>document.playback_range.start or
            int(source_range[1])<document.playback_range.end or
            document.frame_step != 1 or
            contract.get('pixel_aspect') != [1.0, 1.0] or
            contract.get('camera_shift') != [0.0, 0.0]):
        raise ValueError(f'Native GP transfer needs matching orthographic canvas and timeline: {layer.name}')
    camera_matrix = contract.get('camera_matrix')
    ortho_scale = float(contract.get('ortho_scale', 0))
    if (not isinstance(camera_matrix, list) or len(camera_matrix) != 4 or
            any(not isinstance(row, list) or len(row) != 4 for row in camera_matrix) or
            not 0 < ortho_scale < 1_000_000):
        raise ValueError(f'Invalid GP camera registration: {layer.name}')
    camera_matrix = Matrix(camera_matrix)
    if abs(camera_matrix.determinant()) < 1e-9:
        raise ValueError(f'Noninvertible GP camera registration: {layer.name}')
    before_images = set(bpy.data.images)
    before_fonts = set(bpy.data.fonts)
    with bpy.data.libraries.load(str(snapshot), link=False) as (source, target):
        if name not in source.collections:
            raise ValueError(f'GP collection {name!r} is absent from {snapshot}')
        target.collections = [name]
    collection = target.collections[0]
    if collection is None or not any(obj.type in NATIVE_TYPES for obj in collection.all_objects):
        raise ValueError(f'Native GP snapshot did not append GP objects for {layer.name}')
    members = set(collection.all_objects)
    for obj in members:
        if obj.parent is not None and obj.parent not in members:
            raise ValueError(f'GP object has an external parent: {obj.name}')
        for constraint in obj.constraints:
            target_obj = getattr(constraint, 'target', None)
            if target_obj is not None and target_obj not in members:
                raise ValueError(f'GP constraint has an external target: {obj.name}')
    for image in set(bpy.data.images) - before_images:
        if image.source == 'FILE' and not image.packed_file:
            source_path = Path(bpy.path.abspath(image.filepath))
            if not source_path.is_file():
                raise FileNotFoundError(f'Native GP image dependency is missing: {source_path}')
            image.pack()
    for font in set(bpy.data.fonts) - before_fonts:
        # A Text object keeps its typeface: the font file travels inside the project.
        if font.filepath and font.filepath != '<builtin>' and not font.packed_file:
            if not Path(bpy.path.abspath(font.filepath)).is_file():
                raise FileNotFoundError(f'Text font file is missing: {font.filepath}')
            font.pack()
    for datablock in bpy.data.user_map():
        if getattr(datablock, 'library', None) is not None or getattr(datablock, 'override_library', None) is not None:
            raise ValueError(f'Native GP transfer retained a linked datablock: {datablock.name_full}')
    parent.children.link(collection)
    collection['handoff_layer_id'] = layer.id
    collection['handoff_gp_source_snapshot'] = snapshot.name
    return collection


def _gp_plane_matrix(scale, order, depth):
    """Parent inverse placing a camera-parented plane ``depth`` units in front of the camera.

    The plane's own location keeps its Bluik canvas coordinates (Y = order spacing),
    which this cancels, so moving a plane in depth never changes its registration.
    """
    from mathutils import Matrix
    from .canvas_layout import LAYER_SPACING
    origin = order * LAYER_SPACING - depth
    return Matrix(((scale, 0, 0, 0), (0, 0, scale, 0), (0, -1, 0, origin), (0, 0, 0, 1)))


GP_PLANE_GAP = 0.05          # scene units between the drawing's depth range and the nearest plane
GP_DEPTH_FRAME_LIMIT = 2000  # animated drawings are measured on every frame up to this length


def gp_depth_range(scene, camera, collection):
    """Nearest and farthest camera distance of a GP Collection over the playback range.

    Uses every evaluated bounding-box corner. Static drawings are measured once; animated
    ones on each frame. Raises ValueError, with the reason, when it cannot measure.
    """
    from mathutils import Vector
    if collection is None:
        raise ValueError('no appended GP Collection')
    members = [obj for obj in collection.all_objects if obj.type in NATIVE_TYPES]
    if not members:
        raise ValueError(f'no GP objects in {collection.name}')
    def animated(obj):
        while obj is not None:
            if obj.animation_data or obj.constraints:
                return True
            obj = obj.parent
        return False
    static = not any(animated(obj) or (obj.type == 'GREASEPENCIL' and
                                       any(len(layer.frames) > 1 for layer in obj.data.layers))
                     for obj in members)
    frames = [scene.frame_current] if static else list(range(scene.frame_start, scene.frame_end + 1))
    if len(frames) > GP_DEPTH_FRAME_LIMIT:
        raise ValueError(f'animated drawing over {GP_DEPTH_FRAME_LIMIT} frames')
    for layer in scene.view_layers:
        layer.update()
    view_layer = next((layer for layer in scene.view_layers
                       if all(layer.objects.get(obj.name) is not None for obj in members)), None)
    if view_layer is None:
        raise ValueError('no View Layer shows every GP object')
    current = scene.frame_current
    near = far = None
    try:
        for frame in frames:
            if frame != scene.frame_current:
                scene.frame_set(frame)
            view_layer.update()
            graph = view_layer.depsgraph
            to_camera = camera.matrix_world.inverted()
            for obj in members:
                evaluated = obj.evaluated_get(graph)
                for corner in evaluated.bound_box:
                    distance = -(to_camera @ (evaluated.matrix_world @ Vector(corner))).z
                    near = distance if near is None else min(near, distance)
                    far = distance if far is None else max(far, distance)
    finally:
        if scene.frame_current != current:
            scene.frame_set(current)
    if near is None:
        raise ValueError('GP objects have no bounds')
    return near, far


def _pace_planes_around_gp(scene, camera, collection, gp_order, planes, contract):
    """Stack the raster planes directly behind and in front of the native GP drawing.

    Artist report 2026-12-10: the planes sat about 1000 units from the camera (past the
    source camera's far clip) while the Shine drawing sat at its authored 25 units. The
    orthographic camera renders the same either way; the planes now keep their order at
    the usual spacing beside the drawing. Front planes that would not fit before the near
    clip share the space between camera and drawing. If the drawing cannot be measured,
    the planes keep their fallback depths.
    """
    from .canvas_layout import LAYER_SPACING
    try:
        near, far = gp_depth_range(scene, camera, collection)
    except ValueError as exc:
        print(f'[HandOff] Native GP depth not measurable ({exc}); planes keep fallback depths', flush=True)
        return None
    front = [order for _, order, _ in planes if order < gp_order]
    nearest = near - GP_PLANE_GAP - max((gp_order - order for order in front), default=0) * LAYER_SPACING
    pace_front = nearest > max(camera.data.clip_start, 1e-3) * 10
    deepest = 0.0
    for obj, order, scale in planes:
        if order < gp_order:
            # Too close for the usual spacing: share the space between camera and drawing.
            depth = (near - GP_PLANE_GAP - (gp_order - order) * LAYER_SPACING if pace_front
                     else near * (order + 1) / (gp_order + 1))
        else:
            depth = far + GP_PLANE_GAP + (order - gp_order) * LAYER_SPACING
        obj.matrix_parent_inverse = _gp_plane_matrix(scale, order, depth)
        deepest = max(deepest, depth)
    camera.data.clip_end = max(float(contract.get('clip_end', 1000)), deepest + 1.0)
    print(f'[HandOff] Native GP depth {near:.3f} to {far:.3f}; planes paced beside it '
          f'(front planes {"paced" if pace_front else "between camera and drawing"})', flush=True)
    return near, far


def centre_camera(scene, camera, gp_collections):
    """Move the source camera to the centre of the world, the artwork with it.

    Each native GP Collection goes under an empty at its drawing; those empties and every
    other top-level object go under the camera. The camera then sits on the world Y axis
    looking along +Y (Bluik Plus convention), so the frame centre is world X = Z = 0 and the
    nearest artwork is at Y = 0, further layers deeper. Rendering is unchanged: the whole
    scene moves rigidly. Returns the world matrix the camera had in the source scene.
    """
    bpy = _bpy()
    from math import pi
    from mathutils import Matrix, Vector
    constrained = sorted(obj.name for obj in scene.objects
                         if any(constraint.enabled for constraint in obj.constraints))
    if constrained:
        # Constraints can evaluate in world space and would change after reparenting
        # so keep the source camera rather than risk the render.
        print('[HandOff] Camera kept at its source position: constrained objects '
              + ', '.join(constrained[:5]) + (' ...' if len(constrained) > 5 else ''), flush=True)
        return None
    source = camera.matrix_world.copy()
    layer = scene.view_layers[0]

    def corners(objects):
        layer.update()
        graph = layer.depsgraph
        for obj in objects:
            evaluated = obj.evaluated_get(graph)
            for corner in evaluated.bound_box:
                yield evaluated.matrix_world @ Vector(corner)

    def adopt(child, parent):
        child.parent = parent   # as Ctrl+P Object: world placement and animation unchanged
        child.matrix_parent_inverse = parent.matrix_world.inverted()

    for collection in gp_collections:
        roots = [obj for obj in collection.all_objects if obj.parent is None and obj is not camera]
        if not roots:
            continue
        drawn = [obj for obj in collection.all_objects if obj.type in NATIVE_TYPES]
        points = list(corners(drawn)) or [obj.matrix_world.translation for obj in roots]
        centre = sum(points, Vector()) / len(points)
        rig = bpy.data.objects.new(collection.name + ' Root', None)
        rig.empty_display_type = 'PLAIN_AXES'
        rig['handoff_camera_rig'] = True
        collection.objects.link(rig)
        rig.matrix_world = Matrix.Translation(centre) @ source.to_quaternion().to_matrix().to_4x4()
        for obj in roots:
            adopt(obj, rig)
    for obj in scene.objects:
        if obj is not camera and obj.parent is None:
            adopt(obj, camera)
    # Visible artwork only: hidden reference planes do not set the origin.
    drawn = [obj for obj in scene.objects if obj.type in ('MESH', *NATIVE_TYPES) and not obj.hide_render
             and not obj.hide_viewport and not obj.get('handoff_reference')]
    to_camera = source.inverted()
    depths = [-(to_camera @ point).z for point in corners(drawn)]
    near = max(0.0, min(depths)) if depths else 0.0
    camera.matrix_world = Matrix.Translation((0.0, -near, 0.0)) @ Matrix.Rotation(pi / 2, 4, 'X')
    camera['handoff_source_camera_matrix'] = [list(row) for row in source]
    layer.update()
    print(f'[HandOff] Camera centred: artwork parented to the camera, nearest artwork at Y = 0 '
          f'(source camera kept as a custom property)', flush=True)
    return source


def create_scene_contents(document: AnimationDocument, *, scene=None,
                          base_directory=None, media_directory=None, isolatable=False):
    """Create one editable offset-driven raster plane per track, plus native GP.

    Raster drawings must share registered track dimensions and use local PNG resources.
    A-B-A uses one numbered drawing file for A. Variable-size per-cel media,
    non-normal groups and cross-layer effects are rejected until registered.
    """
    bpy = _bpy()
    scene = scene or bpy.context.scene
    _frame_settings(scene, document)
    if scene.objects or scene.collection.children:
        raise ValueError('Scene Contents requires an empty authoring scene')
    if media_directory is None:
        raise ValueError('Scene Contents requires a staged local media directory')
    media = Path(media_directory).expanduser().resolve()
    media.mkdir(parents=True, exist_ok=True)
    scene.render.use_sequencer = False
    from .native_output import FALLBACK
    scene.render.filepath = FALLBACK
    # EEVEE with Blended materials is the receiving engine: one sample keeps pixel-aligned
    # planes exact and fast. Cycles stays configured for artists who switch engines.
    configure_receiving_eevee(scene)
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.image_settings.color_depth = default_png_depth(document.resources)
    scene.view_settings.view_transform = 'Standard'
    scene.render.dither_intensity = 0
    from .native_material_blends import scene_contents_blend, effective_scene_contents_mode
    from ..core.layers import strip_tags
    groups = {group.id: group for group in document.groups}
    for group in groups.values():
        if group.opacity != 1 or not group.visible:
            raise ValueError(f'Scene Contents cannot preserve group compositing: {group.name}')
    collections = {}
    def group_collection(group_id):
        if group_id in collections:
            return collections[group_id]
        group = groups[group_id]
        parent = group_collection(group.parent_id) if group.parent_id else scene.collection
        result = bpy.data.collections.new(group.name)
        result.color_tag = group_tag(document, group)
        result['handoff_group_id'] = group.id
        parent.children.link(result)
        collections[group_id] = result
        return result
    for group in sorted(groups.values(), key=lambda value: value.order):
        group_collection(group.id)
    layers = {layer.id: layer for layer in document.layers}
    layer_collections = {}
    for layer in sorted(document.layers, key=lambda value: value.order):
        parent = group_collection(layer.group_id) if layer.group_id else scene.collection
        if layer.metadata.get('native_gp_candidate'):
            # The appended authored GP Collection is the layer's collection: a generated
            # wrapper of the same name only duplicates it (Shine > Shine.001 > Shine.002).
            layer_collections[layer.id] = parent
            continue
        group = groups.get(layer.group_id)
        if (group is not None and strip_tags(group.name).casefold() == strip_tags(layer.name).casefold()
                and sum(other.group_id == group.id for other in document.layers) == 1
                and not any(other.parent_id == group.id for other in document.groups)):
            # A Collection rendered to one same-named layer: the group is the layer's
            # collection (ForeArm_L, not ForeArm_L > ForeArm_L.001 > plane).
            parent['handoff_layer_id'] = layer.id
            if parent.color_tag == 'NONE':
                parent.color_tag = layer_tag(document, layer)
            layer_collections[layer.id] = parent
            continue
        collection = bpy.data.collections.new(layer.name)
        collection.color_tag = layer_tag(document, layer)
        collection['handoff_layer_id'] = layer.id
        parent.children.link(collection)
        layer_collections[layer.id] = collection
    camera_data = bpy.data.cameras.new('Camera')
    camera_data.type = 'ORTHO'
    original_clipping = (camera_data.clip_start, camera_data.clip_end)
    layout = canvas_camera(document.width, document.height,
                           max((layer.order for layer in document.layers), default=0))
    camera_data.ortho_scale = layout['ortho_scale']
    camera_data.clip_end = layout['clip_end']
    camera_data.clip_start = 0.001
    camera_data.sensor_fit = 'AUTO'
    scene.render.pixel_aspect_x = scene.render.pixel_aspect_y = 1.0
    camera = bpy.data.objects.new('Camera', camera_data)
    scene.collection.objects.link(camera)
    camera.location = layout['location']
    camera.rotation_euler = layout['rotation']
    scene.camera = camera
    resource_by_id = {resource.id: resource for resource in document.resources}
    source_camera = False
    gp_layers = [layer for layer in document.layers if layer.metadata.get('native_gp_candidate')]
    if gp_layers:
        if any(not layer.metadata.get('gp_transfer_contract', {}).get('verified')
               for layer in gp_layers):
            raise ValueError('Native GP transfer needs verified camera and timeline registration')
        contracts = [layer.metadata['gp_transfer_contract'] for layer in gp_layers]
        if any((contract['camera_matrix'], contract['ortho_scale'], contract['render_engine']) !=
               (contracts[0]['camera_matrix'], contracts[0]['ortho_scale'], contracts[0]['render_engine'])
               for contract in contracts[1:]):
            raise ValueError('Native GP layers use incompatible source cameras')
        from mathutils import Matrix
        mixed = any(not layer.metadata.get('native_gp_candidate') and not layer.metadata.get('reference')
                    for layer in document.layers)
        if not mixed or len(gp_layers) == 1:
            camera.matrix_world = Matrix(contracts[0]['camera_matrix'])
            source_camera = True
            camera_data.ortho_scale = float(contracts[0]['ortho_scale'])
            camera_data.clip_start, camera_data.clip_end = original_clipping
            if mixed:
                camera_data.clip_start = 0.001
                camera_data.clip_end = contracts[0].get('clip_end', 1000) + 2 + len(layers)

    gp_planes = []
    for track in sorted(document.tracks, key=lambda value: value.order):
        layer = layers[track.layer_id]
        parent = layer_collections[layer.id]
        if layer.metadata.get('native_gp_candidate'):
            # Appending GP datablocks alone does not establish camera-space
            # registration or source-to-document frame mapping. The standalone
            # transfer laboratory used matching cameras; retained Hatshepsut
            # captures have not yet supplied that contract.
            contract = layer.metadata.get('gp_transfer_contract') or {}
            if not contract.get('verified'):
                raise ValueError(f'Native GP transfer needs verified camera and timeline registration: {layer.name}')
            authored = layer.metadata.get('gp_collection_root', '').split('/')[-1]
            group = groups.get(layer.group_id)
            wrapper = collections.get(layer.group_id)
            # A group generated from the same authored Collection that holds only this
            # layer is replaced by the appended Collection itself, keeping the authored
            # name, colour and ancestry (FX > Shine, not FX > Shine > Shine).
            replace_group = (group is not None and wrapper is not None and
                             strip_tags(group.name).casefold() == strip_tags(authored).casefold() and
                             not wrapper.objects and not wrapper.children and
                             sum(other.group_id == group.id for other in document.layers) == 1 and
                             not any(other.parent_id == group.id for other in document.groups))
            if replace_group:
                grand = next((candidate for candidate in [scene.collection, *bpy.data.collections]
                              if wrapper.name in candidate.children), scene.collection)
                colour = wrapper.color_tag
                bpy.data.collections.remove(wrapper)
                parent = grand
            collection = _append_gp_collection(bpy, layer, parent, document)
            if replace_group:
                collection.name = authored
                collection['handoff_group_id'] = group.id
                if colour != 'NONE':
                    collection.color_tag = colour
                collections[group.id] = collection
            layer_collections[layer.id] = collection
            if mixed and len(gp_layers) > 1:
                # Transform source camera coordinates into the receiver's XZ canvas.
                # Preserve XY scale and drawing animation. Fit camera-visible depth
                # inside this layer's slot without editing its object transforms.
                from .canvas_layout import LAYER_SPACING
                from mathutils import Matrix
                anchor = bpy.data.objects.new(layer.name + ' Registration', None)
                parent.objects.link(anchor)
                scale = layout['ortho_scale'] / contract['ortho_scale']
                depth_scale = LAYER_SPACING / (2 * contract.get('clip_end', 1000))
                camera_to_canvas = Matrix(((scale, 0, 0, 0), (0, 0, -depth_scale, layer.order * LAYER_SPACING),
                                           (0, scale, 0, 0), (0, 0, 0, 1)))
                # Parent inverse stores the full matrix, including non-uniform scale.
                for member in collection.all_objects:
                    if member.parent is None:
                        member.parent = anchor
                        member.matrix_parent_inverse = camera_to_canvas @ Matrix(contract['camera_matrix']).inverted()

            engine = contract.get('render_engine')
            if engine not in ('BLENDER_EEVEE', 'CYCLES'):
                raise ValueError(f'Unverified GP render engine: {engine}')
            # GP draws through its own engine under EEVEE and Cycles alike; the receiving
            # scene stays on EEVEE so shader-blended planes and GP share one fast engine
            # (artist report 2026-12-09). The source engine is kept for reference.
            scene['handoff_gp_source_engine'] = engine
            if not mixed:
                scene.view_settings.view_transform = str(contract.get('view_transform', 'Standard'))
                scene.view_settings.look = str(contract.get('look', 'None'))
            continue
        resources = []
        for exposure in track.exposures:
            if exposure.resource_id is not None and exposure.resource_id not in resources:
                resources.append(exposure.resource_id)
        if not resources:
            continue
        sizes = {(resource_by_id[key].width, resource_by_id[key].height) for key in resources}
        def registered(resource):
            # A full-canvas drawing is registered at the origin; trim leaves it untouched
            # at unchanged precision while smaller drawings in the track are cropped.
            return ((resource.width, resource.height) == (document.width, document.height) or
                    (resource.metadata.get('trim_canvas') == [document.width, document.height]
                     and 'trim_origin' in resource.metadata))
        registered_crops = all(registered(resource_by_id[key]) for key in resources)
        # Per-drawing crops differ in size: one plane, stepped scale compensation per drawing.
        if (len(sizes) != 1 and not registered_crops) or any(resource_by_id[key].kind != 'raster' or
               resource_by_id[key].precision not in ('uint8', 'uint16', 'float16','float32') or
               resource_by_id[key].colour.get('interpretation') not in ('display-referred-png','scene-linear-exr')
               for key in resources):
            raise ValueError(f'Scene Contents needs registered, equal-sized display PNG drawings: {layer.name}')
        aw, ah = resource_by_id[resources[0]].width, resource_by_id[resources[0]].height
        if (len(sizes) != 1 or (aw, ah) != (document.width, document.height)) and not registered_crops:
            raise ValueError(f'Scene Contents requires explicit crop registration: {layer.name}')
        paths = [_resource_path(resource_by_id[key], base_directory) for key in resources]
        # The publication stage already owns an ordered series for this track.
        # Standalone authoring callers can also provide unstaged source images.
        if not all(path.is_relative_to(media) for path in paths):
            folder = _layer_media_folder(media, document, layer)
            folder.mkdir(parents=True, exist_ok=True)
            local_paths = []
            for index, path in enumerate(paths, 1):
                from ..core.media_names import BLEND_DIGITS, drawing_stem
                local = folder / (drawing_stem(_media_component(layer.name), index, len(paths),
                                               digits=BLEND_DIGITS) + path.suffix)
                if local.exists() and _sha256(local) != _sha256(path):
                    raise ValueError(f'Artwork filename collision: {local}')
                if not local.exists():
                    shutil.copyfile(path, local)
                local_paths.append(local)
            paths = local_paths
        image = bpy.data.images.load(str(paths[0]), check_existing=False)
        image.source = 'SEQUENCE' if len(paths) > 1 else 'FILE'
        image.filepath = '//' + paths[0].relative_to(media.parent).as_posix()
        image.name = layer.name
        colour = resource_by_id[resources[0]].colour
        image.alpha_mode = 'STRAIGHT'   # Display PNG drawings store straight alpha.
        if colour.get('interpretation') == 'scene-linear-exr':
            image.colorspace_settings.name = colour['colorspace']
            image.alpha_mode = ('PREMUL' if colour['alpha_association'] == 'premultiplied'
                                else 'STRAIGHT')
        mesh = bpy.data.meshes.new(layer.name)
        w, h = document.width, document.height
        mesh.from_pydata(artwork_vertices(aw, ah), [], [(0, 1, 2, 3)])
        uv = mesh.uv_layers.new(name='UVMap')
        for polygon in mesh.polygons:
            for loop_index, coordinate in zip(polygon.loop_indices,
                                              ((0, 0), (1, 0), (1, 1), (0, 1))):
                uv.data[loop_index].uv = coordinate
        obj = bpy.data.objects.new(layer.name, mesh)
        obj['handoff_layer_id'] = layer.id
        parent.objects.link(obj)
        obj.visible_shadow = False   # Flat artwork neither casts nor needs shadows.
        if layer.metadata.get('reference'):
            obj['handoff_reference'] = True
            obj.hide_viewport = True
        if gp_layers and mixed and len(gp_layers) == 1:
            # Preserve the authored GP camera and stroke thickness. Raster planes
            # retain their local Bluik coordinates in front of or behind the drawing.
            from .canvas_layout import LAYER_SPACING
            from mathutils import Matrix
            contract = contracts[0]
            scale = contract['ortho_scale'] / layout['ortho_scale']
            # Fallback depths, safe wherever the drawing is: just past the near clip, or
            # past the source camera's far clip. _pace_planes_around_gp moves the planes
            # beside the drawing once its depth is measured (artist report 2026-12-10).
            if layer.order < gp_layers[0].order:
                depth = contract.get('clip_start', 0.1) * (layer.order + 1) / (gp_layers[0].order + 1)
            else:
                depth = contract.get('clip_end', 1000) + 1 + layer.order * LAYER_SPACING
            obj.parent = camera
            obj.matrix_parent_inverse = _gp_plane_matrix(scale, layer.order, depth)
            gp_planes.append((obj, layer.order, scale))
        obj.rotation_euler = layout['rotation']
        obj.location = artwork_location(w, h, aw, ah, (0, 0), layer.order)
        material = _image_material(bpy, image, layer.name,
                                   blend=scene_contents_blend(effective_scene_contents_mode(layer, groups)[0])[0],
                                   layer_opacity=float(layer.opacity) if isolatable else None)
        mesh.materials.append(material)
        texture = next(node for node in material.node_tree.nodes if node.type == 'TEX_IMAGE')
        texture.label = 'Local drawings | Frames = 1 | Offset selects drawing'
        # A document may begin at frame zero or use a negative source range
        # shifted into Blender's playback range. Before the sequence start,
        # Blender requests Drawing_0000 even when Frames is one.
        texture.image_user.frame_start = scene.frame_start
        texture.image_user.frame_duration = 1
        texture.image_user.use_cyclic = False
        texture.image_user.use_auto_refresh = True
        alpha = material.node_tree.nodes['Opacity']
        offset = scene['handoff_frame_offset']
        playback = document.playback_range
        drawings = []
        placements = []
        scales = []
        rw, rh = aw, ah
        opacities = []
        visibility = {playback.start: True}
        for exposure in track.exposures:
            start = max(exposure.start, playback.start)
            end = min(exposure.end, playback.end)
            if start >= end:
                continue
            frame = start + offset
            if len(resources) > 1 and exposure.resource_id is not None:
                drawings.append((frame, resources.index(exposure.resource_id)))
            active = bool(exposure.resource_id is not None and exposure.visible and layer.visible
                          and not exposure.metadata.get('blank'))
            visibility[start] = not active
            if end < playback.end:
                visibility[end] = True
            if exposure.resource_id is not None:
                drawn = resource_by_id[exposure.resource_id]
                rw, rh = drawn.width, drawn.height
            # Crop size is not artist scaling: the plane keeps the original pixel density.
            placements.append((frame, artwork_location(w, h, rw, rh, exposure.position, layer.order)))
            scales.append((frame, (rw / aw, rh / ah, 1.0)))
            opacities.append((frame, (1.0 if isolatable else float(layer.opacity)) * float(exposure.opacity)))

        def author_changes(owner, field, values, key_group=None):
            if not values:
                return
            changes = [values[0]]
            for frame, value in values[1:]:
                if value != changes[-1][1]:
                    changes.append((frame, value))
            for frame, value in changes:
                setattr(owner, field, value)
                if len(changes) > 1:
                    options = {'group': key_group} if key_group else {}
                    owner.keyframe_insert(data_path=field, frame=frame, **options)

        author_changes(texture.image_user, 'frame_offset', drawings, 'Drawing exposures')
        author_changes(obj, 'hide_render', [(f + offset, hidden) for f, hidden in sorted(visibility.items())])
        author_changes(obj, 'location', placements, 'Crop placement' if len(sizes) > 1 else None)
        if len(sizes) > 1:
            author_changes(obj, 'scale', scales, 'Crop placement')
        author_changes(alpha.inputs[1], 'default_value', opacities)
        _constant_keys(obj)
        _constant_keys(material.node_tree)
    if gp_planes:
        _pace_planes_around_gp(scene, camera, layer_collections.get(gp_layers[0].id),
                               gp_layers[0].order, gp_planes, contracts[0])
    if source_camera and not document.provenance.get('native_keep_source_camera'):
        # Measure on the frame the file opens on.
        scene.frame_set(document.playback_range.start + scene['handoff_frame_offset'])
        centre_camera(scene, camera, [layer_collections[layer.id] for layer in gp_layers
                                      if layer_collections.get(layer.id) is not None])
    # Every raster plane is a transparent surface along each camera ray. Cycles stops
    # at its transparent bounce limit (8 by default), which would hide deeper layers,
    # and Russian roulette would randomly end tinted (Multiply) paths at one sample.
    planes = sum(1 for obj in scene.objects if obj.type == 'MESH' and obj.get('handoff_layer_id'))
    scene.cycles.transparent_max_bounces = max(scene.cycles.transparent_max_bounces, planes + 1)
    scene.cycles.min_transparent_bounces = scene.cycles.transparent_max_bounces
    scene.frame_set(document.playback_range.start + scene['handoff_frame_offset'])
    return scene


def create_scene_strip_project(document: AnimationDocument, *, scene=None,
                               base_directory=None, media_directory=None, hybrid=False):
    """Author VSE Scene Strip and Hybrid projects with native strip blending.

    Scene inputs stay independently editable. Raster tracks use direct image
    strips where they are a simpler representation. Authored groups are Meta
    Strips, and their native blend mode is applied once at that group boundary.
    """
    bpy = _bpy()
    from dataclasses import replace as _replace
    scene = scene or bpy.context.scene
    _frame_settings(scene, document)
    if scene.objects or scene.collection.children:
        raise ValueError('Scene Strip master needs an empty authoring scene')
    scene.render.use_sequencer = True
    configure_receiving_eevee(scene)
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.image_settings.color_depth = default_png_depth(document.resources)
    scene.render.dither_intensity = 0
    scene.view_settings.view_transform = 'Standard'
    scene.view_settings.look = 'None'
    configuration = 'VSE_HYBRID' if hybrid else 'VSE_SCENE_STRIPS'
    routes = plan_native_routes(document, configuration)
    layers = {layer.id: layer for layer in document.layers}
    groups = {group.id: group for group in document.groups}
    resources = {resource.id: resource for resource in document.resources}
    ordered = sorted(document.tracks, key=lambda track: (layers[track.layer_id].order,
                                                         track.order, track.id))
    if len({track.layer_id for track in ordered}) != len(ordered):
        raise ValueError('Scene Strip receiver needs one track per logical layer')
    scene_inputs = {}
    used_scene_names = set()
    eligible = [track for track in ordered if not layers[track.layer_id].metadata.get('reference')
                and routes[track.layer_id] == 'SCENE_STRIP']
    # Native GP retains its verified camera and linked dependencies. Compatible
    # raster layers can share the document camera without relocating artwork.
    share = (bpy.types.SceneStrip.bl_rna.properties.get('view_layer') is not None and
             not document.provenance.get('native_separate_layer_scenes'))
    # One Document scene, authored exactly like Scene Contents (blends, opacity and native GP),
    # whose per-layer View Layers feed the VSE (artist direction 2026-12-09).
    def camera_key(track):
        contract = layers[track.layer_id].metadata.get('gp_transfer_contract') or {}
        return (str(contract.get('camera_matrix')), contract.get('ortho_scale'), contract.get('render_engine'))
    gp_tracks = [track for track in eligible if layers[track.layer_id].metadata.get('native_gp_candidate')]
    # GP layers whose source camera differs from the first one cannot share its camera;
    # they keep their own scene.
    shared_camera = camera_key(gp_tracks[0]) if gp_tracks else None
    shared = [track for track in eligible if share and (
        not layers[track.layer_id].metadata.get('native_gp_candidate') or camera_key(track) == shared_camera)]
    if shared:
        included = {track.layer_id for track in shared}
        groups_needed = set()
        for track in shared:
            parent = layers[track.layer_id].group_id
            while parent:
                groups_needed.add(parent)
                parent = groups[parent].parent_id
        def hidden_by_group(layer):
            parent = layer.group_id
            while parent:
                if not groups[parent].visible:
                    return True
                parent = groups[parent].parent_id
            return False
        shared_document = _replace(
            document, id=document.id + ':artwork',
            # Scene Contents has no group compositing (native captures carry no group opacity).
            # Layers under a hidden group are hidden, so Combined hides what the muted Meta
            # Strip hides.
            groups=tuple(_replace(group, opacity=1., visible=True)
                         for group in document.groups if group.id in groups_needed),
            layers=tuple(layer if not hidden_by_group(layer) else _replace(layer, visible=False)
                         for layer in document.layers if layer.id in included),
            tracks=tuple(shared),
            resources=tuple(resources[rid] for rid in dict.fromkeys(
                exposure.resource_id for track in shared for exposure in track.exposures
                if exposure.resource_id is not None)))
        artwork = bpy.data.scenes.new('Document')   # brief §9: the generated editable receiving scene
        create_scene_contents(shared_document, scene=artwork, base_directory=base_directory,
                              media_directory=media_directory, isolatable=True)
        def isolate(collection, layer_id):
            tag = collection.collection.get('handoff_layer_id')
            if tag is not None:
                collection.exclude = tag != layer_id
            else:
                for child in collection.children:
                    isolate(child, layer_id)
        from .native_material_blends import ISOLATED
        # The first View Layer shows the whole document in real time with authored blends;
        # it is not requested as an additional render layer of the master.
        combined = artwork.view_layers[0]
        combined.name = 'Combined'
        combined.use = False
        for track in shared:
            view = artwork.view_layers.new(layers[track.layer_id].name)
            view[ISOLATED] = 1.0
            isolate(view.layer_collection, track.layer_id)
            scene_inputs[track.id] = (artwork, 'CAMERA', view)
        trim_render_passes(artwork)

    for track in ordered:
        layer = layers[track.layer_id]
        if track.id in scene_inputs or layer.metadata.get('reference') or routes[layer.id] != 'SCENE_STRIP':
            continue
        ancestors = []
        parent_id = layer.group_id
        while parent_id is not None:
            group = groups[parent_id]
            ancestors.append(group)
            parent_id = group.parent_id
        # A source scene renders one logical layer with ordinary alpha. The
        # parent VSE hierarchy applies authored collection and layer modes.
        neutral_groups = tuple(_replace(group, blend_mode='normal', opacity=1.0, visible=True)
                               for group in reversed(ancestors))
        neutral_layer = _replace(layer, blend_mode='normal', opacity=1., visible=True, group_id=(ancestors[0].id
                              if ancestors else None))
        needed = {exposure.resource_id for exposure in track.exposures
                  if exposure.resource_id is not None}
        if layer.metadata.get('native_gp_candidate'):
            # Native GP objects are appended from their local snapshot; their
            # temporary raster captures are not part of this receiving route.
            needed.clear()
        source_document = _replace(document, id=document.id + ':' + layer.id,
                                   groups=neutral_groups, layers=(neutral_layer,),
                                   tracks=(track,), resources=tuple(resources[key] for key in needed))
        base_name = layer.name or 'Artwork'
        source_name = base_name
        suffix = 2
        while source_name.casefold() in used_scene_names:
            source_name = f'{base_name} ({suffix})'
            suffix += 1
        used_scene_names.add(source_name.casefold())
        source_scene = bpy.data.scenes.new(source_name)
        create_scene_contents(source_document, scene=source_scene,
                              base_directory=base_directory,
                              media_directory=media_directory)
        scene_inputs[track.id] = (source_scene, 'CAMERA')
    create_vse_scene(document, scene=scene, base_directory=base_directory,
                     scene_inputs=scene_inputs)
    scene.frame_set(document.playback_range.start + scene['handoff_frame_offset'])
    return scene
