"""Blender 5.3 test: continuous Meta Strip inputs with a transparent exposure gap."""
from pathlib import Path
import json, os, sys
import bpy
import numpy as np

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from handoff.animation.model import (AnimationDocument,ArtworkResource,Exposure,
    FrameRange,Group,LogicalLayer,AnimationTrack)
from handoff.animation.blender_authoring import (create_scene_strip_project,
    create_vse_scene,stage_portable_resources)

args=sys.argv[sys.argv.index('--')+1:]
fixture,out,expected_overlay,expected_backdrop=map(Path,args)
out.mkdir(parents=True,exist_ok=True)
blend=out/'MetaOverlay.blend'
bpy.ops.wm.read_factory_settings(use_empty=True)
scene=bpy.context.scene
scene.render.resolution_x=64;scene.render.resolution_y=49;scene.render.resolution_percentage=100
scene.render.engine='BLENDER_EEVEE';scene.render.film_transparent=True
scene.render.use_sequencer=True;scene.render.use_compositing=False
scene.render.image_settings.file_format='PNG';scene.render.image_settings.color_mode='RGBA'
scene.render.image_settings.color_depth='8';scene.render.dither_intensity=0
scene.view_settings.view_transform='Standard';scene.view_settings.look='None'
scene.view_settings.exposure=0;scene.view_settings.gamma=1;scene.frame_start=1;scene.frame_end=2
resources=(ArtworkResource('back','back.png','raster',64,49,'uint8',
             {'alpha_association':'straight','interpretation':'display-referred-png'}),
           ArtworkResource('front','front.png','raster',64,49,'uint8',
             {'alpha_association':'straight','interpretation':'display-referred-png'}))
groups=(Group('overlay','Overlay Group',0,blend_mode='overlay',opacity=.5),)
layers=(LogicalLayer('foreground','Foreground',0,group_id='overlay'),
        LogicalLayer('backdrop','Backdrop',1))
tracks=(AnimationTrack('foreground-track','foreground','Foreground',0,
            (Exposure(1,2,'front'),Exposure(2,3,None))),
        AnimationTrack('backdrop-track','backdrop','Backdrop',1,(Exposure(1,3,'back'),)))
document=AnimationDocument('meta-overlay-fixture',64,49,__import__('fractions').Fraction(24),
    FrameRange(1,3),FrameRange(1,3),groups,layers,tracks,resources)
document=stage_portable_resources(document,blend,base_directory=fixture)
create_vse_scene(document,scene=scene,base_directory=out)
editor=scene.sequence_editor
scene.render.filepath=str(out/'frame')
bpy.ops.wm.save_as_mainfile(filepath=str(blend))
bpy.ops.wm.open_mainfile(filepath=str(blend),load_ui=False)
scene=bpy.context.scene;editor=scene.sequence_editor
all_strips=list(editor.strips_all)
composition=next((s for s in editor.strips if s.type=='META' and s.name=='Composition'),None)
if composition is None:
    raise RuntimeError('Master timeline must expose a named Composition container')
inner=list(composition.strips)
metas=[s for s in inner if s.type=='META']
children={s.name:[c for c in s.strips] for s in metas}
if len(metas)!=2 or len(children.get('Backdrop',[]))!=1 or len(children.get('Foreground',[]))!=2:
    raise RuntimeError('Meta layers did not reopen with independently editable exposure strips')
if any(not meta.mute for meta in metas):
    raise RuntimeError('Logical Meta dependencies must be muted to avoid duplicate VSE compositing')
if any(meta.frame_final_start!=1 or meta.frame_final_end!=3 for meta in metas):
    raise RuntimeError('Logical layer Meta Strip does not span the continuous document interval')
if not any(child.get('handoff_transparent_gap') for child in children['Foreground']):
    raise RuntimeError('Foreground exposure gap is not represented by an explicit transparent child')
if any(child.mute for values in children.values() for child in values):
    raise RuntimeError('Editable artwork/gap dependencies were unexpectedly muted')
effects=[s for s in inner if s.type=='COMPOSITOR']
effect=next((s for s in effects if s.get('handoff_group_id')=='overlay'),None)
if effect is None or effect.input_1.name=='Transparent' or effect.input_2.name=='Transparent':
    raise RuntimeError('Continuous compositor did not retain both Meta Strip inputs')
effect_count=int(scene.get('handoff_vse_compositor_strips',-1))
if effect_count!=3:
    raise RuntimeError(f'Expected one fixed 3-operation compositor fold, got {effect_count} effect strips')
if len(effects)!=3 or len(editor.strips)!=1:
    raise RuntimeError('Generated effect dependencies escaped the named Composition container')
if (effect.frame_final_start!=1 or effect.frame_final_end!=3 or
        effect.use_default_fade or abs(effect.effect_fader-.5)>1e-7):
    raise RuntimeError('Compositor Strip is not continuous or lost its authored fractional opacity')
renders=[]
for frame in (1,2):
    scene.frame_set(frame);scene.render.filepath=str(out/f'frame_{frame:02d}')
    bpy.ops.render.render(write_still=True)
    path=Path(scene.render.filepath+'.png')
    im=bpy.data.images.load(str(path),check_existing=False);im.colorspace_settings.name='Non-Color'
    arr=np.empty(len(im.pixels),dtype=np.float32);im.pixels.foreach_get(arr)
    arr=np.rint(np.clip(arr.reshape(49,64,4),0,1)*255).astype(np.uint8)
    bpy.data.images.remove(im)
    renders.append((frame,path,arr))
comparisons=[]
for (frame,path,actual),reference in zip(renders,(expected_overlay,expected_backdrop)):
    im=bpy.data.images.load(str(reference),check_existing=False);im.colorspace_settings.name='Non-Color'
    exp=np.empty(len(im.pixels),dtype=np.float32);im.pixels.foreach_get(exp)
    exp=np.rint(np.clip(exp.reshape(49,64,4),0,1)*255).astype(np.uint8);bpy.data.images.remove(im)
    d=np.abs(actual.astype(np.int16)-exp.astype(np.int16))
    premul=np.abs(actual[...,:3].astype(float)*actual[...,3:4]/255-exp[...,:3].astype(float)*exp[...,3:4]/255)
    comparisons.append({'frame':frame,'different_channels':int(np.count_nonzero(d)),
        'different_pixels':int(np.count_nonzero(np.any(d,axis=2))),
        'max_alpha':int(d[...,3].max(initial=0)),
        'max_visible_rgb':int(d[...,:3][(actual[...,3]>0)|(exp[...,3]>0)].max(initial=0)),
        'max_premultiplied_rgb':float(premul.max(initial=0)),
        'nonempty_alpha':int(np.count_nonzero(actual[...,3]))})
    if comparisons[-1]['max_alpha'] or comparisons[-1]['max_premultiplied_rgb']>1.01:
        raise RuntimeError(f'Meta Strip compositor parity failed: {comparisons[-1]}')
# The second foreground exposure is absent; its transparent interval must reveal only the backdrop.
if not renders[1][2][...,3].any():
    raise RuntimeError('Backdrop should remain visible through the foreground Meta Strip gap')
editable_front=next(c for c in children['Foreground'] if c.get('handoff_resource_id')=='front')
editable_front.mute=True
scene.frame_set(1);scene.render.filepath=str(out/'edited_without_foreground')
bpy.ops.render.render(write_still=True)
edit_path=Path(scene.render.filepath+'.png')
edit=bpy.data.images.load(str(edit_path),check_existing=False);edit.colorspace_settings.name='Non-Color'
edit_pixels=np.empty(len(edit.pixels),dtype=np.float32);edit.pixels.foreach_get(edit_pixels)
edit_pixels=np.rint(np.clip(edit_pixels.reshape(49,64,4),0,1)*255).astype(np.uint8);bpy.data.images.remove(edit)
back_ref=bpy.data.images.load(str(expected_backdrop),check_existing=False);back_ref.colorspace_settings.name='Non-Color'
back_pixels=np.empty(len(back_ref.pixels),dtype=np.float32);back_ref.pixels.foreach_get(back_pixels)
back_pixels=np.rint(np.clip(back_pixels.reshape(49,64,4),0,1)*255).astype(np.uint8);bpy.data.images.remove(back_ref)
edit_delta=np.abs(edit_pixels.astype(np.int16)-back_pixels.astype(np.int16))
edit_visible=(edit_pixels[...,3]>0)|(back_pixels[...,3]>0)
edit_premul=np.abs(edit_pixels[...,:3].astype(float)*edit_pixels[...,3:4]/255-
                   back_pixels[...,:3].astype(float)*back_pixels[...,3:4]/255)
editable_front.mute=False
if (int(edit_delta[...,3].max(initial=0)) or
        int(edit_delta[...,:3][edit_visible].max(initial=0)) or float(edit_premul.max(initial=0))):
    raise RuntimeError('Muting the independently editable foreground exposure did not reveal the backdrop exactly')
meta_report=[{'name':m.name,'mute':m.mute,'start':m.frame_final_start,'end':m.frame_final_end,
    'children':[{'name':c.name,'mute':c.mute,'start':c.frame_final_start,'end':c.frame_final_end,
        'filename':getattr(c.elements[0],'filename','') if getattr(c,'elements',None) else '',
        'transparent_gap':bool(c.get('handoff_transparent_gap'))}
        for c in m.strips]} for m in metas]
effect_report={'name':effect.name,'input1':effect.input_1.name,'input2':effect.input_2.name,
    'start':effect.frame_final_start,'end':effect.frame_final_end,'fader':effect.effect_fader}
# Exercise the actual Scene Strips authoring route through continuous compositor
# reconstruction. The source scenes remain independent and editable.
scene_input_scene=bpy.data.scenes.new('Meta Scene Input Composition')
create_scene_strip_project(document,scene=scene_input_scene,base_directory=out,
    media_directory=out/'media',hybrid=False)
scene_input_composition=next((s for s in scene_input_scene.sequence_editor.strips
                              if s.type=='META' and s.name=='Composition'),None)
if scene_input_composition is None or len(scene_input_scene.sequence_editor.strips)!=1:
    raise RuntimeError('Scene Strip dependencies are not presented inside Composition')
scene_input_strips=[strip for strip in scene_input_scene.sequence_editor.strips_all
                    if strip.type=='SCENE' and strip.get('handoff_track_id')]
if len(scene_input_strips)!=2 or any(not strip.mute for strip in scene_input_strips):
    raise RuntimeError('Scene Strip project did not retain muted native scene dependencies')
scene_input_source_names=[strip.scene.name for strip in scene_input_strips]
scene_input_blend=out/'MetaSceneInput.blend'
bpy.context.window.scene=scene_input_scene
scene_input_scene.render.image_settings.file_format='PNG'
scene_input_scene.render.image_settings.color_mode='RGBA'
scene_input_scene.render.image_settings.color_depth='8'
scene_input_scene.render.dither_intensity=0
scene_input_scene.view_settings.view_transform='Standard'
scene_input_scene.view_settings.look='None'
bpy.ops.wm.save_as_mainfile(filepath=str(scene_input_blend))
bpy.ops.wm.open_mainfile(filepath=str(scene_input_blend),load_ui=False)
scene_input_scene=next(scene for scene in bpy.data.scenes
                       if scene.name=='Meta Scene Input Composition')
scene_input_scene.frame_set(1)
scene_input_scene.render.filepath=str(out/'scene_input_frame_01')
bpy.ops.render.render(write_still=True,scene=scene_input_scene.name)
scene_input_path=Path(scene_input_scene.render.filepath+'.png')
scene_input_image=bpy.data.images.load(str(scene_input_path),check_existing=False)
scene_input_image.colorspace_settings.name='Non-Color'
scene_input_values=np.empty(len(scene_input_image.pixels),dtype=np.float32)
scene_input_image.pixels.foreach_get(scene_input_values)
scene_input_pixels=np.rint(np.clip(scene_input_values.reshape(49,64,4),0,1)*255).astype(np.uint8)
bpy.data.images.remove(scene_input_image)
reference_image=bpy.data.images.load(str(expected_overlay),check_existing=False)
reference_image.colorspace_settings.name='Non-Color'
reference_values=np.empty(len(reference_image.pixels),dtype=np.float32)
reference_image.pixels.foreach_get(reference_values)
reference_pixels=np.rint(np.clip(reference_values.reshape(49,64,4),0,1)*255).astype(np.uint8)
bpy.data.images.remove(reference_image)
scene_input_delta=np.abs(scene_input_pixels.astype(np.int16)-reference_pixels.astype(np.int16))
scene_input_visible=(scene_input_pixels[...,3]>0)|(reference_pixels[...,3]>0)
scene_input_premul=np.abs(scene_input_pixels[...,:3].astype(float)*scene_input_pixels[...,3:4]/255-
    reference_pixels[...,:3].astype(float)*reference_pixels[...,3:4]/255)
scene_input_compare={'different_channels':int(np.count_nonzero(scene_input_delta)),
    'max_alpha':int(scene_input_delta[...,3].max(initial=0)),
    'max_visible_rgb':int(scene_input_delta[...,:3][scene_input_visible].max(initial=0)),
    'max_premultiplied_rgb':float(scene_input_premul.max(initial=0))}
# The established 8-bit Scene Strip receiver allowance is two premultiplied
# channel levels; direct raster Meta inputs retain the stricter one-level gate.
if scene_input_compare['max_alpha'] or scene_input_compare['max_premultiplied_rgb']>2.01:
    raise RuntimeError(f'Meta Scene Strip source parity failed: {scene_input_compare}')
report={'blender':bpy.app.version_string,'blend':str(blend),'rendered':[
    {'frame':f,'path':str(p)} for f,p,_ in renders], 'comparisons':comparisons,
    'meta_strips':meta_report,'effect':effect_report,
    'continuous_compositor_effect_count':effect_count,
    'edit_check':{'foreground_child_muted':True,'reference':'backdrop-only','different_channels':int(np.count_nonzero(edit_delta))},
    'scene_input_check':{'project':str(scene_input_blend),'render':str(scene_input_path),
        'source_scenes':scene_input_source_names,
        'comparison':scene_input_compare},
    'saved_reopened':True,'backend':'CONTINUOUS_META_STRIP_COMPOSITOR'}
(out/'worker-result.json').write_text(json.dumps(report,indent=2)+'\n')
print('HANDOFF_META_COMPOSITOR_COMPLETE',json.dumps(report),flush=True)
sys.stdout.flush();sys.stderr.flush()
if os.environ.get('HANDOFF_TEST_NORMAL_SHUTDOWN')!='1':os._exit(0)
