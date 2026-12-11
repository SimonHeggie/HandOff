"""One layered SVG for an animation: every frame stored per layer.

Each output layer holds one group per drawing ("Frame 0001", or "Frames 0001-0004"
when the drawing does not change). Only the first frame is visible, so the file opens
on frame one in Inkscape and other editors; hide and show frame groups to step through.
A drawing that returns later is a clone (<use>) of its first group, not a second copy.
Browsers also play the file: each group carries a discrete SMIL ``display`` animation,
which editors ignore.
"""
import copy
import hashlib
import re
from pathlib import Path
from xml.etree import ElementTree as ET

SVG = '{http://www.w3.org/2000/svg}'
INK = '{http://www.inkscape.org/namespaces/inkscape}'
XLINK = '{http://www.w3.org/1999/xlink}'
LABEL = INK + 'label'
OUTPUT = 'data-handoff-output-layer'
_VOLATILE = {'id', 'data-asset-frame'}


def _layers(root):
    """Output layers keyed by their label path (labels of the enclosing groups)."""
    parents = {child: parent for parent in root.iter() for child in parent}
    found, seen = {}, {}
    for element in root.iter(SVG + 'g'):
        if element.get(OUTPUT) != 'true':
            continue
        path, node = [], element
        while node is not None and node is not root:
            path.append(node.get(LABEL) or '')
            node = parents.get(node)
        key = tuple(reversed(path))
        index = seen.get(key, 0)
        seen[key] = index + 1
        found[key + (index,)] = element
    return found


def _content(layer):
    return [child for child in layer if child.tag not in (SVG + 'title', SVG + 'desc')]


def _signature(elements):
    def strip(node):
        clone = copy.deepcopy(node)
        for item in clone.iter():
            for key in list(item.attrib):
                if key in _VOLATILE:
                    del item.attrib[key]
        return ET.tostring(clone)
    return hashlib.sha256(b''.join(strip(e) for e in elements)).hexdigest()


def _prefix_ids(elements, prefix, used):
    """Give every ID in ``elements`` the frame prefix, unique across the whole document."""
    from .metadata import remap_references
    mapping = {}
    for element in elements:
        for node in element.iter():
            old = node.get('id')
            if old and old not in mapping:
                new, index = prefix + old, 2
                while new in used:
                    new, index = f'{prefix}{old}-{index}', index + 1
                used.add(new)
                mapping[old] = new
    remap_references(elements, mapping)
    return mapping


_REFERENCE = re.compile(r'url\(#([^)]*)\)')


def _references(node):
    """IDs one element refers to (href, path effects, url(#...) in any attribute)."""
    found = []
    for key, value in node.attrib.items():
        if key in ('href', XLINK + 'href', INK + 'path-effect'):
            found += [part[1:] for part in value.split(';') if part.startswith('#')]
        elif 'url(#' in value:
            found += _REFERENCE.findall(value)
    return found


def _self_contained(root, layer, used):
    """Bring everything a layer's drawing refers to inside it, so each frame is complete.

    A clone of artwork in another layer becomes a copy of that artwork; a resource outside
    the layer (gradient, filter, path effect) is copied once into a <defs> in the layer.
    Without this a merged frame would keep showing frame one's source or point at a lost
    ID (review v0.8.0). Copies get IDs unique in the document (``used``). Nested
    clones are resolved round by round; a clone that contains itself is refused.
    """
    from .metadata import remap_references
    index = {node.get('id'): node for node in root.iter() if node.get('id')}
    brought = {}

    def fresh(old):
        new, number = f'{old}-copy', 2
        while new in used:
            new, number = f'{old}-copy{number}', number + 1
        used.add(new)
        return new

    CHAIN = 'data-handoff-inline-chain'
    inlined = 0
    while True:
        content = _content(layer)
        parents = {child: parent for element in [layer] for parent in element.iter() for child in parent}
        inside = {node.get('id') for element in content for node in element.iter() if node.get('id')}
        pending = [(node, target) for element in content for node in element.iter()
                   for target in _references(node) if target not in inside and target in index]
        if not pending:
            for node in layer.iter():
                node.attrib.pop(CHAIN, None)
            return
        replaced = set()
        for node, target in pending:
            if node in replaced:
                continue   # href and xlink:href name the same source
            is_clone = (node.tag == SVG + 'use'
                        and (node.get('href') or node.get(XLINK + 'href')) == '#' + target)
            if not is_clone and target in brought:
                remap_references([node], {target: brought[target]})
                continue
            duplicate = copy.deepcopy(index[target])
            renamed = {item.get('id'): fresh(item.get('id')) for item in duplicate.iter() if item.get('id')}
            remap_references([duplicate], renamed)
            if not is_clone:
                defs = next((child for child in layer if child.tag == SVG + 'defs'
                             and child.get('data-handoff-frame-resources')), None)
                if defs is None:
                    defs = ET.SubElement(layer, SVG + 'defs', {'data-handoff-frame-resources': 'true'})
                defs.append(duplicate)
                brought[target] = renamed.get(target, target)
                remap_references([node], {target: brought[target]})
                continue
            # A clone: draw a copy in its place, with the clone's own offset and transform.
            # The chain lists the sources this copy sits inside; meeting one again is a cycle.
            chain, ancestor = [], node
            while ancestor is not None and ancestor is not layer:
                if ancestor.get(CHAIN):
                    chain = ancestor.get(CHAIN).split(' ')
                    break
                ancestor = parents.get(ancestor)
            if target in chain:
                raise ValueError('Animated SVG artwork has clones that contain themselves; use One SVG Per Frame')
            inlined += 1
            if inlined > 100000:
                raise ValueError('Animated SVG artwork has too many nested clones; use One SVG Per Frame')
            group = ET.Element(SVG + 'g', {k: v for k, v in node.attrib.items()
                                           if k not in ('href', XLINK + 'href', 'x', 'y', 'width', 'height')})
            x, y = float(node.get('x') or 0), float(node.get('y') or 0)
            transform = node.get('transform', '')
            if x or y:
                transform = (transform + f' translate({x:g},{y:g})').strip()
            if transform:
                group.set('transform', transform)
            group.set(CHAIN, ' '.join(chain + [target]))
            group.append(duplicate)
            parent = parents.get(node)
            if parent is None:
                continue
            position = list(parent).index(node)
            parent.remove(node)
            parent.insert(position, group)
            replaced.add(node)


SOURCES = '{urn:asset-parts:source:1}sources'


def _outer(document, layers):
    """Signature of the document without its layers' drawings (order, visibility, blends).
    Per-frame metadata (document title, source records) is not part of it."""
    clone = copy.deepcopy(document)
    for layer in _layers(clone).values():
        for child in _content(layer):
            layer.remove(child)
    for child in [c for c in clone if c.tag == SVG + 'title']:
        clone.remove(child)
    for parent in list(clone.iter()):
        for child in [c for c in parent if c.tag == SOURCES]:
            parent.remove(child)
    return _signature([clone])


def _sources(document):
    import json
    for element in document.iter(SOURCES):
        try:
            return json.loads(element.text or '{}').get('objects', [])
        except ValueError:
            return []
    return []


def _label(first, last):
    return f'Frame {first:04d}' if first == last else f'Frames {first:04d}-{last:04d}'


def _animate(group, spans, starts, duration):
    """Discrete display animation: inline during ``spans`` (frame indexes), none elsewhere.

    ``starts`` holds each sample's start as a fraction of the duration, so a frame step
    above one keeps the source timing."""
    times, values = [], []
    for index, start in enumerate(starts):
        visible = any(first <= index <= last for first, last in spans)
        value = 'inline' if visible else 'none'
        if not values or values[-1] != value:
            times.append(start)
            values.append(value)
    ET.SubElement(group, SVG + 'animate', {
        'attributeName': 'display', 'calcMode': 'discrete', 'repeatCount': 'indefinite',
        'dur': f'{duration:.6g}s', 'keyTimes': ';'.join(f'{t:.6g}' for t in times),
        'values': ';'.join(values)})


def merge_frames(paths, frames, frame_rate, destination):
    """Merge per-frame SVG documents (same layer structure) into ``destination``."""
    if not paths or len(paths) != len(frames):
        raise ValueError('Animated SVG needs one rendered document per frame')
    try:
        return _merge(paths, frames, frame_rate, destination)
    except RecursionError as exc:
        raise ValueError('Animated SVG artwork nests clones too deeply to store per frame; '
                         'use One SVG Per Frame') from exc


def _merge(paths, frames, frame_rate, destination):
    documents = [ET.parse(path).getroot() for path in paths]
    base = documents[0]
    layers = _layers(base)
    total = len(frames)
    steps = [b - a for a, b in zip(frames, frames[1:]) if b > a]
    step = min(steps) if steps else 1
    span = frames[-1] - frames[0] + step
    duration = span / max(float(frame_rate or 24), 1e-6)
    starts = [(frame - frames[0]) / span for frame in frames]
    outer = _outer(base, layers)
    outer_changed = False
    # Per layer: list of [signature, first index, last index, elements].
    runs = {key: [] for key in layers}
    for index, document in enumerate(documents):
        current = _layers(document)
        if set(current) != set(layers):
            raise ValueError('Animated SVG frames have different layer structures; use One SVG Per Frame')
        for layer in current.values():
            _self_contained(document, layer, {node.get('id') for node in document.iter() if node.get('id')})
        if index and _outer(document, current) != outer:
            outer_changed = True
        for key, layer in current.items():
            elements = _content(layer)
            signature = _signature(elements)
            sequence = runs[key]
            if sequence and sequence[-1][0] == signature and sequence[-1][2] == index - 1:
                sequence[-1][2] = index
            else:
                sequence.append([signature, index, index, elements])
    for key, layer in layers.items():
        for child in _content(layer):
            layer.remove(child)
    used = {node.get('id') for node in base.iter() if node.get('id')}
    renamed = {}   # frame index -> source document ID -> merged ID
    for number, (key, layer) in enumerate(layers.items()):
        first_group = {}
        spans = {}
        for signature, start, end, _ in runs[key]:
            spans.setdefault(signature, []).append((start, end))
        for signature, start, end, elements in runs[key]:
            name = _label(frames[start], frames[end])
            group = ET.SubElement(layer, SVG + 'g', {
                LABEL: name, 'data-handoff-frames': f'{frames[start]}-{frames[end]}'})
            if start:
                group.set('style', 'display:none')
            if signature in first_group:
                # The drawing returns: reference the group that already holds it.
                ET.SubElement(group, SVG + 'use', {'href': '#' + first_group[signature],
                                                   LABEL: name})
                _animate(group, [(start, end)], starts, duration)
                continue
            identifier = f'{layer.get("id") or f"layer{number}"}-f{frames[start]:04d}'
            while identifier in used or identifier + '-drawing' in used:
                identifier += '-2'
            used.update((identifier, identifier + '-drawing'))
            group.set('id', identifier)
            # Clones reference the inner drawing, which has no display state of its own.
            first_group[signature] = identifier + '-drawing'
            body = ET.SubElement(group, SVG + 'g', {LABEL: name + ' drawing', 'id': identifier + '-drawing'})
            copies = [copy.deepcopy(element) for element in elements]
            renamed.setdefault(start, {}).update(_prefix_ids(copies, f'f{frames[start]:04d}-', used))
            body.extend(copies)
            _animate(group, [(start, end)], starts, duration)
        if len(runs[key]) > 1 or total > 1:
            layer.set('data-handoff-frame-count', str(total))
    # Source records name the merged IDs, one record per stored drawing element.
    import json
    present = {node.get('id') for node in base.iter() if node.get('id')}
    records, seen = [], set()
    for start, mapping in sorted(renamed.items()):
        for record in _sources(documents[start]):
            merged = mapping.get(record.get('svg_id'), record.get('svg_id'))
            if merged in present and merged not in seen:
                seen.add(merged)
                records.append(dict(record, svg_id=merged))
    for element in base.iter(SOURCES):
        try:
            data = json.loads(element.text or '{}')
        except ValueError:
            data = {}
        data['objects'] = records
        element.text = json.dumps(data, ensure_ascii=False)
    base.set('data-handoff-frames', f'{frames[0]}-{frames[-1]}')
    base.set('data-handoff-frame-rate', f'{float(frame_rate or 24):.6g}')
    destination = Path(destination)
    staging = destination.with_name(destination.stem + '.writing.svg')
    try:
        ET.ElementTree(base).write(staging, encoding='utf-8', xml_declaration=True)
        staging.replace(destination)
    finally:
        staging.unlink(missing_ok=True)
    stored = sum(1 for sequence in runs.values() for run in sequence)
    unique = sum(len({run[0] for run in sequence}) for sequence in runs.values())
    return dict(frames=total, drawings=stored, unique=unique, outer_changed=outer_changed)
