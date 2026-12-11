"""Save, reopen and render one two-input VSE compositor-strip case.

Arguments after ``--``: mode, depth, fixture directory, result directory.
Uses retained R6 alpha fixtures copied into tests/fixtures/compositor-strip-r6.
"""
from pathlib import Path
import json,sys
import bpy
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from handoff.animation.native_blend_nodes import new_compositor_strip
mode,depth,fixture,result=map(str,sys.argv[sys.argv.index('--')+1:])
fixture=Path(fixture).resolve();result=Path(result).resolve();result.mkdir(parents=True,exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene=bpy.context.scene
scene.name='Compositor Strip Test'
scene.render.resolution_x=64;scene.render.resolution_y=49;scene.render.resolution_percentage=100
scene.render.engine='BLENDER_EEVEE';scene.render.film_transparent=True
scene.render.use_sequencer=True;scene.render.use_compositing=False
scene.render.image_settings.file_format='PNG';scene.render.image_settings.color_mode='RGBA';scene.render.image_settings.color_depth=str(depth)
scene.render.dither_intensity=0;scene.view_settings.view_transform='Standard';scene.view_settings.look='None';scene.view_settings.exposure=0;scene.view_settings.gamma=1
scene.frame_start=1;scene.frame_end=1;scene.frame_set(1)
editor=scene.sequence_editor_create()
back=editor.strips.new_image('Backdrop',str(fixture/'back.png'),1,1)
front=editor.strips.new_image('Foreground',str(fixture/'front.png'),2,1)
effect=new_compositor_strip(editor,bpy,'Compositor Result',mode,back,front,channel=3,frame_start=1,length=1)
scene.render.filepath=str(result/'render')
blend=result/'Compositor.blend';bpy.ops.wm.save_as_mainfile(filepath=str(blend))
bpy.ops.wm.open_mainfile(filepath=str(blend),load_ui=False)
scene=bpy.context.scene;editor=scene.sequence_editor
strips={strip.name:strip for strip in editor.strips}
effect=strips['Compositor Result']
if effect.type!='COMPOSITOR' or effect.node_group is None or effect.input_1 is None or effect.input_2 is None:
 raise RuntimeError('Reopened Compositor Strip has incomplete inputs or node group')
if effect.use_default_fade or abs(effect.effect_fader-1.0)>1e-7:
 raise RuntimeError('Compositor Strip fade factor is not fixed at 1')
scene.render.filepath=str(result/'render')
bpy.ops.render.render(write_still=True)
image=Path(scene.render.filepath+'.png')
if not image.is_file() or image.stat().st_size==0:raise RuntimeError('Compositor Strip render did not write an image')
if int(depth)==16:
 from handoff.images.png16 import read_png16_samples
 import numpy as np
 actual=read_png16_samples(image);expected=read_png16_samples(fixture/'expected_display_0.png')
else:
 from handoff.images.pillow import ensure_pillow
 ensure_pillow()
 from PIL import Image
 import numpy as np
 actual=np.asarray(Image.open(image).convert('RGBA'),dtype=np.uint8)
 expected=np.asarray(Image.open(fixture/'expected_display_0.png').convert('RGBA'),dtype=np.uint8)
delta=np.abs(actual.astype(np.int32)-expected.astype(np.int32))
visible=(actual[...,3]>0)|(expected[...,3]>0)
scale=65535 if int(depth)==16 else 255
premul=np.abs(actual[...,:3].astype(np.float64)*actual[...,3:4]/scale-
               expected[...,:3].astype(np.float64)*expected[...,3:4]/scale)
comparison={'different_channels':int(np.count_nonzero(delta)),
    'different_pixels':int(np.count_nonzero(np.any(delta!=0,axis=2))),
    'max_alpha':int(delta[...,3].max(initial=0)),
    'max_visible_rgb':int(delta[...,:3][visible].max(initial=0)),
    'max_premultiplied_rgb':float(premul.max(initial=0)),
    'mean_premultiplied_rgb':float(premul.mean()),
    'visible_rgb_differing_samples':int(np.count_nonzero(delta[...,:3][visible]))}
report={'mode':mode,'depth':int(depth),'blend':str(blend),'output':str(image),'bytes':image.stat().st_size,
        'strips':[{'name':s.name,'type':s.type,'channel':s.channel,'mute':s.mute} for s in editor.strips],
        'effect_inputs':[effect.input_1.name,effect.input_2.name],
        'interface':[(item.name,item.in_out,getattr(item,'socket_type','')) for item in effect.node_group.interface.items_tree],
        'fade_enabled':effect.use_default_fade,'effect_fader':effect.effect_fader,'blender':bpy.app.version_string,
        'comparison':comparison}
(result/'worker-result.json').write_text(json.dumps(report,indent=2)+'\n')
print('HANDOFF_COMPOSITOR_STRIP_COMPLETE',json.dumps(report),flush=True)
