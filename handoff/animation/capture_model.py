"""Build a shared animation document from retained HandOff frame captures.

Retained sources are read-only. Optional preparation writes derived .merge
artwork into a caller-owned separate staging directory. Missing captures are
never interpreted as held drawings.
"""
from __future__ import annotations

from fractions import Fraction
import hashlib
import json
from pathlib import Path
from dataclasses import replace

from .model import (AnimationDocument, AnimationTrack, ArtworkResource,
                    Exposure, FrameRange, Group, LogicalLayer)
from .sequencing import (validate_inclusive_samples, sample_duration,
                         exposure_state_identity, coalesce_holds)
from ..core.layers import tags as layer_tags
from ..runtime.performance import stage, timed


def _hash_file(path):
    from ..exports.compact_cache import digest
    return digest(path)


@timed("decode_capture_samples")
def _decoded_png(path, depth):
    """Identity of decoded RGBA samples; encoded bytes are integrity only."""
    import numpy as np
    import struct
    from ..images.pillow import ensure_pillow
    ensure_pillow()
    from PIL import Image
    with Path(path).open('rb') as stream:
        header = stream.read(26)
    if (len(header) < 26 or header[:8] != b'\x89PNG\r\n\x1a\n' or
            header[12:16] != b'IHDR' or header[24] != depth or
            header[25] not in (2, 6)):
        raise ValueError('Capture PNG precision or channel contract mismatch')
    header_width, header_height = struct.unpack_from('>II', header, 16)
    with Image.open(path) as picture:
        width, height = picture.size
        if (width, height) != (header_width, header_height):
            raise ValueError('Capture PNG header dimensions mismatch')
        profile = picture.info.get('icc_profile') or b''
        colour_chunks = {name: picture.info[name] for name in ('srgb', 'gamma', 'chromaticity')
                         if name in picture.info}
        if depth == 16:
            from ..images.png16 import read_png16_samples
            samples = read_png16_samples(path)
            if samples.shape != (height, width, 4):
                raise ValueError('PNG16 channel or dimension mismatch')
        else:
            samples = np.asarray(picture.convert('RGBA'), dtype=np.uint8)
    key = hashlib.sha256()
    key.update(f'{width}x{height}:RGBA:{samples.dtype}'.encode())
    key.update(samples.tobytes())
    colour = {'interpretation': 'display-referred-png', 'alpha_association': 'straight',
              'precision': f'uint{depth}',
              'icc_sha256': hashlib.sha256(profile).hexdigest() if profile else '',
              'png_colour_chunks': colour_chunks}
    colour_id = hashlib.sha256(json.dumps(colour, sort_keys=True).encode()).hexdigest()
    return width, height, key.hexdigest(), colour, colour_id, not bool(np.any(samples[..., 3]))


def _authored(entry):
    values = entry.get('oca_authored') or {}
    if not isinstance(values, dict):
        raise ValueError('Invalid authored properties')
    if values.get('sourceLayer') or values.get('external'):
        raise ValueError('Native capture adapter cannot represent OCA reference sources')
    if values.get('inheritAlpha') or values.get('isolate'):
        raise ValueError('Native capture adapter cannot represent alpha inheritance or isolation')
    if values.get('blend', 'SOURCE') not in ('SOURCE', 'normal', 'multiply', 'screen', 'add', 'overlay', 'darken', 'lighten'):
        raise ValueError('Unsupported authored blend')
    return values


def _offset(entry):
    import math
    raw = entry.get('scheduled_offset_px', (0, 0))
    if not isinstance(raw, (tuple, list)) or len(raw) != 2:
        raise ValueError('Invalid scheduled offset')
    result = tuple(float(value) for value in raw)
    if not all(math.isfinite(value) for value in result):
        raise ValueError('Nonfinite scheduled offset')
    return result


def from_capture_job(job, *, preparation_directory=None):
    """Create disk-backed raster tracks without an exported OCA document.

    The source job must contain complete frame captures. Native GP transfer,
    colour calibration and arbitrary animated transforms require later adapters.
    Optional common-track trim follows filtering. This adapter starts with full-canvas raster captures and rejects
    incomplete or reordered sources rather than inventing their state.
    """
    from ..core.layers import prepared_entries, build_stack
    from .capture_preparation import leaves, prepare_merged_stack
    from ..exports.pipeline import find_inputs
    from ..animation.comparison import FilterOptions
    from ..core.blends import canonical_mode, effective_layer_mode, promoted_blend

    if not job.get('oca_frames') or not job.get('oca_range'):
        raise ValueError('Capture-model adapter requires retained frame captures')
    start, end, step = map(int, job['oca_range'])
    frames = sorted(job['oca_frames'], key=lambda frame: int(frame['frame']))
    numbers = validate_inclusive_samples([int(frame['frame']) for frame in frames], start, end, step)
    canvas = job.get('canvas_size')
    if not canvas or len(canvas) != 2 or min(canvas) <= 0:
        raise ValueError('Capture-model adapter requires valid canvas dimensions')
    if any(type(value) is not int for value in canvas):
        raise ValueError('Canvas dimensions must be integers')
    if job.get('cache_kind') not in ('PNG8', 'PNG16','EXR32'):
        raise ValueError('Read-only capture model requires an explicit RGBA colour and precision contract')
    if job.get('flatten'):
        raise ValueError('Flattened output needs a separate native representation')
    options = FilterOptions.from_job(job)
    filter_mode = options.mode
    apply_tolerance = filter_mode == 'TOLERANT'
    sequence_report = []
    if apply_tolerance:
        from .native_sequence import apply_tolerant_rows, evidence_reader
        read_evidence = evidence_reader(frames)
        frame_by_number = dict(zip(numbers, frames))

    frame_items = []
    if preparation_directory is not None:
        preparation_directory = Path(preparation_directory).resolve()
        for frame in frames:
            source_dir = Path(frame['dir']).resolve()
            if (preparation_directory.is_relative_to(source_dir) or
                    source_dir.is_relative_to(preparation_directory)):
                raise ValueError('Native preparation must be outside retained capture directories')
    for frame in frames:
        if any(entry.get('render_disabled') for entry in frame['manifest']):
            raise ValueError('Read-only capture model cannot materialize disabled-source placeholders')
        if any(entry.get('publication_compact_exr') for entry in frame['manifest']):
            raise ValueError('Read-only capture model cannot materialize EXR publication derivatives')
        pairs = find_inputs(frame)
        # Keep native palette slots where available. Legacy jobs carry PSD
        # colour labels; normalize uncoloured slots only for this receiver so
        # the nearest coloured ancestor is retained across .ungroup.
        pairs = [(dict(entry, psd_palette=entry.get('collection_colors', []), collection_colors=[c if c not in ('NONE','NO_COLOR') else ''
                         for c in entry.get('collection_color_tags', entry.get('collection_colors', []))]), path)
                 for entry, path in pairs]
        items = prepared_entries(pairs, use_groups=True,
                                 combined_reference=job.get('native_combined_reference', True))
        psd_items = prepared_entries([(dict(entry, collection_colors=entry['psd_palette']), path)
                                     for entry, path in pairs], use_groups=True)
        for item, psd_item in zip(items, psd_items):
            item['psd_group_colors'] = psd_item['group_colors']
            item['psd_inherited_color'] = psd_item['inherited_color']
        for item in items:
            entry = item['entry']
            if 'merge' in item['flags'] and preparation_directory is None:
                raise ValueError('Native .merge requires a controlled preparation directory')
            if entry.get('oca_vector_only') or entry.get('render_placeholder'):
                raise ValueError('Native capture adapter cannot represent vector-only or placeholder captures as raster')
            if entry.get('cache_colour_rgba') is False:
                raise ValueError('Native capture adapter cannot treat a data pass as display colour')
            _authored(entry)
            _offset(entry)
            states = entry.get('oca_group_visibility', {})
            if (not isinstance(states, dict) or type(entry.get('oca_visible', True)) is not bool or
                    any(type(value) is not bool for value in states.values())):
                raise ValueError('Authored visibility must be explicit booleans')
            for group_name, properties in (entry.get('oca_authored_groups') or {}).items():
                if (not isinstance(properties, dict) or properties.get('inheritAlpha') or
                        properties.get('isolate') or properties.get('sourceLayer') or
                        properties.get('external') or
                        properties.get('blend', 'SOURCE') not in ('SOURCE', 'normal') or
                        float(properties.get('opacity', 1)) != 1):
                    raise ValueError(f'Native capture adapter cannot represent authored group processing: {group_name}')
        frame_items.append(items)
    first = frame_items[0]
    def source_key(item):
        entry = item['entry']
        return (entry.get('source_identity'), entry.get('oca_source_id'), entry['slug'])
    first_keys = [source_key(item) for item in first]
    if len(first_keys) != len(set(first_keys)):
        raise ValueError('Capture source identities are not unique')
    for frame, items in zip(numbers, frame_items):
        if [source_key(item) for item in items] != first_keys:
            raise ValueError(f'Capture source order or identity changed at frame {frame}')

    depth = {'EXR32':32, 'PNG16':16, 'PNG8':8}[job['cache_kind']]
    from .native_exr import describe as describe_exr
    def decode(path, bit_depth, *, entry=None):
        if bit_depth != 32:
            return _decoded_png(path, bit_depth)
        association = (entry or {}).get('exr_alpha_association', 'premultiplied')
        return describe_exr(path, bit_depth, association=association)
    stacks = [build_stack(items) for items in frame_items]
    if preparation_directory is not None:
        stacks = [prepare_merged_stack(stack, preparation_directory, canvas, depth,
                                      frame=number, decode=decode, authored=_authored,
                                      offset=_offset, source_key=source_key)
                  for number, stack in zip(numbers, stacks)]
    frame_items = [list(leaves(stack)) for stack in stacks]
    prepared_keys = [source_key(item) for item in frame_items[0]]
    for number, items in zip(numbers, frame_items):
        if [source_key(item) for item in items] != prepared_keys:
            raise ValueError(f'Prepared native layer identity changed at frame {number}')
    def structure(branch):
        return tuple((child['kind'], child['name'],
                      structure(child) if child['kind'] == 'group' else source_key(child['item']))
                     for child in branch['children'])
    if any(structure(stack) != structure(stacks[0]) for stack in stacks[1:]):
        raise ValueError('Native layer hierarchy changed across captured frames')
    tree = stacks[0]
    groups, layers, layer_keys, layer_group_paths = [], [], [], []
    def visit(node, parent_id=None, group_path=(), parent_blend=None):
        for child in node['children']:
            if child['kind'] == 'group':
                group_blend = promoted_blend(child)
                if job.get('hierarchy') != 'GROUPS' and (not group_blend or len(child['children']) == 1):
                    visit(child, parent_id, group_path + (child['raw'],), parent_blend)
                    continue
                identity = f'group-{len(groups):04d}'
                depth_index = len(group_path)
                psd_colour = next((colors[depth_index] for member in leaves(child)
                                   if len(colors := member.get('psd_group_colors', [])) > depth_index
                                   and colors[depth_index]), '')
                groups.append(Group(identity, child['name'], len(groups), parent_id,
                                    blend_mode=group_blend or 'normal',
                                    metadata={'collection_color_tag': child.get('sheet_color', ''),
                                              'collection_color': child.get('sheet_color', ''),
                                              'psd_colour': psd_colour,
                                              'directives': sorted(layer_tags(child.get('raw', '')))}))
                visit(child, identity, group_path + (child['raw'],), group_blend)
            else:
                item = child['item']
                identity = f'layer-{len(layers):04d}'
                gp_source = item['entry'].get('gp_render_source') or {}
                layers.append(LogicalLayer(identity, child['name'], len(layers), parent_id,
                                           effective_layer_mode(item, parent_blend),
                                           metadata={'source_identity': item['entry'].get('source_identity', ''),
                                                     'source_view_layer': item['entry'].get('source_view_layer', ''),
                                                     'reference': bool(item['flags'] & {'ref', 'reference'}),
                                                     'merge_sources': item['entry'].get('native_merge_sources', []),
                                                     'collection_color_tag': item.get('inherited_color', ''),
                                                     'media_groups': list(group_path),
                                                     'psd_colour': item.get('psd_inherited_color', ''),
                                                     'collection_color': item.get('inherited_color', ''),
                                                     'native_gp_candidate': bool(gp_source),
                                                     'light_blend': item['entry'].get('light_blend', ''),
                                                     'light_source': item['entry'].get('light_source', ''),
                                                     'gp_snapshot': gp_source.get('snapshot', ''),
                                                     'text_strip': gp_source.get('text_strip') or {},
                                                     'gp_collection_root': gp_source.get('collection_root', ''),
                                                     'gp_transfer_contract': gp_source.get('gp_transfer_contract', {}),
                                                     'vector_svg': item['entry'].get('vector_svg', '')}))
                layer_keys.append(source_key(item))
                layer_group_paths.append(group_path)
    visit(tree)
    group_by_id = {group.id: group for group in groups}
    resources_by_id = {}
    tracks = []
    frame_lookup = [{source_key(item): item for item in items} for items in frame_items]
    for layer, key, group_path in zip(layers, layer_keys, layer_group_paths):
        rows = []
        base_blend = base_opacity = None
        for index, frame in enumerate(numbers):
            item = frame_lookup[index][key]
            entry = item['entry']
            gp_source = entry.get('gp_render_source') or {}
            if (gp_source.get('snapshot', '') != layer.metadata.get('gp_snapshot', '') or
                    gp_source.get('collection_root', '') != layer.metadata.get('gp_collection_root', '')):
                raise ValueError(f'Native GP source binding changed across frames: {layer.name}')
            if gp_source and gp_source.get('gp_transfer_contract', {}) != layer.metadata.get('gp_transfer_contract', {}):
                raise ValueError(f'Native GP camera/timeline registration changed across frames: {layer.name}')
            path = Path(item['source']).resolve()
            if not path.is_file():
                raise FileNotFoundError(f'Missing retained capture: {path}')
            if path.suffix.lower() != ('.exr' if depth == 32 else '.png'):
                raise ValueError('Capture filename differs from the recorded media contract')
            width, height, pixel_id, colour, colour_id, blank = decode(path, depth, entry=entry)
            if (width, height) != tuple(canvas):
                raise ValueError(f'Capture dimensions require verified crop registration: {path}')
            authored = _authored(entry)
            blend = canonical_mode(authored.get('blend') if authored.get('blend', 'SOURCE') != 'SOURCE' else layer.blend_mode)
            opacity = float(authored.get('opacity', 1))
            if base_blend is None:
                base_blend, base_opacity = blend, opacity
            elif blend != base_blend:
                raise ValueError(f'Animated layer blend mode is unsupported: {layer.name}')
            group_states = entry.get('oca_group_visibility') or {}
            if not isinstance(group_states, dict):
                raise ValueError('Invalid group visibility state')
            if type(entry.get('oca_visible', True)) is not bool or any(
                    type(value) is not bool for value in group_states.values()):
                raise ValueError('Authored visibility must be explicit booleans')
            # Capture visibility includes ancestors removed by .ungroup.
            group_visible = all(group_states.values())
            reference = bool(item['flags'] & {'ref', 'reference'})
            if reference != layer.metadata['reference']:
                raise ValueError(f'Reference status changed across frames: {layer.name}')
            visible = bool(entry.get('oca_visible', True)) and group_visible and not reference
            position = _offset(entry)
            digest = _hash_file(path)
            owner_id = hashlib.sha256(repr(key).encode()).hexdigest()[:16]
            vector = None
            if job.get('format') in ('PSD', 'PSB') and not job.get('bake_svg_png') and entry.get('vector_svg'):
                from ..formats.psd.svg_links import prepared_vector
                vector = prepared_vector(entry['vector_svg'], canvas)
            resource_id = f'capture-{owner_id}-{pixel_id}-{colour_id[:12]}'
            if vector:
                from ..runtime.grease_pencil_cache import recovered_render
                vector['prefer_vector_preview'] = recovered_render(entry, path)
                resource_id += '-' + vector['identity']
                if vector['prefer_vector_preview']:
                    resource_id += '-vector-preview'
            if filter_mode == 'OFF':
                resource_id += f'-sample-{frame}'
            if resource_id not in resources_by_id:
                resources_by_id[resource_id] = ArtworkResource(
                    resource_id, str(path), 'raster', width, height,
                    precision=colour['precision'], colour=colour,
                    exact_identity='decoded-rgba-sha256:' + pixel_id,
                    metadata={'integrity_sha256': digest, 'source_file': str(path),
                              'source_scene': job.get('source_scene', ''),
                              'source_identity': key[0],
                              **({'psd_vector': vector} if vector else {})})
            next_end = frame + sample_duration(numbers, index, end + 1)
            semantic = dict(resource_id=resource_id, exact_identity=pixel_id,
                            colour_identity=colour_id, visible=visible,
                            blend_mode=blend, position=position,
                            opacity=opacity * float(authored.get('frameOpacity', 1)),
                            layer_id=layer.id, group_id=layer.group_id,
                            group_blend_mode=(group_by_id[layer.group_id].blend_mode
                                              if layer.group_id is not None else 'normal'), group_opacity=1.0,
                            group_visible=group_visible, dimensions=(width, height),
                            trim_registration=(0, 0),
                            metadata={'vector_identity': vector['identity'] if vector else '',
                                      'group_visibility': {name: group_states.get(name, True)
                                                           for name in dict.fromkeys((*group_path, *group_states))}})
            exposure_state_identity(semantic)
            rows.append(dict(semantic, start=frame, end=next_end,
                             source_start=frame, capture_frame=frame, blank=blank))
        layers[layer.order] = replace(layer, blend_mode=base_blend)
        decisions = []
        if apply_tolerance:
            with stage("sequence_analysis"):
                from . import shared_sequence
                rows, decisions = shared_sequence.apply(
                    job.get('_shared_sequence'), rows, resources_by_id, frame_by_number, layer, canvas, options,
                    lambda: apply_tolerant_rows(rows, resources_by_id, frame_by_number,
                                                layer, canvas, options, read_evidence=read_evidence),
                    read_evidence=read_evidence)
            sequence_report.append({'layer': layer.name, 'layer_id': layer.id, 'samples': decisions})
        collapsed = rows if filter_mode == 'OFF' else coalesce_holds(rows)
        exposures = [Exposure(row['start'], row['end'], row['resource_id'],
                              source_start=row['source_start'], position=row['position'],
                              opacity=row['opacity'], visible=row['visible'],
                              exact_identity=row['exact_identity'],
                              approximation=any(sample.get('approximate') for sample in rows
                                                if row['start'] <= sample['capture_frame'] < row['end']),
                              metadata={'capture_frames': [sample['capture_frame'] for sample in rows
                                                          if row['start'] <= sample['capture_frame'] < row['end']],
                                        'approximated_frames': [sample['capture_frame'] for sample in rows
                                                                if sample.get('approximate') and
                                                                row['start'] <= sample['capture_frame'] < row['end']],
                                        'capture_source_identity': key[0],
                                        'group_visibility': row['metadata']['group_visibility'],
                                        'blank': row['blank']})
                     for row in collapsed]
        tracks.append(AnimationTrack('track-' + layer.id, layer.id, layer.name,
                                     layer.order, tuple(exposures),
                                     metadata={'filter_mode': filter_mode,
                                               'approximate_reuse': 'applied' if apply_tolerance else 'not-attempted'}))
    referenced = {e.resource_id for t in tracks for e in t.exposures if e.resource_id}
    resources_by_id = {key: value for key, value in resources_by_id.items() if key in referenced}
    fps_base = Fraction(str(job.get('source_fps_base', 1))).limit_denominator(100_000)
    rate = (Fraction(job['source_fps']) / fps_base if job.get('source_fps') else
            Fraction(str(job.get('frame_rate', 24))).limit_denominator(1_000_000))
    document = AnimationDocument(
        id='capture-' + hashlib.sha256(str(job.get('dest', '')).encode()).hexdigest()[:16],
        width=int(canvas[0]), height=int(canvas[1]), fps=rate,
        source_range=FrameRange(start, end + 1, step),
        playback_range=FrameRange(start, end + 1),
        groups=tuple(groups), layers=tuple(layers), tracks=tuple(tracks),
        resources=tuple(resources_by_id.values()), frame_step=step,
        blender_fps=job.get('source_fps'), blender_fps_base=fps_base,
        provenance={'kind': 'retained-handoff-capture',
                    'document_name': str(job.get('native_document_name') or Path(job.get('dest') or 'Document').stem),
                    'source_scene': job.get('source_scene', ''),
                    'native_colour': job.get('native_colour', {}),
                    'source_file': job.get('source_file', ''),
                    'colour_and_trim_policy': 'display-png-full-canvas-only',
                    'frame_rate_origin': 'job float; original fps/fps_base unavailable',
                    'filter_mode': filter_mode,
                    'approximate_reuse': 'applied' if apply_tolerance else 'not-attempted',
                    'native_sequence_decisions': sequence_report},
    )
    trim = job.get('trim_empty_pixels', job.get('native_trim', False))
    media_format = job.get('native_media_format','AUTO')
    if trim or (depth == 32 and media_format in ('AUTO','EXR16')) or (depth == 16 and media_format == 'PNG8'):
        if preparation_directory is None:
            raise ValueError('Native trim requires a controlled preparation directory')
        from .native_trim import trim_document
        document = trim_document(document, Path(preparation_directory)/'native-trim',
                                 job.get('artwork_padding', job.get('native_trim_padding', 0)),
                                 trim_gp_proxies=job.get('native_configuration') == 'VSE_BAKED',
                                 crop=trim, media_format=media_format,
                                 shared_directory=job.get('_shared_native_media'),
                                 fixed_crop=bool(job.get('fixed_crop', False)))
    return document
