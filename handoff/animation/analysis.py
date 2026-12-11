"""Read-only evaluated evidence for exported image streams, not rig reconstruction.

Camera-visible geometry narrows detailed inspection; all render-included objects,
lights, world and referenced rigs remain potential appearance dependencies. Their
relationships are evidence, not a claim of experimentally established causation.
"""
import hashlib
import json
import re
import time
import uuid
from pathlib import Path
import numpy as np

GEOMETRY = {'MESH', 'CURVE', 'FONT', 'SURFACE', 'META', 'GREASEPENCIL', 'VOLUME', 'POINTCLOUD'}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), default=str).encode()).hexdigest()


def matrix(value):
    return [[float(v) for v in row] for row in value]


def animation(owner):
    data = getattr(owner, 'animation_data', None)
    if not data:
        return None
    return dict(action=getattr(getattr(data, 'action', None), 'name', None),
                drivers=[d.data_path for d in data.drivers], nla=[track.name for track in data.nla_tracks])


def has_effective_animation(owner):
    """Return whether an ID has curves that can change evaluated state.

    Blender 5 layered Actions can be attached to an ID while their selected
    channelbag is empty. Treating the mere presence of ``animation_data`` as
    animation incorrectly rejects static assets such as GP materials with an
    unused Action. Drivers and populated NLA strips remain conservative.
    """
    data = getattr(owner, 'animation_data', None)
    if data is None:
        return False
    if len(getattr(data, 'drivers', ())):
        return True
    if any(len(getattr(track, 'strips', ())) for track in getattr(data, 'nla_tracks', ())):
        return True
    action = getattr(data, 'action', None)
    if action is None:
        return False
    if len(getattr(action, 'fcurves', ())):
        return True
    for layer in getattr(action, 'layers', ()):
        for strip in getattr(layer, 'strips', ()):
            bags = getattr(strip, 'channelbags', ())
            if any(len(getattr(bag, 'fcurves', ())) for bag in bags):
                return True
    return False


def _rna_value(value):
    """Convert a Blender RNA value to a deterministic JSON-compatible value."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    # ColorRamp is an RNA pointer whose default ``str()`` includes a memory
    # address. Serialize the authored stops instead so material appearance
    # signatures are stable across frames and Blender sessions.
    if hasattr(value, 'elements') and hasattr(value, 'interpolation'):
        return dict(interpolation=str(value.interpolation),
                    color_mode=str(getattr(value, 'color_mode', '')),
                    hue_interpolation=str(getattr(value, 'hue_interpolation', '')),
                    elements=[dict(position=float(item.position),
                                   color=[float(channel) for channel in item.color])
                              for item in value.elements])
    if hasattr(value, 'bl_rna'):
        return getattr(value, 'name_full', getattr(value, 'name', str(value)))
    try:
        return [_rna_value(item) for item in value]
    except TypeError:
        return str(value)


def _grease_pencil_drawing_signature(drawing):
    """Hash GPv3 curve and point attributes without materialising the drawing.

    Production drawings can contain many points and attributes. Building one
    nested Python list of every RNA value creates a large memory multiplier
    before JSON encoding. Stream length-prefixed JSON fragments directly into
    SHA-256 instead; ordering and values remain deterministic while temporary
    memory is bounded by one attribute element.
    """
    hasher = hashlib.sha256()

    def feed(value):
        encoded = json.dumps(value, sort_keys=True, separators=(',', ':'),
                             default=str).encode('utf-8')
        hasher.update(len(encoded).to_bytes(8, 'big'))
        hasher.update(encoded)

    feed(('handoff-gp-drawing-v2', getattr(drawing, 'type', '')))
    for attribute in drawing.attributes:
        # Selection state has no effect on a render. All other data attributes
        # are retained because material indices, opacity, radius, handles and
        # curve topology can affect the evaluated drawing.
        if attribute.name.startswith('.selection'):
            continue
        feed(('attribute', attribute.name, attribute.data_type,
              attribute.domain, len(attribute.data)))
        if not attribute.data:
            continue
        properties = [prop.identifier for prop in attribute.data[0].bl_rna.properties
                      if prop.identifier not in {'rna_type', 'id_data'}]
        for element in attribute.data:
            values = []
            for identifier in properties:
                try:
                    value = getattr(element, identifier)
                except (AttributeError, RuntimeError, TypeError):
                    continue
                values.append((identifier, _rna_value(value)))
            feed(values)
    feed(('curve_offsets', [int(getattr(item, 'value', item))
                            for item in getattr(drawing, 'curve_offsets', ())]))
    return hasher.hexdigest()


def grease_pencil_state(obj, frame, depsgraph):
    """Capture evaluated GPv3 drawing, placement and appearance state.

    The result deliberately separates content from transform and appearance.
    It is evidence for scheduling, not a claim that a rendered image can be
    translated without resampling.
    """
    evaluated = obj.evaluated_get(depsgraph)
    data = evaluated.data
    drawings = []
    appearance_layers = []
    for layer in data.layers:
        active = layer.get_frame_at(int(frame))
        drawing = getattr(active, 'drawing', None) if active else None
        drawings.append(dict(layer=layer.name, keyframe=int(active.frame_number) if active else None,
                             drawing=_grease_pencil_drawing_signature(drawing) if drawing else None))
        group = getattr(layer, 'parent_group', None)
        appearance_layers.append(dict(
            layer=layer.name, group=getattr(group, 'name', None), hide=bool(layer.hide),
            opacity=float(layer.opacity), blend=str(layer.blend_mode),
            use_lights=bool(layer.use_lights), use_masks=bool(layer.use_masks),
            use_viewlayer_masks=bool(layer.use_viewlayer_masks),
            viewlayer_render=str(layer.viewlayer_render),
            translation=list(layer.translation), rotation=list(layer.rotation),
            scale=list(layer.scale), matrix_local=matrix(layer.matrix_local),
            radius_offset=float(layer.radius_offset), tint=list(layer.tint_color),
            tint_factor=float(layer.tint_factor),
            masks=[getattr(mask, 'name', '') for mask in layer.mask_layers]))
    materials = []
    for material in data.materials:
        gp_style = getattr(material, 'grease_pencil', None) if material else None
        properties = []
        if gp_style:
            for prop in gp_style.bl_rna.properties:
                if prop.identifier in {'rna_type', 'id_data'} or prop.type in {'COLLECTION'}:
                    continue
                try:
                    value = getattr(gp_style, prop.identifier)
                except (AttributeError, RuntimeError, TypeError):
                    continue
                properties.append((prop.identifier, _rna_value(value)))
        materials.append(dict(name=getattr(material, 'name_full', '') if material else None,
                              animation=animation(material), properties=properties,
                              node_signature=_shader(material)))
    parents = []
    parent = evaluated.parent
    visited = set()
    while parent and parent.as_pointer() not in visited:
        visited.add(parent.as_pointer())
        parent_eval = parent.evaluated_get(depsgraph)
        parents.append(dict(name=parent.name, type=parent.type,
                            world_matrix=matrix(parent_eval.matrix_world),
                            animation=animation(parent)))
        parent = parent.parent
    drawing_identity = [{'layer': item['layer'], 'drawing': item['drawing']} for item in drawings]
    return dict(frame=int(frame), object=obj.name, drawing_state=digest(drawing_identity),
                drawings=drawings, transform_state=digest(dict(
                    world_matrix=matrix(evaluated.matrix_world), parents=parents,
                    constraints=constraints(evaluated))),
                world_matrix=matrix(evaluated.matrix_world), parents=parents,
                constraints=constraints(evaluated),
                appearance_state=digest(dict(layers=appearance_layers,
                    materials=materials,
                    modifiers=[(m.name, m.type, bool(m.show_render)) for m in evaluated.modifiers],
                    hide_render=bool(evaluated.hide_render))),
                layers=appearance_layers, materials=materials,
                modifiers=[(m.name, m.type, bool(m.show_render)) for m in evaluated.modifiers],
                hide_render=bool(evaluated.hide_render))


def classify_grease_pencil_states(samples):
    """Report independent GP drawing, transform and appearance changes."""
    if not samples:
        return dict(classification='UNKNOWN', drawing_changed=None,
                    transform_changed=None, appearance_changed=None)
    first = samples[0]
    drawing_changed = any(s['drawing_state'] != first['drawing_state'] for s in samples[1:])
    transform_changed = any(s['transform_state'] != first['transform_state'] for s in samples[1:])
    appearance_changed = any(s['appearance_state'] != first['appearance_state'] for s in samples[1:])
    reasons = []
    if drawing_changed:
        reasons.append('DRAWING_CHANGED')
    if transform_changed:
        reasons.append('TRANSFORM_CHANGED')
    if appearance_changed:
        reasons.append('APPEARANCE_CHANGED')
    return dict(classification='+'.join(reasons) if reasons else 'STATIC',
                drawing_changed=drawing_changed, transform_changed=transform_changed,
                appearance_changed=appearance_changed)


def constraints(owner):
    result=[]
    for c in getattr(owner, 'constraints', ()):
        targets=[]
        if getattr(c, 'target', None):
            targets.append(dict(object=c.target.name, bone=getattr(c, 'subtarget', '')))
        for target in getattr(c, 'targets', ()):
            targets.append(dict(object=getattr(getattr(target, 'target', None), 'name', None),
                                bone=getattr(target, 'subtarget', ''), weight=getattr(target, 'weight', None)))
        result.append(dict(name=c.name, type=c.type, influence=float(c.influence), mute=c.mute, targets=targets))
    return result


def render_members(view_layer):
    objects={}; paths={}
    def walk(layer, parents=(), excluded=False):
        excluded = excluded or layer.exclude or layer.collection.hide_render
        if excluded:
            return
        path=parents+(layer.collection.name,)
        for obj in layer.collection.objects:
            objects[obj.name]=obj
            paths.setdefault(obj.name, []).append(dict(path='/'.join(path), indirect_only=layer.indirect_only,
                                                       holdout=layer.holdout))
        for child in layer.children:
            walk(child, path, excluded)
    walk(view_layer.layer_collection)
    return objects, paths


def project(points, transform, canvas):
    points=np.asarray(points, np.float64)
    if not points.size:
        return np.empty((0, 2))
    points=np.column_stack((points, np.ones(len(points)))) @ np.asarray(transform, np.float64).T
    denominator=points[:, 3:4]
    denominator=np.where(np.abs(denominator)<1e-12, np.nan, denominator)
    ndc=points[:, :2]/denominator
    return np.column_stack(((ndc[:, 0]+1)*canvas[0]/2, (1-ndc[:, 1])*canvas[1]/2))


def _shader(owner):
    if owner is None:
        return None
    values=[getattr(owner, 'name', ''), animation(owner)]
    tree=getattr(owner, 'node_tree', None)
    if tree:
        values.append(animation(tree))
        for node in tree.nodes:
            fields=[]
            for socket in node.inputs:
                value=getattr(socket, 'default_value', None)
                if isinstance(value, (int, float, bool)):
                    fields.append((socket.identifier, value))
                elif value is not None:
                    try: fields.append((socket.identifier, list(value)))
                    except TypeError: pass
            values.append((node.name, node.bl_idname, fields, getattr(getattr(node, 'image', None), 'name', None)))
    return digest(values)


def _rig_evidence(obj, evaluated, graph, weighted):
    import bpy
    rigs={}
    for modifier in obj.modifiers:
        if modifier.type=='ARMATURE' and modifier.show_render and modifier.object:
            rigs[modifier.object.name] = (modifier.object, weighted if modifier.use_vertex_groups else set(),
                                          bool(modifier.use_bone_envelopes))
    if obj.parent and obj.parent_type=='BONE':
        rigs[obj.parent.name]=(obj.parent, {obj.parent_bone}, False)
    for c in getattr(evaluated, 'constraints', ()):
        for target in getattr(c, 'targets', ()):
            if target.target and target.target.type=='ARMATURE':
                rigs[target.target.name]=(target.target, {target.subtarget}, False)
        if getattr(c, 'target', None) and c.target.type=='ARMATURE':
            rigs[c.target.name]=(c.target, {getattr(c, 'subtarget', '')}, False)
    result=[]
    for rig,names,envelopes in rigs.values():
        try:
            rig_eval=rig.evaluated_get(graph)
            names={name for name in names if name in rig_eval.pose.bones}
            bones={}; pending=[(name,0) for name in names if name]
            if envelopes:
                pending += [(bone.name,0) for bone in rig.data.bones if bone.use_deform]
            while pending and len(bones)<96:
                name,depth=pending.pop()
                if name in bones or depth>4:
                    continue
                bone=rig_eval.pose.bones.get(name)
                if not bone:
                    continue
                cs=constraints(bone)
                bones[name]=dict(world_matrix=matrix(rig_eval.matrix_world@bone.matrix),
                                 parent=getattr(bone.parent, 'name', None), constraints=cs,
                                 relation='sampled visible vertex weight / direct constraint' if depth==0 else 'potential controller')
                if bone.parent:pending.append((bone.parent.name,depth+1))
                for c in cs:
                    for target in c['targets']:
                        if target['object']==rig.name and target['bone']:pending.append((target['bone'],depth+1))
            result.append(dict(name=rig.name, weighted_bones=sorted(names), envelope_weighting=envelopes,
                               bones=bones, animation=animation(rig),
                               limitation='Weights are sampled from projected vertices; constraints/ancestors are potential influences, not proven pixel causes'))
        except Exception as exc:
            result.append(dict(name=rig.name, error=str(exc)))
    return result


def _geometry(obj, evaluated, graph, vp, canvas, roi):
    if obj.type not in {'MESH', 'CURVE', 'FONT', 'SURFACE', 'META'}:
        return dict(inspected=False, reason='Geometry type not converted for analysis: '+obj.type), set()
    mesh=None;temporary=False
    try:
        if graph.mode=='RENDER':
            if obj.type!='MESH':return dict(inspected=False,reason='Render geometry is not a Mesh; no conversion performed inside render callback'),set()
            mesh=evaluated.data
        else:
            mesh=evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=graph);temporary=True
        if mesh is None or not len(mesh.vertices):
            return dict(inspected=True,vertices=0,polygons=0,hash='empty',samples=[],indices=[],
                        projected=[],weighted_samples=[],topology=[0,0,0]), set()
        coords=np.empty(len(mesh.vertices)*3, np.float32)
        mesh.vertices.foreach_get('co', coords); coords=coords.reshape((-1,3))
        # Hash all evaluated coordinates; only projection/weight inspection is
        # sampled. An unchanged hash is stronger evidence than a stable origin.
        geom_hash=hashlib.sha256(coords.astype('<f4',copy=False).tobytes()).hexdigest()
        indices=np.unique(np.concatenate((np.linspace(0,len(coords)-1,min(256,len(coords)),dtype=int),
                                         coords.argmin(axis=0),coords.argmax(axis=0))))
        samples=coords[indices].astype(np.float64)
        projection=project(samples, np.asarray(vp)@np.asarray(evaluated.matrix_world), canvas)
        left,top,right,bottom=roi or [0,0,*canvas]
        visible=(np.isfinite(projection).all(axis=1)&(projection[:,0]>=left)&(projection[:,0]<right)&
                 (projection[:,1]>=top)&(projection[:,1]<bottom))
        groups=set()
        group_names={g.index:g.name for g in obj.vertex_groups}
        for index in indices[visible]:
            for weight in mesh.vertices[int(index)].groups:
                if weight.weight>0 and weight.group in group_names:
                    groups.add(group_names[weight.group])
        weighted_samples=[[(group_names[w.group],float(w.weight)) for w in mesh.vertices[int(index)].groups if w.weight>0 and w.group in group_names] for index in indices]
        return dict(weighted_samples=weighted_samples,inspected=True, vertices=len(coords), polygons=len(mesh.polygons), hash=geom_hash,
                    samples=samples.tolist(), indices=indices.tolist(), projected=projection.tolist(),
                    projected_visible_samples=int(visible.sum()), topology=[len(coords),len(mesh.edges),len(mesh.polygons)],
                    correspondence='evaluated vertex index; topology counts checked, index stability not guaranteed by arbitrary modifiers'), groups
    finally:
        if mesh is not None and temporary:
            evaluated.to_mesh_clear()


def _view_snapshot(scene, layer, owners, roi, canvas, graph):
    import bpy
    objects,paths=render_members(layer)
    camera=graph.scene_eval.camera
    if camera is None:
        return dict(available=False, reason='No source render camera')
    camera_eval=camera.evaluated_get(graph)
    vp=camera_eval.calc_matrix_camera(graph,x=canvas[0],y=canvas[1],
        scale_x=scene.render.pixel_aspect_x,scale_y=scene.render.pixel_aspect_y)@camera_eval.matrix_world.inverted()
    snapshot=dict(available=True, scene=scene.name, view_layer=layer.name, source_frame=int(scene.frame_current),
                  evaluation_mode=graph.mode, camera=camera.name, camera_matrix=matrix(vp),canvas=canvas,
                  roi=roi, objects=[],potential_render_dependencies=[],world=_shader(graph.scene_eval.world), limitations=[],motion_complete=True)
    if camera_eval.data.type=='PANO':
        snapshot['motion_complete']=False
        snapshot['limitations'].append('Panoramic projection not modelled; approximate filtering disabled')
    if scene.render.use_border:
        snapshot['motion_complete']=False
        snapshot['limitations'].append('Border/crop projection is not modelled; approximate filtering disabled')
    for obj in objects.values():
        if obj.type not in GEOMETRY|{'LIGHT','ARMATURE'}:
            continue
        try:
            evaluated=obj.evaluated_get(graph)
            if evaluated.hide_render:continue
            potential=dict(name=obj.name,type=obj.type,world_matrix=matrix(evaluated.matrix_world),
                           animation=animation(obj), collections=paths.get(obj.name,[]),
                           materials=[_shader(slot.material) for slot in evaluated.material_slots])
            if obj.type=='LIGHT':
                light=evaluated.data
                potential.update(energy=float(light.energy),colour=list(light.color),
                                 shader=_shader(light),data_animation=animation(light))
            if obj.type=='ARMATURE':
                potential['pose_hash']=digest([matrix(b.matrix) for b in evaluated.pose.bones])
            snapshot['potential_render_dependencies'].append(potential)
            if obj.type not in GEOMETRY:
                continue
            direct=any(not p['indirect_only'] and not p['holdout'] for p in paths.get(obj.name,[]))
            if obj.name not in owners and not direct:
                continue
            bounds=project([tuple(v) for v in evaluated.bound_box],np.asarray(vp)@np.asarray(evaluated.matrix_world),canvas)
            finite=bounds[np.isfinite(bounds).all(axis=1)]
            in_camera=bool(len(finite) and finite[:,0].max()>=0 and finite[:,0].min()<canvas[0] and
                           finite[:,1].max()>=0 and finite[:,1].min()<canvas[1])
            if not in_camera:
                continue  # Remains above as a possible lighting dependency.
            modifiers=[dict(name=m.name,type=m.type,viewport=m.show_viewport,render=m.show_render,
                            levels=getattr(m,'levels',None),render_levels=getattr(m,'render_levels',None)) for m in obj.modifiers]
            geometry,groups=_geometry(obj,evaluated,graph,vp,canvas,roi)
            parents=[];parent_states=[];parent=obj.parent
            while parent and parent.name not in parents:
                parents.append(parent.name)
                parent_states.append(dict(name=parent.name,world_matrix=matrix(parent.evaluated_get(graph).matrix_world),animation=animation(parent)))
                parent=parent.parent
            snapshot['objects'].append(dict(name=obj.name,type=obj.type,world_matrix=matrix(evaluated.matrix_world),
                owner_collection_match=obj.name in owners, camera_bounds=[float(finite[:,0].min()),float(finite[:,1].min()),float(finite[:,0].max()),float(finite[:,1].max())],
                geometry=geometry,modifiers=modifiers,parent_chain=parents,parent_states=parent_states,parent_bone=obj.parent_bone,
                constraints=constraints(evaluated),animation=animation(obj),shape_keys=animation(getattr(obj.data,'shape_keys',None)),
                rigs=_rig_evidence(obj,evaluated,graph,groups)))
            if graph.mode!='RENDER' and any(m['viewport']!=m['render'] or (m['levels'] is not None and m['render_levels'] is not None and m['levels']!=m['render_levels']) for m in modifiers):
                snapshot['motion_complete']=False
                snapshot['limitations'].append(obj.name+': viewport/render modifier settings differ; evaluated geometry is diagnostic, rendered pixels remain authoritative')
        except Exception as exc:
            snapshot['motion_complete']=False
            snapshot['limitations'].append(obj.name+': '+str(exc))
    instances=[instance for instance in graph.object_instances if instance.is_instance]
    snapshot['instances']=[dict(object=i.object.original.name,matrix=matrix(i.matrix_world),
                                 parent=getattr(i.parent,'name',None)) for i in instances]
    if instances:snapshot['limitations'].append('Rendered instances retained as potential dependencies; detailed instanced-geometry attribution is not complete')
    snapshot['render_context_hash']=digest([snapshot['world'],snapshot['potential_render_dependencies'],snapshot['instances']])
    snapshot['limitations'].append('No complete surface/object-ID attribution for compositor masks; direct render geometry supplements Collection ownership')
    return snapshot


def wants_render_evidence(job):
    """Select animation destinations that consume the render analysis sidecar."""
    return (job.get('format') in {'OCA', 'BLEND', 'PSD', 'PSB'}
            and job.get('sequence_filter', {}).get('mode', 'EXACT') != 'OFF'
            and not job.get('still_frame')
            and not (job.get('format') in {'PSD', 'PSB'} and job.get('flatten')))


def capture_render_graph(owner_scene, session, graph, trace):
    """Read RENDER evidence once per compatible source in this callback."""
    import bpy
    from ..formats.svg.source import direct_render_image_source
    if graph.mode != 'RENDER':
        return
    source_scene = graph.scene_eval.original
    source_layer = source_scene.view_layers.get(graph.view_layer.name)
    if source_layer is None:
        return
    frame = int(owner_scene.frame_current)
    tree = session['tree']
    node_inputs, source_routes, snapshots = {}, {}, {}
    for job in session['jobs']:
        if not wants_render_evidence(job):
            continue
        name = job.get('node_name', '')
        if name not in node_inputs:
            node = tree.nodes.get(name)
            node_inputs[name] = [
                socket.links[0].from_socket for socket in node.inputs if socket.is_linked
            ] if node else []
        key = (name, job.get('export_index'), frame)
        rows = session.setdefault('sequence_render_states', {}).setdefault(key, {})
        canvas = tuple(job.get('canvas_size') or (
            int(owner_scene.render.resolution_x * owner_scene.render.resolution_percentage / 100),
            int(owner_scene.render.resolution_y * owner_scene.render.resolution_percentage / 100)))
        for socket, entry in zip(node_inputs[name], job['manifest']):
            socket_key = socket.as_pointer()
            if socket_key not in source_routes:
                sources = trace(tree, socket, default_scene=owner_scene)
                _, _, reason = direct_render_image_source(tree, socket, owner_scene, trace)
                source_routes[socket_key] = sources, reason
            sources, reason = source_routes[socket_key]
            if not any(origin == source_scene and layer == source_layer.name for origin, layer in sources):
                continue
            collection = bpy.data.collections.get(entry.get('collection_path', '').split('/')[-1])
            owners = frozenset(obj.name for obj in collection.all_objects) if collection else frozenset()
            # Graph, evaluated frame, camera and View Layer are common to this
            # callback. Collection ownership and canvas affect the projection.
            snapshot_key = (owners, canvas)
            if snapshot_key not in snapshots:
                started = time.perf_counter()
                base = _view_snapshot(source_scene, source_layer, owners, None, list(canvas), graph)
                snapshots[snapshot_key] = dict(base, capture_seconds=time.perf_counter() - started)
            base = snapshots[snapshot_key]
            direct = reason == 'Direct Render Layers image source'
            snap = dict(base, spatial_attribution='DIRECT' if direct else 'COMPOSITOR')
            if not direct:
                snap['motion_complete'] = False
                snap['limitations'] = [
                    *base.get('limitations', ()), 'Compositor spatial attribution is incomplete: ' + reason,
                ]
            existing = rows.setdefault(entry['slug'], [])
            existing[:] = [v for v in existing if (v.get('scene'), v.get('view_layer'))
                           != (source_scene.name, source_layer.name)]
            existing.append(snap)

def capture(scene, tree, node, job, pairs, trace, render_states=None):
    import bpy
    start=time.perf_counter();result={};render_states=render_states or {}
    linked=[socket for socket in node.inputs if socket.is_linked]
    for index,entry in enumerate(job['manifest']):
        identifier=str(uuid.uuid5(uuid.NAMESPACE_URL,bpy.data.filepath+'|'+tree.name+'|'+node.name+'|'+
            (getattr(linked[index],'identifier','') if index<len(linked) else entry['name'])))
        sources = list(render_states.get(entry['slug'], ()))
        if index < len(pairs) and sources:
            required = {((origin or scene).name, layer) for origin, layer in
                        trace(tree, pairs[index][1], default_scene=scene)}
            actual = {(row.get('scene'), row.get('view_layer')) for row in sources}
            for missing_scene, missing_view in sorted(required - actual):
                sources.append(dict(available=False, scene=missing_scene, view_layer=missing_view,
                                    reason='No evaluated RENDER graph captured for this source'))
            sources.sort(key=lambda row: (row.get('scene', ''), row.get('view_layer', '')))
        if not sources:
            sources = [dict(available=False, reason='No evaluated RENDER graph captured for this source frame')]
        result[entry['slug']]=dict(name=entry['name'],id=identifier,collection=entry.get('collection_path',''),
            frame=int(scene.frame_current),sources=sources,causal_status='potential influences; not experimental attribution')
    return dict(layers=result,seconds=time.perf_counter()-start)


def refine_visible_weights(evidence,pixels,origin):
    """Narrow potential skinning influences using the actual output alpha mask.

    This identifies projected candidates, not depth-verified surface ownership.
    Original samples stay in the cache for future analysis/reconstruction work.
    """
    if not evidence:return evidence
    evidence=json.loads(json.dumps(evidence))
    for source in evidence.get('sources',[]):
        for obj in source.get('objects',[]):
            geom=obj.get('geometry',{});weighted=geom.get('weighted_samples',[])
            projected=np.asarray(geom.get('projected',[]),dtype=np.float64)
            if not weighted or not projected.size:continue
            groups=set();count=0;alpha_indices=[]
            for index,point,weights in zip(geom.get('indices',[]),projected,weighted):
                if not np.isfinite(point).all():continue
                x,y=int(np.floor(point[0]-origin[0])),int(np.floor(point[1]-origin[1]))
                if 0<=x<pixels.shape[1] and 0<=y<pixels.shape[0] and pixels[y,x,3]!=0:
                    groups.update(name for name,weight in weights if weight>0);count+=1;alpha_indices.append(index)
            geom['projected_alpha_samples']=count
            geom['alpha_candidate_indices']=alpha_indices
            geom['bone_attribution']='projected output-alpha candidates; not raycast-confirmed visible surfaces'
            for rig in obj.get('rigs',[]):
                if 'weighted_bones' not in rig:continue
                if not rig.get('envelope_weighting') and any(m['type']=='ARMATURE' for m in obj.get('modifiers',[])):
                    rig['weighted_bones']=[name for name in rig['weighted_bones'] if name in groups]
                keep=set(rig['weighted_bones']);pending=list(keep)
                while pending:
                    name=pending.pop();bone=rig.get('bones',{}).get(name,{})
                    related=[bone.get('parent')]
                    related += [t.get('bone') for c in bone.get('constraints',[]) for t in c.get('targets',[]) if t.get('object')==rig.get('name')]
                    for other in related:
                        if other and other not in keep:keep.add(other);pending.append(other)
                rig['bones']={name:data for name,data in rig.get('bones',{}).items() if name in keep}
    return evidence


def compare_snapshots(reference, candidate):
    result=dict(available=bool(reference and candidate),uncertain=False,object_transform_changed=False,
                geometry_changed=False,projected_motion_px=0.0,projected_deformation_px=0.0,
                camera_changed=False,render_context_changed=False,rig_changes=[],objects=[],limitations=[],
                motion_attribution='UNVERIFIED')
    if not result['available']:
        return result
    aa=reference.get('sources',[]);bb=candidate.get('sources',[])
    if len(aa)!=len(bb) or not aa:
        result.update(available=False,uncertain=True);return result
    # Only explicitly matched, compositor-derived source pairs qualify. A
    # generic uncertainty flag also covers missing samples, topology changes,
    # instances and mixed sources; it is not permission to ignore motion.
    def compositor_pair(a,b):
        return (a.get('available') and b.get('available')
                and a.get('spatial_attribution') == b.get('spatial_attribution') == 'COMPOSITOR'
                and a.get('motion_complete') is False and b.get('motion_complete') is False
                and all(a.get(key) is not None and a.get(key)==b.get(key)
                        for key in ('scene','view_layer','camera_matrix','canvas'))
                and not any('Scaled OCA projection not bounded' in note
                            for source in (a,b) for note in source.get('limitations',[])))
    def direct_render_pair(a, b):
        return (a.get('evaluation_mode') == b.get('evaluation_mode') == 'RENDER'
                and a.get('spatial_attribution') == b.get('spatial_attribution') == 'DIRECT'
                and all(a.get(key) is not None and a.get(key) == b.get(key)
                        for key in ('scene', 'view_layer', 'canvas')))
    if all(compositor_pair(a,b) for a,b in zip(aa,bb)):
        result['motion_attribution']='COMPOSITOR_UNATTRIBUTED'
    for a,b in zip(aa,bb):
        if not a.get('available') or not b.get('available'):
            result.update(available=False,uncertain=True);continue
        result['camera_changed'] |= a['camera_matrix']!=b['camera_matrix']
        result['render_context_changed'] |= a['render_context_hash']!=b['render_context_hash']
        result['limitations'] += b.get('limitations',[])
        if a['instances'] or b['instances'] or not a.get('motion_complete',False) or not b.get('motion_complete',False) or a.get('spatial_attribution')!='DIRECT' or b.get('spatial_attribution')!='DIRECT':result['uncertain']=True
        objects_a={o['name']:o for o in a['objects']};objects_b={o['name']:o for o in b['objects']}
        if objects_a.keys()!=objects_b.keys():result['uncertain']=True
        for name,obj in objects_b.items():
            previous=objects_a.get(name)
            if previous is None:continue
            ga,gb=previous['geometry'],obj['geometry']
            transform=previous['world_matrix']!=obj['world_matrix']
            geometry=ga.get('hash')!=gb.get('hash')
            result['object_transform_changed'] |= transform
            result['geometry_changed'] |= geometry
            movement=deformation=0.0
            if ga.get('inspected') and gb.get('inspected') and ga.get('topology')==gb.get('topology') and ga.get('indices') is not None and gb.get('indices') is not None:
                common,ia,ib=np.intersect1d(ga['indices'],gb['indices'],return_indices=True)
                if len(common)<min(len(ga['indices']),len(gb['indices']))//2:result['uncertain']=True
                if 'alpha_candidate_indices' in ga and 'alpha_candidate_indices' in gb:
                    candidates=set(ga['alpha_candidate_indices'])|set(gb['alpha_candidate_indices'])
                    keep=np.asarray([index in candidates for index in common])
                    if keep.any():
                        common,ia,ib=common[keep],ia[keep],ib[keep]
                    else:
                        # Vertex samples can miss a small filled polygon. Keep
                        # full-object evidence, but do not call it a bound on
                        # visible motion for approximate filtering.
                        result['uncertain']=True
                old=np.asarray(ga['projected'],dtype=np.float64)[ia];new=np.asarray(gb['projected'],dtype=np.float64)[ib]
                if old.size:
                    valid=np.isfinite(old).all(axis=1)&np.isfinite(new).all(axis=1)
                    if valid.any():movement=float(np.linalg.norm(new[valid]-old[valid],axis=1).max(initial=0))
                    projection=np.asarray(b['camera_matrix'])@np.asarray(obj['world_matrix'])
                    old_here=project(np.asarray(ga['samples'],dtype=np.float64)[ia],projection,b['canvas'])
                    valid=np.isfinite(old_here).all(axis=1)&np.isfinite(new).all(axis=1)
                    if valid.any():deformation=float(np.linalg.norm(new[valid]-old_here[valid],axis=1).max(initial=0))
                if geometry and deformation==0:result['uncertain']=True
                if not len(common):result['uncertain']=True
            else:result['uncertain']=True
            result['projected_motion_px']=max(result['projected_motion_px'],movement)
            result['projected_deformation_px']=max(result['projected_deformation_px'],deformation)
            if previous['rigs']!=obj['rigs']:result['rig_changes'].append(name)
            result['objects'].append(dict(name=name,transform_changed=transform,geometry_changed=geometry,
                                          projected_motion_px=movement,projected_deformation_px=deformation))
    result['complete_direct_render'] = (result['available'] and not result['uncertain']
                                        and all(direct_render_pair(a, b) for a, b in zip(aa, bb)))
    return result
