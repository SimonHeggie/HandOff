"""Resolve Blender path templates in a File Output name.

Blender 5 fills a new File Output node's file name with ``{blend_name}`` and
expands it only when it writes its own files. HandOff names its documents from
the same field, so the template has to be expanded here as well.
"""
import re

_FIELD = re.compile(r'\{\{|\}\}|\{([^{}:]*)(?::([^{}]*))?\}')
_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def has_template(text):
    return bool(text) and any(match.group(1) is not None for match in _FIELD.finditer(text))


def _format(value, spec):
    if isinstance(value, (int, float)) and spec:
        # Blender's number format: '#' digits, with an optional fraction ('###.##').
        whole, _, fraction = spec.partition('.')
        if set(whole + fraction) <= {'#'}:
            if fraction or isinstance(value, float) and '.' in spec:
                return f'{value:0{len(whole) + len(fraction) + 1}.{len(fraction)}f}'
            return f'{int(round(value)):0{len(whole)}d}'
    if isinstance(value, float):
        return f'{value:g}'
    return str(value)


def resolve(text, variables):
    """Expand ``{name}`` and ``{name:format}`` fields. Unknown fields expand to nothing."""
    def replace(match):
        if match.group(1) is None:
            return match.group(0)[0]
        value = variables.get(match.group(1).strip())
        return '' if value is None else _format(value, match.group(2) or '')
    return _FIELD.sub(replace, text or '')


def document_name(text, variables, fallback='Image'):
    """A usable document name from a File Output file name that may hold templates."""
    text = (text or '').strip()
    if has_template(text):
        text = _UNSAFE.sub('_', resolve(text, variables)).strip(' ._')
        if not text:
            text = _UNSAFE.sub('_', str(variables.get('blend_name') or '')).strip(' ._')
    return text or fallback


def blender_variables(bpy, node=None, scene=None):
    """Template variables as Blender defines them, read from the open project."""
    import os
    filepath = bpy.data.filepath
    scene = scene or getattr(bpy.context, 'scene', None)
    values = {'blend_name': os.path.splitext(os.path.basename(filepath))[0] if filepath else '',
              'blend_dir': os.path.dirname(filepath) if filepath else ''}
    if node is not None:
        values['node_name'] = node.name
    if scene is not None:
        render = scene.render
        scale = render.resolution_percentage / 100
        values.update(scene_name=scene.name, fps=render.fps / max(0.0001, render.fps_base),
                      resolution_x=int(render.resolution_x * scale),
                      resolution_y=int(render.resolution_y * scale),
                      camera_name=scene.camera.name if scene.camera else '')
    return values
