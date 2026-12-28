"""Run INSIDE separate headless Blender. No Cycles, no .blend saving.

Reads configuration only from HANDOFF_LAB_EVAL_CONFIG to avoid argument
collisions with installed script handlers. Supervisor enforces memory limits.
"""
from __future__ import annotations

import datetime, json, os, sys, time, traceback
from pathlib import Path


def main():
    import bpy
    config = json.loads(Path(os.environ['HANDOFF_LAB_EVAL_CONFIG']).read_text())
    out = Path(config['outdir']);out.mkdir(parents=True,exist_ok=True)
    original_path = Path(config['scene'])
    scene = bpy.context.scene
    if original_path.resolve() != Path(bpy.data.filepath).resolve():
        raise RuntimeError('Loaded .blend path does not match configuration')
    frames = [int(f) for f in config['frames']]
    layers = [str(n) for n in config['layers']]
    if not frames or len(frames)>3 or not layers or len(layers)>25:
        raise RuntimeError('Out of bounds: maximum 3 evaluated frames, 25 View Layers')
    # Do not evaluate all possible bones. Include all bones involved in
    # vertex-group deformation and any explicit bone parenting/constraints.
    selected={}
    for obj in scene.objects:
        if obj.type=='ARMATURE': selected[obj.name]=set()
    for obj in scene.objects:
        rigs=[]
        for mod in getattr(obj,'modifiers',()):
            if mod.type=='ARMATURE' and mod.show_render and mod.object and mod.object.type=='ARMATURE':
                rigs.append(mod.object)
        if obj.parent and obj.parent.type=='ARMATURE':
            rigs.append(obj.parent)
            if obj.parent_type=='BONE' and obj.parent_bone:
                selected.setdefault(obj.parent.name,set()).add(obj.parent_bone)
        for constraint in getattr(obj,'constraints',()):
            target=getattr(constraint,'target',None)
            if target and target.type=='ARMATURE' and constraint.subtarget:
                selected.setdefault(target.name,set()).add(constraint.subtarget)
        for rig in rigs:
            bones=selected.setdefault(rig.name,set())
            if obj.type=='MESH':
                bones.update(v.name for v in obj.vertex_groups if rig.data.bones.get(v.name))
    # Bound pose sample size; count omitted bones explicitly.
    max_bones=int(config.get('max_bones_per_rig',400))
    omitted={rig:max(0,len(names)-max_bones) for rig,names in selected.items()}
    selected={rig:sorted(names)[:max_bones] for rig,names in selected.items()}
    membership={}
    bone_influence={}
    for name in layers:
        layer=scene.view_layers.get(name)
        if layer is None:
            membership[name]=[]
        else:
            member_objs=[]
            for obj in layer.objects:
                if obj.hide_render: continue
                try:
                    if not obj.visible_get(view_layer=layer): continue
                except Exception:
                    pass
                member_objs.append(obj)
            membership[name]=sorted(obj.name for obj in member_objs)
            influencing=set()
            for obj in member_objs:
                for mod in getattr(obj,'modifiers',()):
                    if mod.type!='ARMATURE' or not mod.show_render or not mod.object:
                        continue
                    rig=mod.object
                    influencing.update(rig.name+':'+v.name for v in obj.vertex_groups
                                       if rig.data.bones.get(v.name))
                if obj.parent and obj.parent.type=='ARMATURE' and obj.parent_type=='BONE':
                    influencing.add(obj.parent.name+':'+obj.parent_bone)
            bone_influence[name]=sorted(influencing)
    samples={}
    original_frame=scene.frame_current
    try:
        for f in frames:
            print('HANDOFF_LAB_FRAME_SET_BEGIN '+str(f), flush=True)
            t=time.monotonic()
            scene.frame_set(f)
            print('HANDOFF_LAB_FRAME_SET_END '+json.dumps({'frame':f,'elapsed_seconds':round(time.monotonic()-t,3)}),flush=True)
            objects={}
            for obj in scene.objects:
                if obj.type not in {'MESH','CURVE','CURVES','FONT','GREASEPENCIL','LIGHT','CAMERA','ARMATURE','EMPTY','SURFACE','META','VOLUME'}:
                    continue
                try:
                    m=[round(float(v),9) for row in obj.matrix_world for v in row]
                    entry={'matrix':m,'type':obj.type}
                    if obj.type=='LIGHT':
                        d=obj.data
                        entry['light']=[float(d.energy), *map(float,d.color),float(getattr(d,'size',0.0)),float(getattr(d,'spot_size',0.0))]
                    objects[obj.name]=entry
                except Exception as ex:
                    objects[obj.name]={'type':obj.type,'error':str(ex)}
            bones={}
            for rig,names in selected.items():
                obj=scene.objects.get(rig)
                if not obj or not getattr(obj,'pose',None): continue
                bm={}
                for n in names:
                    pose=obj.pose.bones.get(n)
                    if pose:
                        try: bm[n]=[round(float(v),9) for row in pose.matrix for v in row]
                        except Exception: pass
                bones[rig]=bm
            cam=scene.camera
            samples[str(f)]={'objects':objects,'bones':bones,'camera':cam.name if cam else None}
            progress=out/'progress.json'
            progress.write_text(json.dumps({'last_finished_frame':f,'elapsed_frame_set_seconds':round(time.monotonic()-t,3)})+'\n')
            print('HANDOFF_LAB_FRAME_CAPTURED '+json.dumps({'frame':f,'objects':len(objects),'sampled_bones':sum(map(len,bones.values()))}),flush=True)
    finally:
        # Restore only IN MEMORY, never bpy.ops.wm.save*.
        # Avoid re-evaluation if something failed and memory is stressed.
        pass
    # No dependence on add-on registration. Core module imported without __init__
    # so this worker can use an isolated pure function without enabling any add-on.
    import importlib.util
    core=Path(__file__).with_name('lab_eval_core.py')
    spec=importlib.util.spec_from_file_location('_handoff_lab_eval_core',core)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    report=module.build_delta_report(samples,frames=frames,layer_membership=membership,layer_bone_influence=bone_influence)
    report.update({'scene_path':str(original_path),'scene_name':scene.name,
                   'generated_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
                   'blender_version':bpy.app.version_string,
                   'original_frame':original_frame,'omitted_bones':omitted,
                   'total_scene_objects':len(scene.objects),
                   'layer_influence_bone_counts':{k:len(v) for k,v in bone_influence.items()},
                   'sample_type':'evaluated frame advancement; object world matrices + pose bone matrices; no evaluated mesh topology',
                   'caveats':['The worker runs with auto-execution disabled; external scripted rig drivers may not match normal GUI',
                              'Identical transforms and pose matrices do not certify identical Cycles pixels',
                              'Other View Layers may require distinct dependency graphs; this samples the active scene graph only',
                              'Node shader, texture, visibility, modifiers, particles, indirect lighting and compositor effects are not proven',
                              'No renderer invocation and no new render-skip grants']})
    dest=out/'evaluated-observations.json'
    tmp=dest.with_suffix('.tmp');tmp.write_text(json.dumps(report,indent=2,sort_keys=True)+'\n');tmp.replace(dest)
    print('HANDOFF_LAB_EVALUATION_PASS '+json.dumps(report['summary']),flush=True)


if __name__=='__main__':
    try: main()
    except BaseException:
        traceback.print_exc()
        sys.exit(1)
