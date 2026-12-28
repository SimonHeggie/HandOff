"""Selective source capture and publication through the authored compositor."""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from ..animation.camera import camera_context_reason, camera_reuse_reason, evaluated_view
from ..runtime.cache import resource_digest, verify_resource


def _linked_input(tree, socket):
    link = next((link for link in tree.links if link.to_socket == socket), None)
    return link.from_socket if link else None


def _static_material(material):
    from ..animation.analysis import has_effective_animation
    if material is None or not material.use_nodes or has_effective_animation(material):
        return False
    tree = material.node_tree
    if tree and has_effective_animation(tree):
        return False
    active = [node for node in tree.nodes if node.bl_idname == 'ShaderNodeOutputMaterial'
              and node.is_active_output]
    if len(active) != 1:
        return False
    surface = _linked_input(tree, active[0].inputs.get('Surface'))
    if not surface or surface.node.bl_idname != 'ShaderNodeEmission':
        return False
    emission = surface.node
    if len(tree.nodes) != 2 or any(socket.is_linked for socket in emission.inputs):
        return False
    return True


def _gp_material_is_static(material):
    """Accept only GP materials whose render inputs are time independent."""
    from ..animation.analysis import has_effective_animation
    if material is None or has_effective_animation(material):
        return False, 'Grease Pencil material has effective animation or is missing'
    tree = getattr(material, 'node_tree', None)
    if tree and has_effective_animation(tree):
        return False, 'Grease Pencil material node tree is animated'
    gp_style = getattr(material, 'grease_pencil', None)
    if gp_style:
        legacy_texture = getattr(gp_style, 'texture', None)
        if legacy_texture and (getattr(legacy_texture, 'type', '') != 'IMAGE' or
                               getattr(legacy_texture, 'image', None) is None):
            return False, 'Grease Pencil material uses an unsupported procedural texture'
        for texture in (legacy_texture, getattr(gp_style, 'stroke_image', None),
                        getattr(gp_style, 'fill_image', None)):
            image = getattr(texture, 'image', texture) if texture else None
            if image and getattr(image, 'source', 'FILE') in {'MOVIE', 'SEQUENCE'}:
                return False, 'Grease Pencil material uses a time-dependent image texture'
    if tree and len(tree.nodes):
        node_types = {node.bl_idname for node in tree.nodes}
        # Blender creates this inert default pair for some GP materials. It is
        # safe only when its sole connection is the standard surface output;
        # arbitrary links, groups, textures and procedural nodes stay unknown.
        if node_types != {'ShaderNodeBsdfPrincipled', 'ShaderNodeOutputMaterial'} or (
                len(tree.nodes) != 2 or len(tree.links) != 1 or
                not any(link.from_node.bl_idname == 'ShaderNodeBsdfPrincipled' and
                        link.to_node.bl_idname == 'ShaderNodeOutputMaterial' and
                        link.to_socket.name == 'Surface' for link in tree.links)):
            return False, 'Grease Pencil material shader nodes are outside the static subset'
    return True, 'Static Grease Pencil material inputs'


def _static_light_shader(light_data):
    """Prove a bounded, time-invariant light shader without depsgraph evaluation.

    This does not prove its rendered *contribution* is static if receiving
    geometry changes. The caller independently checks source geometry and
    other scene dependencies. Unknown shader nodes remain a render decision.
    """
    from ..animation.analysis import has_effective_animation

    if light_data is None:
        return False, 'Light datablock missing'
    if has_effective_animation(light_data):
        return False, 'Light datablock has animation or drivers'
    if not getattr(light_data, 'use_nodes', False):
        return True, 'Static non-node light datablock'
    tree = getattr(light_data, 'node_tree', None)
    if tree is None:
        return False, 'Node-based light has no accessible shader tree'
    if has_effective_animation(tree):
        return False, 'Light shader tree has animation or drivers'

    # Known constant-input shader primitives. External scene dependencies,
    # group nodes, textures, attributes, time-dependent sources and unknown
    # node types must not be accepted without additional analysis.
    allowed = {
        'ShaderNodeOutputLight', 'ShaderNodeEmission',
        'ShaderNodeRGB', 'ShaderNodeValue', 'ShaderNodeBlackbody',
        'ShaderNodeMath', 'ShaderNodeVectorMath', 'ShaderNodeLightFalloff',
        'ShaderNodeMixRGB', 'ShaderNodeMix', 'ShaderNodeHueSaturation',
        'ShaderNodeGamma', 'ShaderNodeBrightContrast',
    }
    nodes = list(tree.nodes)
    if not nodes:
        return False, 'Light shader tree is empty'
    for node in nodes:
        kind = node.bl_idname
        if kind not in allowed:
            return False, f'Unsupported light shader node: {kind}'
        if getattr(node, 'node_tree', None) is not None:
            return False, f'Light shader node {node.name} references another node tree'
        if getattr(node, 'object', None) is not None:
            return False, f'Light shader node {node.name} references a scene object'
        if getattr(node, 'image', None) is not None:
            return False, f'Light shader node {node.name} references an image'

    outputs = [node for node in nodes if node.bl_idname == 'ShaderNodeOutputLight'
               and getattr(node, 'is_active_output', True)]
    if len(outputs) != 1:
        return False, 'Light shader must have exactly one active output'
    surface = outputs[0].inputs.get('Surface')
    if surface is None:
        return False, 'Light shader output surface is unavailable'
    links = [link for link in tree.links if link.to_socket == surface]
    if len(links) != 1 or links[0].from_node.bl_idname != 'ShaderNodeEmission':
        return False, 'Light output is not a directly connected Emission shader'
    return True, 'Static bounded light shader graph (no animation/drivers)'


def _static_world(world):
    """Prove a static world shader from a deliberately bounded node subset."""
    from ..animation.analysis import has_effective_animation
    if world is None:
        return True, ''
    if has_effective_animation(world):
        return False, 'World settings are animated'
    tree = getattr(world, 'node_tree', None)
    if tree is None:
        return True, ''
    if has_effective_animation(tree):
        return False, 'World shader node tree is animated'
    allowed = {'ShaderNodeOutputWorld', 'ShaderNodeBackground', 'ShaderNodeTexCoord',
               'ShaderNodeMapping', 'ShaderNodeTexImage', 'ShaderNodeTexEnvironment',
               'ShaderNodeRGB', 'ShaderNodeValue', 'ShaderNodeRGBCurve', 'ShaderNodeMix',
               'ShaderNodeMixRGB', 'ShaderNodeTexNoise', 'ShaderNodeTexVoronoi',
               'ShaderNodeMath', 'ShaderNodeVectorMath', 'ShaderNodeSeparateColor',
               'ShaderNodeCombineColor', 'ShaderNodeGamma', 'ShaderNodeHueSaturation',
               'ShaderNodeBrightContrast'}
    for node in tree.nodes:
        if node.bl_idname == 'ShaderNodeTexCoord' and getattr(node, 'object', None):
            return False, 'World texture coordinates depend on an external object'
        if node.bl_idname not in allowed:
            return False, f'World shader uses unsupported node {node.bl_idname}'
        image = getattr(node, 'image', None)
        if image and getattr(image, 'source', 'FILE') in {'MOVIE', 'SEQUENCE'}:
            return False, 'World shader uses a time-dependent image texture'
    return True, 'Static world shader dependency subset'


def _external_handler_reason(scene, layer):
    """Reject only external callbacks that can affect this source's inputs.

    The known Blender-add-on callbacks in this project are tolerated only
    when their source-relevant controls are absent/disabled. Unknown handlers
    remain conservative failures.
    """
    import bpy
    source_objects = set(layer.objects)
    for handler_name in ('frame_change_pre', 'frame_change_post',
                         'depsgraph_update_post', 'render_init', 'render_pre',
                         'render_post', 'render_write', 'render_complete'):
        for handler in getattr(bpy.app.handlers, handler_name, ()):
            module = getattr(handler, '__module__', '')
            name = getattr(handler, '__name__', '')
            if module.startswith('handoff'):
                continue
            if module == 'bluik_plus.tex_anim' and name == 'update_image_handler':
                # Bluik updates Image Texture nodes carrying a non-empty
                # animation list. Check source materials and the world, not
                # unrelated datablocks elsewhere in the file.
                owners = [getattr(obj.data, 'materials', ()) for obj in source_objects]
                materials = {material for slots in owners for material in slots if material}
                if scene.world:
                    materials.add(scene.world)
                queue = [getattr(owner, 'node_tree', None) for owner in materials]
                visited = set()
                while queue:
                    tree = queue.pop()
                    if tree is None or tree.as_pointer() in visited:
                        continue
                    visited.add(tree.as_pointer())
                    for node in tree.nodes:
                        child = getattr(node, 'node_tree', None)
                        if child is not None:
                            queue.append(child)
                        images = getattr(node, 'duik_texanim_images', None)
                        if node.bl_idname == 'ShaderNodeTexImage' and images and len(images):
                            return (f'Bluik texture animation can change source material '
                                    f'{tree.name}/{node.name}')
                continue
            if module == 'bluik_plus.object_selector' and name == 'update_object_handler':
                for obj in bpy.data.objects:
                    selector = getattr(obj, 'bluik_object_selector', None)
                    if selector and getattr(selector, 'enabled', False):
                        if any(getattr(item, 'obj', None) in source_objects
                               for item in selector.objects):
                            return f'Bluik object selector can change visibility in {layer.name}'
                continue
            if module == 'bluik_plus.cam_linker' and name == 'update_camera_links':
                if any(getattr(item, 'target_rna', '')
                       for obj in scene.collection.all_objects
                       for item in getattr(obj, 'cam_linkers', ())):
                    return 'Bluik camera links can change source transforms or constraints'
                continue
            if 'dynamic_render_border_se' in module and name in {
                    'dynamic_border_handler', 'dynamic_border_render_pre'}:
                props = getattr(scene, 'dynamic_render_border_props', None)
                if props and getattr(props, 'enable', False):
                    return 'Dynamic Render Border changes the render region'
                continue
            # Render-cancel handlers do not alter a successfully rendered
            # image; they are deliberately outside the appearance gate.
            if handler_name == 'render_cancel':
                continue
            return (f'Unresolved external {handler_name} handler '
                    f'{module}.{name} may alter render inputs')
    return None


def _grease_pencil_data_profile(scene, gp_objects, frames):
    """Fast exact profile for GP data with no evaluated transform influences.

    This path reads GPv3's effective held drawing directly. It is valid only
    when objects/data/layers/materials have no animation, parenting,
    constraints or modifiers; all other cases use evaluated dependency-graph
    sampling in ``_grease_pencil_profile``.
    """
    from ..animation.analysis import (classify_grease_pencil_states, digest, has_effective_animation,
                                      matrix, _grease_pencil_drawing_signature)
    if has_effective_animation(scene):
        return None
    profiles = {}
    for obj in gp_objects:
        data = obj.data
        if (obj.parent or obj.constraints or obj.modifiers or
                has_effective_animation(obj) or has_effective_animation(data)):
            return None
        layers = list(data.layers)
        if any(getattr(layer, 'parent_group', None) or has_effective_animation(layer)
               for layer in layers):
            return None
        materials = list(data.materials)
        material_status = [_gp_material_is_static(material) for material in materials]
        rejected = next((status[1] for status in material_status if not status[0]), None)
        if rejected:
            return None

        drawing_hashes = {}
        states = []
        for frame in frames:
            drawing_records = []
            layer_appearance = []
            for gp_layer in layers:
                active = gp_layer.get_frame_at(int(frame))
                drawing = getattr(active, 'drawing', None) if active else None
                drawing_key = None
                if drawing is not None:
                    try:
                        pointer = drawing.as_pointer()
                    except (AttributeError, ReferenceError, RuntimeError):
                        pointer = id(drawing)
                    if pointer not in drawing_hashes:
                        drawing_hashes[pointer] = _grease_pencil_drawing_signature(drawing)
                    drawing_key = drawing_hashes[pointer]
                drawing_records.append({'layer': gp_layer.name,
                                        'keyframe': int(active.frame_number) if active else None,
                                        'drawing': drawing_key})
                layer_appearance.append({
                    'name': gp_layer.name, 'hide': bool(gp_layer.hide),
                    'opacity': float(gp_layer.opacity), 'blend': str(gp_layer.blend_mode),
                    'use_lights': bool(gp_layer.use_lights),
                    'use_masks': bool(gp_layer.use_masks),
                    'use_viewlayer_masks': bool(gp_layer.use_viewlayer_masks),
                    'viewlayer_render': str(gp_layer.viewlayer_render),
                    'translation': list(gp_layer.translation),
                    'rotation': list(gp_layer.rotation), 'scale': list(gp_layer.scale),
                    'matrix_local': matrix(gp_layer.matrix_local),
                    'radius_offset': float(gp_layer.radius_offset),
                    'tint': list(gp_layer.tint_color),
                    'tint_factor': float(gp_layer.tint_factor),
                    'masks': [getattr(mask, 'name', '') for mask in gp_layer.mask_layers],
                })
            states.append({
                'frame': int(frame), 'object': obj.name,
                'drawings': drawing_records,
                'drawing_state': digest([(row['layer'], row['drawing']) for row in drawing_records]),
                'transform_state': digest(matrix(obj.matrix_world)),
                'appearance_state': digest({
                    'layers': layer_appearance,
                    'materials': [getattr(material, 'name_full', '') if material else None
                                  for material in materials],
                    'hide_render': bool(obj.hide_render),
                }),
                'world_matrix': matrix(obj.matrix_world),
            })
        changes = classify_grease_pencil_states(states)
        if changes['drawing_changed']:
            reason = 'DRAWING_CHANGED: effective GPv3 drawing content differs'
        elif changes['transform_changed']:
            reason = 'TRANSFORM_CHANGED: GP object placement differs'
        elif changes['appearance_changed']:
            reason = 'APPEARANCE_CHANGED: GP layer/material state differs'
        else:
            reason = 'STATIC: GPv3 drawings, transforms and appearance match'
        profiles[obj.name] = dict(
            classification=changes['classification'],
            drawing_changed=changes['drawing_changed'],
            transform_changed=changes['transform_changed'],
            appearance_changed=changes['appearance_changed'],
            samples=states, reason=reason)
    rejected = next((profile for profile in profiles.values()
                     if not profile['reason'].startswith('STATIC:')), None)
    return dict(eligible=rejected is None,
                reason=(rejected['reason'] if rejected else 'STATIC: all evaluated Grease Pencil sources match'),
                classification='STATIC' if rejected is None else rejected['classification'],
                objects=profiles, method='direct_static_gp_data')


def _low_memory_gp_profile(scene, layer, frames):
    """Un-evaluated GP evidence only; conservatively render every other source."""
    from ..animation.camera import _fixed_object_mount
    gp_objects = [obj for obj in layer.objects
                  if obj.type == 'GREASEPENCIL' and not obj.hide_render]
    if not gp_objects:
        return None, 'Low-memory preflight: non-GP source requires rendering'
    if scene.camera is None or not _fixed_object_mount(scene.camera):
        return None, 'Low-memory preflight: camera needs evaluated proof'
    profile = _grease_pencil_data_profile(scene, gp_objects, frames)
    if profile is None:
        return None, 'Low-memory preflight: rig/constraints/animation require rendering'
    return profile, ''


def _grease_pencil_profile(scene, layer, frames):
    """Evaluate GPv3 artwork, transform and appearance for requested frames."""
    import bpy
    from ..animation.analysis import grease_pencil_state, classify_grease_pencil_states
    gp_objects = [obj for obj in layer.objects if obj.type == 'GREASEPENCIL' and not obj.hide_render]
    if not gp_objects:
        return None
    direct_profile = _grease_pencil_data_profile(scene, gp_objects, frames)
    if direct_profile is not None:
        return direct_profile
    original_frame = scene.frame_current
    samples_by_object = {}
    try:
        for frame in frames:
            scene.frame_set(int(frame))
            with bpy.context.temp_override(scene=scene, view_layer=layer):
                depsgraph = bpy.context.evaluated_depsgraph_get()
                depsgraph.update()
                for obj in gp_objects:
                    samples_by_object.setdefault(obj.name, []).append(
                        grease_pencil_state(obj, frame, depsgraph))
    except Exception as exc:
        return dict(eligible=False, reason=f'GP evaluated-state capture failed: {exc}',
                    classification='UNKNOWN', samples={})
    finally:
        if scene.frame_current != original_frame:
            scene.frame_set(original_frame)

    profiles = {}
    for obj in gp_objects:
        states = samples_by_object.get(obj.name, [])
        changes = classify_grease_pencil_states(states)
        if changes['drawing_changed']:
            reason = 'DRAWING_CHANGED: effective Grease Pencil drawing content differs'
        elif changes['transform_changed']:
            reason = 'TRANSFORM_CHANGED: evaluated Grease Pencil placement or hierarchy differs'
        elif changes['appearance_changed']:
            reason = 'APPEARANCE_CHANGED: Grease Pencil layer or material state differs'
        elif obj.modifiers:
            reason = 'UNKNOWN: Grease Pencil modifiers are not yet validated for static reuse'
        elif any(getattr(layer_item, 'parent_group', None) for layer_item in obj.data.layers):
            reason = 'UNKNOWN: nested Grease Pencil layer groups are not yet validated'
        else:
            materials = list(obj.data.materials)
            material_status = [_gp_material_is_static(material) for material in materials]
            rejected = next((status[1] for status in material_status if not status[0]), None)
            reason = rejected or 'STATIC: evaluated Grease Pencil drawings, transforms and appearance match'
        profiles[obj.name] = dict(classification=changes['classification'],
                                  drawing_changed=changes['drawing_changed'],
                                  transform_changed=changes['transform_changed'],
                                  appearance_changed=changes['appearance_changed'],
                                  samples=states, reason=reason)
    rejected = next((profile for profile in profiles.values()
                     if not profile['reason'].startswith('STATIC:')), None)
    return dict(eligible=rejected is None,
                reason=(rejected['reason'] if rejected else 'STATIC: all evaluated Grease Pencil sources match'),
                classification='STATIC' if rejected is None else rejected['classification'],
                objects=profiles)


def _static_view_layer(scene, layer, frames=None, *, gp_profile=None):
    """Prove a narrow static case; return (eligible, reason)."""
    if os.environ.get('HANDOFF_LAB_SHARED_DEPENDENCIES') == '1':
        from .dependency_planner import shared_static_proof
        return shared_static_proof(scene, layer, list(frames or (scene.frame_current,)), gp_profile)
    import bpy
    from ..animation.analysis import has_effective_animation
    frames = list(frames or (scene.frame_current,))
    if has_effective_animation(scene):
        return False, 'Scene animation or drivers are present'
    if any(marker.camera for marker in scene.timeline_markers):
        return False, 'Timeline markers can change the active camera'
    if layer.material_override:
        return False, 'View Layer material overrides require fresh rendering'
    handler_reason = _external_handler_reason(scene, layer)
    if handler_reason:
        return False, handler_reason
    camera = scene.camera
    world_ok, world_reason = _static_world(scene.world)
    if not world_ok:
        return False, world_reason
    if getattr(scene.cycles, 'use_animated_seed', False):
        return False, 'Animated Cycles seed changes the rendered sample'
    if any(obj.hide_render and has_effective_animation(obj) for obj in layer.objects):
        return False, 'Animated render visibility is unresolved'
    objects = [obj for obj in layer.objects if obj != camera and not obj.hide_render]
    if gp_profile is None:
        gp_profile = _grease_pencil_profile(scene, layer, frames)
    if gp_profile and not gp_profile['eligible']:
        return False, gp_profile['reason']
    for obj in objects:
        # An Empty camera mount has no renderable surface. Collection
        # instancers can introduce artwork and stay outside this exception.
        if (obj == getattr(camera, 'parent', None) and obj.type == 'EMPTY'
                and obj.instance_type == 'NONE' and obj.instance_collection is None):
            continue
        is_gp = obj.type == 'GREASEPENCIL'
        if any(slot.link == 'OBJECT' for slot in obj.material_slots):
            return False, f'{obj.name} uses object-linked material overrides'
        if is_gp and any(getattr(item, 'parent', None) for item in obj.data.layers):
            return False, f'{obj.name} has externally parented Grease Pencil layers'
        if (has_effective_animation(obj) or obj.constraints or obj.parent or
                has_effective_animation(getattr(obj, 'data', None)) or obj.modifiers):
            if is_gp:
                # The GP profile compares effective drawings and evaluated
                # matrices at every requested frame. Parent/constraint/driver
                # motion is detected there; only a completely stable result
                # can pass.
                if gp_profile and gp_profile['eligible'] and not obj.modifiers:
                    continue
            return False, f'{obj.name} has animation, constraints, parenting or modifiers'
        if obj.type == 'MESH':
            shape_keys = getattr(obj.data, 'shape_keys', None)
            if shape_keys and shape_keys.animation_data:
                return False, f'{obj.name} shape keys are animated'
            if not obj.data.materials or any(not _static_material(mat) for mat in obj.data.materials):
                return False, f'{obj.name} has a material outside the static emission subset'
        elif obj.type == 'LIGHT':
            light_ok, light_reason = _static_light_shader(obj.data)
            if not light_ok:
                return False, f'{obj.name}: {light_reason}'
        elif is_gp:
            if not gp_profile or not gp_profile['eligible']:
                return False, gp_profile['reason'] if gp_profile else 'Grease Pencil state is unavailable'
        else:
            return False, f'{obj.name} uses unsupported {obj.type} rendering'
    if reason := camera_reuse_reason(scene, layer, frames):
        return False, reason
    return True, (gp_profile['reason'] if gp_profile else 'Static evaluated source subset')


def _held_drawing_frames(scene, layer, frames, profile):
    """Map held GP drawings to their first frame only for a proven static context."""
    if not profile or profile.get('method') != 'direct_static_gp_data':
        return {}
    if scene.render.use_motion_blur:
        return {}
    first_drawing = _grease_pencil_profile(scene, layer, frames[:1])
    if not _static_view_layer(scene, layer, frames, gp_profile=first_drawing)[0]:
        return {}
    first = {}
    references = {}
    for index, frame in enumerate(frames):
        state = tuple((row['drawing_state'], row['appearance_state'], row['transform_state'])
                      for obj in profile['objects'].values()
                      for row in [obj['samples'][index]])
        references[frame] = first.setdefault(state, frame)
    return references


def _rigid_translation_plan(scene, layer, frames):
    """Prove OCA cel-position-only reuse for a single emissive mesh.

    Evaluated camera-space matrices are sampled at every requested frame. The
    accepted case has invariant geometry/material/camera and a pure integer
    screen translation; parent and constraint evaluation is included in the
    evaluated object matrix and recorded for later reconstruction work.
    """
    import hashlib
    import bpy
    import numpy as np
    from ..animation.analysis import constraints, matrix, project

    if scene.animation_data:
        return None, 'Scene-level animation may affect the render'
    for handler_list in (bpy.app.handlers.frame_change_pre,
                         bpy.app.handlers.frame_change_post,
                         bpy.app.handlers.depsgraph_update_post):
        if any(not getattr(handler, '__module__', '').startswith('handoff')
               for handler in handler_list):
            return None, 'External frame/dependency handlers may change render inputs'
    camera = scene.camera
    if camera is None or camera.data.type != 'ORTHO':
        return None, 'Rigid reuse requires an orthographic camera'
    if scene.render.use_motion_blur or layer.material_override:
        return None, 'Shutter samples or material overrides require fresh rendering'
    from ..animation.analysis import has_effective_animation
    if any(has_effective_animation(candidate) and candidate.hide_render
           for candidate in layer.objects):
        return None, 'Animated render visibility is unresolved'
    world = scene.world
    if world and (world.animation_data or (world.node_tree and
            (world.node_tree.animation_data or {node.bl_idname for node in world.node_tree.nodes} -
             {'ShaderNodeBackground', 'ShaderNodeOutputWorld'}))):
        return None, 'World appearance is not in the static subset'
    if getattr(scene.cycles, 'use_animated_seed', False):
        return None, 'Animated Cycles seed changes rendered appearance'

    objects = [obj for obj in layer.objects if obj != camera and not obj.hide_render]
    meshes = [obj for obj in objects if obj.type == 'MESH']
    if len(meshes) != 1 or any(obj.type not in {'MESH', 'EMPTY'} for obj in objects):
        return None, 'Rigid reuse requires one mesh and only non-rendering Empty influences'
    obj = meshes[0]
    ancestors = set()
    parent = obj.parent
    while parent and parent not in ancestors:
        ancestors.add(parent)
        parent = parent.parent
    if any(candidate != obj and candidate not in ancestors and not (
            candidate == camera.parent and candidate.type == 'EMPTY' and
            candidate.instance_type == 'NONE' and candidate.instance_collection is None)
           for candidate in objects):
        return None, 'Other visible objects could occlude or affect the artwork'
    if (any(candidate.instance_type != 'NONE' for candidate in objects)
            or any(slot.link == 'OBJECT' for slot in obj.material_slots)
            or obj.modifiers or getattr(obj.data, 'animation_data', None) or
            getattr(obj.data, 'shape_keys', None) or
            not obj.data.materials or any(not _static_material(mat) for mat in obj.data.materials)):
        return None, 'Geometry or material appearance is outside the rigid static subset'
    if reason := camera_context_reason(scene):
        return None, reason
    # A parent/constraint is permitted only because the evaluated result below
    # is checked at every requested frame; its influence chain is retained.
    mesh = obj.data
    coords = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get('co', coords)
    geometry_hash = hashlib.sha256(coords.astype('<f4', copy=False).tobytes()).hexdigest()
    canvas = (int(scene.render.resolution_x * scene.render.resolution_percentage / 100),
              int(scene.render.resolution_y * scene.render.resolution_percentage / 100))
    old_frame, old_subframe = scene.frame_current, scene.frame_subframe
    samples = {}
    reference_linear = reference_depth = reference_camera = None
    try:
        for frame in frames:
            scene.frame_set(frame)
            with bpy.context.temp_override(scene=scene, view_layer=layer):
                depsgraph = bpy.context.evaluated_depsgraph_get()
                depsgraph.update()
                try:
                    view = evaluated_view(scene, depsgraph)
                except (RuntimeError, ReferenceError, ValueError) as exc:
                    return None, f'Camera evaluated state unavailable: {exc}'
                obj_eval = obj.evaluated_get(depsgraph)
            if obj_eval.hide_render:
                return None, f'{obj.name} visibility changes at frame {frame}'
            camera_world = np.asarray(view[0], dtype=np.float64)
            camera_projection = np.asarray(view[1], dtype=np.float64)
            transform = np.asarray(obj_eval.matrix_world, dtype=np.float64)
            camera_space = np.linalg.inv(camera_world) @ transform
            linear = camera_space[:3, :3]
            depth = float(camera_space[2, 3])
            if reference_linear is None:
                reference_linear = linear.copy()
                reference_depth = depth
                reference_camera = view
            elif (not np.allclose(linear, reference_linear, rtol=0.0, atol=1e-9) or
                  abs(depth-reference_depth) > 1e-9 or reference_camera != view):
                return None, f'{obj.name} changes projected shape, scale, orientation, depth or camera at frame {frame}'
            vp = camera_projection @ np.linalg.inv(camera_world)
            origin_px = project([(0, 0, 0)], vp @ transform, canvas)[0]
            shift = origin_px - samples.get(frames[0], {}).get('screen_origin_px', origin_px)
            pixel_delta = (float(shift[0]), float(shift[1]))
            rounded = tuple(int(round(value)) for value in pixel_delta)
            if any(abs(value-nearest) > 1e-7 for value, nearest in zip(pixel_delta, rounded)):
                return None, f'{obj.name} moves by a fractional screen pixel at frame {frame}'
            samples[frame] = dict(
                source_frame=int(frame), object=obj.name,
                world_matrix=matrix(transform), camera_space_matrix=matrix(camera_space),
                camera_matrix=matrix(camera_world), geometry_hash=geometry_hash,
                material_names=[mat.name for mat in mesh.materials if mat],
                pivot_local=[0.0, 0.0, 0.0], screen_origin_px=[float(v) for v in origin_px],
                screen_offset_px=list(rounded), hierarchy_influences=[
                    {'object': ancestor.name, 'world_matrix': matrix(ancestor.evaluated_get(depsgraph).matrix_world)}
                    for ancestor in ancestors], constraints=constraints(obj_eval))
    finally:
        if (scene.frame_current, scene.frame_subframe) != (old_frame, old_subframe):
            scene.frame_set(old_frame, subframe=old_subframe)
    if scene.render.engine == 'CYCLES' and any(
            sample['screen_offset_px'] != [0, 0] for sample in samples.values()):
        return None, ('Cycles pixel sampling can change edge samples after screen translation; '
                      'render required until target-image identity can be established')
    return samples, 'Evaluated rigid integer-pixel translation'


def _direct_source(tree, source_socket, scene, trace):
    resolved = source_socket
    visited = set()
    while getattr(getattr(resolved, 'node', None), 'bl_idname', '') == 'NodeReroute':
        node = resolved.node
        if node.as_pointer() in visited or not node.inputs:
            return None, None, 'Compositor reroute source is cyclic or incomplete'
        visited.add(node.as_pointer())
        resolved = _linked_input(tree, node.inputs[0])
        if resolved is None:
            return None, None, 'Compositor reroute has no linked source'
    node = getattr(resolved, 'node', None)
    if node is None or node.bl_idname != 'CompositorNodeRLayers':
        return None, None, 'Output branch is not a direct Render Layers output'
    if getattr(resolved, 'name', '') != 'Image':
        return None, None, 'Only the Render Layers Image pass is supported'
    sources = trace(tree, source_socket, default_scene=scene)
    if len(sources) != 1 or sources[0][0] != scene:
        return None, None, 'Output branch has multiple or external Render Layers sources'
    return (sources[0][1], dict(scene=scene.name, view_layer=sources[0][1],
                                node=node.name, pass_name=source_socket.name,
                                socket=getattr(source_socket, 'identifier', source_socket.name),
                                source_node=node.name, source_pass=resolved.name), None)


def _direct_layer_pass(tree, socket, scene):
    """Trace a File Output input through reroutes to one same-scene Render Layer."""
    resolved = _linked_input(tree, socket)
    visited = set()
    while resolved is not None and getattr(getattr(resolved, 'node', None), 'bl_idname', '') == 'NodeReroute':
        node = resolved.node
        if node.as_pointer() in visited or not node.inputs:
            return None
        visited.add(node.as_pointer())
        resolved = _linked_input(tree, node.inputs[0])
    node = getattr(resolved, 'node', None)
    if (node is None or node.bl_idname != 'CompositorNodeRLayers' or
            getattr(node, 'scene', None) not in (None, scene)):
        return None
    return dict(view_layer=node.layer, pass_name=resolved.name,
                node=node, source_socket=resolved)


def _independent_file_outputs(tree, outputs, scene):
    """Accept native File Output nodes only when each input is a direct pass."""
    mapping = {}
    for node in outputs:
        links = []
        for socket in node.inputs:
            if not socket.is_linked:
                continue
            source = _direct_layer_pass(tree, socket, scene)
            if source is None:
                return None, f'Authored File Output {node.name!r} has a processed or multi-source input'
            links.append((socket, source))
        if not links:
            continue
        mapping[node] = links
    return mapping, None


def _plan(scene, session, tree, trace):
    # Fonts have no compositor image streams. All other enabled HandOff
    # destinations consume the same prepared cache sockets and can carry the
    # same safe direct-source reference independently.
    jobs = [job for job in session.get('jobs', [])
            if job.get('format') != 'FONTS' and job.get('manifest')]
    if not jobs:
        return None, 'No HandOff image-cache streams are available'
    for job in jobs:
        node = tree.nodes.get(job.get('node_name', ''))
        if node is None:
            return None, 'OCA File Output node is unavailable'
        pairs = []
        for socket in node.inputs:
            if not socket.is_linked:
                continue
            source = _linked_input(tree, socket)
            layer_name, source_info, reason = _direct_source(tree, source, scene, trace)
            pairs.append((socket.name, layer_name if not reason else None,
                          source_info if not reason else dict(reason=reason)))
        if len(pairs) != len(job['manifest']):
            return None, 'OCA output sockets changed after cache preparation'
        for entry, (name, layer_name, source_info) in zip(job['manifest'], pairs):
            entry['_scheduler_layer'] = layer_name
            entry['_scheduler_source'] = source_info
            entry['_scheduler_reuse_safe'] = layer_name is not None
            if entry.get('name') != name:
                return None, 'OCA socket order no longer matches the cache manifest'
    return jobs, None


def _cache_nodes(tree, session, jobs):
    nodes = []
    for name in session.get('temps', []):
        node = tree.nodes.get(name)
        if node is None:
            continue
        folder = str(Path(node.directory).resolve())
        matching = [job for job in jobs if str(Path(job['dir']).resolve()) == folder]
        if not matching:
            raise RuntimeError('Cannot map HandOff cache node to an export job')
        # Several destinations may share the same precision/colour cache.
        # The node and manifests have identical socket layouts in that case;
        # the first job is sufficient to activate its sockets for rendering.
        nodes.append((node, matching[0]))
    if not nodes:
        raise RuntimeError('HandOff prepared no compositor cache nodes')
    return nodes


def _native_output_fallback(scene, addon):
    """Reject only graph conditions that prevent preserving native outputs.

    Unknown compositor nodes remain in the authored graph and are evaluated
    normally. Their presence does not invalidate an independent cached
    Render Layers Image input; auxiliary passes keep their source layer live.
    """
    if scene.render.is_movie_format:
        return 'Native movie encoding requires a continuous animation render'
    if scene.render.image_settings.file_format == 'OPEN_EXR_MULTILAYER':
        return 'Native multilayer animation output requires the original Render Result passes'
    if scene.render.use_multiview:
        return 'Multiview sources require separate camera and pass identities'
    if scene.render.use_sequencer and scene.sequence_editor and scene.sequence_editor.strips:
        return 'Active sequencer strips require the original scene context'
    tree = addon.scene_tree(scene)
    if tree is None:
        return 'No compositor tree is available for output-preservation checks'
    for node in tree.nodes:
        if node.bl_idname == 'CompositorNodeRLayers':
            if (getattr(node, 'scene', None) not in (None, scene)):
                return f'Render Layers node {node.name!r} reads another scene'
    filepath = str(getattr(scene.render, 'filepath', '') or '').strip()
    has_composite = any(node.bl_idname in {'CompositorNodeComposite', 'NodeGroupOutput'} and
                        any(socket.is_linked for socket in node.inputs)
                        for node in tree.nodes)
    # With no connected Composite/group output, Blender's native animation
    # image is the active View Layer render result. That output can be
    # preserved by the same one-layer batch that owns the layer cache.
    if any(node.bl_idname == 'CompositorNodeOutputFile' and not node.mute and
           any(socket.is_linked for socket in node.inputs) for node in tree.nodes) and not scene.render.use_compositing:
        return 'Authored File Output nodes require compositing to be enabled'
    return None


def _source_cache_node(tree, directory, layer_name, source_nodes):
    """Create a temporary lossless cache for one layer's compositor Image inputs."""
    node = tree.nodes.new('CompositorNodeOutputFile')
    node.label = 'HandOff temporary static source cache'
    node.hide = True
    node.directory = str(directory)
    node.file_name = 'source_'
    node.format.media_type = 'IMAGE'
    node.format.file_format = 'OPEN_EXR'
    node.format.color_mode = 'RGBA'
    node.format.color_depth = '32'
    node.format.exr_codec = 'ZIP'
    for item in list(node.file_output_items):
        node.file_output_items.remove(item)
    slots = []
    for index, source in enumerate(source_nodes):
        slug = f'{layer_name}_{index:03d}_'
        node.file_output_items.new('RGBA', slug)
        socket = node.inputs[index]
        tree.links.new(source.outputs['Image'], socket)
        slots.append((source, slug))
    return node, slots


def _install_source_images(tree, node, slots, frame, directory):
    """Replace a proven static Render Layers image with its lossless EXR cache."""
    import bpy
    images = []
    for source, slug in slots:
        path = Path(directory) / f'source_{slug}{frame:04d}.exr'
        # Single-layer still renders use a frame-neutral File Output name in
        # Blender 5.3, while animation renders include the frame number.
        if not path.is_file():
            path = Path(directory) / f'source_{slug}.exr'
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError(f'Static source cache was not written: {path}')
        image = bpy.data.images.load(str(path), check_existing=False)
        images.append(image)
        image_node = tree.nodes.new('CompositorNodeImage')
        image_node.label = 'HandOff cached static source'
        image_node.image = image
        outgoing = [link for link in list(tree.links) if link.from_socket == source.outputs['Image']
                    and link.to_node != node]
        for link in outgoing:
            target = link.to_socket
            tree.links.remove(link)
            tree.links.new(image_node.outputs['Image'], target)
    return images


def _render_with_static_sources(scene, addon, render_operator, session, jobs,
                                eligibility, frames, schedule_started):
    """Render only changing layers while evaluating the original compositor.

    Static Render Layers Image outputs are first cached as full-float EXR,
    then substituted by Image nodes. The user's compositor and output nodes
    remain active for each final frame render. This path accepts only the
    conservative node/pass subset checked by ``_native_output_fallback``.
    """
    import bpy
    from . import layer_jobs

    tree = session['tree']
    original_nodes = set(tree.nodes)
    original_frame = scene.frame_current
    original_filepath = scene.render.filepath
    original_uses = {layer.name: bool(layer.use) for layer in scene.view_layers}
    original_links = [(link.from_socket, link.to_socket) for link in list(tree.links)]
    source_nodes = [node for node in tree.nodes if node.bl_idname == 'CompositorNodeRLayers'
                    and (getattr(node, 'scene', None) in (None, scene))]
    for node in source_nodes:
        if node.layer not in eligibility:
            eligibility[node.layer] = dict(kind='RENDER',
                reason='Native compositor source is not mapped to a HandOff OCA stream', transforms={})
    static_layers = [name for name, profile in eligibility.items() if profile['kind'] == 'STATIC']
    changing_layers = [name for name, profile in eligibility.items() if profile['kind'] != 'STATIC']
    if not changing_layers:
        addon.cleanup(scene, discard=False)
        return None, 'All sources are static; native animation outputs need a compositor-only frame writer'
    source_dir = Path(session['root']) / 'pre-render-source-exr'
    source_dir.mkdir(parents=True, exist_ok=True)
    cache_images = []
    cache_nodes = []
    output_file_nodes = [node for node in tree.nodes if node.bl_idname == 'CompositorNodeOutputFile']
    original_file_names = {node: node.file_name for node in output_file_nodes}
    original_item_names = {node: [item.name for item in node.file_output_items]
                           for node in output_file_nodes}
    records = []
    cache_first = frames[0]
    lifecycle_path = Path(session['root']) / 'pre-render-schedule.jsonl'

    def log(event, **details):
        from .memory import snapshot
        record = dict(time=time.time(), event=event, scene=scene.name,
                      memory=snapshot(), **details)
        with lifecycle_path.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(record, sort_keys=True) + '\n')
            handle.flush()

    def render_call(frame, layer_name, *, write_still):
        started = time.perf_counter()
        log('render.begin', frame=frame, view_layer=layer_name,
            pixel_area=_pixel_area(scene), write_still=bool(write_still))
        layer_jobs._INTERNAL_RENDER_SCENES.add(scene.as_pointer())
        cycle_stats = []
        def capture_stats(message, _unused=None):
            cycle_stats.append(str(message))
        bpy.app.handlers.render_stats.append(capture_stats)
        try:
            if layer_name is None:
                status = render_operator(scene=scene.name, write_still=write_still)
            else:
                status = render_operator(scene=scene.name, layer=layer_name,
                                         write_still=write_still)
        finally:
            try:
                bpy.app.handlers.render_stats.remove(capture_stats)
            except ValueError:
                pass
            layer_jobs._INTERNAL_RENDER_SCENES.discard(scene.as_pointer())
        if status is not None and 'CANCELLED' in status:
            raise RuntimeError(f'Blender cancelled frame {frame}' +
                               (f', View Layer {layer_name}' if layer_name else ''))
        samples = sum(bool(re.search(r'\bSample\s+0\s*/', text)) for text in cycle_stats)
        objects = sorted({match.group(1).strip() for text in cycle_stats
                          if (match := re.search(r'Synchronizing object\s*\|\s*(.+)$', text))})
        record = dict(frame=frame, view_layers=([layer_name] if layer_name else changing_layers),
                      elapsed_seconds=time.perf_counter()-started, pixel_area=_pixel_area(scene),
                      cycles_sample_sequences=samples, cycles_synchronized_objects=objects,
                      cycles_stats_events=len(cycle_stats), write_still=bool(write_still))
        records.append(record)
        log('render.complete', **record)
        return record

    try:
        # Cache a complete linear source for each proven-static View Layer.
        for layer_name in static_layers:
            nodes = [node for node in source_nodes if node.layer == layer_name and
                     node.outputs.get('Image') and node.outputs['Image'].is_linked]
            if not nodes:
                raise RuntimeError(f'Static View Layer {layer_name!r} has no linked Image source')
            scene.frame_set(cache_first)
            temp, slots = _source_cache_node(tree, source_dir, layer_name, nodes)
            cache_nodes.append(temp)
            # Suppress every user and HandOff File Output write during this
            # isolated source capture. The temporary EXR is the sole sink.
            saved = [(link.from_socket, link.to_socket) for link in list(tree.links)]
            for link in list(tree.links):
                if link.to_node.bl_idname == 'CompositorNodeOutputFile' and link.to_node != temp:
                    tree.links.remove(link)
            for layer in scene.view_layers:
                layer.use = (layer.name == layer_name)
            log('static_cache.begin', frame=cache_first, view_layer=layer_name,
                source_nodes=[node.name for node in nodes])
            render_call(cache_first, layer_name, write_still=False)
            for source, target in saved:
                if target.node.bl_idname == 'CompositorNodeOutputFile' and target.node != temp:
                    try:
                        tree.links.new(source, target)
                    except (RuntimeError, ValueError):
                        pass
            cache_images.extend(_install_source_images(tree, temp, slots, cache_first, source_dir))
            _release_render_result(bpy, log, frame=cache_first, view_layer=layer_name)
            tree.nodes.remove(temp)
            cache_nodes.remove(temp)
            log('static_cache.complete', frame=cache_first, view_layer=layer_name,
                cached_sources=len(slots), cache_format='OPEN_EXR_RGBA32')

        for frame in frames:
            scene.frame_set(frame)
            for layer in scene.view_layers:
                layer.use = bool(original_uses.get(layer.name, True) and layer.name in changing_layers)
            if not any(layer.use for layer in scene.view_layers):
                raise RuntimeError('No changing View Layer is enabled for the final compositor render')
            # Render Animation normally appends the frame number to every
            # destination. Still operators do not. Recreate Blender's native
            # scene filename, and add the frame suffix to File Output names
            # while preserving their per-slot channel names.
            scene_path = scene.render.frame_path(frame=frame)
            scene.render.filepath = os.path.splitext(scene_path)[0]
            for node in output_file_nodes:
                if node.name in session.get('temps', []):
                    for item in node.file_output_items:
                        item.name = original_item_names[node][list(node.file_output_items).index(item)] + f'{frame:04d}'
                else:
                    node.file_name = original_file_names[node] + f'{frame:04d}'
            try:
                render_call(frame, None, write_still=True)
                _release_render_result(bpy, log, frame=frame, view_layer='batched')
            finally:
                for node in output_file_nodes:
                    node.file_name = original_file_names[node]
                    for item, name in zip(node.file_output_items, original_item_names[node]):
                        item.name = name
                scene.render.filepath = original_filepath
            # The static layer is represented by the cached compositor Image
            # during rendering, but remains a valid export source. Capture its
            # normal enabled state so HandOff does not classify it as a
            # deliberately render-disabled layer.
            for layer in scene.view_layers:
                layer.use = original_uses.get(layer.name, True)
            for job in jobs:
                for entry in job['manifest']:
                    layer_name = entry.get('_scheduler_layer')
                    if (entry.get('_scheduler_reuse_safe') and layer_name in eligibility and
                            eligibility[layer_name]['kind'] == 'STATIC'):
                        entry['cache_frame'] = cache_first
                        if frame != cache_first:
                            entry['scheduled_reuse'] = 'REUSE_STATIC'
                    else:
                        entry.pop('cache_frame', None)
                        entry.pop('scheduled_reuse', None)
            addon._capture_oca_frame_work(scene)
            log('frame.captured', frame=frame,
                reused=[entry['slug'] for job in jobs for entry in job['manifest']
                        if entry.get('cache_frame') is not None and entry.get('scheduled_reuse')])

        # Restore the authored graph before deferred source analysis and worker
        # dispatch. Source Image links are restored exactly as found.
        for link in list(tree.links):
            tree.links.remove(link)
        for source, target in original_links:
            try:
                tree.links.new(source, target)
            except (RuntimeError, ValueError):
                pass
        addon.dispatch(scene)
        report = dict(frame_count=len(frames), render_invocations=len(records),
                      requested_view_layer_renders=sum(len(record['view_layers']) for record in records),
                      view_layer_renders=records, static_cache_layers=static_layers,
                      reused_static_layers={name: cache_first for name in static_layers},
                      reused_layers={name: cache_first for name in static_layers},
                      stream_eligibility={name: {'kind': profile['kind'], 'reason': profile['reason']}
                                          for name, profile in eligibility.items()},
                      grease_pencil_states={name: profile.get('grease_pencil', {})
                                            for name, profile in eligibility.items()
                                            if profile.get('grease_pencil')},
                      requested_pixel_area_total=sum(record['pixel_area'] * len(record['view_layers'])
                                                     for record in records),
                      render_operator_seconds=sum(record['elapsed_seconds'] for record in records),
                      elapsed_seconds=time.perf_counter()-schedule_started,
                      lifecycle_log=str(lifecycle_path))
        lifecycle_path.with_suffix('.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        log('schedule.complete', **report)
        return report, None
    except Exception as exc:
        log('schedule.failed', exception=repr(exc))
        addon.cleanup(scene, discard=False)
        raise
    finally:
        for link in list(tree.links):
            tree.links.remove(link)
        for source, target in original_links:
            try:
                tree.links.new(source, target)
            except (RuntimeError, ValueError):
                pass
        for node in cache_nodes:
            if tree.nodes.get(node.name):
                tree.nodes.remove(node)
        for node in list(tree.nodes):
            if node not in original_nodes:
                try:
                    tree.nodes.remove(node)
                except (RuntimeError, ReferenceError):
                    pass
        for node in output_file_nodes:
            if tree.nodes.get(node.name):
                node.file_name = original_file_names[node]
                for item, name in zip(node.file_output_items, original_item_names[node]):
                    item.name = name
        for image in cache_images:
            try:
                bpy.data.images.remove(image)
            except (RuntimeError, ReferenceError):
                pass
        for layer in scene.view_layers:
            layer.use = original_uses.get(layer.name, True)
        scene.render.filepath = original_filepath
        if scene.frame_current != original_frame:
            scene.frame_set(original_frame)


def _copy_rna_values(source, target):
    """Copy writable scalar/array RNA settings between equivalent groups."""
    for prop in source.bl_rna.properties:
        name = prop.identifier
        if name == 'rna_type' or prop.is_readonly or prop.type in {'POINTER', 'COLLECTION'}:
            continue
        try:
            setattr(target, name, getattr(source, name))
        except (AttributeError, TypeError, ValueError, RuntimeError):
            continue


def _iter_compositor_trees(root):
    """Yield each reachable compositor tree once, with its group-instance path."""
    visited = set()

    def walk(node_tree, path):
        pointer = node_tree.as_pointer()
        if pointer in visited:
            return
        visited.add(pointer)
        yield node_tree, path
        for node in node_tree.nodes:
            child = getattr(node, 'node_tree', None)
            if node.bl_idname == 'CompositorNodeGroup' and child is not None:
                yield from walk(child, path + (node.name,))

    yield from walk(root, ())


_FRAME_INDEPENDENT_COMPOSITOR_NODES = {
    'CompositorNodeRLayers', 'CompositorNodeOutputFile',
    'CompositorNodeComposite', 'NodeGroupOutput', 'NodeGroupInput',
    'CompositorNodeGroup', 'NodeReroute',
}


# These operations depend only on their input pixels, node properties and
# render dimensions. Other node types retain the source frame during replay.
_PIXEL_OPERATIONS = {
    'CompositorNodeAlphaOver', 'CompositorNodeAntiAliasing', 'CompositorNodeBilateralblur',
    'CompositorNodeBlur', 'CompositorNodeCombineColor', 'CompositorNodeDenoise',
    'CompositorNodeDilateErode', 'CompositorNodeHueSat', 'CompositorNodeImageCoordinates',
    'CompositorNodeInpaint', 'CompositorNodeInvert', 'CompositorNodeKuwahara',
    'CompositorNodeMaskToSDF', 'CompositorNodePremulKey', 'CompositorNodeRGB',
    'CompositorNodeRGBToBW', 'CompositorNodeRelativeToPixel', 'CompositorNodeSeparateColor',
    'CompositorNodeSetAlpha', 'CompositorNodeViewer', 'GeometryNodeMenuSwitch',
    'GeometryNodeSwitch', 'NodeFrame', 'ShaderNodeClamp', 'ShaderNodeCombineXYZ',
    'ShaderNodeMapRange', 'ShaderNodeMath', 'ShaderNodeMix', 'ShaderNodeSeparateXYZ',
    'ShaderNodeTexNoise', 'ShaderNodeTexVoronoi', 'ShaderNodeTexWhiteNoise',
    'ShaderNodeValue', 'ShaderNodeVectorMath', 'ShaderNodeVectorRotate',
}


def _can_defer_assembly(scene, tree):
    import bpy
    if scene.animation_data or any(
            not getattr(handler, '__module__', '').startswith('handoff')
            for name in ('frame_change_pre', 'frame_change_post', 'depsgraph_update_pre',
                         'depsgraph_update_post', 'render_init', 'render_pre', 'render_post',
                         'render_write', 'render_complete')
            for handler in getattr(bpy.app.handlers, name)):
        return False
    supported = _FRAME_INDEPENDENT_COMPOSITOR_NODES | _PIXEL_OPERATIONS
    return all(not group.animation_data and all(node.bl_idname in supported for node in group.nodes)
               for group, _ in _iter_compositor_trees(tree))


def _cached_compositor_frame_context(tree):
    """Return whether cached replay can own frame evaluation for this graph.

    Only the pass-through/output nodes used by the restricted cache fixture
    are proven frame-independent here. Animated node trees, time-dependent
    nodes, image sequences/movies, and unfamiliar effects require evaluating
    the source scene at each requested frame. The compositor is still replayed
    in a frame-set empty scene either way; this guard protects side effects
    and dependencies which may be tied to the original scene or its handlers.
    """
    for node_tree, path in _iter_compositor_trees(tree):
        group_path = '/'.join(path) or node_tree.name
        if getattr(node_tree, 'animation_data', None) is not None:
            return False, f'Animated compositor tree {group_path!r}'
        for node in node_tree.nodes:
            if node.bl_idname not in _FRAME_INDEPENDENT_COMPOSITOR_NODES | {'CompositorNodeImage'}:
                return False, (f'Compositor node {group_path}/{node.name} '
                               f'({node.bl_idname}) may depend on frame evaluation')
            if node.bl_idname == 'CompositorNodeImage':
                image = getattr(node, 'image', None)
                if image is None or getattr(image, 'source', 'FILE') != 'FILE':
                    return False, f'Animated or unresolved compositor image {group_path}/{node.name}'
    return True, 'Compositor graph uses the verified frame-independent subset'


def _source_frame_evaluation_required(current_frame, requested_frame, subframe,
                                      sources_to_capture, sequence_analysis_required,
                                      compositor_context_safe):
    """Decide whether the original scene must be advanced before capture/reuse."""
    frame_changed = (int(current_frame) != int(requested_frame) or
                     abs(float(subframe)) > 1e-9)
    if not frame_changed:
        return False
    return bool(sources_to_capture or sequence_analysis_required or
                not compositor_context_safe)


def _interface_socket(sockets, socket):
    """Resolve a group socket by stable interface identifier, then by name."""
    identifier = getattr(socket, 'identifier', '')
    return (next((candidate for candidate in sockets
                  if getattr(candidate, 'identifier', '') == identifier), None) or
            sockets.get(socket.name))


def _compositor_dependencies(root, *, diagnostics=None, progress=None,
                             max_states_per_output=50000,
                             max_group_contexts=10000, max_depth=256):
    """Trace each output's Render Layers dependencies through compositor groups.

    Shared subgraphs are memoized by source socket *and the complete group
    instance stack*. Two instances of the same node group therefore remain
    distinct when their external inputs differ. Active-path detection reports
    cycles instead of silently truncating them. Each output and group walk has
    explicit limits so malformed or pathological graphs fail conservatively.

    Node operations are treated conservatively: every linked input contributes.
    This records dependencies, not mathematical behavior; authored effects stay
    in Blender's graph and need no HandOff-specific evaluator.
    """
    dependencies = {}
    unresolved = []
    stats = {
        'output_count': 0,
        'group_contexts_visited': 0,
        'trace_states_expanded': 0,
        'memo_hits': 0,
        'cycle_count': 0,
        'max_trace_depth': 0,
        'outputs': {},
    }
    memo = {}
    incoming_cache = {}
    outputs = []
    output_walk_seen = set()
    output_walk_active_trees = set()
    output_walk_errors = []

    def ptr(value):
        try:
            return value.as_pointer()
        except (AttributeError, ReferenceError, RuntimeError):
            return id(value)

    def incoming(node_tree, socket):
        tree_key = ptr(node_tree)
        index = incoming_cache.get(tree_key)
        if index is None:
            index = {}
            for link in node_tree.links:
                if not getattr(link, 'is_valid', True):
                    continue
                index.setdefault(ptr(link.to_socket), []).append(link.from_socket)
            incoming_cache[tree_key] = index
        return index.get(ptr(socket), ())

    def report_unresolved(message):
        if message not in unresolved:
            unresolved.append(message)

    def enumerate_outputs(node_tree, contexts=(), path=()):
        context_key = tuple(ptr(instance) for instance in contexts)
        walk_key = (ptr(node_tree), context_key)
        if walk_key in output_walk_seen:
            return
        tree_key = ptr(node_tree)
        if tree_key in output_walk_active_trees:
            output_walk_errors.append(
                f"Recursive compositor group tree at {'/'.join(path) or node_tree.name!r}")
            return
        if stats['group_contexts_visited'] >= max_group_contexts:
            output_walk_errors.append(
                f"Compositor group traversal exceeded {max_group_contexts} group contexts at {'/'.join(path)}")
            return
        output_walk_seen.add(walk_key)
        output_walk_active_trees.add(tree_key)
        stats['group_contexts_visited'] += 1
        if progress and (stats['group_contexts_visited'] == 1 or
                         stats['group_contexts_visited'] % 25 == 0):
            progress('group_visit', group_path=list(path),
                     group_tree=node_tree.name,
                     group_context_count=stats['group_contexts_visited'])
        try:
            for node in node_tree.nodes:
                is_output = node.bl_idname in {
                    'CompositorNodeOutputFile', 'CompositorNodeComposite'} or (
                        node.bl_idname == 'NodeGroupOutput' and not contexts)
                if is_output:
                    for socket in node.inputs:
                        links = incoming(node_tree, socket)
                        if links:
                            key = '/'.join(path + (node.name, socket.name))
                            for source in links:
                                outputs.append((key, source, contexts, path))
                if node.bl_idname == 'CompositorNodeGroup':
                    child = getattr(node, 'node_tree', None)
                    if child is None:
                        output_walk_errors.append(
                            f"Group node {'/'.join(path + (node.name,))!r} has no node tree")
                        continue
                    enumerate_outputs(child, contexts + (node,), path + (node.name,))
        finally:
            output_walk_active_trees.remove(tree_key)

    enumerate_outputs(root)
    unresolved.extend(item for item in output_walk_errors if item not in unresolved)

    class _TraceLimit(Exception):
        pass

    for output_key, source_socket, contexts, output_path in outputs:
        state = {
            'expanded': 0,
            'memo_hits': 0,
            'cycles': 0,
            'max_depth': 0,
            'active': set(),
        }
        stats['output_count'] += 1
        if progress:
            progress('output_begin', output=output_key, stats=stats)

        def trace(socket, group_stack, group_path, depth=0):
            if depth > max_depth:
                report_unresolved(
                    f"Dependency depth exceeded {max_depth} while tracing {output_key!r} at {'/'.join(group_path)}")
                return {}
            node = socket.node
            context_key = tuple(ptr(item) for item in group_stack)
            marker = (ptr(socket), context_key)
            state['max_depth'] = max(state['max_depth'], depth)
            if marker in state['active']:
                state['cycles'] += 1
                stats['cycle_count'] += 1
                report_unresolved(
                    f"Compositor dependency cycle while tracing {output_key!r} at "
                    f"{'/'.join(group_path + (node.name, socket.name))}")
                return {}
            cached = memo.get(marker)
            if cached is not None:
                state['memo_hits'] += 1
                stats['memo_hits'] += 1
                return cached
            state['expanded'] += 1
            stats['trace_states_expanded'] += 1
            if state['expanded'] > max_states_per_output:
                raise _TraceLimit(
                    f"Dependency trace for {output_key!r} exceeded {max_states_per_output} states")
            if progress and (state['expanded'] == 1 or state['expanded'] % 500 == 0):
                progress('trace_progress', output=output_key,
                         current_node=node.name, current_socket=socket.name,
                         group_path=list(group_path),
                         visited_state_count=state['expanded'],
                         recursion_depth=depth)
            state['active'].add(marker)
            cycle_count_before = state['cycles']
            try:
                if node.bl_idname == 'CompositorNodeRLayers':
                    result = {(ptr(node), ptr(socket)): (node, socket, group_path)}
                elif node.bl_idname == 'NodeGroupInput':
                    if not group_stack:
                        report_unresolved(
                            f"Root compositor graph unexpectedly contains Group Input {node.name!r} "
                            f"while tracing {output_key!r}")
                        result = {}
                    else:
                        instance = group_stack[-1]
                        outer = _interface_socket(instance.inputs, socket)
                        if outer is None:
                            report_unresolved(
                                f"Group input {socket.name!r} in {node.id_data.name!r} has no "
                                f"parent interface socket while tracing {output_key!r}")
                            result = {}
                        else:
                            result = {}
                            for upstream in incoming(instance.id_data, outer):
                                parent_path = group_path[:-1] if group_path else ()
                                result.update(trace(upstream, group_stack[:-1], parent_path, depth + 1))
                elif node.bl_idname == 'CompositorNodeGroup':
                    child = getattr(node, 'node_tree', None)
                    if child is None:
                        report_unresolved(
                            f"Group node {node.name!r} has no node tree while tracing {output_key!r}")
                        result = {}
                    else:
                        group_outputs = [candidate for candidate in child.nodes
                                         if candidate.bl_idname == 'NodeGroupOutput' and
                                         getattr(candidate, 'is_active_output', True)]
                        inner = (_interface_socket(group_outputs[0].inputs, socket)
                                 if group_outputs else None)
                        if inner is None:
                            report_unresolved(
                                f"Group output {node.name}/{socket.name} has no matching internal "
                                f"output socket while tracing {output_key!r}")
                            result = {}
                        else:
                            result = {}
                            for upstream in incoming(child, inner):
                                result.update(trace(upstream, group_stack + (node,),
                                                    group_path + (node.name,), depth + 1))
                else:
                    result = {}
                    for input_socket in node.inputs:
                        for upstream in incoming(node.id_data, input_socket):
                            result.update(trace(upstream, group_stack, group_path, depth + 1))
            finally:
                state['active'].remove(marker)
            # Do not cache a result if a recursive edge made this branch
            # incomplete. The unresolved error will conservatively reject it.
            if state['cycles'] == cycle_count_before:
                memo[marker] = result
            return result

        try:
            found = trace(source_socket, contexts, output_path)
        except _TraceLimit as exc:
            found = {}
            report_unresolved(str(exc))
        dependencies.setdefault(output_key, {}).update(found)
        stats['outputs'][output_key] = {
            'visited_state_count': state['expanded'],
            'memo_hits': state['memo_hits'],
            'cycle_count': state['cycles'],
            'max_recursion_depth': state['max_depth'],
            'group_path': list(output_path),
        }
        if progress:
            completed_sources = [
                dict(scene=getattr(node, 'scene', None).name
                          if getattr(node, 'scene', None) else None,
                     view_layer=node.layer, render_layers_node=node.name,
                     node_tree=node.id_data.name, pass_name=socket.name,
                     socket_type=socket.type, group_path=list(group_path))
                for node, socket, group_path in found.values()]
            progress('output_complete', output=output_key, stats=stats,
                     output_dependencies=completed_sources,
                     unresolved=list(unresolved))

    result = {
        output: [dict(scene=getattr(node, 'scene', None).name
                           if getattr(node, 'scene', None) else None,
                      view_layer=node.layer, render_layers_node=node.name,
                      node_tree=node.id_data.name, pass_name=socket.name,
                      socket_type=socket.type, group_path=list(group_path))
                 for node, socket, group_path in sources.values()]
        for output, sources in dependencies.items()
    }
    if diagnostics is not None:
        diagnostics.clear()
        diagnostics.update(stats)
        diagnostics['unresolved_count'] = len(unresolved)
    return result, unresolved


def _cached_compositor_supported(scene, tree, *, dependency_result=None):
    """Check whether every reachable source pass can be captured losslessly."""
    trees = list(_iter_compositor_trees(tree))
    dependencies, unresolved = (dependency_result if dependency_result is not None
                                else _compositor_dependencies(tree))
    if unresolved:
        return 'Unresolved compositor dependency: ' + unresolved[0]
    required = {(item['node_tree'], item['render_layers_node'], item['pass_name'])
                for branches in dependencies.values() for item in branches}
    sources = [node for node_tree, _path in trees for node in node_tree.nodes
               if node.bl_idname == 'CompositorNodeRLayers' and
               any((node.id_data.name, node.name, socket.name) in required
                   for socket in node.outputs)]
    if not sources:
        return 'No Render Layers sources to cache'
    if not scene.render.use_compositing:
        return 'Compositor is disabled in Render settings'
    for node_tree, path in trees:
        for group in (node for node in node_tree.nodes
                      if node.bl_idname == 'CompositorNodeGroup'):
            if group.node_tree is None:
                return f"Compositor group {'/'.join(path + (group.name,))!r} has no node tree"
        if node_tree != tree:
            nested_outputs = [node.name for node in node_tree.nodes
                              if node.bl_idname == 'CompositorNodeOutputFile']
            if nested_outputs:
                return (f"Authored File Output node(s) {', '.join(nested_outputs)} inside "
                        f"compositor group {'/'.join(path)!r} require separate frame-path handling")
    for node in sources:
        if getattr(node, 'scene', None) not in (None, scene):
            return f"Cross-scene Render Layers source {node.name!r} requires coordinated scheduling"
        source_layer = scene.view_layers.get(node.layer)
        if source_layer is None or not source_layer.use:
            return f'Source View Layer {node.layer!r} is missing or disabled'
        if node.id_data != tree:
            return f"Render Layers {node.name!r} is inside a group; nested source capture is not yet supported"
        linked = {socket.name for socket in node.outputs
                  if socket.is_linked and
                  (node.id_data.name, node.name, socket.name) in required}
        unsupported = linked - {'Image', 'Alpha', 'Diffuse Color', 'Surface_Front', 'Surface_Back'}
        if unsupported:
            pass_name = sorted(unsupported)[0]
            consumers = sorted(output for output, branches in dependencies.items()
                               if any(item['node_tree'] == node.id_data.name and
                                      item['render_layers_node'] == node.name and
                                      item['pass_name'] == pass_name for item in branches))
            return (f"Render Layers {node.name!r} pass {pass_name!r} is unsupported; "
                    f"required by outputs {consumers or ['unresolved output branch']} (safe full-render fallback)")
        for socket in node.outputs:
            if socket.name not in linked:
                continue
            if socket.type not in {'RGBA', 'VALUE'}:
                return f"Render Layers {node.name!r} pass {socket.name!r} has unsupported socket type {socket.type}"
    return ''


def _restore_node_mutes(node_tree, original_mutes):
    """Restore node mute state through live tree lookups, never stale RNA refs.

    Blender can invalidate Python node wrappers as soon as a temporary node is
    removed. Holding those wrappers as dictionary keys and assigning through
    them later can segfault Blender instead of raising ``ReferenceError``.
    Node names are unique within a node tree, so snapshots use names and each
    restore resolves the current live node immediately before assignment.
    Removed temporary nodes are intentionally ignored.
    """
    for name, value in original_mutes.items():
        node = node_tree.nodes.get(name)
        if node is not None:
            node.mute = value


def _flat_pass_sink(tree, directory, stem, source_socket, *, pack_scalar=False):
    """Add one lossless flat RGBA32 EXR sink and return its expected path."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    source = source_socket
    if pack_scalar:
        pack = tree.nodes.new('CompositorNodeCombineColor')
        pack.mode = 'RGB'
        pack.label = 'HandOff temporary scalar pass packing'
        tree.links.new(source_socket, pack.inputs['Red'])
        pack.inputs['Green'].default_value = 0.0
        pack.inputs['Blue'].default_value = 0.0
        pack.inputs['Alpha'].default_value = 1.0
        source = pack.outputs['Image']
    node = tree.nodes.new('CompositorNodeOutputFile')
    node.label = 'HandOff temporary flat pass cache'
    node.directory = str(directory)
    node.file_name = stem
    node.format.media_type = 'IMAGE'
    node.format.file_format = 'OPEN_EXR'
    node.format.color_mode = 'RGBA'
    node.format.color_depth = '32'
    node.format.exr_codec = 'ZIP'
    node.file_output_items.clear()
    node.file_output_items.new('RGBA', stem)
    tree.links.new(source, node.inputs[0])
    return directory / f'{stem}{stem}_.exr'


def _pass_directory(root, layer_name, frame):
    slug = re.sub(r'[^A-Za-z0-9_.-]+', '_', layer_name).strip('._') or 'layer'
    directory = root / slug / f'{int(frame):04d}'
    directory.mkdir(parents=True, exist_ok=False)
    return directory


def _add_flat_passes(tree, source, directory, pass_types):
    paths = {}
    for name, socket_type in sorted(pass_types.items()):
        socket = source.outputs.get(name)
        if socket is None or socket.type != socket_type:
            raise RuntimeError(f'Missing typed source socket {source.layer}/{name}')
        # Each layer and frame already has a private directory.
        slug = re.sub(r'[^A-Za-z0-9_.-]+', '_', name).strip('._') or 'pass'
        paths[name] = _flat_pass_sink(tree, directory / slug, slug + '_', socket,
                                      pack_scalar=(socket_type == 'VALUE'))
    return paths


def _capture_batches(scene, sources, pass_types, budget):
    from .memory import batches
    # Reserve a float RGBA render buffer and a flat output buffer per pass.
    # Also count enabled renderer passes even if the compositor never reads them.
    def cost(name):
        layer = scene.view_layers[name]
        enabled = sum(bool(getattr(layer, key)) for key in layer.bl_rna.properties.keys()
                      if key.startswith('use_pass_') and key != 'use_pass_cryptomatte_accurate')
        buffers = max(1, enabled + len(layer.aovs), len(pass_types[name]))
        return _pixel_area(scene) * 16 * (buffers + len(pass_types[name]))
    if scene.render.use_single_layer:
        return [dict(items=[name], estimated_bytes=cost(name)) for name in sources]
    return batches(sources, budget, cost)


def _can_publish_during_capture(tree):
    """Still renders can reproduce plain frame-suffixed File Output names."""
    if any(group.animation_data for group, _ in _iter_compositor_trees(tree)):
        return False
    for node in tree.nodes:
        if node.bl_idname != 'CompositorNodeOutputFile' or node.mute:
            continue
        if any(char in node.directory for char in '#{}<>'):
            return False
        names = [node.file_name, *(item.name for item in node.file_output_items)]
        if any(not re.fullmatch(r'[\w. -]*', name) or len(name.encode()) > 54 for name in names):
            return False
    return True


def _frame_output_names(tree, frame):
    for node in tree.nodes:
        if node.bl_idname != 'CompositorNodeOutputFile' or node.mute:
            continue
        if node.format.file_format == 'OPEN_EXR_MULTILAYER':
            node.file_name += f'{frame:04d}'
        else:
            # Move longer names first so an existing prefix plus the frame
            # suffix cannot temporarily collide with another socket name.
            for item in sorted(node.file_output_items, key=lambda entry: len(entry.name), reverse=True):
                item.name += f'{frame:04d}'


def _new_replay_scene(source_scene, tree, frame, filepath, *, needs_camera=True):
    """Create an empty render context carrying the source's output settings."""
    import bpy
    replay = bpy.data.scenes.new(f'HandOff cached compositor replay {frame}')
    _copy_rna_values(source_scene.render, replay.render)
    for name in ('image_settings',):
        _copy_rna_values(getattr(source_scene.render, name), getattr(replay.render, name))
    for name in ('view_settings', 'display_settings', 'sequencer_colorspace_settings'):
        _copy_rna_values(getattr(source_scene, name), getattr(replay, name))
    _copy_rna_values(source_scene.cycles, replay.cycles)
    replay.render.engine = source_scene.render.engine
    replay.render.resolution_x = source_scene.render.resolution_x
    replay.render.resolution_y = source_scene.render.resolution_y
    replay.render.resolution_percentage = source_scene.render.resolution_percentage
    replay.render.pixel_aspect_x = source_scene.render.pixel_aspect_x
    replay.render.pixel_aspect_y = source_scene.render.pixel_aspect_y
    replay.render.use_compositing = True
    replay.render.use_sequencer = False
    replay.render.filepath = filepath
    if needs_camera:
        replay.camera = source_scene.camera
    replay.compositing_node_group = tree
    replay.frame_set(int(frame))
    return replay


def _render_cached_compositor(scene, addon, render_operator, session, jobs,
                              eligibility, frames, schedule_started, dependency_map):
    """Capture scheduled sources in bounded batches and evaluate the authored graph.

    Capture typed sources first. Pure compositor graphs can be evaluated
    later on the empty replay scene. Preserve frame-local evaluation for
    time-sensitive graphs and keep single-batch native writes when possible.
    """
    import bpy
    from . import layer_jobs
    from .memory import snapshot

    from ..runtime import lifecycle

    tree = session['tree']
    required_passes_by_layer = {}
    for branches in dependency_map.values():
        for dependency in branches:
            if dependency['node_tree'] == tree.name:
                required_passes_by_layer.setdefault(dependency['view_layer'], set()).add(
                    dependency['pass_name'])
    all_source_nodes = [node for node in tree.nodes if node.bl_idname == 'CompositorNodeRLayers'
                        and getattr(node, 'scene', None) in (None, scene)
                        and any(socket.is_linked for socket in node.outputs)]
    source_nodes = [node for node in all_source_nodes
                    if any(socket.is_linked and socket.name in
                           required_passes_by_layer.get(node.layer, set())
                           for socket in node.outputs)]
    source_names = {node.layer: node.name for node in source_nodes if node.layer}
    layer_names = sorted(source_names)
    pass_types = {
        layer_name: {socket.name: socket.type
                     for node in source_nodes if node.layer == layer_name
                     for socket in node.outputs if socket.is_linked and
                     socket.name in required_passes_by_layer.get(layer_name, set())}
        for layer_name in layer_names
    }
    original_frame = scene.frame_current
    original_tree = scene.compositing_node_group
    original_filepath = scene.render.filepath
    original_uses = {layer.name: bool(layer.use) for layer in scene.view_layers}
    # Source isolation and cache substitution currently mutate root-tree links.
    # Group trees are recursively inspected but left byte-for-byte untouched;
    # writing every node's mute state back can invalidate Blender 5.3 group RNA.
    original_links = [(tree, link.from_socket, link.to_socket) for link in list(tree.links)]
    temp_names = set(session.get('temps', ()))
    original_mutes = {node.name: bool(node.mute) for node in tree.nodes
                      if node.bl_idname == 'CompositorNodeRLayers' or node.name in temp_names}
    output_nodes = [node for node in tree.nodes
                    if node.bl_idname == 'CompositorNodeOutputFile']
    from ..exports.raster_resources import authored_exr_stems, publication_settings, retain_exr
    frame_local = not _can_defer_assembly(scene, tree)
    # On the sequential CLI the render operator evaluates its own frame.
    # A viewport frame_set first would build all 21 production view graphs.
    # Frame-local handlers, keyed scene/view-layer or collection authoring,
    # and interactive callers keep immediate evaluation.
    render_evaluates_frame = (
        bpy.app.background and os.environ.get('HANDOFF_DEFER_CONVERSION') == '1'
        and not frame_local and scene.frame_subframe == 0
        and not any(getattr(collection, 'animation_data', None) for collection in bpy.data.collections))
    color = None if frame_local else publication_settings(scene, jobs)
    stems = authored_exr_stems(tree, jobs, temp_names) if color and frames[0] >= 0 else None
    if stems:
        native_paths = {Path(bpy.path.abspath(scene.render.frame_path(frame=frame))).resolve()
                        for frame in frames}
        if any(Path(f'{stem}{frame:04d}.exr').resolve() in native_paths
               for stem in stems.values() for frame in frames):
            stems = None
    deferred = stems is not None
    if deferred:
        for job in jobs:
            job['publication_color'] = color
            job['publication_save_as_render'] = job['save_as_render']
    sequence_dirs = {job['dir'] for job in jobs if job['format'] == 'OCA'}
    assembly = []
    authored_snapshots = {}
    before_write = {}

    def record_authored_versions(frame):
        for stem in (stems or {}).values():
            path = Path(f'{stem}{frame:04d}.exr')
            try:
                previous = path.stat()
                before_write[path] = (previous.st_ino, previous.st_mtime_ns, previous.st_ctime_ns)
            except FileNotFoundError:
                before_write[path] = None

    frame_context_safe, frame_context_reason = _cached_compositor_frame_context(tree)
    pass_root = Path(session['root']) / 'flat-pass-cache'
    lifecycle_path = Path(session['root']) / 'pre-render-schedule.jsonl'
    records = []
    cache_paths = {}
    pass_digests = {}
    reusable_first = {}
    sparse_manifest = {'schema': 'handoff-flat-pass-cache-2', 'scene': scene.name,
                       'frame_range': list(frames), 'sources': {},
                       'compositor_dependencies': dependency_map,
                       'pass_descriptors': {}}
    loaded_images = []
    temporary_nodes = []
    replay_scene = None
    failure = None

    def log(event, **details):
        record = dict(time=time.time(), event=event, scene=scene.name,
                      memory=snapshot(), **details)
        with lifecycle_path.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(record, sort_keys=True) + '\n')
            handle.flush()
            os.fsync(handle.fileno())

    preflight_seconds = time.perf_counter() - schedule_started
    log('scheduler.preflight.complete', elapsed_seconds=preflight_seconds, frames=[int(frame) for frame in frames],
        publication_from_exr=deferred, frame_local_assembly=frame_local,
        render_evaluates_frame=render_evaluates_frame,
        view_layers=layer_names,
        required_passes={name: sorted(passes)
                         for name, passes in required_passes_by_layer.items()},
        eligibility={name: {'kind': profile.get('kind'),
                            'reason': profile.get('reason')}
                     for name, profile in eligibility.items()})

    def render_stats_for_call(call, *, label, frame, layer=None, write_still=False):
        cycle_stats = []
        offsets = []
        milestones = {}
        def capture_stats(message, _unused=None):
            if not records:
                for marker in ('Synchronizing object', 'Initializing', 'Sample 0/'):
                    if marker not in milestones and marker in str(message):
                        milestones[marker] = snapshot()
                        log('source_render.milestone', frame=frame, milestone=marker)
            offsets.append(round(time.perf_counter() - started, 6))
            cycle_stats.append(str(message))
        started = time.perf_counter()
        bpy.app.handlers.render_stats.append(capture_stats)
        try:
            status = call()
        finally:
            try:
                bpy.app.handlers.render_stats.remove(capture_stats)
            except ValueError:
                pass
        if status is not None and 'CANCELLED' in status:
            raise RuntimeError(f'Blender cancelled {label} at frame {frame}' +
                               (f', View Layer {layer}' if layer else ''))
        samples = sum(bool(re.search(r'\bSample\s+0\s*/', text)) for text in cycle_stats)
        objects = sorted({match.group(1).strip() for text in cycle_stats
                          if (match := re.search(r'Synchronizing object\s*\|\s*(.+)$', text))})
        record = dict(kind=label, frame=int(frame), view_layer=layer,
                      elapsed_seconds=time.perf_counter() - started,
                      cycles_sample_sequences=samples, cycles_synchronized_objects=objects,
                      cycles_stats_events=len(cycle_stats), write_still=bool(write_still),
                      stats=cycle_stats, stats_elapsed_seconds=offsets, memory_milestones=milestones)
        records.append(record)
        log('cached_render.complete', **record)
        return record

    def replay(frame, effective):
        nonlocal replay_scene
        downstream = []
        source_image_inputs = {}
        for layer_name in layer_names:
            for pass_name, image_path in effective[layer_name].items():
                socket_type = pass_types[layer_name][pass_name]
                cached_image = bpy.data.images.load(str(image_path), check_existing=False)
                loaded_images.append(cached_image)
                if min(cached_image.size) <= 0:
                    raise RuntimeError(f'Unreadable captured EXR: {image_path}')
                cached_image.colorspace_settings.name = (
                    'Linear Rec.709' if pass_name == 'Image' else 'Non-Color')
                image_node = tree.nodes.new('CompositorNodeImage')
                image_node.label = f'HandOff cached {pass_name} {layer_name}'
                image_node.image = cached_image
                temporary_nodes.append((tree, image_node))
                if socket_type == 'VALUE':
                    separate = tree.nodes.new('CompositorNodeSeparateColor')
                    separate.mode = 'RGB'
                    tree.links.new(image_node.outputs['Image'], separate.inputs['Image'])
                    temporary_nodes.append((tree, separate))
                    source_image_inputs[(layer_name, pass_name)] = separate.outputs['Red']
                else:
                    source_image_inputs[(layer_name, pass_name)] = image_node.outputs['Image']
        for node in all_source_nodes:
            for link in list(tree.links):
                if link.from_node != node:
                    continue
                replacement = source_image_inputs.get((node.layer, link.from_socket.name))
                if replacement is None:
                    if link.from_socket.name in required_passes_by_layer.get(node.layer, set()):
                        raise RuntimeError(f'No cached replacement for {node.layer}/{link.from_socket.name}')
                    # Unconsumed outputs (for example a Viewer-only noisy
                    # pass) are not publication dependencies. Their links
                    # are removed only in the temporary replay and restored
                    # with the original graph in the finally block.
                    tree.links.remove(link)
                    continue
                downstream.append((tree, replacement, link.to_socket))
                tree.links.remove(link)
            node.mute = True
        for node_tree, source_socket, target_socket in downstream:
            node_tree.links.new(source_socket, target_socket)
        for name in temp_names:
            node = tree.nodes.get(name)
            if node is not None:
                node.mute = deferred or (frame != frames[-1] and node.directory not in sequence_dirs)

        replay_path = str(Path(scene.render.frame_path(frame=int(frame))))
        replay_path = os.path.splitext(replay_path)[0]
        replay_scene = _new_replay_scene(scene, tree, frame, replay_path, needs_camera=frame_local)
        for layer in scene.view_layers:
            layer.use = False
        replay_scene.frame_start = replay_scene.frame_end = int(frame)
        replay_scene.render.filepath = original_filepath
        layer_jobs._INTERNAL_RENDER_SCENES.add(replay_scene.as_pointer())
        log('compositor_replay.begin', frame=int(frame),
            cached_sources=layer_names,
            required_passes={name: sorted(passes)
                             for name, passes in required_passes_by_layer.items()})
        try:
            replay_record = render_stats_for_call(
                lambda: render_operator(scene=replay_scene.name, animation=True),
                label='all-cached-compositor-replay', frame=frame, write_still=False)
        finally:
            layer_jobs._INTERNAL_RENDER_SCENES.discard(replay_scene.as_pointer())
            _release_render_result(bpy, log, frame=frame, view_layer='cached compositor replay')
            bpy.data.scenes.remove(replay_scene)
            replay_scene = None
            for link in list(tree.links):
                tree.links.remove(link)
            for node_tree, source, target in original_links:
                try:
                    node_tree.links.new(source, target)
                except (RuntimeError, ValueError):
                    pass
            _restore_node_mutes(tree, original_mutes)
            for node_tree, node in temporary_nodes:
                try:
                    node_tree.nodes.remove(node)
                except (RuntimeError, ReferenceError):
                    pass
            temporary_nodes.clear()
            for image in loaded_images:
                try:
                    bpy.data.images.remove(image)
                except (RuntimeError, ReferenceError):
                    pass
            loaded_images.clear()
        return replay_record

    def assemble_frame(index, frame, resource_frames, publish_live):
        effective = {name: cache_paths[name, resource_frames[name]] for name in layer_names}
        if not publish_live:
            for paths in effective.values():
                for path in paths.values():
                    verify_resource(path, pass_digests[path])
            record_authored_versions(frame)
            replay_record = replay(frame, effective)
        else:
            replay_record = None
        for job in jobs:
            if frame != frames[-1] and job['format'] != 'OCA':
                continue
            key = (job['node_name'], job['export_index'])
            captured = session['oca_frames'].get(key)
            entries = captured[index]['manifest'] if captured else job['manifest']
            for entry, final_entry in zip(entries, job['manifest']):
                layer_name = entry.get('_scheduler_layer')
                cache_frame = resource_frames[layer_name] if deferred and layer_name else frame
                entry['cache_frame'] = int(cache_frame)
                if cache_frame != frame:
                    entry['scheduled_reuse'] = 'REUSE_STATIC'
                if deferred and layer_name:
                    path = effective[layer_name]['Image']
                    entry['publication_exr'] = dict(path=str(path), sha256=pass_digests[path])
                elif deferred:
                    stem = stems[job['node_name'], entry['name']]
                    source = Path(f'{stem}{frame:04d}.exr')
                    if source not in authored_snapshots:
                        stat = source.stat()
                        if before_write[source] == (stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns):
                            raise RuntimeError(f'Compositor did not refresh authored EXR: {source}')
                        target = pass_root.parent / 'assembled' / f'{len(authored_snapshots):08d}.exr'
                        authored_snapshots[source] = retain_exr(source, target)
                    entry['publication_exr'] = authored_snapshots[source]
                else:
                    path = Path(job['dir']) / f"{entry['slug']}{frame:04d}{job['extension']}"
                    if path not in pass_digests:
                        pass_digests[path] = resource_digest(path)
                    entry['cache_sha256'] = pass_digests[path]
                if frame == frames[-1]:
                    final_entry.update(entry)
        for layer in scene.view_layers:
            layer.use = original_uses[layer.name]
        session['completed_frames'].append(int(frame))
        lifecycle.snapshot_session(scene, session, state='frame-cached', frame=int(frame))
        log('frame.captured', frame=frame,
            published_during_capture=publish_live,
            replay_cycles_samples=replay_record['cycles_sample_sequences'] if replay_record else 0,
            replay_cycles_objects=replay_record['cycles_synchronized_objects'] if replay_record else [])


    try:
        budget = max(1, int(os.environ.get('HANDOFF_RENDER_MEMORY_BUDGET_MIB', '512'))) << 20
        dense = (deferred and frames[0] >= 0 and
                 all(profile['kind'] == 'RENDER' for profile in eligibility.values()) and
                 _can_publish_during_capture(tree))
        publication_bytes = _pixel_area(scene) * 16 * (1 + sum(
            socket.is_linked for node in output_nodes if not node.mute and node.name not in temp_names
            for socket in node.inputs))
        for index, frame in enumerate(frames):
            if (not scene.render.use_overwrite and
                    Path(bpy.path.abspath(scene.render.frame_path(frame=int(frame)))).exists()):
                raise RuntimeError(f'Native frame {frame} exists and overwrite is disabled')
            resource_frames = {
                name: eligibility.get(name, {}).get('resource_frames', {}).get(
                    frame, reusable_first.get(name, frame))
                for name in layer_names}
            sources_to_capture = [name for name in layer_names if resource_frames[name] == frame]
            sequence_analysis_required = any(
                job.get('format') == 'OCA' and
                job.get('sequence_filter', {}).get('mode', 'EXACT') != 'OFF'
                for job in jobs)
            current_subframe = float(getattr(scene, 'frame_subframe', 0.0))
            needs_frame_set = _source_frame_evaluation_required(
                scene.frame_current, frame, current_subframe, sources_to_capture,
                sequence_analysis_required, frame_context_safe)
            if needs_frame_set:
                log('source_frame_evaluation.begin', frame=int(frame),
                    view_layers=sources_to_capture,
                    sequence_analysis_required=sequence_analysis_required,
                    compositor_context_safe=frame_context_safe,
                    compositor_context_reason=frame_context_reason,
                    previous_frame=int(scene.frame_current), subframe=current_subframe)
                if render_evaluates_frame and sources_to_capture:
                    scene.frame_current = int(frame)
                else:
                    scene.frame_set(int(frame))
                log('source_frame_evaluation.complete', frame=int(frame),
                    evaluated_by_render=bool(render_evaluates_frame and sources_to_capture),
                    view_layers=sources_to_capture)
            else:
                log('source_frame_evaluation.skipped', frame=int(frame),
                    reason=('Scene is already evaluated at requested frame'
                            if (int(scene.frame_current) == int(frame) and
                                abs(current_subframe) <= 1e-9)
                            else 'Static cache reuse and compositor context are frame-independent'),
                    compositor_context_safe=frame_context_safe,
                    compositor_context_reason=frame_context_reason,
                    sequence_analysis_required=sequence_analysis_required,
                    view_layers=sources_to_capture)
            for name in layer_names:
                if resource_frames[name] != frame:
                    resource = resource_frames[name]
                    log('source_capture.reused', frame=int(frame), view_layer=name,
                        resource_frame=resource, passes={key: str(path) for key, path in
                                                        cache_paths[name, resource].items()})

            planned_batches = _capture_batches(scene, sources_to_capture, pass_types, budget)
            log('batch.plan', frame=int(frame), batches=planned_batches, budget_bytes=budget)
            publish_live = (dense and len(planned_batches) == 1 and
                            planned_batches[0]['estimated_bytes'] + publication_bytes <= budget)
            native_frame_path = scene.render.frame_path(frame=frame)
            for planned in planned_batches:
                batch = planned['items']
                only = batch[0] if len(batch) == 1 else None
                directories = {name: _pass_directory(pass_root, name, frame) for name in batch}
                capture_tree = (tree.copy() if publish_live else
                                bpy.data.node_groups.new('HandOff source batch', 'CompositorNodeTree'))
                batch_paths = {}
                try:
                    if publish_live:
                        record_authored_versions(frame)
                        for node in list(capture_tree.nodes):
                            if node.bl_idname == 'CompositorNodeRLayers' and node.layer not in batch:
                                capture_tree.nodes.remove(node)
                        for name in temp_names:
                            capture_tree.nodes.remove(capture_tree.nodes[name])
                        _frame_output_names(capture_tree, frame)
                        scene.render.filepath = native_frame_path
                    for name in batch:
                        if publish_live:
                            source = capture_tree.nodes[source_names[name]]
                        else:
                            source = capture_tree.nodes.new('CompositorNodeRLayers')
                            source.scene, source.layer = scene, name
                        batch_paths[name] = _add_flat_passes(
                            capture_tree, source, directories[name], pass_types[name])
                    scene.compositing_node_group = capture_tree
                    for candidate in scene.view_layers:
                        candidate.use = candidate.name in batch
                    capture_node_types = sorted(node.bl_idname for node in capture_tree.nodes)
                    log('source_capture.begin', frame=frame, view_layers=batch,
                        view_layer=only, compositor_nodes=capture_node_types)
                    layer_jobs._INTERNAL_RENDER_SCENES.add(scene.as_pointer())
                    kwargs = {'layer': only} if only else {}
                    kind = 'isolated-source-capture' if only else 'batched-source-capture'
                    capture_record = render_stats_for_call(
                        lambda: render_operator(scene=scene.name, write_still=publish_live, **kwargs),
                        label='source-capture-and-publication' if publish_live else kind,
                        frame=frame, layer=only, write_still=publish_live)
                    capture_record.update(view_layers=batch, capture_compositor_node_types=capture_node_types,
                                          estimated_pass_buffer_bytes=planned['estimated_bytes'], sources={})
                finally:
                    layer_jobs._INTERNAL_RENDER_SCENES.discard(scene.as_pointer())
                    scene.compositing_node_group = original_tree
                    scene.render.filepath = original_filepath
                    for candidate in scene.view_layers:
                        candidate.use = original_uses[candidate.name]
                    _release_render_result(bpy, log, frame=frame, view_layer=only or batch)
                    bpy.data.node_groups.remove(capture_tree)
                for layer_name, paths in batch_paths.items():
                    profile = eligibility[layer_name]
                    source_details = {}
                    capture_record['sources'][layer_name] = source_details
                    for pass_name, path in paths.items():
                        if not path.is_file() or path.stat().st_size == 0:
                            candidates = [candidate for candidate in path.parent.glob('*.exr')
                                          if candidate.is_file() and candidate.stat().st_size]
                            if len(candidates) != 1:
                                raise RuntimeError(f'Expected flat EXR for {layer_name}/{pass_name}; got {candidates}')
                            path = candidates[0]
                            paths[pass_name] = path
                        pass_digests[path] = resource_digest(path)
                    source_details['cache_files'] = [str(path) for path in paths.values()]
                    source_details['cached_passes'] = sorted(paths)
                    source_details['handoff_cache_files'] = []
                    if only:
                        capture_record.update(source_details)  # Existing single-source record fields.
                    cache_paths[(layer_name, int(frame))] = paths
                    if profile.get('kind') == 'STATIC':
                        reusable_first[layer_name] = int(frame)
                    log('source_capture.cached', frame=frame, view_layer=layer_name,
                        passes={name: str(path) for name, path in paths.items()},
                        batch_view_layers=batch)

            # Use each source's effective cache for this frame, holding only a
            # static source's first cache across later exposures.
            effective = {}
            for layer_name in layer_names:
                cache_frame = resource_frames[layer_name]
                effective[layer_name] = cache_paths.get((layer_name, cache_frame))
                if not effective[layer_name]:
                    raise RuntimeError(f'No cached source data for {layer_name} at frame {frame}')
                source_manifest = sparse_manifest['sources'].setdefault(layer_name, {})
                for pass_name, path in effective[layer_name].items():
                    socket_type = pass_types[layer_name][pass_name]
                    descriptor = {
                        'socket_type': socket_type,
                        'channel_layout': 'R' if socket_type == 'VALUE' else 'RGBA',
                        'packed_channel': 'R' if socket_type == 'VALUE' else None,
                        'precision': '32-bit-float',
                        'format': 'OPEN_EXR',
                        'colorspace': 'Linear Rec.709' if pass_name == 'Image' else 'Non-Color',
                        'source_scene': scene.name,
                        'source_view_layer': layer_name,
                        'pass_name': pass_name,
                        'dimensions': [
                            int(scene.render.resolution_x * scene.render.resolution_percentage / 100),
                            int(scene.render.resolution_y * scene.render.resolution_percentage / 100)],
                    }
                    sparse_manifest['pass_descriptors'][f'{layer_name}/{pass_name}'] = descriptor
                    source_manifest.setdefault(pass_name, []).append({
                        'frame': int(frame),
                        'state': ('REUSE' if int(frame) != cache_frame else 'RENDER_NEW'),
                        'resource': str(path),
                        'sha256': pass_digests[path],
                        'resource_frame': int(cache_frame),
                        'descriptor': descriptor,
                    })
            manifest_path = pass_root / 'manifest.json'
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            temporary_manifest = manifest_path.with_suffix('.json.tmp')
            temporary_manifest.write_text(json.dumps(sparse_manifest, indent=2), encoding='utf-8')
            with temporary_manifest.open('rb') as stream:
                os.fsync(stream.fileno())
            temporary_manifest.replace(manifest_path)
            log('cache.exposures_written', frame=int(frame),
                manifest=str(manifest_path),
                exposures={source: {
                    pass_name: rows[-1] for pass_name, rows in passes.items()
                    if rows and rows[-1].get('frame') == int(frame)}
                    for source, passes in sparse_manifest['sources'].items()})

            # Capture rig, vector, visibility and OCA authoring while the source
            # is at this exposure. Bind the verified raster after assembly.
            addon._capture_oca_frame_work(scene, frame_number=int(frame))
            task = (index, frame, resource_frames, publish_live)
            if frame_local or publish_live:
                assemble_frame(*task)
            else:
                assembly.append(task)

        log('source_acquisition.complete', frames=frames)
        for task in assembly:
            assemble_frame(*task)

        captures = [record for record in records if record.get('view_layers')]
        layer_renders = sum(len(record['view_layers']) for record in captures)
        report = dict(frame_count=len(frames),
            render_invocations=len(records),
            source_capture_invocations=len(captures),
            compositor_replay_invocations=sum(1 for record in records if record['kind'] == 'all-cached-compositor-replay'),
            source_capture_records=captures,
            frame_local_assembly=frame_local,
            compositor_replay_records=[record for record in records if record['kind'] == 'all-cached-compositor-replay'],
            stream_eligibility={name: {'kind': profile['kind'], 'reason': profile['reason']}
                                for name, profile in eligibility.items()},
            reused_static_layers=reusable_first,
            requested_view_layer_renders=layer_renders,
            preflight_seconds=preflight_seconds,
            memory_batch_budget_mib=budget >> 20,
            source_cache_hits=len(frames) * len(layer_names) - layer_renders,
            cycles_sample_sequences=sum(record['cycles_sample_sequences'] for record in records),
            requested_pixel_area_total=_pixel_area(scene) * layer_renders,
            estimated_memory_budget_is_hard_limit=False,
            output_formats=[job.get('format') for job in session.get('jobs', [])],
            handoff_cache_stage='publication' if deferred else 'compositor-replay',
            pass_cache_manifest=str(pass_root / 'manifest.json'),
            elapsed_seconds=time.perf_counter() - schedule_started,
            lifecycle_log=str(lifecycle_path))
    except Exception as exc:
        log('schedule.failed', exception=repr(exc))
        failure = exc
    finally:
        if replay_scene is not None:
            layer_jobs._INTERNAL_RENDER_SCENES.discard(replay_scene.as_pointer())
            bpy.data.scenes.remove(replay_scene)
        scene.compositing_node_group = original_tree
        for link in list(tree.links):
            tree.links.remove(link)
        for node_tree, source, target in original_links:
            try:
                node_tree.links.new(source, target)
            except (RuntimeError, ValueError):
                pass
        _restore_node_mutes(tree, original_mutes)
        for node_tree, node in temporary_nodes:
            try:
                node_tree.nodes.remove(node)
            except (RuntimeError, ReferenceError):
                pass
        for image in loaded_images:
            try:
                bpy.data.images.remove(image)
            except (RuntimeError, ReferenceError):
                pass
        for layer in scene.view_layers:
            layer.use = original_uses.get(layer.name, True)
        scene.render.filepath = original_filepath
        if scene.frame_current != original_frame:
            if render_evaluates_frame:
                scene.frame_current = original_frame
            else:
                scene.frame_set(original_frame)
    if failure is not None:
        addon.cleanup(scene, discard=False)
        raise failure
    # dispatch removes the cache nodes. Finish all RNA restoration first.
    addon.dispatch(scene)
    lifecycle_path.with_suffix('.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    log('schedule.complete', **report)
    return report, None


def render_animation(scene, addon, *, render_operator=None):
    """Run an optimized still-frame schedule; return None when unsupported.

    The caller should then run Blender's unmodified animation renderer. This
    function owns preparation, frame capture and worker dispatch only after a
    conservative graph preflight succeeds.
    """
    import bpy
    from . import layer_jobs
    render_operator = render_operator or bpy.ops.render.render
    output_reason = _native_output_fallback(scene, addon)
    if output_reason:
        return None, output_reason
    from .memory import snapshot, write_event
    schedule_started = time.perf_counter()
    analysis_start = snapshot()
    addon.prepare(scene)
    session = addon.SESSIONS.get(scene.as_pointer())
    if not session:
        return None, 'HandOff did not prepare an export session'
    memory_log = Path(session['root']) / 'analysis-memory.jsonl'
    write_event(memory_log, 'scene.prepared', analysis_start=analysis_start)
    tree = session['tree']
    if session.get('helpers'):
        # Add-mode light is captured through helper nodes between the source and the
        # cache companion; scheduled source substitution does not preserve them.
        addon.cleanup(scene, discard=False)
        return None, 'Add-mode light capture is not supported by the scheduler'
    jobs, reason = _plan(scene, session, tree, addon.source_render_layers)
    if reason:
        addon.cleanup(scene, discard=False)
        return None, reason
    try:
        cache_nodes = _cache_nodes(tree, session, jobs)
    except Exception as exc:
        addon.cleanup(scene, discard=False)
        return None, str(exc)

    # The HandOff File Output node and its temporary cache companions are the
    # scheduler's sinks, not independent native outputs. Counting them here
    # forced every OCA-only export through the all-changing-layers batched
    # path, making the per-layer memory bound unreachable in normal use.
    handoff_output_names = {job.get('node_name') for job in jobs}
    handoff_output_names.update(session.get('temps', ()))
    authored_outputs = [node for node in tree.nodes
                        if node.bl_idname == 'CompositorNodeOutputFile' and
                        node.name not in handoff_output_names and not node.mute and
                        any(socket.is_linked for socket in node.inputs)]
    authored_output_map, authored_output_reason = _independent_file_outputs(
        tree, authored_outputs, scene)
    has_animation_filepath = bool(str(getattr(scene.render, 'filepath', '') or '').strip())
    has_composite_output = any(
        node.bl_idname in {'CompositorNodeComposite', 'NodeGroupOutput'} and
        any(socket.is_linked for socket in node.inputs) for node in tree.nodes)
    if any(entry.get('render_disabled') for job in jobs for entry in job['manifest']):
        addon.cleanup(scene, discard=False)
        return None, 'Disabled output streams require native visibility handling'
    processed_streams = any(entry['_scheduler_layer'] is None
                            for job in jobs for entry in job['manifest'])
    publish_on_replay = processed_streams or (not has_composite_output and bool(authored_output_reason))
    cached_replay = has_composite_output or publish_on_replay
    source_layers = {entry['_scheduler_layer'] for job in jobs for entry in job['manifest']
                     if entry['_scheduler_layer'] is not None}
    if cached_replay:
        dep_result = _compositor_dependencies(tree)
        if reason := _cached_compositor_supported(scene, tree, dependency_result=dep_result):
            addon.cleanup(scene, discard=False)
            return None, reason
        if not has_composite_output and not any(
                node.bl_idname == 'NodeGroupOutput' and node.is_active_output and
                node.inputs.get('Image') is not None for node in tree.nodes):
            addon.cleanup(scene, discard=False)
            return None, 'No active compositor Image output to preserve the native animation image'
        dependencies, _ = dep_result
        source_layers = {source['view_layer'] for sources in dependencies.values() for source in sources}
        for job in jobs:
            for entry in job['manifest']:
                key = f"{job['node_name']}/{entry['name']}"
                if key not in dependencies:
                    addon.cleanup(scene, discard=False)
                    return None, f'Cannot resolve publication dependencies for {key!r}'
                entry['_scheduler_dependencies'] = dependencies[key]
                if entry['_scheduler_layer'] is None:
                    views = {source['view_layer'] for source in dependencies[key]}
                    entry['_scheduler_source'] = {
                        'output': key, 'kind': 'MULTI_SOURCE' if len(views) > 1 else 'PROCESSED'}
    write_event(memory_log, 'eligibility.begin')
    eligibility = {}
    start, end, step = session['frame_range']
    frames = list(range(start, end + 1, step))
    if not frames:
        addon.cleanup(scene, discard=False)
        return None, 'Empty render frame range'
    layer_jobs._INTERNAL_RENDER_SCENES.add(scene.as_pointer())
    try:
        for layer_name in sorted(source_layers):
            view_layer = scene.view_layers.get(layer_name)
            if view_layer is None:
                addon.cleanup(scene, discard=False)
                return None, f'Missing source View Layer {layer_name}'
            if os.environ.get('HANDOFF_LOW_MEMORY_PREFLIGHT') == '1':
                gp_profile, bypass_reason = _low_memory_gp_profile(scene, view_layer, frames)
                if gp_profile is None:
                    eligibility[layer_name] = dict(kind='RENDER', reason=bypass_reason,
                                                   transforms={})
                    continue
            else:
                gp_profile = _grease_pencil_profile(scene, view_layer, frames)
            is_static, static_reason = _static_view_layer(scene, view_layer, frames,
                                                          gp_profile=gp_profile)
            if is_static:
                eligibility[layer_name] = dict(kind='STATIC', reason=static_reason,
                                               transforms={}, grease_pencil=(gp_profile or {}).get('objects', {}))
            elif held := _held_drawing_frames(scene, view_layer, frames, gp_profile):
                eligibility[layer_name] = dict(kind='HELD_DRAWINGS', reason=static_reason,
                                               resource_frames=held, transforms={})
            elif gp_profile:
                # Keep the independent GP causes and evaluated placement as
                # scheduler evidence. Moving artwork remains a render until a
                # target-format transform has been validated pixel-exactly.
                eligibility[layer_name] = dict(kind='RENDER', reason=static_reason,
                    transforms={name: profile['samples'] for name, profile in gp_profile.get('objects', {}).items()},
                    grease_pencil=gp_profile.get('objects', {}))
            else:
                transforms, translation_reason = _rigid_translation_plan(scene, view_layer, frames)
                if transforms is not None:
                    eligibility[layer_name] = dict(kind='TRANSLATION', reason=translation_reason,
                                                   transforms=transforms)
                else:
                    eligibility[layer_name] = dict(kind='RENDER',
                                                   reason=f'Static: {static_reason}; translation: {translation_reason}',
                                                   transforms={})
    finally:
        layer_jobs._INTERNAL_RENDER_SCENES.discard(scene.as_pointer())
    write_event(memory_log, 'eligibility.complete')
    # LAB SAFETY: do not turn a full 21-layer native render into dozens of
    # experimental per-source still calls unless pre-render reuse is material.
    # This is an explicit unsupported result; the guarded test operator will
    # CANCEL rather than invoke Blender's full native fallback silently.
    max_fraction = float(os.environ.get('HANDOFF_MAX_RENDER_FRACTION', os.environ.get('HANDOFF_LAB_MAX_RENDER_FRACTION', '0.85')))
    total_pairs = max(1, len(source_layers) * len(frames))
    needed_pairs = 0
    for name in source_layers:
        profile = eligibility[name]
        kind = profile['kind']
        if kind in {'STATIC', 'TRANSLATION'}:
            needed_pairs += 1
        elif kind == 'HELD_DRAWINGS':
            needed_pairs += len(set(profile['resource_frames'].values()))
        else:
            needed_pairs += len(frames)
    if needed_pairs / total_pairs > max_fraction:
        from .memory import write_event as _write_event
        _write_event(memory_log, 'schedule.native_more_efficient',
                     required_source_frames=needed_pairs, possible_source_frames=total_pairs,
                     max_fraction=max_fraction,
                     eligibility={name: {'kind': row['kind'], 'reason': row['reason']}
                                  for name, row in eligibility.items()})
        addon.cleanup(scene, discard=False)
        return None, (f'HandOff scheduler selected native rendering: {needed_pairs}/'
                      f'{total_pairs} source-frame renders still required; '
                      'no rendering was started')
    if cached_replay:
        return _render_cached_compositor(scene, addon, render_operator, session, jobs,
                                         eligibility, frames, schedule_started, dependencies)
    first = frames[0]
    original_frame = scene.frame_current
    original_filepath = scene.render.filepath
    original_layer_use = {view_layer.name: bool(view_layer.use) for view_layer in scene.view_layers}
    cache_node_set = {node for node, _ in cache_nodes}
    authored_output_nodes = {node for node in tree.nodes
                             if node.bl_idname == 'CompositorNodeOutputFile'}
    sink_node_set = cache_node_set | authored_output_nodes
    original_links = [(link.from_socket, link.to_socket) for link in tree.links
                      if link.to_node in sink_node_set]
    records = []
    reusable_first = {}
    original_file_names = {node: node.file_name for node in authored_output_nodes}
    context_layer = (getattr(bpy.context, 'view_layer', None)
                     if getattr(bpy.context, 'scene', None) == scene else None)
    native_active_layer_name = (context_layer.name if context_layer else
                                (scene.view_layers[0].name if len(scene.view_layers) else None))
    if has_animation_filepath and native_active_layer_name not in eligibility:
        addon.cleanup(scene, discard=False)
        return None, 'Active native image has no scheduled View Layer'
    native_sinks = [node for node in authored_output_nodes
                    if node not in cache_node_set and not node.mute]
    native_sources, reason = _independent_file_outputs(tree, native_sinks, scene)
    if reason:
        addon.cleanup(scene, discard=False)
        return None, reason
    multilayer_files = {}
    for node, branches in native_sources.items():
        layers = {source['view_layer'] for _, source in branches}
        if not layers.issubset(eligibility):
            addon.cleanup(scene, discard=False)
            return None, f'Native output {node.name!r} needs unscheduled View Layers'
        if node.format.file_format == 'OPEN_EXR_MULTILAYER' and len(layers) > 1:
            multilayer_files[node.name] = layers
        for name in layers:
            eligibility[name].update(kind='RENDER', reason='Native File Output must write every frame')
    if has_animation_filepath and eligibility[native_active_layer_name]['kind'] == 'TRANSLATION':
        eligibility[native_active_layer_name].update(kind='RENDER', reason='Native animation needs moved pixels')
    lifecycle_path = Path(session['root']) / 'pre-render-schedule.jsonl'

    def log(event, **details):
        from .memory import snapshot
        record = dict(time=time.time(), event=event, scene=scene.name,
                      memory=snapshot(), **details)
        with lifecycle_path.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(record, sort_keys=True) + '\n')
            handle.flush()

    completed = False
    try:
        for frame in frames:
            scene.frame_set(frame)
            required = {}
            for job in jobs:
                for entry in job['manifest']:
                    layer_name = entry['_scheduler_layer']
                    reusable = eligibility[layer_name]['kind'] in {'STATIC', 'TRANSLATION'}
                    if not reusable or frame == first:
                        required.setdefault(layer_name, []).append(entry['slug'])
                    elif layer_name not in reusable_first:
                        required.setdefault(layer_name, []).append(entry['slug'])
            width = int(scene.render.resolution_x * scene.render.resolution_percentage / 100)
            height = int(scene.render.resolution_y * scene.render.resolution_percentage / 100)
            pass_names = {}
            for layer_name in required:
                passes = set()
                for source_node in tree.nodes:
                    if (source_node.bl_idname == 'CompositorNodeRLayers' and
                            source_node.layer == layer_name):
                        passes.update(socket.name for socket in source_node.outputs if socket.is_linked)
                view_layer = scene.view_layers.get(layer_name)
                enabled_passes = {
                    'use_pass_z': 'Depth', 'use_pass_normal': 'Normal',
                    'use_pass_diffuse_color': 'Diffuse Color',
                    'use_pass_ambient_occlusion': 'AO', 'use_pass_emit': 'Emit',
                    'use_pass_shadow': 'Shadow', 'use_pass_environment': 'Environment',
                    'use_pass_diffuse_direct': 'Diffuse Direct',
                    'use_pass_diffuse_indirect': 'Diffuse Indirect',
                    'use_pass_glossy_direct': 'Glossy Direct',
                    'use_pass_glossy_indirect': 'Glossy Indirect',
                    'use_pass_transmission_direct': 'Transmission Direct',
                    'use_pass_transmission_indirect': 'Transmission Indirect',
                    'use_pass_volume_direct': 'Volume Direct',
                    'use_pass_volume_indirect': 'Volume Indirect',
                }
                passes.update(name for prop, name in enabled_passes.items()
                              if view_layer is not None and getattr(view_layer, prop, False))
                pass_names[layer_name] = sorted(passes or {'Image'})
            from .memory import batches, estimated_layer_bytes
            budget_mib = max(1, int(os.environ.get('HANDOFF_RENDER_MEMORY_BUDGET_MIB', '512')))
            memory_budget = budget_mib * 1024 * 1024
            batch_plan = batches(sorted(required), memory_budget,
                lambda name: estimated_layer_bytes(width, height, len(pass_names[name]),
                                                   buffer_multiplier=3.0))
            for name, layers in multilayer_files.items():
                if not any(layers.issubset(batch['items']) for batch in batch_plan):
                    reason = f'Native multilayer output {name!r} spans separate render batches'
                    if records:
                        raise RuntimeError(reason)
                    return None, reason
            log('batch.plan', frame=frame, budget_mib=budget_mib,
                batches=[dict(view_layers=batch['items'],
                              estimated_bytes=batch['estimated_bytes']) for batch in batch_plan],
                note='estimate is a planning heuristic; process RSS records are measured separately')
            for batch_index, batch in enumerate(batch_plan):
                batch_layers = list(batch['items'])
                selected_by_layer = {name: set(required[name]) for name in batch_layers}
                selected = set().union(*selected_by_layer.values())
                # Temporarily disconnect every other cache stream. The scene's
                # source nodes and authored graph are never redirected.
                saved_links = []
                for node in sink_node_set:
                    for socket in node.inputs:
                        for link in list(socket.links):
                            saved_links.append((link.from_socket, socket))
                            tree.links.remove(link)
                # Activate only the selected source branch across every file
                # sink. Leaving the authored OCA node connected to all of its
                # Render Layers inputs makes Blender evaluate all those layers
                # even when a temporary cache branch is isolated.
                for cache_node, job in cache_nodes:
                    for index, entry in enumerate(job['manifest']):
                        if entry['_scheduler_layer'] not in selected_by_layer or entry['slug'] not in selected_by_layer[entry['_scheduler_layer']]:
                            continue
                        socket = cache_node.inputs[index]
                        source = next((src for src, dst in original_links if dst == socket), None)
                        if source is not None:
                            tree.links.new(source, socket)
                for job in jobs:
                    source_node = tree.nodes.get(job.get('node_name', ''))
                    if source_node not in authored_output_nodes:
                        continue
                    for index, entry in enumerate(job['manifest']):
                        layer_name = entry['_scheduler_layer']
                        if layer_name not in selected_by_layer or entry['slug'] not in selected_by_layer[layer_name]:
                            continue
                        socket = source_node.inputs[index]
                        source = next((src for src, dst in original_links if dst == socket), None)
                        if source is not None:
                            tree.links.new(source, socket)
                # Keep independently authored direct-pass destinations with
                # the View Layer that owns their source. This preserves Alpha,
                # Normal, Depth and other typed pass outputs without turning
                # unrelated layers back on.
                for output_node, branches in (authored_output_map or {}).items():
                    for socket, source_info in branches:
                        if source_info['view_layer'] not in batch_layers:
                            continue
                        source = next((src for src, dst in original_links if dst == socket), None)
                        if source is not None:
                            tree.links.new(source, socket)
                expected = []
                temporary_outputs = []
                for job in jobs:
                    for entry in job['manifest']:
                        layer_name = entry['_scheduler_layer']
                        if layer_name not in selected_by_layer or entry['slug'] not in selected_by_layer[layer_name]:
                            continue
                        path = Path(job['dir']) / f"{entry['slug']}{frame:04d}{job['extension']}"
                        path.unlink(missing_ok=True)
                        expected.append(path)
                        temporary = Path(job['dir']) / (entry['slug'] + job['extension'])
                        temporary.unlink(missing_ok=True)
                        temporary_outputs.append((temporary, path))
                for output_node, branches in (authored_output_map or {}).items():
                    if not any(info['view_layer'] in batch_layers for _, info in branches):
                        continue
                    # File Output paths are frame-suffixed by Blender's
                    # animation writer; per-frame still calls need that suffix
                    # explicitly to avoid replacing the previous exposure.
                    output_node.file_name = original_file_names[output_node] + f'{frame:04d}'
                for job in jobs:
                    output_node = tree.nodes.get(job.get('node_name', ''))
                    if output_node in original_file_names:
                        output_node.file_name = original_file_names[output_node] + f'{frame:04d}'
                linked_passes = set()
                for source_node in tree.nodes:
                    if (source_node.bl_idname == 'CompositorNodeRLayers' and
                            source_node.layer in batch_layers):
                        linked_passes.update(socket.name for socket in source_node.outputs
                                             if socket.is_linked)
                write_native = bool(has_animation_filepath and native_active_layer_name in batch_layers)
                native_path = None
                if write_native:
                    native_path = Path(scene.render.frame_path(frame=frame))
                    scene.render.filepath = os.path.splitext(str(native_path))[0]
                before = time.time_ns()
                started = time.perf_counter()
                log('render.begin', frame=frame, view_layers=batch_layers,
                    streams=sorted(selected), pixel_area=width * height,
                    required_passes=sorted(linked_passes), estimated_batch_bytes=batch['estimated_bytes'],
                    memory_bound=f'{budget_mib} MiB estimated batch budget', batch_index=batch_index,
                    native_active_layer_write=write_native)
                layer_jobs._INTERNAL_RENDER_SCENES.add(scene.as_pointer())
                cycle_stats = []
                def capture_render_stats(message, _unused=None):
                    cycle_stats.append((time.perf_counter(), str(message)))
                bpy.app.handlers.render_stats.append(capture_render_stats)
                try:
                    for view_layer in scene.view_layers:
                        view_layer.use = view_layer.name in batch_layers
                    if len(batch_layers) == 1:
                        status = render_operator(scene=scene.name, layer=batch_layers[0],
                                                 write_still=write_native)
                    else:
                        status = render_operator(scene=scene.name, write_still=write_native)
                finally:
                    scene.render.filepath = original_filepath
                    for view_layer in scene.view_layers:
                        view_layer.use = original_layer_use.get(view_layer.name, True)
                    try:
                        bpy.app.handlers.render_stats.remove(capture_render_stats)
                    except ValueError:
                        pass
                    layer_jobs._INTERNAL_RENDER_SCENES.discard(scene.as_pointer())
                    for output_node in (authored_output_map or {}):
                        if output_node in original_file_names:
                            output_node.file_name = original_file_names[output_node]
                    for job in jobs:
                        output_node = tree.nodes.get(job.get('node_name', ''))
                        if output_node in original_file_names:
                            output_node.file_name = original_file_names[output_node]
                    for link in list(tree.links):
                        if link.to_node in sink_node_set:
                            tree.links.remove(link)
                    for source, socket in original_links:
                        if socket.node in sink_node_set:
                            tree.links.new(source, socket)
                elapsed = time.perf_counter() - started
                if status is not None and 'CANCELLED' in status:
                    raise RuntimeError(f'Blender cancelled frame {frame}, View Layers {batch_layers}')
                # Single-frame renders omit Blender's animation frame suffix.
                # Move the fresh still output into the existing cache naming
                # contract consumed by find_inputs and the OCA worker.
                for temporary, target in temporary_outputs:
                    if temporary.is_file() and temporary.stat().st_size > 0 and temporary.stat().st_mtime_ns >= before:
                        temporary.replace(target)
                missing = [str(path) for path in expected if not path.is_file() or
                           path.stat().st_size == 0 or path.stat().st_mtime_ns < before]
                if missing:
                    raise RuntimeError('Selected View Layer did not produce fresh cache outputs: ' + ', '.join(missing))
                for output_node, branches in (authored_output_map or {}).items():
                    if not any(info['view_layer'] in batch_layers for _, info in branches):
                        continue
                    output_dir = Path(output_node.directory)
                    expected_stem = original_file_names[output_node] + f'{frame:04d}'
                    produced = [path for path in output_dir.glob(expected_stem + '*')
                                if path.is_file() and path.stat().st_mtime_ns >= before and path.stat().st_size]
                    if not produced:
                        raise RuntimeError(f'Authored File Output {output_node.name!r} wrote no fresh files for frame {frame}')
                if write_native and native_path is not None:
                    if not native_path.is_file() or native_path.stat().st_size == 0:
                        raise RuntimeError(f'Active View Layer did not write native animation image: {native_path}')
                _release_render_result(bpy, log, frame=frame, view_layer=','.join(batch_layers))
                sample_starts = [event for _, event in cycle_stats if re.search(r'\bSample\s+0\s*/', event)]
                synchronized_objects = sorted({match.group(1).strip() for _, event in cycle_stats
                    if (match := re.search(r'Synchronizing object\s*\|\s*(.+)$', event))})
                records.append(dict(frame=frame, view_layer=batch_layers[0], view_layers=batch_layers,
                                    streams=sorted(selected),
                                    elapsed_seconds=elapsed, pixel_area=_pixel_area(scene),
                                    estimated_batch_bytes=batch['estimated_bytes'],
                                    cycles_sample_sequences=len(sample_starts),
                                    cycles_synchronized_objects=synchronized_objects,
                                    cycles_stats_events=len(cycle_stats),
                                    cache_files=[str(path) for path in expected]))
                for layer_name in batch_layers:
                    if eligibility[layer_name]['kind'] in {'STATIC', 'TRANSLATION'}:
                        reusable_first.setdefault(layer_name, frame)
                log('render.complete', frame=frame, view_layers=batch_layers,
                    elapsed_seconds=elapsed, cache_files=[str(path) for path in expected])

            # Assign cache references independently per stream, then capture
            # the usual authoring and OCA sequence metadata for this exposure.
            for job in jobs:
                for entry in job['manifest']:
                    layer_name = entry['_scheduler_layer']
                    profile = eligibility[layer_name]
                    if profile['kind'] in {'STATIC', 'TRANSLATION'} and layer_name in reusable_first:
                        entry['cache_frame'] = reusable_first[layer_name]
                        if profile['kind'] == 'TRANSLATION':
                            transform = profile['transforms'][frame]
                            entry['scheduled_offset_px'] = transform['screen_offset_px']
                            entry['scheduled_transform'] = transform
                            entry['scheduled_reuse'] = 'REUSE_TRANSLATION'
                        elif frame != reusable_first[layer_name]:
                            entry.pop('scheduled_offset_px', None)
                            entry.pop('scheduled_transform', None)
                            entry['scheduled_reuse'] = 'REUSE_STATIC'
                        else:
                            entry.pop('scheduled_offset_px', None)
                            entry.pop('scheduled_transform', None)
                            entry.pop('scheduled_reuse', None)
                    else:
                        entry.pop('cache_frame', None)
                        entry.pop('scheduled_offset_px', None)
                        entry.pop('scheduled_transform', None)
                        entry.pop('scheduled_reuse', None)
            if has_animation_filepath and not has_composite_output:
                active_name = native_active_layer_name
                if active_name:
                    if active_name in required:
                        pass  # Written by that layer's still render above.
                    elif eligibility.get(active_name, {}).get('kind') == 'STATIC':
                        source_frame = reusable_first.get(active_name)
                        source_path = (Path(scene.render.frame_path(frame=source_frame))
                                       if source_frame is not None else None)
                        target_path = Path(scene.render.frame_path(frame=frame))
                        if source_path and source_path.is_file() and source_path != target_path:
                            import shutil
                            shutil.copy2(source_path, target_path)
                            log('native_image.reused', frame=frame, view_layer=active_name,
                                source=str(source_path), destination=str(target_path))
                        elif not target_path.is_file():
                            raise RuntimeError(f'Cannot preserve native active-layer image for frame {frame}')
            addon._capture_oca_frame_work(scene)
            log('frame.captured', frame=frame,
                reused=[entry['slug'] for job in jobs for entry in job['manifest']
                        if entry.get('cache_frame') is not None])

        report = dict(frame_count=len(frames), render_invocations=len(records),
                      requested_view_layer_renders=sum(len(record['view_layers']) for record in records),
                      view_layer_renders=records,
                      stream_eligibility={name: {'kind': profile['kind'], 'reason': profile['reason']}
                                          for name, profile in eligibility.items()},
                      reused_layers={name: first for name, first in reusable_first.items()},
                      reused_static_layers={name: first for name, first in reusable_first.items()
                                            if eligibility[name]['kind'] == 'STATIC'},
                      requested_pixel_area_total=sum(record['pixel_area'] * len(record['view_layers'])
                                                     for record in records),
                      memory_bounded=True,
                      maximum_concurrent_view_layers=max(
                          (len(record['view_layers']) for record in records), default=0),
                      memory_batch_budget_mib=max(
                          1, int(os.environ.get('HANDOFF_RENDER_MEMORY_BUDGET_MIB', '512'))),
                      estimated_peak_batch_bytes=max(
                          (record['estimated_batch_bytes'] for record in records), default=0),
                      batch_count=len(records),
                      native_output_fallback=False,
                      authored_direct_outputs=len(authored_output_map or {}),
                      render_operator_seconds=sum(record['elapsed_seconds'] for record in records),
                      elapsed_seconds=time.perf_counter() - schedule_started,
                      lifecycle_log=str(lifecycle_path))
        completed = True
    except Exception as exc:
        log('schedule.failed', exception=repr(exc))
        raise
    finally:
        # Restore every compositor link and scene setting even after failure.
        for link in list(tree.links):
            if link.to_node in sink_node_set:
                tree.links.remove(link)
        for source, target in original_links:
            try:
                if target.node in sink_node_set:
                    tree.links.new(source, target)
            except (RuntimeError, ValueError):
                pass
        scene.render.filepath = original_filepath
        for view_layer in scene.view_layers:
            view_layer.use = original_layer_use.get(view_layer.name, True)
        if scene.frame_current != original_frame:
            scene.frame_set(original_frame)
        if not completed:
            addon.cleanup(scene, discard=False)
    addon.dispatch(scene)
    lifecycle_path.with_suffix('.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    log('schedule.complete', **report)
    return report, None


def _pixel_area(scene):
    render = scene.render
    return (int(render.resolution_x * render.resolution_percentage / 100) *
            int(render.resolution_y * render.resolution_percentage / 100))


def _release_render_result(bpy, log, *, frame, view_layer):
    """Release the just-consumed render buffer before the next isolated job.

    File Output writes and HandOff cache validation have completed before this
    is called. Blender's Render Result is repopulated by its next render.
    If the running Blender build refuses the release, retain normal behaviour.
    """
    image = bpy.data.images.get('Render Result')
    released = False
    if image is not None:
        try:
            image.buffers_free()
            released = True
        except (RuntimeError, ReferenceError, AttributeError):
            pass
    log('render_result.released', frame=frame, view_layer=view_layer,
        released=bool(released))
