"""Capture the ticked render passes of each layer into the job cache.

One temporary File Output per cache writes every pass in the cache's own format, so the
worker reads passes exactly like layers. Each pass takes the layer's alpha: light and
colour passes replace their alpha, data passes are masked by it, so a pass trims to the
same bounds as its layer.
"""
from ..exports.passes import (PASS_FILE_PREFIX, REST_NAME, is_deliverable, light_components,
                              pass_blend, pass_kind)


def render_layers_node(tree, socket, sources):
    """(Render Layers node, linked directly) for one File Output input, or (None, False)."""
    node = getattr(socket, 'node', None)
    seen = 0
    while node is not None and node.bl_idname == 'NodeReroute' and seen < 64:
        link = next((l for l in tree.links if l.to_socket == node.inputs[0]), None)
        socket = link.from_socket if link else None
        node = getattr(socket, 'node', None)
        seen += 1
    if node is not None and node.bl_idname == 'CompositorNodeRLayers':
        return node, socket.name == 'Image'
    sources = list(sources or ())
    if len(sources) != 1:
        return None, False
    scene, layer = sources[0]
    found = [n for n in tree.nodes if n.bl_idname == 'CompositorNodeRLayers'
             and n.scene == scene and n.layer == layer and not n.mute]
    return (found[0], False) if found else (None, False)


def pass_sockets(node):
    return [s for s in node.outputs if s.enabled and not getattr(s, 'is_unavailable', False)
            and is_deliverable(s.name)]


def capture(tree, original, folder, entries, manifest, cache_kind, save_as_render, new_helper,
            *, sources_of, plain=True, deconstruct=True, camera=None):
    """Add the pass File Output and its helpers; record each pass on its manifest entry.

    ``new_helper(node)`` marks a node as temporary. Returns the number of passes captured.
    """
    png = cache_kind.startswith('PNG')
    output = None
    count = 0

    def helper(idname, x, y):
        node = tree.nodes.new(idname)
        node.hide = True
        node.location = (x, y)
        new_helper(node)
        return node

    def with_alpha(source, alpha, mode, x, y):
        node = helper('CompositorNodeSetAlpha', x, y)
        node.inputs['Type'].default_value = mode
        tree.links.new(source, node.inputs['Image'])
        tree.links.new(alpha, node.inputs['Alpha'])
        return node.outputs['Image']

    def mix(kind, a, b, x, y):
        node = helper('ShaderNodeMix', x, y)
        node.data_type = 'RGBA'
        node.blend_type = kind
        node.clamp_result = False
        node.inputs[0].default_value = 1.0  # Factor (float)
        tree.links.new(a, node.inputs[6])  # A (colour)
        tree.links.new(b, node.inputs[7])  # B (colour)
        return node.outputs[2]  # Result (colour)

    def ensure_output():
        nonlocal output
        if output is not None:
            return output
        output = helper('CompositorNodeOutputFile', original.location.x + 120, original.location.y - 260)
        output.directory = str(folder)
        output.file_name = PASS_FILE_PREFIX
        output.format.media_type = 'IMAGE'
        if png:
            output.format.file_format = 'PNG'
            output.format.color_mode = 'RGBA'
            output.format.color_depth = cache_kind[3:]
            try:
                output.save_as_render = bool(save_as_render)
            except AttributeError:
                pass
            try:
                output.format.color_management = 'FOLLOW_SCENE'
            except (AttributeError, TypeError, ValueError):
                pass
        else:
            output.format.file_format = 'OPEN_EXR'
            output.format.color_mode = 'RGBA'
            output.format.color_depth = '32'
            output.format.exr_codec = 'ZIP'
            output.format.linear_colorspace_settings.name = 'Linear Rec.709'
        output.file_output_items.clear()
        return output

    def write(source, slug, colour):
        node = ensure_output()
        item = node.file_output_items.new('RGBA', slug)
        if png:
            if colour:
                try:
                    item.save_as_render = bool(save_as_render)
                except AttributeError:
                    pass
            else:
                # Data is stored as numbers, never through the view transform.
                item.override_node_format = True
                item.format.media_type = 'IMAGE'
                item.format.file_format = 'PNG'
                item.format.color_mode = 'RGBA'
                item.format.color_depth = cache_kind[3:]
                item.save_as_render = False
        tree.links.new(source, node.inputs[len(node.file_output_items) - 1])

    extension = '.png' if png else '.exr'
    for index, (entry, row) in enumerate(zip(entries, manifest)):
        if row.get('render_disabled'):
            continue
        node, direct = render_layers_node(tree, entry['socket'], sources_of(entry['socket']))
        if node is None:
            continue
        alpha = node.outputs.get('Alpha')
        sockets = pass_sockets(node)
        if alpha is None or not sockets:
            continue
        x, y = original.location.x - 900, original.location.y - 400 - 40 * index
        records = []

        def record(name, kind, source, colour, blend='normal'):
            nonlocal count
            slug = f'L{index:04d}_P{len(records):02d}_'
            write(source, slug, colour)
            records.append(dict(name=name, slug=PASS_FILE_PREFIX + slug, kind=kind, blend=blend,
                                dir=str(folder), extension=extension))
            count += 1

        for socket in (sockets if plain else ()):
            kind = pass_kind(socket.type)
            source = socket
            if png and socket.name == 'Depth' and camera is not None:
                # A picture of depth: near is white, far is black, across the camera's clip range.
                ranged = helper('ShaderNodeMapRange', x, y)
                ranged.clamp = True
                ranged.inputs['From Min'].default_value = float(camera.clip_start)
                ranged.inputs['From Max'].default_value = float(camera.clip_end)
                ranged.inputs['To Min'].default_value = 1.0
                ranged.inputs['To Max'].default_value = 0.0
                tree.links.new(socket, ranged.inputs['Value'])
                source = ranged.outputs['Result']
            elif png and socket.name == 'Normal':
                # The usual normal map encoding: -1..1 stored as 0..1.
                encoded = helper('ShaderNodeVectorMath', x, y)
                encoded.operation = 'MULTIPLY_ADD'
                encoded.inputs[1].default_value = (0.5, 0.5, 0.5)
                encoded.inputs[2].default_value = (0.5, 0.5, 0.5)
                tree.links.new(socket, encoded.inputs[0])
                source = encoded.outputs['Vector']
            mode = 'Replace Alpha' if kind == 'colour' else 'Apply Mask'
            record(socket.name, kind, with_alpha(source, alpha, mode, x + 200, y), kind == 'colour',
                   pass_blend(socket.name))

        additive_png = png and row.get('light_blend') == 'add'
        if deconstruct and direct and not additive_png:
            by_name = {s.name: s for s in sockets}
            components, _missing = light_components(by_name)
            values = [by_name[light] if colour is None else mix('MULTIPLY', by_name[light], by_name[colour], x + 100, y)
                      for _, light, colour in components]
            total = None
            for value in values:
                total = value if total is None else mix('ADD', total, value, x + 300, y)
            if total is not None:
                rest = mix('SUBTRACT', node.outputs['Image'], total, x + 400, y)
                # Display colours do not add up, so a PNG cache stores the running total
                # (remaining light, then each light added in turn); the worker keeps the
                # difference between neighbours, which adds up to the Combined image.
                running = rest
                for (name, _, _), value in zip(components, values):
                    if png:
                        running = mix('ADD', running, value, x + 450, y)
                    record(name, 'component', with_alpha(running if png else value, alpha, 'Replace Alpha', x + 200, y),
                           True, 'add')
                    if png:
                        records[-1]['running_total'] = True
                record(REST_NAME, 'rest', with_alpha(rest, alpha, 'Replace Alpha', x + 500, y), True)
        if records:
            row['passes'] = records
    return count
