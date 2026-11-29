"""Read-only source-local render participation and rig influence analysis.

Uses LayerCollection render inclusion, not ViewLayer.objects/visible_get.
An object linked to several active collections is counted once, with every
active contribution retained. This is NOT camera-ray reachability evidence:
indirect, holdout, shader-driven ray effects and compositor outputs remain
possible dependencies. Never authorise a render skip from these observations.
"""
from __future__ import annotations

from collections import defaultdict

GEOMETRY = frozenset({'MESH','CURVE','CURVES','FONT','SURFACE','META',
                      'POINTCLOUD','VOLUME','GREASEPENCIL','GPENCIL'})


def layer_participants(view_layer):
    """Return conservative union of objects from included render collections.

    Does not use hide_viewport, visible_get or visible_camera as exclusion
    predicates: those do not prove absence of indirect render contributions.
    """
    groups = defaultdict(lambda: {'roles': set(), 'paths': [], 'type': None})
    excluded_branches = []
    uncertain = []
    root = getattr(view_layer, 'layer_collection', None)
    if root is None:
        return {'objects': {}, 'excluded_collections': [],
                'uncertainties': ['View Layer has no collection tree']}

    def visit(node, path=(), *, blocked=False, indirect=False, holdout=False):
        coll = node.collection
        label = '/'.join(path+(str(coll.name),))
        inactive = blocked or bool(getattr(node, 'exclude', False)) or bool(getattr(coll, 'hide_render', False))
        if inactive:
            excluded_branches.append(label)
            if getattr(coll,'animation_data',None):
                uncertain.append(f'{label}: collection render visibility has animation')
            return
        local_indirect = indirect or bool(getattr(node,'indirect_only',False))
        local_holdout = holdout or bool(getattr(node,'holdout',False))
        # Include objects directly in the root; unlike some PSD folder walkers
        # the root might carry rendered geometry in a production scene.
        for obj in getattr(coll,'objects',()):
            if bool(getattr(obj,'hide_render',False)):
                # If hide_render is animated this snapshot cannot prove
                # invariance. Keep it out of current render participation but
                # mark its visibility as unresolved.
                if getattr(obj, 'animation_data', None):
                    uncertain.append(f"{obj.name}: hidden object's animation may change render visibility")
                continue
            name = str(obj.name)
            if local_holdout:
                role = 'holdout'
            elif local_indirect:
                role = 'indirect'
            elif obj.type == 'LIGHT':
                role = 'light'
            elif obj.type in GEOMETRY and not getattr(obj,'visible_camera',True):
                role = 'non_camera_ray'
            else:
                role = 'direct'
            record = groups[name]
            record['roles'].add(role)
            record['paths'].append(label)
            record['type'] = str(obj.type)
        for child in getattr(node,'children',()):
            visit(child,path+(str(coll.name),),blocked=inactive,
                  indirect=local_indirect,holdout=local_holdout)
    visit(root)
    return {
        'objects': {k:{'roles':sorted(v['roles']), 'paths':sorted(set(v['paths'])),
                       'type':v['type']} for k,v in sorted(groups.items())},
        'excluded_collections':sorted(excluded_branches),
        'uncertainties':sorted(set(uncertain))
    }


def rig_dependencies(obj, *, weight_scan_limit=2_000_000):
    """Conservative relevant bones, including weights and bone constraints.

    A plain OBJECT-parent to an armature follows only the armature object's
    world transform, NOT every pose bone. Bone-parented and constrained
    objects explicitly depend on their target bones. Armature modifier groups
    can be narrowed to nonzero weights, but if the bounded scan cannot finish
    we fall back to ALL potential deform groups, never an empty false proof.
    """
    found = defaultdict(set)
    reasons = []
    targets=set()
    parent = getattr(obj, 'parent', None)
    visited=set()
    ancestor=parent
    for _ in range(64):
        if ancestor is None or getattr(ancestor,'name',None) in visited: break
        targets.add(str(ancestor.name));visited.add(str(ancestor.name))
        ancestor=getattr(ancestor,'parent',None)
    if ancestor is not None: reasons.append(f'{obj.name}: parent hierarchy exceeds 64 hops or contains a cycle')
    if parent is not None and getattr(parent,'type',None)=='ARMATURE':
        if getattr(obj,'parent_type',None)=='BONE' and getattr(obj,'parent_bone',''):
            found[parent.name].add(str(obj.parent_bone))
        else:
            reasons.append(f'{obj.name}: armature object parent only (not all pose bones)')
    for constraint in getattr(obj,'constraints',()):
        if getattr(constraint,'mute',False) or float(getattr(constraint,'influence',1)) == 0:
            continue
        target = getattr(constraint,'target',None)
        if target is not None: targets.add(str(target.name))
        if target is not None and getattr(target,'type',None)=='ARMATURE':
            subtarget = str(getattr(constraint,'subtarget',''))
            if subtarget:
                found[target.name].add(subtarget)
            else:
                reasons.append(f'{obj.name}: armature constraint on object transform')
        for item in getattr(constraint,'targets',()):
            target=getattr(item,'target',None)
            if target is not None: targets.add(str(target.name))
            if target is not None and getattr(target,'type',None)=='ARMATURE':
                subtarget=str(getattr(item,'subtarget',''))
                if subtarget: found[target.name].add(subtarget)
    for modifier in getattr(obj,'modifiers',()):
        if getattr(modifier,'type',None) != 'ARMATURE' or not getattr(modifier,'show_render',True):
            continue
        rig=getattr(modifier,'object',None)
        if rig is not None: targets.add(str(rig.name))
        if rig is None or getattr(rig,'type',None)!='ARMATURE':
            reasons.append(f'{obj.name}: armature modifier has unresolved rig')
            continue
        all_bones = {b.name:b for b in getattr(getattr(rig,'data',None),'bones',())}
        deform = {name for name,bone in all_bones.items() if getattr(bone,'use_deform',False)}
        group_map = {int(group.index):str(group.name) for group in getattr(obj,'vertex_groups',())
                     if getattr(group,'name',None) in deform}
        if getattr(modifier,'use_bone_envelopes',False):
            found[rig.name].update(deform)
            reasons.append(f'{obj.name}: bone envelopes, all deform bones retained')
        if not getattr(modifier,'use_vertex_groups',True):
            continue
        data=getattr(obj,'data',None)
        vertices=getattr(data,'vertices',None)
        if vertices is None:
            found[rig.name].update(group_map.values())
            reasons.append(f'{obj.name}: mesh vertex data unavailable; all candidate groups retained')
            continue
        if len(vertices)>weight_scan_limit:
            found[rig.name].update(group_map.values())
            reasons.append(f'{obj.name}: vertex scan over budget; all candidate groups retained')
            continue
        try:
            active = set()
            # No evaluated mesh allocation. Iterate authored vertex weights only.
            for vertex in vertices:
                for group in vertex.groups:
                    if float(group.weight)>0 and int(group.group) in group_map:
                        active.add(group_map[int(group.group)])
            found[rig.name].update(active)
            reasons.append(f'{obj.name}: sampled {len(vertices)} authored vertices for nonzero weights')
        except (AttributeError,ReferenceError,RuntimeError,TypeError,ValueError) as exc:
            found[rig.name].update(group_map.values())
            reasons.append(f'{obj.name}: weight scan incomplete ({type(exc).__name__}); all candidate groups retained')
    return {'bones':{rig:sorted(names) for rig,names in sorted(found.items())},
            'object_targets':sorted(targets), 'notes':sorted(set(reasons))}


def source_scope_snapshot(scene, *, layer_names=None, weight_scan_limit=2_000_000):
    """Compute source-local participation and rig evidence once for all layers.

    Cache object rig evidence because most rigged objects occur in many layers.
    No frame_set, evaluated_depsgraph_get or render call.
    """
    names=list(layer_names) if layer_names is not None else [l.name for l in scene.view_layers]
    evidence_cache={};result={}
    for name in names:
        layer=scene.view_layers.get(name)
        if layer is None:
            result[name]={'error':'Missing View Layer','objects':{},'uncertainties':['Missing View Layer']}
            continue
        entry=layer_participants(layer)
        rigs=defaultdict(set)
        relations=[]
        external_targets=set()
        for obj_name,record in entry['objects'].items():
            obj=scene.objects.get(obj_name)
            if obj is None:
                entry['uncertainties'].append(f'{obj_name}: object not found in Scene.objects')
                continue
            if obj_name not in evidence_cache:
                evidence_cache[obj_name]=rig_dependencies(obj,weight_scan_limit=weight_scan_limit)
            info=evidence_cache[obj_name]
            for rig,bones in info['bones'].items(): rigs[rig].update(bones)
            external_targets.update(info['object_targets'])
            if info['bones'] or info['notes'] or info['object_targets']:
                relations.append({'object':obj_name,'rigs':info['bones'],
                                  'object_targets':info['object_targets'],'notes':info['notes']})
        entry['rig_bones']={rig:sorted(bones) for rig,bones in sorted(rigs.items())}
        entry['external_object_dependencies']=sorted(external_targets-set(entry['objects']))
        entry['rig_relations']=relations
        entry['object_counts']={role:sum(role in r['roles'] for r in entry['objects'].values())
                                for role in ('direct','light','indirect','holdout','non_camera_ray')}
        entry['rig_bone_count']=sum(map(len,entry['rig_bones'].values()))
        result[name]=entry
    return {'schema':'handoff.lab.source-scope.v1','layers':result,
            'cached_object_rig_proofs':len(evidence_cache),
            'note':'Conservative render collection participation, NOT per-pixel ray reachability or render skip authority'}


def reconcile_existing_observations(scope, evaluated):
    """Project existing evaluated transitions onto true collection-scoped inputs.

    No new frame_set and no new skip authorisations. Rig movement is shared,
    but only relevant bone sets are intersected with the moving bone evidence.
    """
    transitions=[]
    for t in evaluated.get('transitions',[]):
        changed=set(t.get('changed_world_objects',()))
        unknown=set(t.get('unknown_world_objects',()))
        bones_changed=set(t.get('changed_pose_bones',()))
        bones_unknown=set(t.get('unknown_pose_bones',()))
        light_changed=set(t.get('changed_light_inputs',()))
        rows={}
        for name,entry in scope.get('layers',{}).items():
            participants=entry.get('objects',{})
            membership=set(participants)
            source_bones={f'{rig}:{bone}' for rig,bones in entry.get('rig_bones',{}).items() for bone in bones}
            external=set(entry.get('external_object_dependencies',()))
            # A source's lighting may be affected by scene-wide world/light
            # changes not visible as light input changes in v6, so even zero
            # apparent local changes does NOT mean render reuse.
            moved=sorted(membership & changed)
            bone_motion=sorted(source_bones & bones_changed)
            rows[name]={
                'direct_object_motion':sorted(n for n in moved if 'direct' in participants[n]['roles']),
                'indirect_or_holdout_motion':sorted(n for n in moved if 'direct' not in participants[n]['roles']),
                'source_bone_motion':bone_motion,
                'external_dependency_object_motion':sorted(external & changed),
                'external_dependency_object_unknown':sorted(external & unknown),
                'source_bone_unknown':sorted(source_bones & bones_unknown),
                'participating_unknown_objects':sorted(membership & unknown),
                'changed_light_inputs':sorted(membership & light_changed),
                'source_object_count':len(membership),
                'source_rig_bones':len(source_bones),
                'unattributed_changed_scene_objects':sorted(changed-membership-external),
                'decision':'UNKNOWN_RENDER',
                'reuse_authorised':False,
                'reason':'Unresolved evaluated geometry, shading, occlusion, visibility, compositor and render equivalence'
            }
        transitions.append({'from':t.get('from'),'to':t.get('to'),'layers':rows})
    # Output sockets may blend or mask several render View Layers, and their
    # names need not correspond to any layer. Project through the actual
    # upstream compositor links, never through socket-name heuristics.
    outputs={}
    for mapping in scope.get('output_socket_provenance',[]):
        key=f"{mapping['output_node']} / {mapping['socket']}"
        upstream=mapping.get('upstream_view_layers',[])
        current_layers=[x['layer'] for x in upstream if x.get('scene')==scope.get('scene')
                        and x.get('layer') in scope.get('layers',{})]
        foreign=[x for x in upstream if x.get('scene')!=scope.get('scene')]
        entry={'upstream_view_layers':sorted(set(current_layers)),
               'foreign_scene_dependencies':foreign,
               'unresolved':bool(mapping.get('unresolved') or foreign or not current_layers),
               'source_processed':bool(mapping.get('source_processed')),
               'transition_observations':[],'reuse_authorised':False}
        for t in transitions:
            related=[t['layers'][n] for n in current_layers]
            entry['transition_observations'].append({
                'from':t['from'],'to':t['to'],
                'direct_object_motion':sorted({name for row in related for name in row['direct_object_motion']}),
                'source_bone_motion':sorted({name for row in related for name in row['source_bone_motion']}),
                'indirect_or_holdout_motion':sorted({name for row in related for name in row['indirect_or_holdout_motion']}),
                'decision':'UNKNOWN_RENDER',
            })
        outputs[key]=entry
    return {'schema':'handoff.lab.reconciled-scopes.v1',
            'source_schema':scope.get('schema'),'evaluated_schema':evaluated.get('schema'),
            'transitions':transitions,'compositor_outputs':outputs,
            'new_proven_reuses':0,'reuse_authorised':False,
            'note':'Scope-aware observations only, no selective-render eligibility change'}
