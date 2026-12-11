"""Registered ordinary three-frame render with an independent linear sequence."""
import bpy, json, os, sys, time
import numpy as np
import OpenEXR
from pathlib import Path
audit = Path(sys.argv[sys.argv.index('--') + 1]).resolve()
dest = audit/'linear'
dest.mkdir(exist_ok=True)
sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
import handoff
bpy.ops.wm.read_factory_settings(use_empty=True)
handoff.register()
scene=bpy.context.scene
camera=bpy.data.objects.new('Camera',bpy.data.cameras.new('Camera'))
scene.collection.objects.link(camera)
scene.camera=camera
scene.render.use_sequencer=False
scene.render.film_transparent=True
scene.render.engine='CYCLES'
scene.cycles.samples=1
scene.cycles.use_denoising=False
scene.render.resolution_x,scene.render.resolution_y=64,48
scene.render.resolution_percentage=100
scene.render.dither_intensity=0
scene.view_settings.view_transform='Standard'
scene.view_settings.look='None'
scene.render.threads_mode='FIXED'
scene.render.threads=2
scene.frame_start,scene.frame_end=7,9
scene.frame_set(7)
scene.render.filepath=str(dest/'ordinary'/'frame')
tree=bpy.data.node_groups.new('Artwork capture','CompositorNodeTree')
scene.compositing_node_group=tree
for frame in range(7,10):
    a=np.zeros((48,64,4),dtype='float32')
    x=12 if frame<9 else 14
    a[8:25,x:x+10,:]=[1.75,.125,.25,.5]
    if os.environ.get('HANDOFF_TEST_ISOLATED_VARIATION') and frame == 8:
        # A controlled one-pixel colour change, with stable alpha, camera
        # and source motion evidence. The two-pixel move at 9 must survive.
        a[15,x+5,1] += .0078125
    OpenEXR.File({}, {'RGBA':a}).write(str(dest/f'Plate{frame:04d}.exr'))
img=tree.nodes.new('CompositorNodeImage')
img.image=bpy.data.images.load(str(dest/'Plate0007.exr'))
img.image.source='SEQUENCE'
img.frame_start=7
img.frame_offset=6
img.frame_duration=3
tree.interface.new_socket(name='Image',in_out='OUTPUT',socket_type='NodeSocketColor')
out=tree.nodes.new('NodeGroupOutput')
tree.links.new(img.outputs[0],out.inputs[0])
node=tree.nodes.new('CompositorNodeOutputFile')
node.directory=str(dest/'authored')
node.format.media_type='IMAGE'
node.format.file_format='PNG'
node.file_name='Character'
node.file_output_items.clear()
node.file_output_items.new('RGBA','Plate')
render_layers=tree.nodes.new('CompositorNodeRLayers')
render_layers.scene=scene
alpha_over=tree.nodes.new('CompositorNodeAlphaOver')
rgba=[port for port in alpha_over.inputs if port.type=='RGBA']
assert len(rgba)==2, [(p.name,p.type) for p in alpha_over.inputs]
tree.links.new(render_layers.outputs['Image'],rgba[0])
tree.links.new(img.outputs[0],rgba[1])
tree.links.new(alpha_over.outputs[0],node.inputs[0])
node.handoff_active=True
node.handoff_format_override=True
node.handoff_job_directory=True
node.handoff_trim_whitespace=True
node.handoff_padding=2
for fmt,mode,depth,still in [('BLEND','VSE_BAKED','EXR16',False),('BLEND','SCENE_CONTENTS','EXR32',False),
        ('BLEND','VSE_SCENE_STRIPS','PNG16',False),('BLEND','VSE_HYBRID','EXR16',False),
        ('PSD','Timeline','8',False),('PSD','Still','16',True),('OCA','OCA','8',False)]:
    i=node.blend_artwork_exports.add()
    i.format=fmt
    i.enabled=True
    i.relative_path=False
    i.path=str(dest/mode)
    i.use_groups=True
    i.save_as_render=True
    if fmt=='BLEND':
        i.native_configuration=mode
        i.native_media_format=depth
    else:
        i.depth=depth
        i.bake_svg_png=True
        i.still_frame=still
        if still:i.still_index=9
expected=(node.directory,node.format.file_format,node.format.color_depth)
bpy.ops.wm.save_as_mainfile(filepath=str(dest/'fixture.blend'))
bpy.ops.render.render(animation=True)
assert expected==(node.directory,node.format.file_format,node.format.color_depth)
job=Path(scene.blend_psd_retry_folder)
assert job.is_dir() and (job/'jobs.json').is_file(),scene.blend_psd_status
print('LINEAR JOB',job,flush=True)
(audit/'job-path.txt').write_text(str(job))
for _ in range(600):
    receipt=job/'result.json'
    if receipt.is_file():
        result=json.loads(receipt.read_text())
        assert result['succeeded']==7 and not result['failed'],result
        assert len(result['details'])==7 and all(r.get('success') and not r.get('partial') for r in result['details']),result
        captured=json.loads((job/'jobs.json').read_text())['jobs']
        assert len(captured)==7
        assert all(row['cache_kind']=='EXR32' for row in captured)
        assert len({row['dir'] for row in captured})==1, 'Shared capture did not use one stream'
        break
    log=job/'conversion.log'
    if log.is_file() and ('Traceback' in log.read_text(errors='replace') or 'Incomplete publication' in log.read_text(errors='replace')):
        raise RuntimeError(f'Conversion failed; see {log}')
    time.sleep(1)
else:
    raise TimeoutError(f'No complete publication receipt; inspect {job}')

from handoff.animation.analysis import compare_snapshots
evidence_by_frame={}
for capture_job in captured:
    if capture_job.get('still_frame'):
        continue
    for frame in capture_job['oca_frames']:
        evidence=json.loads(Path(frame['sequence_analysis']).read_text())
        layer=next(iter(evidence['layers'].values()))
        assert layer['sources'], (capture_job['format'],frame['frame'])
        for source in layer['sources']:
            assert source['available'] and source['evaluation_mode']=='RENDER', (capture_job['format'],frame['frame'],source)
            assert source['source_frame']==frame['frame'], source
            assert source['spatial_attribution']=='COMPOSITOR', source
        key=frame['frame']
        if key in evidence_by_frame:
            assert layer['sources']==evidence_by_frame[key]['sources'], (capture_job['format'],key)
        evidence_by_frame[key]=layer
assert compare_snapshots(evidence_by_frame[7],evidence_by_frame[9])['motion_attribution']=='COMPOSITOR_UNATTRIBUTED'
(audit/'shared-evidence.json').write_text(json.dumps(evidence_by_frame,indent=2))

if os.environ.get('HANDOFF_TEST_ISOLATED_VARIATION'):
    stage = next(p.parent for p in job.glob('blend-publication-*/publication.json')
                 if json.loads(p.read_text())['configuration'] == 'VSE_BAKED')
    model_path = stage/'source-model.json'
    model = json.loads(model_path.read_text())
    decisions = model['provenance']['native_sequence_decisions'][0]['samples']
    assert [row['approximation'] for row in decisions] == [False, True, False], decisions
