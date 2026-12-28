"""Experimental per-View-Layer render regions for simple layered artwork.

Unlike a scene-wide border, each job here renders one Blender View Layer with
its own camera-space region. Eligibility is intentionally narrow: unknown
materials, render dependencies, or compositor nodes return a full-frame job.
This module is a scheduler primitive; the existing compositor File Output
pipeline still renders all View Layers together and does not call it yet.
"""

from __future__ import annotations

import math
import time
from pathlib import Path

_INTERNAL_RENDER_SCENES = set()


def is_internal_render(scene):
    return scene is not None and scene.as_pointer() in _INTERNAL_RENDER_SCENES


def image_alpha_uv_bounds(image, threshold=1e-6):
    """Return the tight nonzero-alpha UV rectangle for a static image mask."""
    import numpy as np

    if image is None or image.source not in {'GENERATED', 'FILE'}:
        return None, 'Mask image must be a static generated or file image'
    width, height = (int(image.size[0]), int(image.size[1]))
    if width < 1 or height < 1 or image.channels < 4:
        return None, 'Mask image has no usable alpha channel'
    try:
        pixels = np.empty(width * height * 4, dtype=np.float32)
        image.pixels.foreach_get(pixels)
        alpha = pixels.reshape((height, width, 4))[..., 3]
    except Exception as exc:
        return None, 'Cannot read mask alpha: ' + str(exc)
    ys, xs = np.nonzero(alpha > float(threshold))
    if not len(xs):
        return None, 'Mask is fully transparent'
    # Blender image row zero is the bottom row, matching UV v=0.
    return (float(xs.min()) / width, float(xs.max() + 1) / width,
            float(ys.min()) / height, float(ys.max() + 1) / height), None


def _linked_node(tree, socket):
    return next((link.from_node for link in tree.links if link.to_socket == socket), None)


def _direct_image_alpha(material):
    """Recognise only a direct image-alpha transparency chain."""
    if not material or not material.use_nodes or material.animation_data:
        return None, 'Material is missing nodes or has animated material state'
    tree = material.node_tree
    if tree.animation_data:
        return None, 'Animated shader graphs are unsupported for alpha bounds'
    outputs = [node for node in tree.nodes if node.bl_idname == 'ShaderNodeOutputMaterial'
               and node.is_active_output]
    if len(outputs) != 1:
        return None, 'Material must have one active surface output'
    surface = _linked_node(tree, outputs[0].inputs.get('Surface'))
    alpha_socket = None
    if surface and surface.bl_idname == 'ShaderNodeBsdfPrincipled':
        alpha_socket = surface.inputs.get('Alpha')
    elif surface and surface.bl_idname == 'ShaderNodeMixShader':
        shader_nodes = [_linked_node(tree, surface.inputs[index]) for index in (1, 2)]
        if not (shader_nodes[0] and shader_nodes[0].bl_idname == 'ShaderNodeBsdfTransparent'
                and shader_nodes[1] and shader_nodes[1].bl_idname == 'ShaderNodeEmission'):
            return None, 'Alpha mask must select transparent then emission surfaces'
        alpha_socket = surface.inputs[0]
    else:
        return None, 'Material output is not a supported alpha surface'
    tex = _linked_node(tree, alpha_socket) if alpha_socket else None
    if not tex or tex.bl_idname != 'ShaderNodeTexImage' or not tex.image:
        return None, 'Surface alpha is not driven directly by an image texture'
    # Image datablock source was restricted to static FILE/GENERATED above;
    # ImageUser.frame_duration also has a non-animation default on static images.
    vector = tex.inputs.get('Vector')
    if not vector or not vector.is_linked:
        return None, 'Alpha texture must have an explicit UV mapping'
    uv_source = _linked_node(tree, vector)
    if not uv_source or uv_source.bl_idname not in {'ShaderNodeTexCoord', 'ShaderNodeUVMap'}:
        return None, 'Procedural or transformed texture coordinates are unsupported'
    link = next((link for link in tree.links if link.to_socket == vector), None)
    if uv_source.bl_idname == 'ShaderNodeTexCoord' and (not link or link.from_socket.name != 'UV'):
        return None, 'Alpha mask does not use UV texture coordinates'
    return tex, None


def _simple_surface_material(material):
    """Return whether every surface contribution is spatially local and opaque/emissive."""
    if not material or not material.use_nodes or material.animation_data:
        return False
    tree = material.node_tree
    if tree.animation_data:
        return False
    outputs = [node for node in tree.nodes if node.bl_idname == 'ShaderNodeOutputMaterial'
               and node.is_active_output]
    if len(outputs) != 1:
        return False
    surface = _linked_node(tree, outputs[0].inputs.get('Surface'))
    if surface and surface.bl_idname == 'ShaderNodeEmission':
        return True
    if surface and surface.bl_idname == 'ShaderNodeMixShader':
        shader_nodes = [_linked_node(tree, surface.inputs[index]) for index in (1, 2)]
        return (any(node and node.bl_idname == 'ShaderNodeBsdfTransparent' for node in shader_nodes)
                and any(node and node.bl_idname == 'ShaderNodeEmission' for node in shader_nodes)
                and _direct_image_alpha(material)[0] is not None)
    return False


def _compositor_dependencies(scene):
    """Return the active output's reachable nodes, rejecting unknown effects."""
    tree = getattr(scene, 'compositing_node_group', None)
    if tree is None:
        tree = getattr(scene, 'node_tree', None)
    if (tree is None or not getattr(scene, 'use_nodes', True) or
            not getattr(scene.render, 'use_compositing', True)):
        return [], None
    terminals = {'CompositorNodeComposite', 'CompositorNodeViewer',
                 'CompositorNodeOutputFile', 'NodeGroupOutput'}
    allowed = terminals | {'CompositorNodeRLayers', 'CompositorNodeBlur',
                           'NodeReroute', 'NodeFrame'}
    roots = []
    for node in tree.nodes:
        if node.bl_idname in terminals and getattr(node, 'is_active_output', True):
            roots.extend(socket for socket in node.inputs if socket.is_linked and
                         getattr(socket, 'type', '') in {'RGBA', 'COLOR'})
    if not roots:
        return [], 'Compositor graph has no linked active image output'
    visited = set()
    reachable = []
    stack = list(roots)
    while stack:
        socket = stack.pop()
        node = socket.links[0].from_node if socket.is_linked else None
        if node is None or node.as_pointer() in visited:
            continue
        visited.add(node.as_pointer())
        if node.bl_idname not in allowed:
            return reachable, f'Compositor node {node.name} has unknown render influence'
        if getattr(node, 'mute', False):
            return reachable, f'Muted compositor node {node.name} has ambiguous passthrough behavior'
        reachable.append(node)
        for input_socket in node.inputs:
            if input_socket.is_linked:
                stack.append(input_socket)
    render_layers = [node for node in reachable if node.bl_idname == 'CompositorNodeRLayers']
    if len(render_layers) != 1:
        return reachable, 'Active compositor result must depend on exactly one Render Layers node'
    return reachable, None


def _barycentric_map(point, triangle):
    (a, pa), (b, pb), (c, pc) = triangle
    v0 = (b[0] - a[0], b[1] - a[1])
    v1 = (c[0] - a[0], c[1] - a[1])
    v2 = (point[0] - a[0], point[1] - a[1])
    denom = v0[0] * v1[1] - v1[0] * v0[1]
    if abs(denom) < 1e-12:
        return None
    v = (v2[0] * v1[1] - v1[0] * v2[1]) / denom
    w = (v0[0] * v2[1] - v2[0] * v0[1]) / denom
    u = 1.0 - v - w
    if min(u, v, w) < -1e-6:
        return None
    return tuple(u * pa[i] + v * pb[i] + w * pc[i] for i in range(3))


def _alpha_mask_object_bounds(scene, obj_eval, depsgraph, camera_eval, matrix_world=None):
    """Project a single UV-mapped quad's image-alpha support into the camera."""
    if obj_eval.type != 'MESH' or len(obj_eval.modifiers) or len(obj_eval.material_slots) != 1:
        return None, 'Alpha-aware bounds support an unmodified, single-material mesh'
    material = obj_eval.material_slots[0].material
    texture, reason = _direct_image_alpha(material)
    if reason:
        return None, reason
    uv_bounds, reason = image_alpha_uv_bounds(texture.image)
    if reason:
        if reason == 'Mask is fully transparent':
            return (), None
        return None, reason
    if texture.interpolation not in {'Closest', 'Linear'}:
        return None, 'Unsupported image interpolation for alpha bounds'

    mesh = None
    try:
        mesh = obj_eval.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
        uv_layer = mesh.uv_layers.active
        if not uv_layer or len(mesh.polygons) != 1 or mesh.polygons[0].loop_total != 4:
            return None, 'Alpha-aware mapping currently requires one UV-mapped quad'
        poly = mesh.polygons[0]
        loops = range(poly.loop_start, poly.loop_start + poly.loop_total)
        corners = []
        for loop_index in loops:
            loop = mesh.loops[loop_index]
            uv = uv_layer.data[loop_index].uv
            co = mesh.vertices[loop.vertex_index].co
            corners.append(((float(uv.x), float(uv.y)), (float(co.x), float(co.y), float(co.z))))
        u0, u1, v0, v1 = uv_bounds
        quad_uv = [corner[0] for corner in corners]
        if min(u for u, _ in quad_uv) > u0 or max(u for u, _ in quad_uv) < u1 or \
                min(v for _, v in quad_uv) > v0 or max(v for _, v in quad_uv) < v1:
            return None, 'Texture alpha support is outside the quad UV bounds'
        triangles = ((corners[0], corners[1], corners[2]),
                     (corners[0], corners[2], corners[3]))
        from mathutils import Vector
        from bpy_extras.object_utils import world_to_camera_view
        matrix = matrix_world or obj_eval.matrix_world
        projected = []
        for uv_point in ((u0, v0), (u1, v0), (u1, v1), (u0, v1)):
            local = None
            for triangle in triangles:
                local = _barycentric_map(uv_point, triangle)
                if local is not None:
                    break
            if local is None:
                return None, 'Alpha mask rectangle cannot be mapped through the quad UVs'
            point = matrix @ Vector(local)
            projected.append(world_to_camera_view(scene, camera_eval, point))
        if any(point.z <= 0 for point in projected):
            return None, 'Alpha-masked quad crosses the camera plane'
        return (min(point.x for point in projected), max(point.x for point in projected),
                min(point.y for point in projected), max(point.y for point in projected)), None
    except Exception as exc:
        return None, 'Alpha UV projection failed: ' + str(exc)
    finally:
        if mesh is not None:
            obj_eval.to_mesh_clear()


def _object_bounds(scene, obj_eval, camera_eval, matrix_world=None):
    from mathutils import Vector
    from bpy_extras.object_utils import world_to_camera_view
    matrix = matrix_world or obj_eval.matrix_world
    projected = [world_to_camera_view(scene, camera_eval, matrix @ Vector(corner))
                 for corner in obj_eval.bound_box]
    front = [point for point in projected if point.z > 0]
    if not front:
        return (), None
    if len(front) != len(projected):
        return None, 'Object bounds cross the camera plane'
    return (min(point.x for point in front), max(point.x for point in front),
            min(point.y for point in front), max(point.y for point in front)), None


def _safe_simple_render(scene, view_layer):
    if scene.render.engine not in {'CYCLES', 'BLENDER_EEVEE_NEXT'}:
        return False, 'Render engine is outside the validated Cycles/Eevee subset'
    if not scene.render.film_transparent:
        return False, 'Opaque world/background can contribute outside geometry bounds'
    if getattr(scene.render, 'use_sequencer', False):
        return False, 'Sequencer effects are outside the region dependency subset'
    if scene.render.use_motion_blur or getattr(getattr(scene, 'cycles', None), 'use_motion_blur', False):
        return False, 'Motion blur requires full-frame rendering'
    if getattr(getattr(scene, 'cycles', None), 'use_denoising', False):
        return False, 'Cycles denoising needs a validated surrounding-pixel margin'
    if any(obj.type == 'LIGHT' and not obj.hide_render for obj in view_layer.objects):
        return False, 'Lighting and shadow dependencies require full-frame rendering'
    reachable, error = _compositor_dependencies(scene)
    if error:
        return False, error
    for node in reachable:
        if node.bl_idname == 'CompositorNodeRLayers' and node.scene and node.scene != scene:
            return False, 'External scene compositor inputs are unsupported'
    for obj in view_layer.objects:
        if obj.hide_render or obj.type not in {'MESH', 'CURVE', 'FONT', 'SURFACE', 'META'}:
            continue
        if not obj.material_slots or any(not _simple_surface_material(slot.material)
                                         for slot in obj.material_slots):
            return False, f'Material influence is unsupported on {obj.name}'
    return True, ''


def _compositor_margin(scene):
    """Conservative support margin for the initial Blur compositor subset."""
    reachable, error = _compositor_dependencies(scene)
    if error:
        return None
    if not reachable:
        return 0
    margin = 0
    for node in reachable:
        if node.bl_idname != 'CompositorNodeBlur':
            continue
        size = node.inputs.get('Size')
        if size is None or size.is_linked:
            return None
        try:
            margin = max(margin, int(max(abs(float(v)) for v in size.default_value)) + 2)
        except (TypeError, ValueError):
            return None
    return margin


def plan_view_layer_jobs(scene, *, depsgraph=None, minimum_savings=20.0,
                         base_margin_px=16, alpha_threshold=1e-6):
    """Create independent safe region plans for enabled View Layers."""
    import bpy
    if depsgraph is None:
        depsgraph = bpy.context.evaluated_depsgraph_get()
    if not scene.camera or scene.camera.data.type not in {'PERSP', 'ORTHO'}:
        return [], 'An active perspective or orthographic camera is required'
    camera_eval = scene.camera.evaluated_get(depsgraph)
    width = max(1, round(scene.render.resolution_x * scene.render.resolution_percentage / 100))
    height = max(1, round(scene.render.resolution_y * scene.render.resolution_percentage / 100))
    compositor_margin = _compositor_margin(scene)
    compositor_supported = compositor_margin is not None
    compositor_margin = compositor_margin or 0
    base_border = ((scene.render.border_min_x, scene.render.border_max_x,
                    scene.render.border_min_y, scene.render.border_max_y)
                   if scene.render.use_border else (0.0, 1.0, 0.0, 1.0))
    base_area = max(1e-12, (base_border[1] - base_border[0]) *
                    (base_border[3] - base_border[2]))
    jobs = []
    for view_layer in scene.view_layers:
        if not view_layer.use:
            continue
        eligible, reason = _safe_simple_render(scene, view_layer)
        if not compositor_supported:
            eligible, reason = False, 'Compositor filter has an unbounded or linked radius'
        margin_px = max(int(base_margin_px), compositor_margin)
        unsupported_types = [obj.name for obj in view_layer.objects if not obj.hide_render
                             and obj.type in {'GREASEPENCIL', 'VOLUME', 'POINTCLOUD', 'CURVES'}]
        if unsupported_types:
            eligible, reason = False, 'Unsupported render geometry: ' + ', '.join(unsupported_types[:4])
        bounds = []
        evidence = []
        for obj in view_layer.objects:
            if obj.hide_render or obj.type not in {'MESH', 'CURVE', 'FONT', 'SURFACE', 'META'}:
                continue
            evaluated = obj.evaluated_get(depsgraph)
            alpha_bounds, alpha_reason = _alpha_mask_object_bounds(
                scene, evaluated, depsgraph, camera_eval)
            if alpha_bounds == ():
                evidence.append({'object': obj.name, 'method': 'alpha-mask-empty'})
                continue
            if alpha_bounds is not None:
                box, method = alpha_bounds, 'image-alpha-uv'
            else:
                box, box_reason = _object_bounds(scene, evaluated, camera_eval)
                if box is None:
                    eligible, reason = False, box_reason
                    continue
                method = 'evaluated-geometry-fallback'
                alpha_reason = alpha_reason or 'No supported alpha mask'
            if box:
                bounds.append(box)
                evidence.append({'object': obj.name, 'method': method, 'reason': alpha_reason})
        if not bounds:
            eligible, reason = False, reason or 'No camera-visible geometry bounds'
            region = base_border
        else:
            x0 = max(base_border[0], min(box[0] for box in bounds) - margin_px / width)
            x1 = min(base_border[1], max(box[1] for box in bounds) + margin_px / width)
            y0 = max(base_border[2], min(box[2] for box in bounds) - margin_px / height)
            y1 = min(base_border[3], max(box[3] for box in bounds) + margin_px / height)
            if x1 <= x0 or y1 <= y0:
                eligible, reason = False, 'Predicted bounds miss the existing user render border'
                region = base_border
                jobs.append(dict(view_layer=view_layer.name, region=region,
                                 estimated_savings_percent=0.0, eligible=False,
                                 reason=reason, margin_px=margin_px, width=width,
                                 height=height, evidence=evidence))
                continue
            region = (x0, x1, y0, y1)
        area = max(0.0, region[1] - region[0]) * max(0.0, region[3] - region[2])
        savings = 100.0 * (1.0 - area / base_area)
        if savings < float(minimum_savings):
            eligible, reason = False, 'Estimated savings below configured threshold'
        jobs.append(dict(view_layer=view_layer.name, region=region if eligible else base_border,
                         estimated_savings_percent=savings if eligible else 0.0,
                         eligible=eligible, reason=reason, margin_px=margin_px,
                         width=width, height=height, evidence=evidence,
                         fallback_region=base_border))
    return jobs, None


def _render_state(scene):
    render = scene.render
    names = ('use_border', 'border_min_x', 'border_max_x', 'border_min_y',
             'border_max_y', 'use_crop_to_border', 'filepath', 'resolution_percentage')
    state = {name: getattr(render, name) for name in names}
    state['image_format'] = render.image_settings.file_format
    state['image_color_mode'] = render.image_settings.color_mode
    state['image_color_depth'] = render.image_settings.color_depth
    state['compositor_layers'] = []
    tree = getattr(scene, 'compositing_node_group', None) or getattr(scene, 'node_tree', None)
    if tree:
        state['compositor_layers'] = [(node, node.layer) for node in tree.nodes
                                      if node.bl_idname == 'CompositorNodeRLayers']
    return state


def _restore_render_state(scene, state):
    render = scene.render
    for name, value in state.items():
        if name in {'image_format', 'image_color_mode', 'image_color_depth', 'compositor_layers'}:
            continue
        setattr(render, name, value)
    render.image_settings.file_format = state['image_format']
    render.image_settings.color_mode = state['image_color_mode']
    render.image_settings.color_depth = state['image_color_depth']
    for node, layer in state['compositor_layers']:
        try:
            node.layer = layer
        except ReferenceError:
            pass


def render_view_layer_jobs(scene, jobs, output_directory, *, render_operator=None,
                           full_frame_baseline=None):
    """Render eligible plans independently and save full-canvas RGBA outputs.

    Every border is local to one blocking ``bpy.ops.render.render(layer=...)``
    call. Crop-to-border remains disabled so returned files retain exact canvas
    dimensions/origin. Unsupported plans are rendered at the original user
    border. ``full_frame_baseline`` can provide previously measured per-layer
    full-border times; if a crop takes longer, that job is rerendered at the
    original border and the full render replaces the crop output.
    """
    import bpy
    output_directory = Path(output_directory)
    output_directory.mkdir(parents=True, exist_ok=True)
    render_operator = render_operator or bpy.ops.render.render
    state = _render_state(scene)
    pointer = scene.as_pointer()
    # The compositor is part of the render result, not a passive collection
    # of independent Render Layers nodes. Repointing every node (the former
    # prototype behaviour) silently made multi-source graphs render the same
    # source into otherwise unrelated branches. Until branch isolation is
    # implemented and validated, accept only a single-RLayers graph.
    compositor_layers = state.get('compositor_layers', [])
    distinct_layers = {getattr(node, 'layer', '') for node, _ in compositor_layers}
    if len(compositor_layers) > 1 or len(distinct_layers) > 1:
        raise RuntimeError('Independent View Layer rendering is disabled for compositor graphs with multiple Render Layers nodes; branch isolation is not proven')
    _INTERNAL_RENDER_SCENES.add(pointer)
    results = []
    try:
        scene.render.use_crop_to_border = False
        scene.render.image_settings.file_format = 'PNG'
        scene.render.image_settings.color_mode = 'RGBA'
        scene.render.image_settings.color_depth = '8'
        tree = getattr(scene, 'compositing_node_group', None)
        if tree is None:
            tree = getattr(scene, 'node_tree', None)
        for index, job in enumerate(jobs):
            layer_name = job['view_layer']
            layer = scene.view_layers.get(layer_name)
            if layer is None:
                raise RuntimeError('View Layer disappeared during render scheduling: ' + layer_name)
            base_region = job.get('fallback_region', (0.0, 1.0, 0.0, 1.0))
            region = job['region'] if job['eligible'] else base_region
            if tree:
                for node in tree.nodes:
                    if node.bl_idname == 'CompositorNodeRLayers':
                        node.layer = layer_name
            path = output_directory / f'{index:03d}_{layer_name}.png'
            def render_at(target_region):
                scene.render.use_border = target_region != (0.0, 1.0, 0.0, 1.0)
                scene.render.border_min_x, scene.render.border_max_x = target_region[0], target_region[1]
                scene.render.border_min_y, scene.render.border_max_y = target_region[2], target_region[3]
                scene.render.filepath = str(path)
                start_time = time.perf_counter()
                status = render_operator(scene=scene.name, layer=layer_name, write_still=True)
                duration = time.perf_counter() - start_time
                if status is not None and 'CANCELLED' in status:
                    raise RuntimeError('Blender cancelled the View Layer render')
                return duration
            try:
                elapsed = render_at(region)
            except Exception:
                if not job['eligible']:
                    raise
                path.unlink(missing_ok=True)
                elapsed = render_at(base_region)
                region = base_region
                job = dict(job, eligible=False, reason='Cropped render failed; full-border retry succeeded')
            baseline = (full_frame_baseline or {}).get(layer_name)
            if job['eligible'] and baseline is not None and elapsed >= float(baseline):
                path.unlink(missing_ok=True)
                elapsed += render_at(base_region)
                region = base_region
                job = dict(job, eligible=False, reason='Crop slower than measured full-border render')
            results.append(dict(view_layer=layer_name, path=str(path),
                                elapsed_seconds=elapsed, region=region,
                                estimated_savings_percent=job['estimated_savings_percent'],
                                cropped=bool(job['eligible']), reason=job['reason']))
    finally:
        _INTERNAL_RENDER_SCENES.discard(pointer)
        _restore_render_state(scene, state)
    return results
