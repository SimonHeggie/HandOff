"""Exercise the complete shared-model VSE authoring path with a grouped blend."""
from pathlib import Path
import json, os, sys

import bpy
import numpy as np

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from handoff.animation.model import (AnimationDocument, ArtworkResource, Exposure,
    FrameRange, Group, LogicalLayer, AnimationTrack)
from handoff.animation.blender_authoring import create_vse_scene, stage_portable_resources

fixture=Path(sys.argv[sys.argv.index('--')+1]).resolve()
result=Path(sys.argv[sys.argv.index('--')+2]).resolve();result.mkdir(parents=True,exist_ok=True)
expected_path=Path(sys.argv[sys.argv.index('--')+3]).resolve()
gap_expected_path=Path(sys.argv[sys.argv.index('--')+4]).resolve()
blend=result/'GroupedOverlay.blend'
bpy.ops.wm.read_factory_settings(use_empty=True)
scene=bpy.context.scene
scene.render.resolution_x=64;scene.render.resolution_y=49;scene.render.resolution_percentage=100
scene.render.engine='BLENDER_EEVEE';scene.render.film_transparent=True
scene.render.use_sequencer=True;scene.render.use_compositing=False
scene.render.image_settings.file_format='PNG';scene.render.image_settings.color_mode='RGBA';scene.render.image_settings.color_depth='8'
scene.render.dither_intensity=0;scene.view_settings.view_transform='Standard';scene.view_settings.look='None'
scene.view_settings.exposure=0;scene.view_settings.gamma=1
scene.frame_start=1;scene.frame_end=2;scene.frame_set(1)
resources=(
 ArtworkResource('back','back.png','raster',64,49,'uint8',{'alpha_association':'straight'}),
 ArtworkResource('front','front.png','raster',64,49,'uint8',{'alpha_association':'straight'}),)
groups=(Group('g','Overlay Group',0,blend_mode='overlay',opacity=.5),)
layers=(LogicalLayer('front-layer','Foreground',0,group_id='g'),
        LogicalLayer('back-layer','Backdrop',1))
tracks=(AnimationTrack('front-track','front-layer','Foreground',0,(Exposure(1,3,'front'),)),
        AnimationTrack('back-track','back-layer','Backdrop',1,(Exposure(1,3,'back'),)))
document=AnimationDocument('grouped-overlay-fixture',64,49,__import__('fractions').Fraction(24),
    FrameRange(1,3),FrameRange(1,3),groups,layers,tracks,resources)
document=stage_portable_resources(document,blend,base_directory=fixture)
create_vse_scene(document,scene=scene,base_directory=result)
scene.render.filepath=str(result/'frame')
bpy.ops.wm.save_as_mainfile(filepath=str(blend))
bpy.ops.wm.open_mainfile(filepath=str(blend),load_ui=False)
scene=bpy.context.scene
strips=list(scene.sequence_editor.strips)
effects=[s for s in strips if s.type=='COMPOSITOR']
if len(effects)!=3:raise RuntimeError(f'Expected three compositor strips in the held grouped stack, got {[(s.name,s.type) for s in strips]}')
if any(not e.node_group or e.use_default_fade for e in effects):
 raise RuntimeError('Compositor effects did not retain their node groups and fixed fade controls')
group_effect=next((e for e in effects if e.get('handoff_group_id')=='g'),None)
if group_effect is None or abs(group_effect.effect_fader-.5)>1e-6:
 raise RuntimeError('Grouped compositor effect did not retain its static half-opacity')
renders=[]
for frame in (1,2):
 scene.frame_set(frame);scene.render.filepath=str(result/f'frame_{frame:+03d}')
 bpy.ops.render.render(write_still=True)
 path=Path(scene.render.filepath+'.png')
 if not path.is_file() or not path.stat().st_size:raise RuntimeError(f'Missing render {path}')
 image=bpy.data.images.load(str(path),check_existing=False)
 image.colorspace_settings.name='Non-Color'
 pixels=np.empty(len(image.pixels),dtype=np.float32);image.pixels.foreach_get(pixels)
 pixels=np.rint(np.clip(pixels.reshape(49,64,4),0,1)*255).astype(np.uint8)
 bpy.data.images.remove(image)
 renders.append({'frame':frame,'path':str(path),'size':list(pixels.shape),'nonempty_alpha':int(np.count_nonzero(pixels[...,3])),'pixels':pixels})
comparisons=[]
for index,reference_path in enumerate((expected_path,expected_path)):
 image=bpy.data.images.load(str(reference_path),check_existing=False)
 image.colorspace_settings.name='Non-Color'
 expected=np.empty(len(image.pixels),dtype=np.float32);image.pixels.foreach_get(expected)
 expected=np.rint(np.clip(expected.reshape(49,64,4),0,1)*255).astype(np.uint8)
 bpy.data.images.remove(image)
 actual=renders[index]['pixels'];delta=np.abs(actual.astype(np.int16)-expected.astype(np.int16))
 visible=(actual[...,3]>0)|(expected[...,3]>0)
 premul=np.abs(actual[...,:3].astype(np.float64)*actual[...,3:4]/255-
                expected[...,:3].astype(np.float64)*expected[...,3:4]/255)
 comparison={'frame':renders[index]['frame'],'different_channels':int(np.count_nonzero(delta)),
  'different_pixels':int(np.count_nonzero(np.any(delta,axis=2))),
  'max_alpha':int(delta[...,3].max(initial=0)),
  'max_visible_rgb':int(delta[...,:3][visible].max(initial=0)),
  'max_premultiplied_rgb':float(premul.max(initial=0)),
  'mean_premultiplied_rgb':float(premul.mean())}
 comparisons.append(comparison)
 if comparison['max_alpha']!=0 or comparison['max_premultiplied_rgb']>1.01:
  raise RuntimeError(f'Integrated grouped compositor differs from its alpha-aware reference: {comparison}')
for row in renders:row.pop('pixels')
report={'blender':bpy.app.version_string,'blend':str(blend),'strips':[{'name':s.name,'type':s.type,'channel':s.channel,'start':s.frame_final_start,'end':s.frame_final_end,'effect_fader':getattr(s,'effect_fader',None),'input_1':getattr(getattr(s,'input_1',None),'name',''),'input_2':getattr(getattr(s,'input_2',None),'name',''),'tagged_backdrop':s.get('handoff_backdrop_input',''),'tagged_foreground':s.get('handoff_foreground_input','')} for s in strips],
        'rendered':renders,'comparisons':comparisons,'scene_backend':scene.get('handoff_vse_compositor_backend')}
(result/'worker-result.json').write_text(json.dumps(report,indent=2)+'\n')
print('HANDOFF_COMPOSITOR_STACK_COMPLETE',json.dumps(report),flush=True)
sys.stdout.flush();sys.stderr.flush()
if os.environ.get('HANDOFF_TEST_NORMAL_SHUTDOWN')!='1':os._exit(0)
