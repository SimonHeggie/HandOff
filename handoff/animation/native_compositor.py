"""Opt-in, editable raster Scene Contents compositor backend.

R7 verified the alpha-pass technique. This module integrates it with the actual
publisher without silently selecting it for other receiving configurations.
"""
from dataclasses import replace
from .blend_reference import SEPARABLE

AOV = 'HandOffOpacity'
BACKEND = 'AOV_DISPLAY'


def validate_aov_document(document):
    if any(l.metadata.get('native_gp_candidate') for l in document.layers):
        raise ValueError('AOV raster Scene Contents cannot replace native GP; register GP first')
    if any(g.blend_mode not in SEPARABLE or g.opacity != 1 or not g.visible for g in document.groups):
        raise ValueError('Unsupported AOV group compositing state')
    if any(l.blend_mode not in SEPARABLE for l in document.layers):
        raise ValueError('Unsupported AOV layer blend')
    if len({t.layer_id for t in document.tracks}) != len(document.tracks):
        raise ValueError('AOV requires one track per logical layer')
    if any(r.kind != 'raster' or ((r.width, r.height) != (document.width, document.height)
           and (r.metadata.get('trim_canvas') != [document.width, document.height] or 'trim_origin' not in r.metadata))
           or r.precision not in ('uint8', 'uint16')
           or r.colour.get('interpretation') != 'display-referred-png'
           or r.colour.get('alpha_association') != 'straight' for r in document.resources):
        raise ValueError('AOV requires registered straight-alpha display PNG artwork')
    # The compositor traverses nested groups as units. Refuse groups whose
    # members interleave other layers rather than silently changing z-order.
    groups = {g.id: g for g in document.groups}
    ordered = sorted(document.layers, key=lambda l: l.order)
    for g in groups.values():
        indices = []
        for i, layer in enumerate(ordered):
            parent = layer.group_id
            while parent is not None:
                if parent == g.id:
                    indices.append(i)
                    break
                parent = groups[parent].parent_id
        if indices and indices != list(range(indices[0], indices[-1]+1)):
            raise ValueError(f'Interleaved group compositing is unverified: {g.name}')
    if not any(l.visible and not l.metadata.get('reference') for l in document.layers):
        raise ValueError('AOV requires at least one visible artwork layer')


def author_aov_scene(document, scene, media_directory, base_directory):
    import bpy
    from .blender_authoring import create_scene_contents
    from .native_blend_nodes import attach_layer_compositor
    validate_aov_document(document)
    normal = replace(document,
        layers=tuple(replace(l, blend_mode='normal') for l in document.layers),
        groups=tuple(replace(g, blend_mode='normal') for g in document.groups))
    create_scene_contents(normal, scene=scene, media_directory=media_directory,
                          base_directory=base_directory)
    scene.render.engine = 'CYCLES'   # This experimental route is defined for Cycles AOVs.
    scene.cycles.pixel_filter_type = 'BOX'
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    if hasattr(scene.cycles, 'use_adaptive_sampling'):
        scene.cycles.use_adaptive_sampling = False
    scene.view_settings.look = 'None'
    scene.render.dither_intensity = 0
    for obj in scene.objects:
        if obj.type != 'MESH' or not obj.get('handoff_layer_id'):
            continue
        for mat in obj.data.materials:
            tree = mat.node_tree
            nodes = tree.nodes
            emission = next(n for n in nodes if n.type == 'EMISSION')
            alpha = next(n for n in nodes if n.type == 'MATH')
            preview = next(n for n in nodes if n.type == 'OUTPUT_MATERIAL')
            # Material Preview uses Eevee: retain the original transparent
            # shader. Cycles gets the deterministic opaque emission + AOV.
            preview.target = 'EEVEE'
            preview.label = 'Transparent artwork preview (Eevee)'
            final = nodes.new('ShaderNodeOutputMaterial')
            final.target = 'CYCLES'
            final.is_active_output = True
            final.label = 'Compositor render input (Cycles)'
            final.location = (260, -120)
            tree.links.new(emission.outputs[0], final.inputs['Surface'])
            aov = nodes.new('ShaderNodeOutputAOV')
            aov.aov_name = AOV
            aov.location = (0, -180)
            tree.links.new(alpha.outputs[0], aov.inputs['Value'])
    attach_layer_compositor(bpy, scene, document, alpha_aov=AOV)
    scene['handoff_animation_document'] = document.to_json(indent=0)
    scene['handoff_compositor_backend'] = BACKEND
    return scene


def inspect_aov_scene(scene, document):
    validate_aov_document(document)
    if (scene.get('handoff_compositor_backend') != BACKEND or
            not scene.render.use_compositing or scene.render.engine != 'CYCLES'):
        raise ValueError('AOV render backend not retained')
    tree = scene.compositing_node_group
    expected = sum(l.visible and not l.metadata.get('reference') for l in document.layers)
    render_inputs = [n for n in tree.nodes if n.bl_idname == 'CompositorNodeRLayers']
    if len(render_inputs) != expected or any(AOV not in n.outputs for n in render_inputs):
        raise ValueError('AOV compositor inputs missing after reopen')
    materials = 0
    for obj in scene.objects:
        if obj.type != 'MESH' or not obj.get('handoff_layer_id'):
            continue
        for mat in obj.data.materials:
            tree = mat.node_tree
            eevee = tree.get_output_node('EEVEE')
            cycles = tree.get_output_node('CYCLES')
            if (eevee is None or cycles is None or eevee == cycles or
                    eevee.target != 'EEVEE' or cycles.target != 'CYCLES' or
                    not eevee.inputs['Surface'].is_linked or not cycles.inputs['Surface'].is_linked or
                    eevee.inputs['Surface'].links[0].from_node.type != 'MIX_SHADER' or
                    cycles.inputs['Surface'].links[0].from_node.type != 'EMISSION'):
                raise ValueError(f'Preview/render shader targets lost: {mat.name}')
            if not any(n.bl_idname == 'ShaderNodeOutputAOV' and n.aov_name == AOV
                       and n.inputs['Value'].is_linked for n in tree.nodes):
                raise ValueError(f'Opacity pass lost: {mat.name}')
            materials += 1
    return {'backend': BACKEND, 'render_inputs': len(render_inputs), 'materials': materials,
            'view_layers': len(scene.view_layers), 'preview': 'EEVEE transparent material; blend preview unverified'}
