"""Controlled native-export derivatives; retained capture files are read-only.

Reuse the established .merge pixel compositor and hierarchy. This is a bounded
full-canvas PNG preparation path, not a replacement for OCA publication.
"""
from pathlib import Path
import hashlib
import json

from ..core.layers import tags
from ..core.merge import collapse_merged_groups, grease_pencil_only, keep_as_grease_pencil
from ..core.blends import canonical_mode


def leaves(branch):
    for child in branch['children']:
        if child['kind'] == 'group':
            yield from leaves(child)
        else:
            yield child['item']


def prepare_merged_stack(stack, folder, canvas, depth, *, frame, decode, authored, offset, source_key):
    """Replace .merge groups with derived PNGs in a fresh private directory.

    Only operations already faithfully expressible by core.merge are admitted.
    More complex authored opacity, reference/mask and scheduled-motion cases
    fail explicitly rather than being flattened incorrectly.
    """
    from ..exports.pipeline import read_rgba
    from ..formats.oca.images import save
    from ..formats.oca.controls import visible, annotate_stack, check_merge_visibility
    definitions = {}

    def inspect(branch, path=(), inside=False):
        for i, child in enumerate(branch['children']):
            key = path + (i,)
            if child['kind'] == 'layer':
                item = child['item']
                if not inside and 'merge' in item['flags']:
                    raise ValueError('Native .merge requires a corresponding grouped collection or a verified singleton')
                continue
            merged = 'merge' in tags(child['raw'])
            if merged and not inside and grease_pencil_only(child):
                keep_as_grease_pencil(child)
                merged = False
            if merged and not inside:
                members = list(leaves(child))
                if not members:
                    raise ValueError('Empty native .merge group')
                colour_ids = set()
                for item in members:
                    entry = item['entry']
                    values = authored(entry)
                    if (item['flags'] & {'ref', 'reference', 'disabled'} or
                            entry.get('oca_vector_only') or
                            offset(entry) != (0, 0) or
                            float(values.get('opacity', 1)) != 1 or
                            float(values.get('frameOpacity', 1)) != 1 or
                            (values.get('blend', 'SOURCE') != 'SOURCE' and
                             canonical_mode(values['blend']) != canonical_mode(item['mode']))):
                        raise ValueError(f'Native .merge requires registered raster members without independent authored opacity, references or motion: {entry["name"]}')
                    w, h, _, _, colour_id, _ = decode(item['source'], depth, entry=entry)
                    if (w, h) != tuple(canvas):
                        raise ValueError('Native .merge requires full-canvas registered raster members')
                    colour_ids.add(colour_id)
                if len(colour_ids) != 1:
                    raise ValueError('Native .merge members use different colour contexts')
                keys = [source_key(item) for item in members]
                digest = hashlib.sha256(json.dumps([key, keys], sort_keys=True).encode()).hexdigest()
                psd_colors = members[0].get('psd_group_colors', [])
                # The merge replaces this group, retaining its own palette
                # and the surviving ancestor palette separately.
                group_depth = len(key) - 1
                psd_colour = next((c for c in reversed(psd_colors[:group_depth+1]) if c),
                                  members[0].get('psd_inherited_color', ''))
                definitions[key] = (digest, members[0]['source'], keys,
                                    all(visible(item['entry']) for item in members),
                                    psd_colors[:group_depth], psd_colour)
            inspect(child, key, inside or merged)
    inspect(stack)
    if not definitions:
        return stack
    annotate_stack(stack, {'ignoreHiddenLayers': False})
    check_merge_visibility(stack)
    # The established compositor reads full-canvas straight-alpha float data.
    def read_member(item):
        if depth == 32 and item['entry'].get('exr_alpha_association') == 'straight':
            from .native_exr import read
            return read(item['source']).astype('float32', copy=False)
        return read_rgba(Path(item['source']), source_depth=depth)

    collapse_merged_groups(stack, read_member, canvas)
    folder = Path(folder) / f'frame_{frame:+d}'
    folder.mkdir(parents=True, exist_ok=False)

    def materialize(branch, path=()):
        for i, child in enumerate(branch['children']):
            key = path + (i,)
            if child['kind'] == 'group':
                materialize(child, key)
            elif child['item'].get('merged'):
                digest, source, keys, is_visible, psd_colors, psd_colour = definitions[key]
                item = child['item']
                target = folder / ('merged_' + digest + ('.exr' if depth == 32 else '.png'))
                save(target, item.pop('pixels'), depth, source)
                item['source'] = target
                item['psd_group_colors'] = psd_colors
                item['psd_inherited_color'] = psd_colour
                item['entry'] = {'name': child['name'], 'slug': 'merged_' + digest,
                                 'source_identity': 'merge:' + digest,
                                 'oca_source_id': 'merge:' + digest,
                                 'oca_visible': is_visible, 'cache_colour_rgba': True,
                                 'native_merge_sources': keys}
    materialize(stack)
    return stack
