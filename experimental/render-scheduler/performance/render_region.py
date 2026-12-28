"""Conservative, per-frame render-border optimisation.

The border keeps Blender's original output canvas (``use_crop_to_border`` is
never enabled), so downstream layer placement and OCA coordinates stay in the
same pixel space. Unsupported scene features simply use the user's full render.
"""

from __future__ import annotations

_RESTORE = {}
_GEOMETRY_TYPES = {'MESH', 'CURVE', 'FONT', 'SURFACE', 'META', 'GREASEPENCIL'}
_COMPOSITOR_NODES = {
    'CompositorNodeAlphaOver', 'CompositorNodeAntiAliasing',
    'CompositorNodeBilateralblur', 'CompositorNodeBlur',
    'CompositorNodeCombineColor', 'CompositorNodeDenoise',
    'CompositorNodeDilateErode', 'CompositorNodeGroup',
    'CompositorNodeHueSat', 'CompositorNodeImageCoordinates',
    'CompositorNodeInpaint', 'CompositorNodeInvert',
    'CompositorNodeKuwahara', 'CompositorNodeMaskToSDF',
    'CompositorNodeOutputFile', 'CompositorNodePremulKey',
    'CompositorNodeRGB', 'CompositorNodeRGBToBW',
    'CompositorNodeRLayers', 'CompositorNodeRelativeToPixel',
    'CompositorNodeSeparateColor', 'CompositorNodeSetAlpha',
    'CompositorNodeViewer', 'GeometryNodeMenuSwitch',
    'GeometryNodeSwitch', 'NodeFrame', 'NodeGroupInput',
    'NodeGroupOutput', 'NodeReroute', 'ShaderNodeClamp',
    'ShaderNodeCombineXYZ', 'ShaderNodeMapRange', 'ShaderNodeMath',
    'ShaderNodeMix', 'ShaderNodeSeparateXYZ', 'ShaderNodeTexNoise',
    'ShaderNodeTexVoronoi', 'ShaderNodeTexWhiteNoise', 'ShaderNodeValue',
    'ShaderNodeVectorMath', 'ShaderNodeVectorRotate',
    'CompositorNodeComposite',
}


def _restore_values(render):
    return {name: getattr(render, name) for name in (
        'use_border', 'border_min_x', 'border_max_x', 'border_min_y',
        'border_max_y', 'use_crop_to_border')}


def restore(scene):
    """Restore the render settings saved before the current frame render."""
    if scene is None:
        return
    state = _RESTORE.pop(scene.as_pointer(), None)
    if state:
        render = scene.render
        for name, value in state.items():
            setattr(render, name, value)


def _unsupported_reason(scene):
    render = scene.render
    camera = scene.camera
    if camera is None or camera.type != 'CAMERA':
        return 'No active camera'
    if camera.data.type not in {'PERSP', 'ORTHO'}:
        return 'Panoramic camera projection is not supported'
    if getattr(getattr(camera.data, 'dof', None), 'use_dof', False):
        return 'Depth of field requires full-frame rendering'
    if render.use_border and render.use_crop_to_border:
        return 'Existing crop-to-border changes the image origin; AutoCrop is skipped'
    if not render.film_transparent:
        return 'Opaque world/background requires full-frame rendering'
    if any(getattr(owner, 'use_motion_blur', False) for owner in
           (render, getattr(scene, 'cycles', None), getattr(scene, 'eevee', None)) if owner):
        return 'Motion blur requires full-frame rendering'
    # Blender 5.3 exposes the compositor tree as compositing_node_group;
    # node_tree was the legacy API and is absent in this version.
    compositor = (getattr(scene, 'compositing_node_group', None) or
                  getattr(scene, 'node_tree', None))
    if getattr(scene, 'use_nodes', bool(compositor)) and compositor:
        _, reason = _compositor_support(compositor)
        if reason:
            return reason
        if any(node.bl_idname == 'CompositorNodeRLayers' and node.scene and node.scene != scene
               for node in compositor.nodes):
            return 'Compositor inputs from other scenes require full-frame rendering'
    if any(obj.type in {'VOLUME', 'POINTCLOUD'} and not obj.hide_render
           for obj in scene.objects):
        return 'Volume or point-cloud rendering requires full-frame rendering'
    return None


def _compositor_support(tree):
    """Validate known compositor operations and estimate their pixel support.

    Group nodes are inspected recursively. Filters with linked or spatially
    broad controls receive a deliberately generous 128 px support allowance;
    unknown node types use the full-frame fallback.
    """
    seen = set()
    margin = 16
    maximum_margin = 512

    def scalar_size(node, socket_name, linked_margin=128):
        socket = node.inputs.get(socket_name)
        if socket is None:
            return 0.0
        if socket.is_linked:
            return float(linked_margin)
        value = getattr(socket, 'default_value', 0.0)
        try:
            if isinstance(value, (int, float)):
                return abs(float(value))
            return max(abs(float(component)) for component in value)
        except (TypeError, ValueError):
            return float(linked_margin)

    def visit(group):
        nonlocal margin
        if not group or group.as_pointer() in seen:
            return None
        seen.add(group.as_pointer())
        for node in group.nodes:
            kind = node.bl_idname
            if kind not in _COMPOSITOR_NODES:
                return f'Unsupported compositor node {node.name} ({kind})'
            if kind == 'CompositorNodeGroup':
                reason = visit(node.node_tree)
                if reason:
                    return reason
            elif kind in {'CompositorNodeBlur', 'CompositorNodeBilateralblur',
                          'CompositorNodeKuwahara', 'CompositorNodeInpaint',
                          'CompositorNodeDilateErode'}:
                size_name = 'Size'
                support = scalar_size(node, size_name)
                if kind == 'CompositorNodeBlur':
                    support = max(support, 128.0)
                margin = max(margin, int(support + 16))
            elif kind == 'CompositorNodeDenoise':
                margin = max(margin, 80)
            elif kind in {'CompositorNodeMaskToSDF', 'CompositorNodeAntiAliasing'}:
                margin = max(margin, 128 if kind == 'CompositorNodeMaskToSDF' else 16)
            if margin > maximum_margin:
                return f'Compositor filter support exceeds {maximum_margin} pixels'
        return None

    reason = visit(tree)
    return (None, reason) if reason else (margin, None)


def _corners(obj, matrix_world):
    from mathutils import Vector
    return [matrix_world @ Vector(corner) for corner in obj.bound_box]


def bounds(scene, depsgraph=None, margin_px=16):
    """Return normalized conservative camera bounds, or (None, reason)."""
    reason = _unsupported_reason(scene)
    if reason:
        return None, reason
    if depsgraph is None:
        import bpy
        depsgraph = bpy.context.evaluated_depsgraph_get()
    from bpy_extras.object_utils import world_to_camera_view

    camera = scene.camera.evaluated_get(depsgraph)
    points = []
    uncertain = False
    # All view layers are included: one scene may feed multiple Render Layers
    # nodes, and the shared render border must contain every enabled output.
    members = {}
    for view_layer in scene.view_layers:
        if not view_layer.use:
            continue
        for obj in view_layer.objects:
            if obj.type in _GEOMETRY_TYPES and not obj.hide_render:
                members[obj.as_pointer()] = obj

    evaluated_members = []
    for obj in members.values():
        try:
            evaluated = obj.evaluated_get(depsgraph)
            if not evaluated.bound_box:
                uncertain = True
                continue
            evaluated_members.append((evaluated, evaluated.matrix_world.copy()))
        except Exception:
            uncertain = True
    # Include evaluated collection/Geometry Nodes instances, whose source
    # object's ordinary matrix does not describe their rendered placement.
    try:
        for instance in depsgraph.object_instances:
            if not instance.is_instance:
                continue
            evaluated = instance.object
            if evaluated and evaluated.type in _GEOMETRY_TYPES:
                evaluated_members.append((evaluated, instance.matrix_world.copy()))
    except Exception:
        return None, 'Evaluated object instances could not be inspected'

    for evaluated, matrix_world in evaluated_members:
        try:
            corners = _corners(evaluated, matrix_world)
            if (evaluated.type == 'GREASEPENCIL' and
                    all((corners[0] - point).length < 1e-8 for point in corners[1:])):
                return None, f'Grease Pencil bounds are unavailable for {evaluated.name}'
            projected = [world_to_camera_view(scene, camera, point) for point in corners]
            front = [point for point in projected if point.z > 0]
            if not front:
                continue
            if len(front) != len(projected):
                # A bound crossing the camera plane cannot be safely enclosed
                # by projecting only its corners.
                return None, 'Geometry crosses the camera plane'
            points.extend((point.x, point.y) for point in front)
        except Exception:
            uncertain = True

    if uncertain:
        return None, 'Some evaluated geometry bounds could not be read'
    if not points:
        return None, 'No renderable geometry bounds were found'

    compositor = (getattr(scene, 'compositing_node_group', None) or
                  getattr(scene, 'node_tree', None))
    if compositor and getattr(scene, 'use_nodes', True):
        support_margin, reason = _compositor_support(compositor)
        if reason:
            return None, reason
        margin_px = max(int(margin_px), support_margin)

    width = max(1, int(scene.render.resolution_x * scene.render.resolution_percentage / 100))
    height = max(1, int(scene.render.resolution_y * scene.render.resolution_percentage / 100))
    pad_x = max(1, margin_px) / width
    pad_y = max(1, margin_px) / height
    min_x = max(0.0, min(p[0] for p in points) - pad_x)
    max_x = min(1.0, max(p[0] for p in points) + pad_x)
    min_y = max(0.0, min(p[1] for p in points) - pad_y)
    max_y = min(1.0, max(p[1] for p in points) + pad_y)

    render = scene.render
    if render.use_border:
        min_x = max(min_x, render.border_min_x)
        max_x = min(max_x, render.border_max_x)
        min_y = max(min_y, render.border_min_y)
        max_y = min(max_y, render.border_max_y)
    if max_x <= min_x or max_y <= min_y:
        return None, 'Projected bounds do not intersect the active render border'
    return (min_x, max_x, min_y, max_y), None


def apply(scene, *, enabled, minimum_savings, depsgraph=None, margin_px=16):
    """Apply a per-frame border if its estimated pixel savings meet the limit."""
    restore(scene)
    if not enabled:
        return {'applied': False, 'reason': 'Disabled'}
    result, reason = bounds(scene, depsgraph, margin_px=margin_px)
    if result is None:
        return {'applied': False, 'reason': reason}

    render = scene.render
    base = ((render.border_min_x, render.border_max_x,
             render.border_min_y, render.border_max_y) if render.use_border
            else (0.0, 1.0, 0.0, 1.0))
    x0, x1, y0, y1 = result
    bx0, bx1, by0, by1 = base
    base_area = max(0.0, bx1 - bx0) * max(0.0, by1 - by0)
    area = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    savings = 100.0 * (1.0 - area / base_area) if base_area else 0.0
    if savings < max(0.0, min(99.0, float(minimum_savings))):
        return {'applied': False, 'reason': 'Estimated pixel savings below threshold',
                'estimated_savings_percent': savings}

    _RESTORE[scene.as_pointer()] = _restore_values(render)
    render.use_border = True
    render.border_min_x, render.border_max_x = x0, x1
    render.border_min_y, render.border_max_y = y0, y1
    # Do not change crop-to-border: a user-authored crop remains their choice.
    return {'applied': True, 'bounds': result, 'estimated_savings_percent': savings}
