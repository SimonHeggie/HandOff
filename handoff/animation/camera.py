"""Evaluated camera state for temporal source-cache eligibility."""


def _transform_dependencies_supported(camera):
    """Viewport evaluation can prove rigid object transforms, not render geometry."""
    pending = [camera]
    seen = set()
    while pending:
        obj = pending.pop()
        if obj in seen:
            continue
        seen.add(obj)
        if obj.parent:
            if obj.parent_type != 'OBJECT':
                return False
            pending.append(obj.parent)
        for constraint in obj.constraints:
            # A mesh surface, vertex group, path or pose evaluated for the
            # viewport may differ from its render-time tessellation or rig.
            if constraint.type not in {
                    'COPY_LOCATION', 'COPY_ROTATION', 'COPY_SCALE', 'COPY_TRANSFORMS',
                    'TRACK_TO', 'DAMPED_TRACK', 'LOCKED_TRACK', 'CHILD_OF',
                    'LIMIT_LOCATION', 'LIMIT_ROTATION', 'LIMIT_SCALE', 'TRANSFORM'}:
                return False
            if getattr(constraint, 'subtarget', '') or getattr(constraint, 'space_object', None):
                return False
            target = getattr(constraint, 'target', None)
            if target:
                pending.append(target)
        for owner in (obj, camera.data) if obj == camera else (obj,):
            animation = owner.animation_data
            if animation and any(curve.driver.type == 'SCRIPTED' and
                                 not curve.driver.is_simple_expression for curve in animation.drivers
                                 if owner == camera.data or not curve.data_path.startswith('pose.bones[')):
                return False
    return True


def camera_context_reason(scene):
    if scene.render.use_motion_blur:
        # Integer frames cannot prove invariance throughout the Cycles shutter.
        return 'Motion blur requires fresh shutter-time samples'
    if any(marker.camera for marker in scene.timeline_markers):
        return 'Timeline markers can change the active camera'
    camera = scene.camera
    if camera is None:
        return 'Missing scene camera'
    if camera.data.type not in {'ORTHO', 'PERSP'} or camera.data.dof.use_dof:
        return 'Camera projection or depth of field is outside the static subset'
    if not _transform_dependencies_supported(camera):
        return 'Camera depends on geometry or drivers outside the evaluated transform subset'
    return ''


def evaluated_view(scene, graph):
    """Hashable world/projection matrices and clipping state at the current time."""
    evaluated = scene.camera.evaluated_get(graph)
    if not evaluated.is_evaluated:
        raise ValueError('Camera evaluated transform is unavailable')
    data = evaluated.data
    if data.type not in {'ORTHO', 'PERSP'} or data.dof.use_dof:
        raise ValueError('Evaluated camera projection or depth of field requires fresh rendering')
    render = scene.render
    projection = evaluated.calc_matrix_camera(
        graph, x=max(1, render.resolution_x * render.resolution_percentage // 100),
        y=max(1, render.resolution_y * render.resolution_percentage // 100),
        scale_x=render.pixel_aspect_x, scale_y=render.pixel_aspect_y)
    return (tuple(tuple(row) for row in evaluated.matrix_world),
            tuple(tuple(row) for row in projection), data.type, data.clip_start, data.clip_end)


def _fixed_object_mount(camera):
    """Prove that ordinary object parenting cannot animate the camera matrix.

    Pose-bone channels move bones in armature space. They do not move an
    object parented to the armature object itself. Bone parenting, constraints,
    simulation and other transform channels still require evaluated samples.
    """
    from .analysis import has_effective_animation

    if has_effective_animation(camera.data):
        return False
    obj = camera
    while obj:
        if (obj.constraints or obj.rigid_body or obj.parent_type != 'OBJECT' or
                obj.type not in {'CAMERA', 'EMPTY', 'ARMATURE'}):
            return False
        if has_effective_animation(obj):
            animation = obj.animation_data
            if obj.type != 'ARMATURE' or any(track.strips for track in animation.nla_tracks):
                return False
            curves = [animation.drivers]
            action = animation.action
            if action:
                curves.append(getattr(action, 'fcurves', ()))
                curves.extend(bag.fcurves for layer in action.layers for strip in layer.strips
                              for bag in getattr(strip, 'channelbags', ()))
            if any(not curve.data_path.startswith('pose.bones[')
                   for collection in curves for curve in collection):
                return False
        obj = obj.parent
    return True


def camera_reuse_reason(scene, layer, frames):
    """Return an uncertainty/change reason, or an empty string for a stable view."""
    import bpy

    if reason := camera_context_reason(scene):
        return reason
    camera = scene.camera
    if _fixed_object_mount(camera):
        return ''
    previous = scene.frame_current, scene.frame_subframe
    reference = None
    try:
        for frame in frames:
            if (scene.frame_current, scene.frame_subframe) != (frame, 0):
                scene.frame_set(frame)
            with bpy.context.temp_override(scene=scene, view_layer=layer):
                state = evaluated_view(scene, bpy.context.evaluated_depsgraph_get())
            if reference is not None and state != reference:
                return f'Evaluated camera view or projection changes at frame {frame}'
            reference = state
    except (RuntimeError, ReferenceError, ValueError) as exc:
        return f'Camera evaluated state unavailable: {exc}'
    finally:
        if (scene.frame_current, scene.frame_subframe) != previous:
            scene.frame_set(previous[0], subframe=previous[1])
    return ''
