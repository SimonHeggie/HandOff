"""Final pass shared by every SVG HandOff delivers (SVG, PSD Smart Objects, OCA cels).

Vector caches are written once at capture time; these choices belong to the
destination, so they are applied when a file is delivered:

* Blend modes are written for the target application (``svg_blend``). The
  authored mode stays in ``data-handoff-gp-blend`` / ``data-handoff-blend``.
* A Grease Pencil object with one drawing layer is written as the object
  itself. Its layer name (often Blender's "Converted Layer") stays as
  ``data-handoff-layer`` metadata.
* GP layer blends compose with everything drawn earlier in the same View
  Layer, as Blender's GP engine does, so a GP object is no longer an isolated
  group; the View Layer (or the file) is the isolation boundary.
"""
import re
from xml.etree import ElementTree as ET

from ...core.blends import svg_blend

SVG = '{http://www.w3.org/2000/svg}'
INK = '{http://www.inkscape.org/namespaces/inkscape}'
XLINK = '{http://www.w3.org/1999/xlink}'
LABEL = INK + 'label'
_SKIP = {SVG + 'title', SVG + 'desc', SVG + 'metadata'}
_GEOMETRY = ('transform', 'mask', 'clip-path', 'filter', 'display', 'visibility')


def _style(element):
    result = {}
    for part in (element.get('style') or '').split(';'):
        if ':' in part:
            key, value = part.split(':', 1)
            result[key.strip()] = value.strip()
    return result


def _set_style(element, values):
    text = ';'.join(f'{key}:{value}' for key, value in values.items())
    if text:
        element.set('style', text)
    elif 'style' in element.attrib:
        del element.attrib['style']


def _referenced_ids(root):
    found = set()
    for element in root.iter():
        for key, value in element.attrib.items():
            if key in ('href', XLINK + 'href') and value.startswith('#'):
                found.add(value[1:])
            elif 'url(#' in value:
                found.update(re.findall(r'url\(#([^)]*)\)', value))
    return found


def collapse_single_layers(root):
    """Write one-layer GP objects without their layer wrapper. Returns the count."""
    referenced = _referenced_ids(root)
    collapsed = 0
    for group in list(root.iter(SVG + 'g')):
        if group.get('data-handoff-object') is None or group.get('data-handoff-layer') is not None:
            continue
        content = [child for child in group if child.tag not in _SKIP]
        if len(content) != 1 or content[0].tag != SVG + 'g':
            continue
        layer = content[0]
        name = layer.get('data-handoff-layer')
        if (name is None or layer.get('id') in referenced or
                any(layer.get(key) for key in _GEOMETRY)):
            continue
        outer, inner = _style(group), _style(layer)
        if 'mix-blend-mode' in outer and 'mix-blend-mode' in inner:
            continue
        opacity = float(group.get('opacity', '1')) * float(layer.get('opacity', '1'))
        for key, value in layer.attrib.items():
            if key.startswith('data-handoff-') and key not in group.attrib:
                group.set(key, value)
        if opacity != 1:
            group.set('opacity', f'{opacity:.6g}')
        elif 'opacity' in group.attrib:
            del group.attrib['opacity']
        inner.pop('isolation', None)
        outer.pop('isolation', None)   # earlier caches isolated each object
        outer.update(inner)
        _set_style(group, outer)
        if layer.get(INK + 'highlight-color') and not group.get(INK + 'highlight-color'):
            group.set(INK + 'highlight-color', layer.get(INK + 'highlight-color'))
        position = list(group).index(layer)
        group.remove(layer)
        for offset, child in enumerate(list(layer)):
            group.insert(position + offset, child)
        own = group.get(LABEL) or group.get('data-handoff-object')
        for node in group.iter():
            if node is not group and node.get(LABEL) == name:
                node.set(LABEL, own)
        collapsed += 1
    return collapsed


def restore_single_layers(root):
    """Keep Single GP Layer Groups: give every one-layer GP object its layer group back,
    including objects an earlier encoder or capture already wrote without one."""
    restored = 0
    for group in list(root.iter(SVG + 'g')):
        name = group.get('data-handoff-layer')
        if group.get('data-handoff-object') is None or name is None:
            continue
        layer = ET.Element(SVG + 'g', {'data-handoff-layer': name, LABEL: name})
        for key in ('data-handoff-gp-blend', 'data-handoff-blend-approximation', 'opacity'):
            if key in group.attrib:
                layer.set(key, group.attrib.pop(key))
        del group.attrib['data-handoff-layer']
        style = _style(group)
        if 'mix-blend-mode' in style:
            _set_style(layer, {'mix-blend-mode': style.pop('mix-blend-mode')})
            _set_style(group, style)
        own = group.get(LABEL) or group.get('data-handoff-object')
        content = [child for child in group if child.tag not in _SKIP]
        position = list(group).index(content[0]) if content else len(group)
        for child in content:
            group.remove(child)
            layer.append(child)
            if child.get(LABEL) == own:
                child.set(LABEL, name)
        group.insert(position, layer)
        restored += 1
    return restored


def retarget_blends(root, target='INKSCAPE'):
    """Write each recorded blend for ``target``; returns approximated authored modes."""
    approximated = set()
    for element in root.iter():
        mode = element.get('data-handoff-gp-blend') or element.get('data-handoff-blend')
        style = _style(element)
        if element.get('data-handoff-object') is not None and element.get('data-handoff-layer') is None:
            # Earlier caches isolated each GP object; Blender blends across objects.
            if style.get('isolation') == 'isolate' and 'mix-blend-mode' not in style:
                style.pop('isolation')
                _set_style(element, style)
        if not mode:
            if style.get('mix-blend-mode') == 'plus-lighter' and target != 'WEB':
                element.set('data-handoff-blend', 'add')
                mode = 'add'
            else:
                continue
        css, approximate = svg_blend(mode, target)
        if css == 'normal':
            style.pop('mix-blend-mode', None)
        else:
            style['mix-blend-mode'] = css
        _set_style(element, style)
        if approximate:
            element.set('data-handoff-blend-approximation', css)
            approximated.add(str(mode))
        elif 'data-handoff-blend-approximation' in element.attrib:
            del element.attrib['data-handoff-blend-approximation']
    return approximated


def isolate_blends(scope, root=None):
    """Contain descendant blends inside ``scope`` (a View Layer or Collection group).

    Clones count: a <use> draws its referenced content, blends included, here."""
    if scope.tag == SVG + 'svg':
        return False
    index = {e.get('id'): e for e in root.iter() if e.get('id')} if root is not None else {}

    def blended_within(node, seen):
        for item in node.iter():
            if item is not scope and 'mix-blend-mode' in _style(item):
                return True
            target = (item.get('href') or item.get(XLINK + 'href') or '')[1:]
            if item.tag == SVG + 'use' and target in index and target not in seen:
                if blended_within(index[target], seen | {target}):
                    return True
        return False
    blended = blended_within(scope, frozenset())
    if blended:
        style = _style(scope)
        style['isolation'] = 'isolate'
        _set_style(scope, style)
    return blended


def readable_ids(root):
    """Name elements after their authored labels (Illustrator, Photoshop and
    PhotoCraft name layers from ``id``). References are updated."""
    used = {element.get('id') for element in root.iter() if element.get('id') and not element.get(LABEL)}
    mapping = {}
    for element in root.iter():
        old, label = element.get('id'), element.get(LABEL)
        if not old or not label:
            continue
        base = re.sub(r'[^A-Za-z0-9_.-]+', '_', label.strip()).strip('_') or 'artwork'
        if not re.match(r'[A-Za-z_]', base):
            base = '_' + base
        candidate, number = base, 2
        while candidate in used:
            candidate, number = f'{base}_{number}', number + 1
        used.add(candidate)
        mapping[old] = candidate
    from .metadata import remap_references
    remap_references([root], mapping)
    # The provenance manifest names elements by ID too.
    import json
    for sources in root.iter('{urn:asset-parts:source:1}sources'):
        try:
            data = json.loads(sources.text or '{}')
        except ValueError:
            continue
        for record in data.get('objects', ()):
            if record.get('svg_id') in mapping:
                record['svg_id'] = mapping[record['svg_id']]
        sources.text = json.dumps(data, ensure_ascii=False)
    return mapping


def finish(root, *, target='INKSCAPE', keep_layer_groups=False, names_from_labels=None):
    """Apply destination choices to an SVG tree in place. Returns approximated modes."""
    if keep_layer_groups:
        restore_single_layers(root)
    else:
        collapse_single_layers(root)
    approximated = retarget_blends(root, target)
    if names_from_labels or (names_from_labels is None and target == 'ILLUSTRATOR'):
        readable_ids(root)
    return approximated


def finish_bytes(payload, **options):
    root = ET.fromstring(payload)
    finish(root, **options)
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)
