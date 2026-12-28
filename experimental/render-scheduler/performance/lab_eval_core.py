"""Pure calculations for LAB evaluated frame observations, not render-skip proofs.

All data passed here is scalar/small matrix evidence. Shader variation, geometry
modifiers, occlusion, stochastic Cycles and compositor output are unproven.
"""
from __future__ import annotations

import math


def signature_equal(a, b, atol=1e-6):
    """Finite numeric vectors can be compared within explicitly documented epsilon."""
    if not isinstance(a, (list, tuple)) or not isinstance(b, (list, tuple)) or len(a) != len(b):
        return False
    try:
        return all(math.isfinite(float(x)) and math.isfinite(float(y)) and
                   abs(float(x)-float(y)) <= atol for x,y in zip(a,b))
    except (ValueError, TypeError, OverflowError):
        return False


def build_delta_report(samples, *, frames, layer_membership, layer_bone_influence=None, atol=1e-6):
    """Summarise observed changes for all source layers WITHOUT authorising reuse.

    samples: {str(frame): {'objects': {name:{'matrix': [...], 'type':...,
                                       'light': optional vector}},
                          'bones': {rig:{bone:matrix}},
                          'camera': name}}
    """
    frames = [int(f) for f in frames]
    layer_bone_influence = layer_bone_influence or {}
    result = {'schema': 'handoff.lab.evaluated-observations.v1',
              'frames': frames, 'matrix_tolerance': atol,
              'reuse_authorised': False,
              'note': 'Observed transform/pose/light changes are advisory ONLY. Geometry, materials, visibility and actual Cycles pixels not certified.',
              'transitions': [], 'layers': {}}
    for a,b in zip(frames, frames[1:]):
        before, after = samples.get(str(a), {}), samples.get(str(b), {})
        old, new = before.get('objects', {}), after.get('objects', {})
        objects = sorted(set(old)|set(new))
        changed=[]; unchanged=[]; unknown=[]; changed_lights=[]
        for name in objects:
            oa, ob = old.get(name), new.get(name)
            if not oa or not ob or not signature_equal(oa.get('matrix'),ob.get('matrix'),atol):
                # Unknown if either record absent. Otherwise actual measured matrix change.
                (unknown if not oa or not ob else changed).append(name)
                continue
            la,lb=oa.get('light'), ob.get('light')
            if la is not None or lb is not None:
                if not signature_equal(la,lb,atol):
                    changed.append(name);changed_lights.append(name);continue
            unchanged.append(name)
        bones_changed=[]; bones_unknown=[]
        rigs=set(before.get('bones',{}))|set(after.get('bones',{}))
        for rig in sorted(rigs):
            bones_before=before.get('bones',{}).get(rig,{})
            bones_after=after.get('bones',{}).get(rig,{})
            for bone in sorted(set(bones_before)|set(bones_after)):
                if bone not in bones_before or bone not in bones_after:
                    bones_unknown.append(f'{rig}:{bone}')
                elif not signature_equal(bones_before[bone],bones_after[bone],atol):
                    bones_changed.append(f'{rig}:{bone}')
        transition={'from':a,'to':b,'changed_world_objects':changed,
                    'unchanged_world_objects':unchanged,'unknown_world_objects':unknown,
                    'changed_light_inputs':changed_lights,
                    'changed_pose_bones':bones_changed,'unknown_pose_bones':bones_unknown,
                    'camera_changed': bool(before.get('camera')!=after.get('camera')),
                    'layer_observations':{}}
        for layer,members in sorted(layer_membership.items()):
            # Includes all known render-visible layer members and shared lighting; 
            # no inference about whether a member contributes actual visible rays.
            member_set=set(members)
            affected_bones = set(layer_bone_influence.get(layer, ()))
            delta={'observed_member_transform_changes': sorted(member_set.intersection(changed)),
                   'observed_member_unknown': sorted(member_set.intersection(unknown)),
                   'changed_bones_count':len(bones_changed),
                   'source_influencing_bone_changes': sorted(affected_bones.intersection(bones_changed)),
                   'changed_light_inputs':sorted(member_set.intersection(changed_lights)),
                   'decision':'UNKNOWN_RENDER',
                   'reuse_authorised':False}
            transition['layer_observations'][layer]=delta
            result['layers'].setdefault(layer,[]).append({'from':a,'to':b,**delta})
        result['transitions'].append(transition)
    result['summary']={'evaluated_frame_count':len(samples),
                       'frame_transitions':len(result['transitions']),
                       'changed_object_transitions':sum(len(t['changed_world_objects']) for t in result['transitions']),
                       'changed_bone_transitions':sum(len(t['changed_pose_bones']) for t in result['transitions']),
                       'new_proven_reuses':0}
    return result
