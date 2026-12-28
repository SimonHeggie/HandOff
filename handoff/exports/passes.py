"""Render passes delivered with each layer.

Capture stores one image per ticked pass beside the layer's own cache, and records it
on the layer's manifest entry under ``passes``. Publication turns those records into
ordinary layer inputs so every writer handles them like any other layer:

    <Collection>/<Layer>                    the layer itself
    <Collection>/<Layer>_Passes/<Pass>      hidden pass layers, one per ticked pass

Deconstruct Combined replaces the layer with a group that rebuilds it from light:

    <Collection>/<Layer>/Combined           hidden original
    <Collection>/<Layer>/<Light>            one Add layer per light pass
    <Collection>/<Layer>/Remaining Light    what the ticked passes do not cover

This module has no Blender dependency.
"""
import re
from pathlib import Path

from ..core.layers import BLEND_SUFFIX, explicit_parts, image_layer_label, tags

GROUP_SUFFIX = '_Passes'
REST_NAME = 'Remaining Light'
COMBINED_NAME = 'Combined'
PASS_FILE_PREFIX = 'pass_'

# Never delivered as a pass: the layer itself, and sockets that are not pictures.
SKIPPED = ('Image', 'Alpha')
SKIPPED_PREFIXES = ('Crypto', 'Noisy ', 'Denoising ')
# Light = light pass x colour pass. Blender names the colour pass after the light family.
LIGHT_FAMILIES = ('Diffuse', 'Glossy', 'Transmission')
LIGHT_KINDS = ('Direct', 'Indirect')
LIGHT_ALONE = ('Volume Direct', 'Volume Indirect', 'Emission', 'Environment')
MULTIPLY_PASSES = ('Ambient Occlusion', 'Shadow')


def is_deliverable(name):
    return name not in SKIPPED and not name.startswith(SKIPPED_PREFIXES)


def pass_kind(socket_type):
    """'colour' for pictures of light or colour; 'data' for values and vectors."""
    return 'colour' if socket_type == 'RGBA' else 'data'


def pass_blend(name):
    return 'multiply' if name in MULTIPLY_PASSES else 'normal'


def light_components(available):
    """[(component name, light pass, colour pass or None)] that the ticked passes can rebuild,
    plus the light passes left out because their colour pass is not ticked."""
    available = list(available)
    found, missing = [], []
    for family in LIGHT_FAMILIES:
        colour = family + ' Color'
        for kind in LIGHT_KINDS:
            light = f'{family} {kind}'
            if light not in available:
                continue
            if colour in available:
                found.append((light, light, colour))
            else:
                missing.append(light)
    found.extend((name, name, None) for name in LIGHT_ALONE if name in available)
    return found, missing


def layer_path(entry):
    """Group path of a layer, as the stack builder will see it."""
    parts = explicit_parts(entry)
    if len(parts) == 1:
        parts = [p.strip() for p in entry.get('collection_path', '').split('/') if p.strip()] + parts
    return parts


def layer_mode(entry):
    match = BLEND_SUFFIX.search(entry['name'])
    return (match.group(1).lower() if match else None) or entry.get('light_blend') or 'normal'


def find_file(record, job, entry):
    """The retained image of one pass for this frame, or None."""
    folder = Path(record.get('dir') or job['dir'])
    if not folder.is_dir():
        folder = Path(job['dir'])
    extension = record.get('extension', '.png')
    slug = record['slug']
    matches = sorted(folder.glob(slug + '*' + extension))
    frame = entry.get('cache_frame', job.get('cache_frame'))
    if frame is not None:
        numbered = [path for path in matches
                    if (m := re.fullmatch(re.escape(slug) + r'(-?\d+)_?', path.stem)) and int(m[1]) == int(frame)]
        bare = folder / (slug + extension)
        matches = numbered or ([bare] if entry.get('unnumbered_frame') == frame and bare.is_file() else [])
    matches = [path for path in matches if path.stat().st_size]
    return matches[-1] if matches else None


def _synthetic(parent, parts, record, *, hidden, blend, label):
    return {'name': '/'.join(parts), 'slug': record.get('slug', parent.get('slug', '')),
            'collection_path': '', 'collection_colors': [],
            'source_view_layer': parent.get('source_view_layer', ''),
            'pass_of': parent['name'], 'pass_name': record.get('name', ''),
            'pass_kind': record.get('kind', ''), 'pass_blend': blend, 'pass_hidden': bool(hidden),
            'pass_file_label': label, 'vector_svg': '',
            **({'cache_frame': parent['cache_frame']} if 'cache_frame' in parent else {})}


def expand(job, inputs, notify=lambda text: None):
    """Insert pass layers after their layer. ``inputs`` and the result are (entry, path) pairs."""
    want_passes, want_light = bool(job.get('passes')), bool(job.get('deconstruct'))
    if not (want_passes or want_light) or job.get('flatten'):
        return list(inputs)
    only = want_passes and bool(job.get('passes_only'))
    want_light = want_light and not only
    out = []
    light_found = False
    for entry, path in inputs:
        records = entry.get('passes') or ()
        if only and not entry.get('pass_of') and (not records or entry.get('render_placeholder') or entry.get('render_disabled')):
            continue                                        # Passes Only: a layer with no passes has nothing to send
        if not records or entry.get('pass_of') or entry.get('render_placeholder') or entry.get('render_disabled'):
            out.append((entry, path))
            continue
        parts = layer_path(entry)
        label = image_layer_label(parts[-1])
        collection = [p for p in entry.get('collection_path', '').split('/') if p.strip()]
        if any('merge' in tags(component) for component in parts + collection):
            notify(f'{label}: passes are not added to a .merge Collection')
            if not only:
                out.append((entry, path))
            continue
        usable = []
        for record in records:
            if record.get('extension') != job.get('extension', '.png'):
                notify(f'{label}: retained passes were captured for another bit depth; render again to refresh them')
                usable = []
                break
            source = find_file(record, job, entry)
            if source is None:
                notify(f'{label}: pass {record["name"]} has no retained image for this frame')
                continue
            usable.append((record, source))
        light = [(r, s) for r, s in usable if r.get('kind') in ('component', 'rest')]
        plain = [(r, s) for r, s in usable if r.get('kind') in ('colour', 'data')]
        rebuilt = False
        light_found = light_found or any(r['kind'] == 'component' for r, _ in light)
        if want_light and any(r['kind'] == 'component' for r, _ in light) and any(r['kind'] == 'rest' for r, _ in light):
            if layer_mode(entry) != 'normal':
                notify(f'{label}: Deconstruct Combined needs a Normal blend layer; kept as one layer')
            elif entry.get('vector_svg'):
                notify(f'{label}: Deconstruct Combined applies to rendered layers, not vector artwork')
            else:
                rebuilt = True
                base = parts[:-1] + [label]
                out.append((dict(entry, name='/'.join(base + [COMBINED_NAME]), collection_path='',
                                 collection_colors=[], pass_hidden=True, pass_file_label=label,
                                 pass_of=entry['name']), path))
                components = [(r, s) for r, s in light if r['kind'] == 'component']
                rest = next((r, s) for r, s in light if r['kind'] == 'rest')
                below = rest[1]
                layers = []
                for record, source in components:
                    picture = increment(source, below) if record.get('running_total') else source
                    below = source
                    layers.append((_synthetic(entry, base + [record['name']], record, hidden=False, blend='add',
                                              label=f'{label}_Light_{record["name"]}'), picture))
                # Top to bottom: the last light added is on top, the remaining light at the bottom.
                out.extend(reversed(layers))
                out.append((_synthetic(entry, base + [REST_NAME], rest[0], hidden=False, blend='normal',
                                       label=f'{label}_{REST_NAME}'), rest[1]))
        if not rebuilt and not only:
            out.append((entry, path))
        if want_passes:
            group = parts[:-1] + [label + GROUP_SUFFIX]
            for record, source in plain:
                out.append((_synthetic(entry, group + [record['name']], record, hidden=not only,
                                       blend=record.get('blend', 'normal'),
                                       label=f'{label}_{record["name"]}'), source))
    if want_light and not light_found:
        notify('Deconstruct Combined: no light passes were found for this output. Tick the Diffuse, Glossy or '
               'Emission passes on the View Layers (View Layer properties, Passes) and render again.')
    if only and not out:
        raise ValueError('Passes Only: no render passes were found for this output. Tick passes on the View Layers '
                         '(View Layer properties, Passes) and render again.')
    return out


def increment(total, below):
    """What one light adds: this running total minus the one below it, as a PNG beside them.

    Both are display-colour PNGs of the same layer, so the differences of a stack add up
    to the top running total exactly (a channel that would go negative stays at zero).
    """
    import numpy as np
    from ..runtime.additive_light import _encode, _read
    total, below = Path(total), Path(below)
    target = total.parent / 'light' / total.name
    newest = max(total.stat().st_mtime_ns, below.stat().st_mtime_ns)
    if target.is_file() and target.stat().st_size and target.stat().st_mtime_ns >= newest:
        return target
    upper, depth = _read(total)
    lower, lower_depth = _read(below)
    if depth != lower_depth or upper.shape != lower.shape:
        raise ValueError(f'Deconstruct Combined: mismatched light captures {total.name} and {below.name}')
    result = upper.copy()
    result[..., :3] = np.clip(upper[..., :3].astype(np.int64) - lower[..., :3].astype(np.int64),
                              0, None).astype(upper.dtype)
    target.parent.mkdir(exist_ok=True)
    staged = target.with_name(target.name + '.writing')
    staged.write_bytes(_encode(result, depth, total))
    staged.replace(target)
    return target


def has_records(job):
    rows = [job, *job.get('oca_frames', ())]
    return any(entry.get('passes') for row in rows for entry in row.get('manifest', ()))
