"""Native project names and collection-derived presentation metadata.

Legacy capture manifests store PSD palette names, not the original Blender
collection slot. Keep those mapped labels explicit instead of claiming exact
source-theme swatches. New native collection tags can take precedence.
"""
_PSD_TO_TAG = {'RED':'COLOR_01', 'ORANGE':'COLOR_02', 'YELLOW':'COLOR_03',
               'GREEN':'COLOR_04', 'BLUE':'COLOR_05', 'VIOLET':'COLOR_06',
               'MAGENTA':'COLOR_07', 'GRAY':'COLOR_08', 'GREY':'COLOR_08'}
_TAGS = {f'COLOR_{i:02d}' for i in range(1, 9)}


def document_name(document):
    name = str(document.provenance.get('document_name') or '').strip()
    return name or 'Document'


def colour_tag(metadata):
    native = str(metadata.get('collection_color_tag') or '').upper()
    if native in _TAGS:
        return native
    legacy = str(metadata.get('collection_color') or '').upper()
    if legacy in _TAGS:
        return legacy
    return _PSD_TO_TAG.get(legacy, 'NONE')


def group_tag(document, group):
    groups = {row.id: row for row in document.groups}
    while group is not None:
        tag = colour_tag(group.metadata)
        if tag != 'NONE':
            return tag
        group = groups.get(group.parent_id)
    return 'NONE'


def layer_tag(document, layer):
    # The effective layer metadata may include a removed .ungroup ancestor.
    direct = colour_tag(layer.metadata)
    if direct != 'NONE':
        return direct
    groups = {group.id: group for group in document.groups}
    return group_tag(document, groups.get(layer.group_id))


def group_path(document, layer):
    groups = {group.id: group for group in document.groups}
    parent = layer.group_id
    path = []
    while parent is not None:
        group = groups[parent]
        path.append(group.name)
        parent = group.parent_id
    return list(reversed(path))


def decorate_strip(strip, document, layer, *, track=None):
    strip.color_tag = layer_tag(document, layer)
    strip['handoff_layer_id'] = layer.id
    strip['handoff_collection_path'] = '/'.join(group_path(document, layer))
    if track is not None:
        strip['handoff_track_id'] = track.id


def default_png_depth(resources):
    """Keep high-precision artwork out of the 8-bit default render path."""
    return '16' if any(r.precision in ('uint16', 'float16', 'float32') for r in resources) else '8'
