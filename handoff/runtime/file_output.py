"""Temporarily configure a native File Output while an owned capture runs."""
import re


def supported(node, raw):
    # File Output path templates and per-item formats can represent arbitrary
    # authored deliveries. Only claim simple, separate RGBA artwork files.
    return (not node.mute and not node.id_data.animation_data and
            node.format.media_type == 'IMAGE' and
            node.format.file_format != 'OPEN_EXR_MULTILAYER' and
            re.fullmatch(r'[\w .-]*', node.file_name) and
            all(re.fullmatch(r'[\w .-]+', name) and name not in ('.','..')
                and node.inputs[name].type == 'RGBA' for name, _ in raw))


def manage(node, folder, kind, save_as_render):
    fmt = node.format
    fields = ('file_format', 'color_mode', 'color_depth', 'color_management',
              'exr_codec', 'compression')
    values = {key:getattr(fmt, key) for key in fields}
    original = (node, node.directory, values, fmt.linear_colorspace_settings.name,
                [(item, item.override_node_format, item.save_as_render)
                 for item in node.file_output_items])
    try:
        fmt.file_format = 'OPEN_EXR' if kind == 'EXR32' else 'PNG'
        fmt.color_mode = 'RGBA'
        fmt.color_depth = '32' if kind == 'EXR32' else kind[3:]
        fmt.color_management = 'FOLLOW_SCENE'
        if kind == 'EXR32':
            fmt.exr_codec = 'ZIP'
            fmt.linear_colorspace_settings.name = 'Linear Rec.709'
        for item in node.file_output_items:
            item.override_node_format = False
            item.save_as_render = save_as_render
        if folder is not None:
            node.directory = str(folder)
    except Exception:
        restore(original)
        raise
    return original


def restore(original):
    node, directory, values, space, items = original
    node.directory = directory
    for key, value in values.items():
        if getattr(node.format, key) != value:
            setattr(node.format, key, value)
    if node.format.linear_colorspace_settings.name != space:
        node.format.linear_colorspace_settings.name = space
    for item, override, save_as_render in items:
        item.override_node_format = override
        item.save_as_render = save_as_render
