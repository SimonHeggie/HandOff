"""Collapse redundant HandOff-created vector blend envelopes in OCA 1.3.

An authored group remains a group. Only a one-child, same-name group
created solely by auto-promoting a vector layer blend can be removed.
The visual blend is transferred to the vector layer, and the now redundant
asset subdirectory is removed when its path is unambiguous.
"""
from pathlib import Path, PurePosixPath


def _can_collapse(group):
    if group.get('type') != 'grouplayer' or len(group.get('childLayers', [])) != 1:
        return False
    child = group['childLayers'][0]
    if child.get('type') != 'vectorlayer' or child.get('fileType') != 'svg':
        return False
    gmeta = group.get('meta', {})
    cmeta = child.get('meta', {}).get('handoff', {})
    if set(gmeta) != {'handoff'}:
        return False
    gmeta = gmeta['handoff']
    if set(gmeta) - {'sourceIdentity', 'autoPromotedBlend', 'originalName'}:
        return False
    mode = gmeta.get('autoPromotedBlend')
    if not mode or mode == 'normal' or group.get('blendingMode') != mode:
        return False
    if cmeta.get('sourceBlend') != mode or child.get('blendingMode') != 'normal':
        return False
    if group.get('name') != cmeta.get('originalName', child.get('name')):
        return False
    if group.get('passThrough') is not False:
        return False
    if float(group.get('opacity', 1)) != 1.0 or group.get('inheritAlpha', False):
        return False
    if group.get('reference', False) or group.get('visible', True) != child.get('visible', True):
        return False
    if group.get('label', -1) not in (-1, child.get('label', -1)):
        return False
    for key in ('position', 'width', 'height'):
        if group.get(key) != child.get(key):
            return False
    # Extra authored/extension attributes might carry independent group semantics.
    if set(group) - {'name','id','type','animated','fileType','frames','childLayers',
                      'blendingMode','passThrough','inheritAlpha','position','width',
                      'height','label','opacity','visible','reference','meta'}:
        return False
    if group.get('frames') or group.get('animated', False):
        return False
    return True


def collapse(document, project):
    """Modify staged OCA JSON and move assets inside project. Return count.

    Caller must invoke after optional OCA authoring overrides, before validation.
    """
    root = Path(project).resolve()
    if not root.is_dir():
        raise ValueError('OCA project directory is missing')
    changes = []
    moves = []

    def plan(nodes):
        for layer in nodes:
            if layer.get('type') != 'grouplayer':
                continue
            plan(layer.get('childLayers', []))
            if not _can_collapse(layer):
                continue
            child = layer['childLayers'][0]
            updates = []
            for frame in child.get('frames', []):
                filename = frame.get('fileName', '')
                if not filename:
                    continue
                path = PurePosixPath(filename)
                if path.is_absolute() or '..' in path.parts:
                    raise ValueError('Unsafe OCA asset path: ' + filename)
                # Remove only the redundant, same-named path component.
                if len(path.parts) >= 2 and path.parts[-2] == layer['name']:
                    new = PurePosixPath(*path.parts[:-2], path.parts[-1])
                    src = root.joinpath(*path.parts)
                    dst = root.joinpath(*new.parts)
                    if not src.is_file() or not src.resolve().is_relative_to(root):
                        raise ValueError('Expected OCA asset missing: ' + filename)
                    if dst.exists() or dst in (to for _, to in moves):
                        raise FileExistsError('Asset destination already exists: '+str(dst))
                    moves.append((src, dst))
                    updates.append((frame, str(new)))
            changes.append((nodes, layer, child, updates))

    plan(document.get('layers', []))
    for src, dst in moves:
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.replace(dst)
    for nodes, group, child, updates in changes:
        child['blendingMode'] = group['blendingMode']
        child.setdefault('meta', {}).setdefault('handoff', {})['collapsedAutoBlendGroup'] = group['meta']['handoff']['sourceIdentity']
        for frame, new in updates:
            frame['fileName'] = new
        nodes[nodes.index(group)] = child
    # Only staged OCA child asset folders, never the user-chosen OCA/ parent.
    for src, _ in moves:
        parent = src.parent
        while parent != root and parent.is_relative_to(root) and parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
            parent = parent.parent
    if changes:
        from .names import unique_layer_names
        unique_layer_names(document)
    return len(changes)
