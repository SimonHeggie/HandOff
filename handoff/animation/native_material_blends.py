"""Scene Contents material blending with ordinary Blender shader nodes.

A Scene Contents layer is an emissive plane in front of the artwork behind it. Its material
can only express results that are linear in the backdrop: ``backdrop * T(c) + E(c)``, where a
Transparent BSDF supplies ``T`` and an Emission shader supplies ``E``. With layer opacity ``a``
the result is ``backdrop * (1 - a + a*T) + a*E``, which matches the authored mode at any opacity.

Exact in scene-linear light over an opaque backdrop (Bluik-Plus uses the same Transparent and
Add Shader construction for Add and Multiply):

    normal      T = 0                 E = c
    add         T = 1                 E = c
    multiply    T = c                 E = 0
    screen      T = 1 - c             E = c
    hard_light  T = 1 - |2c - 1|      E = max(2c - 1, 0)

Modes whose result depends non-linearly on the backdrop (overlay, darken, lighten, ...) cannot
be reproduced by a surface shader. They use the closest exact mode above, chosen by measured
display-space error, and the export reports the substitution. The shared model keeps the
authored mode; substitutions belong to this receiver only, like the VSE Multiply rule.

Over a transparent backdrop the receiver follows Blender's own rendering: light from Add and
Screen is kept in premultiplied colour, and Multiply tints only what is behind it. Those areas
are documented differences from W3C compositing, which treats empty backdrop as Normal.
"""

EXACT = frozenset({'normal', 'add', 'multiply', 'screen', 'hard_light'})

# Closest exact mode, from the mean display-space error over all backdrop and layer values
# (runs/stabilization/03-scene-contents-blends/substitutes.json).
SUBSTITUTES = {
    'overlay': 'hard_light',
    'soft_light': 'hard_light',
    'linear_light': 'hard_light',
    'vivid_light': 'hard_light',
    'pin_light': 'hard_light',
    'darken': 'multiply',
    'color_burn': 'multiply',
    'linear_burn': 'multiply',
    'lighten': 'screen',
    'exclusion': 'screen',
    'color_dodge': 'add',
}


def scene_contents_blend(mode):
    """Return (material mode, notice or None) for an authored blend mode."""
    from ..core.blends import canonical_mode
    authored = canonical_mode(mode)
    if authored in EXACT:
        return authored, None
    if authored in SUBSTITUTES:
        used = SUBSTITUTES[authored]
        return used, (f'Scene Contents approximates {_label(authored)} with {_label(used)} in its material. '
                      f'A material cannot read the artwork behind it, which {_label(authored)} requires.')
    return 'normal', (f'Scene Contents has no material equivalent for {_label(authored)} and uses Normal.')


def effective_scene_contents_mode(layer, groups_by_id):
    """A Collection cannot isolate its members, so a group's mode applies to its Normal layers."""
    if layer.blend_mode != 'normal':
        return layer.blend_mode, None
    group_id = layer.group_id
    while group_id:
        group = groups_by_id[group_id]
        if group.blend_mode != 'normal':
            return group.blend_mode, group
        group_id = group.parent_id
    return 'normal', None


def _label(mode):
    return mode.replace('_', ' ').title()


def build_material_blend(bpy, material, color, alpha, mode):
    """Connect texture ``color`` and opacity-scaled ``alpha`` sockets to a blended surface."""
    nodes = material.node_tree.nodes
    links = material.node_tree.links
    output = next(node for node in nodes if node.type == 'OUTPUT_MATERIAL')
    transparent = nodes.new('ShaderNodeBsdfTransparent')
    transparent.location = (-280, 50)
    emission = nodes.new('ShaderNodeEmission')
    emission.location = (-280, 260)
    if mode == 'normal':
        mix = nodes.new('ShaderNodeMixShader')
        mix.location = (0, 170)
        links.new(color, emission.inputs['Color'])
        links.new(alpha, mix.inputs[0])
        links.new(transparent.outputs[0], mix.inputs[1])
        links.new(emission.outputs[0], mix.inputs[2])
        links.new(mix.outputs[0], output.inputs['Surface'])
        return
    if mode not in EXACT:
        raise ValueError(f'Scene Contents material mode is not exact: {mode}')

    def vector(operation, a, b=None, c=None, y=0, label=None):
        node = nodes.new('ShaderNodeVectorMath')
        node.operation = operation
        node.location = (-900, y)
        node.label = label or operation.title()
        for socket, value in zip(node.inputs, (a, b, c)):
            if value is None:
                continue
            if isinstance(value, (int, float)):
                socket.default_value = (value, value, value)
            else:
                links.new(value, socket)
        return node.outputs[0]

    def blend_with_opacity(base, term, y, label):
        node = nodes.new('ShaderNodeMix')
        node.data_type = 'RGBA'
        node.blend_type = 'MIX'
        node.location = (-560, y)
        node.label = label
        inputs = {socket.identifier: socket for socket in node.inputs}
        outputs = {socket.identifier: socket for socket in node.outputs}
        inputs['A_Color'].default_value = (*base, 1.0)
        links.new(alpha, inputs['Factor_Float'])
        links.new(term, inputs['B_Color'])
        return outputs['Result_Color']

    if mode == 'add':
        transmit, emit = None, color
    elif mode == 'multiply':
        transmit, emit = color, None
    elif mode == 'screen':
        transmit, emit = vector('SUBTRACT', 1.0, color, y=-100, label='1 - Colour'), color
    else:  # hard_light
        doubled = vector('MULTIPLY_ADD', color, 2.0, -1.0, y=-100, label='2 * Colour - 1')
        transmit = vector('SUBTRACT', 1.0, vector('ABSOLUTE', doubled, y=-250), y=-400, label='Backdrop scale')
        emit = vector('MAXIMUM', doubled, 0.0, y=-550, label='Added light')
    if transmit is not None:
        links.new(blend_with_opacity((1.0, 1.0, 1.0), transmit, -150, 'Backdrop scale with opacity'),
                  transparent.inputs['Color'])
    if emit is None:
        links.new(transparent.outputs[0], output.inputs['Surface'])
        nodes.remove(emission)
        return
    links.new(blend_with_opacity((0.0, 0.0, 0.0), emit, 300, 'Added light with opacity'), emission.inputs['Color'])
    add = nodes.new('ShaderNodeAddShader')
    add.location = (0, 170)
    links.new(transparent.outputs[0], add.inputs[0])
    links.new(emission.outputs[0], add.inputs[1])
    links.new(add.outputs[0], output.inputs['Surface'])


# View-layer attribute set on Scene Strip per-layer View Layers. The VSE applies the authored
# blend and layer opacity to each strip, so an isolated layer must render with plain alpha,
# while the document's Combined View Layer keeps the material blend for real-time viewing.
ISOLATED = 'handoff_isolated'


def isolation_factor(bpy, material):
    """Attribute node output: 1 in an isolated per-layer View Layer, 0 elsewhere."""
    nodes = material.node_tree.nodes
    node = nodes.get('Isolated Layer')
    if node is None:
        node = nodes.new('ShaderNodeAttribute')
        node.name = node.label = 'Isolated Layer'
        node.attribute_type = 'VIEW_LAYER'
        node.attribute_name = ISOLATED
        node.location = (-1250, -200)
    return node.outputs['Fac']


def gate_isolated_surface(bpy, material, color, alpha):
    """In isolated View Layers replace the blended surface with Normal (alpha over)."""
    nodes = material.node_tree.nodes
    links = material.node_tree.links
    output = next(node for node in nodes if node.type == 'OUTPUT_MATERIAL')
    blended = next(link.from_socket for link in links if link.to_socket == output.inputs['Surface'])
    transparent = nodes.new('ShaderNodeBsdfTransparent')
    transparent.location = (-280, -350)
    emission = nodes.new('ShaderNodeEmission')
    emission.location = (-280, -500)
    normal = nodes.new('ShaderNodeMixShader')
    normal.label = 'Normal (isolated)'
    normal.location = (0, -400)
    links.new(color, emission.inputs['Color'])
    links.new(alpha, normal.inputs[0])
    links.new(transparent.outputs[0], normal.inputs[1])
    links.new(emission.outputs[0], normal.inputs[2])
    gate = nodes.new('ShaderNodeMixShader')
    gate.label = 'Isolated Layer: Normal'
    gate.location = (130, 170)
    links.new(isolation_factor(bpy, material), gate.inputs[0])
    links.new(blended, gate.inputs[1])
    links.new(normal.outputs[0], gate.inputs[2])
    output.location = (360, 170)
    links.new(gate.outputs[0], output.inputs['Surface'])
