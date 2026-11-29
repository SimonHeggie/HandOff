"""One-shot Blender read-only collection/rig snapshot. NO scene.frame_set.

Invoked by the isolated v7 automated runner. Not registered as a Blender
operator; does not save preferences, materials, objects or production .blend.
"""
from __future__ import annotations
import datetime, importlib.util, json, os, sys, traceback
from pathlib import Path


def main():
    import bpy
    cfg=json.loads(Path(os.environ['HANDOFF_LAB_SCOPE_CONFIG']).read_text())
    path=Path(cfg['scene']).resolve()
    if Path(bpy.data.filepath).resolve()!=path:
        raise RuntimeError('Unexpected .blend input; refusing analysis')
    source=Path(__file__).with_name('lab_source_scope.py')
    spec=importlib.util.spec_from_file_location('_handoff_scope_v7',source)
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
    scene=bpy.context.scene
    result=m.source_scope_snapshot(scene,weight_scan_limit=int(cfg.get('weight_scan_limit',2_000_000)))
    # Compositor provenance is separate from View Layer participation.
    # Processed OCA sockets can reference multiple Render Layers. Do not
    # mistake the File Output socket name for a View Layer membership proof.
    source_collections=Path(__file__).resolve().parents[1]/'sources'/'collections.py'
    pspec=importlib.util.spec_from_file_location('_handoff_sources_v7',source_collections)
    prov=importlib.util.module_from_spec(pspec);pspec.loader.exec_module(prov)
    outputs=[]
    tree=(getattr(scene,'compositing_node_group',None) or getattr(scene,'node_tree',None))
    if tree is not None:
        for node in tree.nodes:
            if node.bl_idname!='CompositorNodeOutputFile': continue
            for input_socket in node.inputs:
                matches=[link for link in tree.links if link.to_socket==input_socket and getattr(link,'is_valid',True)]
                if not matches: continue
                related=[]
                for link in matches:
                    related.extend(prov.source_render_layers(tree,link.from_socket,default_scene=scene))
                refs=sorted({(s.name,ln) for s,ln in related})
                outputs.append({'output_node':node.name,'socket':input_socket.name,
                                'upstream_view_layers':[{'scene':s,'layer':l} for s,l in refs],
                                'unresolved':not bool(refs),
                                'source_processed':any(link.from_node.bl_idname!='CompositorNodeRLayers'
                                                       for link in matches)})
    result['output_socket_provenance']=outputs
    result.update({'scene':scene.name, 'scene_path':str(path),
                   'frame_current':int(scene.frame_current),
                   'generated_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
                   'blender_version':bpy.app.version_string,
                   'actual_view_layers':[x.name for x in scene.view_layers],
                   'no_render':True,'no_frame_set':True,'no_save':True,
                   'limitations':[
                       'Collection inclusion is broader than actual camera-ray reachability',
                       'Shared rig dependencies are scoped by authored vertex weights; this is not evaluated geometry parity',
                       'Rig constraints, driver execution, compositor dependencies and scripted handlers not certified',
                       'Excluded branches may have animated visibility not detectable from current sampled state',
                       'No source is authorised to skip rendering by this worker',
                   ]})
    dest=Path(cfg['outdir'])/'source-scope.json'
    tmp=dest.with_suffix('.tmp')
    tmp.write_text(json.dumps(result,sort_keys=True,indent=2)+'\n')
    tmp.replace(dest)
    print('HANDOFF_SOURCE_SCOPE_PASS '+json.dumps({
        'layers':len(result['layers']),
        'cached_rig_evaluations':result['cached_object_rig_proofs'],
        'per_layer':{name:{'objects':len(row['objects']),
                            'bones':row.get('rig_bone_count',0),
                            'direct':row.get('object_counts',{}).get('direct',0)}
                     for name,row in result['layers'].items()}
    },sort_keys=True),flush=True)

if __name__=='__main__':
    try:main()
    except BaseException:
        traceback.print_exc()
        sys.exit(1)
