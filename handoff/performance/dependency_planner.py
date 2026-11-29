"""Opt-in, authoring-data-only shared dependency planner for HandOff LAB.

Does not call frame_set(), evaluated_depsgraph_get(), render(), or mutate RNA.
Proves a *small* class of unchanged render inputs. UNKNOWN never means reuse.
The evidence report is advisory; the static proof is the only eligibility grant.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

# These caches live in the transient Blender process, not in the .blend.
_INDEXES = {}
_SUPPORTED_OBJECT_CONSTRAINTS = frozenset({
    'COPY_LOCATION', 'COPY_ROTATION', 'COPY_SCALE', 'COPY_TRANSFORMS',
    'TRACK_TO', 'DAMPED_TRACK', 'LOCKED_TRACK', 'LIMIT_LOCATION',
    'LIMIT_ROTATION', 'LIMIT_SCALE', 'CHILD_OF',
})
_POSE_PATH = re.compile(r'^pose\.bones\[(["\'])(.*?)\1\]')


def _pointer(owner):
    try:
        return int(owner.as_pointer())
    except (AttributeError, ReferenceError, TypeError):
        return id(owner)


def _curves(action):
    """Enumerate Blender legacy and layered action curves, conservatively."""
    if action is None:
        return []
    curves = []
    curves.extend(list(getattr(action, 'fcurves', ()) or ()))
    for layer in getattr(action, 'layers', ()):
        for strip in getattr(layer, 'strips', ()):
            for bag in getattr(strip, 'channelbags', ()):
                curves.extend(list(getattr(bag, 'fcurves', ()) or ()))
    return curves


def _animation_proof(owner, *, armature_object=False):
    """Whether an object's *object-space matrix* is provably independent of time.

    Armature pose action channels can animate bones without animating the
    armature object's own matrix. Drivers/NLA/other channels remain UNKNOWN.
    This proof makes no claim about evaluated pose bones or skinned geometry.
    """
    ad = getattr(owner, 'animation_data', None)
    if ad is None:
        return True, 'No object animation'
    drivers = list(getattr(ad, 'drivers', ()) or ())
    if drivers and not (armature_object and all(
            _POSE_PATH.match(str(getattr(curve, 'data_path', ''))) for curve in drivers)):
        return False, 'Driver may change object transform or non-pose properties'
    # Bone-pose drivers on an ARMATURE object do not directly change that
    # object's matrix. Bone-parented children and skinned meshes are separately
    # rejected until their evaluated pose/deformation is proven stable.

    if any(list(getattr(track, 'strips', ()) or ()) for track in getattr(ad, 'nla_tracks', ())):
        return False, 'NLA strips may affect object transforms'
    action = getattr(ad, 'action', None)
    curves = _curves(action)
    if not curves:
        return True, ('Only pose-bone drivers; armature object matrix independent'
                      if drivers else 'No effective action curves')
    if not armature_object:
        return False, 'Object action has curves; no frame evaluation performed'
    if not all(_POSE_PATH.match(str(getattr(c, 'data_path', ''))) for c in curves):
        return False, 'Armature action animates properties outside pose bones'
    return True, 'Armature action/driver channels affect pose bones only; object matrix unchanged'


def _curve_samples(owner, frames, *, prefix=None, limit=120):
    """Diagnostic FCurve samples. Never used alone as reuse proof."""
    ad = getattr(owner, 'animation_data', None)
    if ad is None:
        return []
    curves = _curves(getattr(ad, 'action', None))
    out = []
    for curve in curves:
        path = str(getattr(curve, 'data_path', ''))
        if prefix is not None and not path.startswith(prefix):
            continue
        if len(out) >= limit:
            break
        try:
            values = [round(float(curve.evaluate(frame)), 9) for frame in frames]
            out.append({'path': path, 'index': int(getattr(curve, 'array_index', 0)),
                        'values': values, 'varies_at_sampled_frames': len(set(values)) > 1,
                        'note': 'FCurve samples are authored evidence, not evaluated pose/geometry'})
        except Exception as exc:
            out.append({'path': path, 'error': str(exc)})
    return out


class SharedDependencyIndex:
    """One cache for all View Layers and requested frames."""

    def __init__(self, scene, frames):
        self.scene = scene
        self.frames = tuple(int(frame) for frame in frames)
        self._transforms = {}
        self._light = {}
        self._mesh = {}
        self._rig = {}
        self._materials = {}
        self._global = None
        self.layers = {}
        self.objects = {}
        self.calls = {'transform_computed': 0, 'transform_cache_hits': 0,
                      'light_computed': 0, 'light_cache_hits': 0,
                      'rig_computed': 0, 'rig_cache_hits': 0,
                      'material_computed': 0, 'material_cache_hits': 0}

    def transform_proof(self, obj, visiting=None):
        """Conservative proof object.matrix_world does not vary by requested frame."""
        key = _pointer(obj)
        if key in self._transforms:
            self.calls['transform_cache_hits'] += 1
            return self._transforms[key]
        visiting = visiting or frozenset()
        if key in visiting:
            return False, 'Parent/constraint dependency cycle'
        visiting = visiting | {key}
        self.calls['transform_computed'] += 1
        name = str(getattr(obj, 'name', '?'))
        if getattr(obj, 'rigid_body', None) is not None:
            result = False, f'{name}: rigid-body evaluation is unresolved'
        else:
            is_rig = getattr(obj, 'type', None) == 'ARMATURE'
            result = _animation_proof(obj, armature_object=is_rig)
            if result[0] and is_rig:
                # Rest-bone/data channels might indirectly affect child setup.
                from ..animation.analysis import has_effective_animation
                if has_effective_animation(getattr(obj, 'data', None)):
                    result = False, f'{name}: armature datablock is animated'
            if result[0]:
                parent = getattr(obj, 'parent', None)
                if parent is not None:
                    if getattr(obj, 'parent_type', 'OBJECT') != 'OBJECT':
                        result = False, f'{name}: bone/vertex parent requires evaluated transform'
                    else:
                        proven, reason = self.transform_proof(parent, visiting)
                        if not proven:
                            result = False, f'{name}: parent {parent.name} unresolved: {reason}'
            if result[0]:
                for c in getattr(obj, 'constraints', ()):
                    if getattr(c, 'mute', False) or float(getattr(c, 'influence', 1.0)) == 0:
                        continue
                    typ = str(getattr(c, 'type', ''))
                    if typ not in _SUPPORTED_OBJECT_CONSTRAINTS:
                        result = False, f'{name}: unsupported active constraint {typ}'
                        break
                    if getattr(c, 'subtarget', '') or getattr(c, 'space_object', None):
                        result = False, f'{name}: constraint has pose/space subtarget'
                        break
                    target = getattr(c, 'target', None)
                    if target is None:
                        # Limit constraints are intrinsic and deterministic.
                        if typ not in {'LIMIT_LOCATION', 'LIMIT_ROTATION', 'LIMIT_SCALE'}:
                            result = False, f'{name}: constraint target unresolved'
                            break
                    else:
                        ok, why = self.transform_proof(target, visiting)
                        if not ok:
                            result = False, f'{name}: constraint target {target.name}: {why}'
                            break
        self._transforms[key] = result
        self.objects.setdefault(name, {})['transform'] = {'proven': result[0], 'reason': result[1],
                                                             'type': getattr(obj, 'type', None),
                                                             'parent_type': getattr(obj, 'parent_type', None),
                                                             'parent': getattr(getattr(obj, 'parent', None), 'name', None)}
        return result

    def light_proof(self, obj):
        """Requires independent stable shader AND stable inherited transform."""
        key = _pointer(obj)
        if key in self._light:
            self.calls['light_cache_hits'] += 1
            return self._light[key]
        self.calls['light_computed'] += 1
        from . import pre_render
        from ..animation.analysis import has_effective_animation
        data = getattr(obj, 'data', None)
        ok, reason = self.transform_proof(obj)
        if ok and has_effective_animation(data):
            ok, reason = False, 'Light datablock animated'
        if ok and not hasattr(pre_render, '_static_light_shader'):
            ok, reason = False, 'Lab static-light shader predicate not installed'
        if ok:
            ok, reason = pre_render._static_light_shader(data)
        self._light[key] = (ok, reason)
        self.objects.setdefault(obj.name, {})['light'] = {'proven': ok, 'reason': reason}
        return ok, reason

    def material_evidence(self, material):
        """Advisory-only bounded shader graph inspection, NOT render-skip proof.

        This intentionally makes no assertion about stochastic Cycles output,
        texture revisions, modifiers or light/geometry dependencies. Cached
        across all View Layers to avoid repeated shader-graph inspections.
        """
        key = _pointer(material) if material is not None else 0
        if key in self._materials:
            self.calls['material_cache_hits'] += 1
            return self._materials[key]
        self.calls['material_computed'] += 1
        from ..animation.analysis import has_effective_animation
        problems = []
        if material is None:
            problems.append('Missing material')
        elif has_effective_animation(material):
            problems.append('Material animates or has drivers')
        tree = getattr(material, 'node_tree', None) if material else None
        if tree is None:
            problems.append('Non-node material has unmodelled render inputs')
        elif has_effective_animation(tree):
            problems.append('Material node tree has animation/drivers')
        # Bounded whitelist for diagnostic static-input CANDIDATES only.
        # Actual render-reuse authority remains the narrower core predicate.
        known = {
            'ShaderNodeOutputMaterial', 'ShaderNodeBsdfPrincipled',
            'ShaderNodeBsdfDiffuse', 'ShaderNodeEmission',
            'ShaderNodeRGB', 'ShaderNodeValue', 'ShaderNodeMix',
            'ShaderNodeMixRGB', 'ShaderNodeMixShader', 'ShaderNodeAddShader',
            'ShaderNodeMath', 'ShaderNodeVectorMath', 'ShaderNodeTexImage',
            'ShaderNodeNormalMap', 'ShaderNodeBump', 'ShaderNodeTexCoord',
            'ShaderNodeUVMap', 'ShaderNodeMapping', 'ShaderNodeSeparateColor',
            'ShaderNodeCombineColor', 'ShaderNodeHueSaturation',
            'ShaderNodeGamma', 'ShaderNodeBrightContrast', 'ShaderNodeValToRGB',
            'ShaderNodeRGBCurve', 'ShaderNodeSeparateXYZ', 'ShaderNodeCombineXYZ',
        }
        node_count = 0
        if tree is not None:
            nodes = list(getattr(tree, 'nodes', ()))
            node_count = len(nodes)
            if not nodes:
                problems.append('Empty shader tree')
            for node in nodes:
                kind = str(getattr(node, 'bl_idname', ''))
                if kind not in known:
                    problems.append('Unmodelled shader node: ' + kind)
                if getattr(node, 'node_tree', None) is not None:
                    problems.append('Nested node group requires recursive evidence')
                if getattr(node, 'object', None) is not None:
                    problems.append('Shader references object input')
                image = getattr(node, 'image', None)
                if image and getattr(image, 'source', '') in {'MOVIE', 'SEQUENCE'}:
                    problems.append('Time-varying image sequence/movie')
        result = {'status': 'UNKNOWN' if problems else 'STATIC_INPUT_CANDIDATE',
                  'render_skip_authorised': False,
                  'reason': problems[0] if problems else
                      'Bounded shader inputs appear static; Cycles parity not proved',
                  'blockers': list(dict.fromkeys(problems))[:12],
                  'node_count': node_count}
        self._materials[key] = result
        if material is not None:
            self.objects.setdefault('material:' + str(getattr(material, 'name', '?')), {})[
                'material_input_evidence'] = result
        return result

    def rig_influence(self, obj):
        """Record likely influencing bones without claiming evaluated mesh parity.

        This is recorded once per mesh and shared across all View Layers.
        No new reuse permissions are derived from FCurve values.
        """
        key = _pointer(obj)
        if key in self._rig:
            self.calls['rig_cache_hits'] += 1
            return self._rig[key]
        self.calls['rig_computed'] += 1
        result = []
        vgroups = {group.name for group in getattr(obj, 'vertex_groups', ())}
        for mod in getattr(obj, 'modifiers', ()):
            if not getattr(mod, 'show_render', True) or getattr(mod, 'type', '') != 'ARMATURE':
                continue
            rig = getattr(mod, 'object', None)
            if rig is None:
                result.append({'modifier': mod.name, 'status': 'UNKNOWN', 'reason': 'Missing rig target'})
                continue
            deform = {bone.name for bone in getattr(getattr(rig, 'data', None), 'bones', ())
                      if getattr(bone, 'use_deform', False)}
            affected = sorted(vgroups & deform)
            if getattr(mod, 'use_bone_envelopes', False):
                affected = sorted(deform)
            samples = _curve_samples(rig, self.frames, prefix='pose.bones[')
            scoped = [entry for entry in samples if any(
                entry['path'].startswith('pose.bones["' + bone + '"]') or
                entry['path'].startswith("pose.bones['" + bone + "']") for bone in affected)]
            result.append({'modifier': mod.name, 'rig': rig.name,
                           'weighted_bones_hint': affected,
                           'bone_action_channels': scoped,
                           'status': 'UNKNOWN',
                           'reason': ('Bone channel samples omit evaluated constraints, ancestry, drivers, '
                                      'actual vertex weights and Cycles deformation; render required')})
        self._rig[key] = result
        if result:
            self.objects.setdefault(obj.name, {})['rig_influence'] = result
        return result

    def _global_blockers(self):
        if self._global is not None:
            return self._global
        from ..animation.analysis import has_effective_animation
        from . import pre_render
        from ..animation.camera import _fixed_object_mount, camera_context_reason
        scene = self.scene
        reasons = []
        if has_effective_animation(scene):
            reasons.append('Scene-level animation or drivers require evaluation')
        if any(getattr(marker, 'camera', None) for marker in scene.timeline_markers):
            reasons.append('Animated camera marker selection')
        if scene.render.use_motion_blur:
            reasons.append('Motion blur requires shutter-time samples')
        if getattr(scene.cycles, 'use_animated_seed', False):
            reasons.append('Animated Cycles sampling seed')
        ok, why = pre_render._static_world(scene.world)
        if not ok:
            reasons.append('World: ' + why)
        why = camera_context_reason(scene)
        if why:
            reasons.append('Camera: ' + why)
        elif scene.camera is None or not _fixed_object_mount(scene.camera):
            # Do not evaluate the camera in dry-run; safe object mount is proven
            # by the pre-existing, independently tested predicate.
            reasons.append('Camera requires evaluated motion proof')
        self._global = reasons
        return reasons

    def layer_proof(self, layer, gp_profile=None):
        """Classify full-range pixel-input invariance; UNKNOWN means render."""
        from . import pre_render
        from ..animation.analysis import has_effective_animation
        reasons = list(self._global_blockers())
        if getattr(layer, 'material_override', None):
            reasons.append('View Layer material override is not in static subset')
        handler = pre_render._external_handler_reason(self.scene, layer)
        if handler:
            reasons.append(handler)
        if any(obj.hide_render and has_effective_animation(obj) for obj in layer.objects):
            reasons.append('Animated render visibility unresolved')
        camera = self.scene.camera
        gp_objects = [o for o in layer.objects if o.type == 'GREASEPENCIL' and not o.hide_render]
        context_only = bool(gp_objects and gp_profile and gp_profile.get('method') == 'direct_static_gp_data'
                            and any(len(item.get('samples', ())) != len(self.frames)
                                    for item in gp_profile.get('objects', {}).values()))
        if gp_objects and gp_profile is None:
            reasons.append('Grease Pencil profile requires evaluation')
        elif gp_profile and not gp_profile.get('eligible', False):
            reasons.append(str(gp_profile.get('reason', 'Grease Pencil profile uncertain')))
        for obj in layer.objects:
            if obj == camera or getattr(obj, 'hide_render', False):
                continue
            # Armatures and non-instancing empties are relationship objects,
            # not rendered surfaces. Any dependent mesh must prove its own state.
            if obj.type in {'ARMATURE', 'EMPTY'}:
                if obj.type == 'EMPTY' and (getattr(obj, 'instance_type', 'NONE') != 'NONE' or
                        getattr(obj, 'instance_collection', None) is not None):
                    reasons.append(f'{obj.name}: instanced geometry unresolved')
                continue
            if any(slot.link == 'OBJECT' for slot in getattr(obj, 'material_slots', ())):
                reasons.append(f'{obj.name}: object-linked material overrides unresolved')
            if obj.type == 'LIGHT':
                ok, why = self.light_proof(obj)
                if not ok:
                    reasons.append(f'{obj.name}: {why}')
                continue
            if obj.type == 'GREASEPENCIL':
                if not gp_profile or not gp_profile.get('eligible', False):
                    continue
                # Only direct GP profiles certify parent/constraint/modifier
                # invariance without evaluated depsgraph work.
                if gp_profile.get('method') != 'direct_static_gp_data':
                    reasons.append(f'{obj.name}: GP evaluated proof is required')
                continue
            if obj.type != 'MESH':
                reasons.append(f'{obj.name}: unsupported rendered type {obj.type}')
                continue
            if any(getattr(mod, 'show_render', True) for mod in getattr(obj, 'modifiers', ())):
                self.rig_influence(obj)
                reasons.append(f'{obj.name}: render modifiers require evaluated geometry proof')
            ok, why = self.transform_proof(obj)
            if not ok:
                reasons.append(f'{obj.name}: {why}')
            data = getattr(obj, 'data', None)
            if has_effective_animation(data):
                reasons.append(f'{obj.name}: geometry datablock animated')
            keys = getattr(data, 'shape_keys', None)
            if keys and has_effective_animation(keys):
                reasons.append(f'{obj.name}: shape keys animated')
            materials = list(getattr(data, 'materials', ()) or ())
            for material in materials:
                self.material_evidence(material)
            if not materials or any(not pre_render._static_material(mat) for mat in materials):
                reasons.append(f'{obj.name}: material is outside known static-emission subset')
        unique = list(dict.fromkeys(reasons))
        categories = {'MATERIAL': 0, 'MODIFIER': 0, 'ANIMATION_DRIVER': 0,
                      'CONSTRAINT_PARENT': 0, 'LIGHT': 0, 'OTHER': 0}
        for reason in unique:
            lower = reason.lower()
            if 'material' in lower or 'shader' in lower:
                category = 'MATERIAL'
            elif 'modifier' in lower or 'geometry' in lower:
                category = 'MODIFIER'
            elif 'driver' in lower or 'animation' in lower or 'nla' in lower:
                category = 'ANIMATION_DRIVER'
            elif 'constraint' in lower or 'parent' in lower or 'pose' in lower:
                category = 'CONSTRAINT_PARENT'
            elif 'light' in lower:
                category = 'LIGHT'
            else:
                category = 'OTHER'
            categories[category] += 1
        status = 'PROVEN_STATIC' if not unique else 'UNKNOWN'
        row = {'status': status,
               'reason': (gp_profile.get('reason') if status == 'PROVEN_STATIC' and gp_profile else
                          'All supported render inputs proven invariant' if status == 'PROVEN_STATIC' else
                          unique[0]),
               'all_blockers': unique, 'blocker_categories': categories,
               'frames': [{'frame': int(f),
                           'decision': 'REUSE' if status == 'PROVEN_STATIC' and i else 'RENDER',
                           'reference': self.frames[0] if status == 'PROVEN_STATIC' else int(f)}
                          for i, f in enumerate(self.frames)],
               'render_required': 1 if status == 'PROVEN_STATIC' else len(self.frames),
               'reuse_count': len(self.frames)-1 if status == 'PROVEN_STATIC' else 0,
               'evaluation_calls': 0}
        if context_only:
            # _held_drawing_frames intentionally checks its FIRST drawing while
            # proving non-drawing inputs static. This MUST NOT overwrite the
            # full-range source decision with a false all-frames STATIC result.
            existing = self.layers.setdefault(layer.name, {'status': 'UNKNOWN'})
            existing['held_context_proof'] = {'static_non_drawing_inputs': status == 'PROVEN_STATIC',
                                               'reason': row['reason']}
        else:
            self.layers[layer.name] = row
        self._write_report()
        return status == 'PROVEN_STATIC', row['reason']

    def _write_report(self):
        folder = os.environ.get('HANDOFF_DRY_RUN_OUTPUT')
        if not folder:
            return
        target = Path(folder) / 'shared-dependency-evidence.json'
        data = {'schema': 'handoff.lab.shared-dependencies.v1',
                'method': 'authoring data only; zero depsgraph/frame_set/render calls',
                'frames': self.frames,
                'limitations': [
                    'UNKNOWN is always render, not proven changed artwork.',
                    'Authored FCurve samples are diagnostic only, never proof of unchanged evaluated mesh.',
                    'Rig modifiers remain UNKNOWN until evaluated geometry/rig constraints are proven.',
                    'No pixel comparison: pixel deduplication remains post-render.',
                    'The lab static-light shader proof only supports a bounded node subset.',
                    'Runtime scheduling must be pixel-tested before applying reuse to production.'
                ],
                'cache': self.calls,
                'layers': self.layers, 'objects': self.objects}
        tmp = target.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True, default=str) + '\n')
        tmp.replace(target)


def shared_static_proof(scene, layer, frames, gp_profile=None):
    """Opt-in entry point used by the LAB scheduler and dry-run."""
    key = (_pointer(scene), tuple(int(frame) for frame in frames))
    index = _INDEXES.get(key)
    if index is None or index.scene is not scene:
        index = SharedDependencyIndex(scene, frames)
        _INDEXES[key] = index
    return index.layer_proof(layer, gp_profile)
