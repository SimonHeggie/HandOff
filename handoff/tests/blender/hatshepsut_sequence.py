"""Actual production poses, isolated output, exact reconstruction at every frame.

Load Remake_v38_TouchUps.blend with --disable-autoexec. All settings changes are
in the disposable process; no production file is saved or output overwritten.
"""
import hashlib
import json
import os
from pathlib import Path
import sys
import traceback
import shutil
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT.parent))


def run():
    import bpy
    import numpy as np
    import handoff as addon
    from handoff.exports.pipeline import assemble, find_inputs
    from handoff.images.pillow import ensure_pillow
    ensure_pillow()
    from PIL import Image
    source=Path(bpy.data.filepath);before=hashlib.sha256(source.read_bytes()).hexdigest()
    out=Path(os.environ['HANDOFF_TEST_OUTPUT']);out.mkdir(parents=True,exist_ok=True)
    os.environ['HANDOFF_JOB_ROOT']=str(out/'jobs')
    addon.register();scene=bpy.data.scenes['Hatshepsut']
    bpy.context.window.scene=scene
    settings=dict(range=[scene.frame_start,scene.frame_end,scene.frame_step],fps=scene.render.fps/scene.render.fps_base,
                  resolution=[scene.render.resolution_x,scene.render.resolution_y,scene.render.resolution_percentage],
                  samples=scene.cycles.samples,denoising=scene.cycles.use_denoising,animated_seed=scene.cycles.use_animated_seed)
    scene.render.engine='CYCLES';scene.cycles.device='CPU'
    scene.render.resolution_percentage=int(os.environ.get('HANDOFF_STUDY_PERCENT','12'))
    scene.blend_psd_chime_volume=0;scene.render.filepath=str(out/'render_')
    tree=addon.scene_tree(scene)
    for nt in addon.all_compositor_trees():
        for node in nt.nodes:
            if node.bl_idname=='CompositorNodeOutputFile':
                node.directory=str(out/'native');node.mute=True
                for item in node.blend_artwork_exports:item.enabled=False
    node=tree.nodes.get('Layered File Output');assert node
    item=node.blend_artwork_exports.add();item.format='OCA';item.enabled=True;item.depth='8'
    item.path=str(out/'filtered');item.relative_path=False;item.use_custom_name=True;item.custom_name='Character'
    item.use_groups=True;item.trim_empty_pixels=True
    bpy.context.scene.blend_psd_sequence_settings.sequence_filter_mode='EXACT'
    item.oca_layout='LEGACY';item.oca_padding=0;item.bake_svg_png=True
    (out/'study-input.json').write_text(json.dumps(dict(source=str(source),sha256=before,settings=settings),indent=2))
    resume=os.environ.get('HANDOFF_RESUME_STUDY')
    if resume:scene.frame_start=2
    manifests=[]
    with patch.object(addon,'launch_worker',side_effect=lambda scene,path,*a,**kw:manifests.append(Path(path))):
        bpy.ops.render.render(animation=True)
    assert len(manifests)==1,manifests
    data=json.loads(manifests[0].read_text());job=next(j for j in data['jobs'] if j['format']=='OCA')
    if resume:
        previous=Path(resume);cache=Path(job['dir'])
        source_cache=next(previous.glob('jobs/*/000_png8'))
        analysis_cache=next(previous.glob('jobs/*/sequence-sources'))
        evidence=cache.parent/'sequence-sources'
        for path in source_cache.glob('*.png'):shutil.copy2(path,cache/path.name)
        for path in analysis_cache.glob('*.json'):shutil.copy2(path,evidence/path.name)
        job['oca_frames']=[dict(job,frame=frame,cache_frame=frame,
            sequence_analysis=str(next(evidence.glob('*_'+str(frame)+'.json')))) for frame in range(settings['range'][0],settings['range'][1]+1,settings['range'][2])]
        job['oca_range']=settings['range']
        scene.frame_start=settings['range'][0]
    samples=[frame['frame'] for frame in job['oca_frames']]
    assert samples==list(range(*[settings['range'][0],settings['range'][1]+1,settings['range'][2]])),samples
    assemble(job)
    doc=json.loads(Path(job['dest']).read_text());report=json.loads(Path(job['_sequence_report']).read_text())
    (out/'captured-jobs.json').write_text(json.dumps({'jobs':[job]},indent=2))
    def leaves(nodes):
        for layer in nodes:
            if layer['type']=='paintlayer':yield layer
            yield from leaves(layer.get('childLayers',[]))
    layers=list(leaves(doc['layers']));assert len(layers)==len(job['manifest'])
    names=[entry['name'] for entry in job['manifest']]
    errors={};missing=[]
    for frame in job['oca_frames']:
        paths={entry['slug']:path for entry,path in find_inputs(frame)}
        for layer in layers:
            cels=[cel for cel in layer['frames'] if cel['frameNumber']<=frame['frame']<cel['frameNumber']+cel['duration']]
            assert len(cels)==1,(layer['name'],frame['frame'],cels)
            cel=cels[0];canvas=np.zeros((doc['height'],doc['width'],4),np.uint8)
            if cel['fileName']:
                pixels=np.asarray(Image.open(Path(job['dest']).parent/cel['fileName']).convert('RGBA'))
                x=cel['position'][0]-cel['width']/2;y=cel['position'][1]-cel['height']/2
                assert x==round(x) and y==round(y)
                canvas[int(y):int(y)+cel['height'],int(x):int(x)+cel['width']]=pixels
            # Existing OCA writer strips directive suffixes; source slugs in
            # its internal diagnostic map distinguish duplicate display names.
            slugs=frame.get('_oca_layer_sources',{}).get(layer['id'])
            if not slugs:
                slugs=next((row['source_slugs'] for row in report['layers'] if row['id']==layer['id']),None)
            if not slugs:
                matches=[e['slug'] for e in frame['manifest'] if e['name'].split('.')[0]==layer['name']]
                if len(matches)!=1:
                    missing.append(layer['name']);continue
                slugs=matches
            if len(slugs)!=1:
                missing.append(layer['name']);continue
            expected=np.asarray(Image.open(paths[slugs[0]]).convert('RGBA'))
            assert np.array_equal(canvas[...,3],expected[...,3]),(layer['name'],frame['frame'],'alpha')
            assert np.array_equal(canvas[expected[...,3]!=0],expected[expected[...,3]!=0]),(layer['name'],frame['frame'],'visible colour')
            errors[layer['name']]=0
    # Export the identical captured frames with filtering disabled, not a new
    # render, and verify no layer/group/colour properties changed.
    off=dict(job,dest=str(out/'unfiltered/Character.oca'),sequence_filter={'mode':'OFF'})
    assemble(off);baseline=json.loads(Path(off['dest']).read_text())
    def properties(nodes):
        return [dict(properties={k:v for k,v in layer.items() if k not in ('frames','animated','childLayers')},
                     children=properties(layer.get('childLayers',[]))) for layer in nodes]
    assert properties(doc['layers'])==properties(baseline['layers'])
    assert (doc['startTime'],doc['endTime'],doc['frameRate'])==(samples[0],settings['range'][1]+1,settings['fps'])
    result=dict(source=str(source),source_sha256=before,original_settings=settings,actual_resolution=[doc['width'],doc['height']],
                frames=samples,original_images=sum(len(l['frames']) for l in leaves(baseline['layers'])),
                filtered_images=report['retained_image_resources'],report=job['_sequence_report'],
                verified_reconstruction=errors,unverified_merged_or_ambiguous_layers=sorted(set(missing)))
    (out/'integration.json').write_text(json.dumps(result,indent=2))
    assert before==hashlib.sha256(source.read_bytes()).hexdigest()
    addon.unregister()
    print('HATSHEPSUT_SEQUENCE_PASS',json.dumps(result),flush=True)


if __name__=='__main__':
    try:run()
    except BaseException:traceback.print_exc();sys.stdout.flush();sys.stderr.flush();os._exit(1)
    sys.stdout.flush();sys.stderr.flush();os._exit(0)
