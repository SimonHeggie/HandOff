"""Open and render a generated VSE project in clean Blender without add-on code."""
from pathlib import Path
import json
import sys
import bpy
import numpy as np

args=sys.argv[sys.argv.index('--')+1:]
blend,out,expected_overlay,expected_backdrop=map(Path,args)
if 'handoff' in sys.modules:
    raise RuntimeError('Vanilla reopen process unexpectedly imported HandOff')
bpy.ops.wm.open_mainfile(filepath=str(blend),load_ui=True)
scene=bpy.context.scene
if not scene.sequence_editor:
    raise RuntimeError('Saved project has no VSE')
window=bpy.context.window
if window is None or window.scene != scene:
    raise RuntimeError('Saved UI does not open on the VSE master scene')
sequence_areas=[area for area in window.screen.areas if area.type=='SEQUENCE_EDITOR']
previews=[area for area in sequence_areas if area.spaces.active.view_type=='PREVIEW']
sequencers=[area for area in sequence_areas if area.spaces.active.view_type=='SEQUENCER']
if window.workspace.name!='Video Editing' or not previews or not sequencers:
    raise RuntimeError('Saved UI must use Blender’s native separate Preview and Sequencer areas')
if not all(area.width>0 and area.height>0 and area.spaces.active.use_zoom_to_fit for area in previews):
    raise RuntimeError('Saved Preview is not visible or fitted to the document')
expected_proxy='PROXY_50' if max(scene.render.resolution_x,scene.render.resolution_y)>=1440 else 'PROXY_100'
if any(area.spaces.active.proxy_render_size!=expected_proxy or area.spaces.active.use_proxies for area in previews):
    raise RuntimeError(f'Saved Preview scale is not {expected_proxy} without proxy-file dependencies')
if not all(area.width>0 and area.height>0 for area in sequencers):
    raise RuntimeError('Saved Sequencer is not visible')
if not scene.render.use_sequencer or scene.render.use_compositing:
    raise RuntimeError('Saved VSE render properties have incorrect Sequencer/Compositing flags')
file_browser=[area for area in window.screen.areas if area.type=='FILE_BROWSER']
if not file_browser:
    raise RuntimeError('Native Video Editing workspace lost its File Browser')
browser_path=file_browser[0].spaces.active.params.directory
if isinstance(browser_path,bytes):browser_path=browser_path.decode(errors='replace')
if not browser_path.startswith('//') or not Path(bpy.path.abspath(browser_path)).is_dir():
    raise RuntimeError(f'Saved File Browser is not pointing at portable project media: {browser_path!r}')
composition=next((strip for strip in scene.sequence_editor.strips
                  if strip.type=='META' and strip.name=='Composition'),None)
if composition is None or not any(strip.type=='COMPOSITOR'
                                  for strip in scene.sequence_editor.strips_all):
    raise RuntimeError('Saved project lost its nested continuous Compositor Strip composition')

def pixels(path):
    image=bpy.data.images.load(str(path),check_existing=False)
    image.colorspace_settings.name='Non-Color'
    result=np.empty(len(image.pixels),dtype=np.float32)
    image.pixels.foreach_get(result)
    result=np.rint(np.clip(result.reshape(49,64,4),0,1)*255).astype(np.uint8)
    bpy.data.images.remove(image)
    return result

comparisons=[]
for frame,reference in ((1,expected_overlay),(2,expected_backdrop)):
    scene.frame_set(frame)
    scene.render.filepath=str(out/f'vanilla_{frame:02d}')
    bpy.ops.render.render(write_still=True)
    actual=pixels(Path(scene.render.filepath+'.png'))
    expected=pixels(reference)
    delta=np.abs(actual.astype(np.int16)-expected.astype(np.int16))
    visible=(actual[...,3]>0)|(expected[...,3]>0)
    premul=np.abs(actual[...,:3].astype(float)*actual[...,3:4]/255-
                  expected[...,:3].astype(float)*expected[...,3:4]/255)
    row={'frame':frame,'max_alpha':int(delta[...,3].max(initial=0)),
         'max_visible_rgb':int(delta[...,:3][visible].max(initial=0)),
         'max_premultiplied_rgb':float(premul.max(initial=0)),
         'nonempty_alpha':int(np.count_nonzero(actual[...,3]))}
    # Native Scene Strip rendering has a previously measured two 8-bit-level
    # premultiplied allowance from its independent source-scene sampling path.
    # Alpha must remain exact; direct image-strip Meta parity is checked with
    # the stricter one-level tolerance in compositor_meta_worker.py.
    if row['max_alpha'] or row['max_premultiplied_rgb']>2.01:
        raise RuntimeError(f'Vanilla Blender output differs from compositor reference: {row}')
    comparisons.append(row)
report={'blender':bpy.app.version_string,'handoff_imported':False,
        'blend':str(blend),'saved_project_opened':True,
        'saved_workspace':window.workspace.name,
        'sequence_areas':[{'view':area.spaces.active.view_type,
                           'width':area.width,'height':area.height}
                          for area in sequence_areas],
        'preview_fit':all(area.spaces.active.use_zoom_to_fit for area in previews),
        'preview_render_size':previews[0].spaces.active.proxy_render_size,
        'file_browser_directory':browser_path,
        'render_settings':{'engine':scene.render.engine,'use_sequencer':scene.render.use_sequencer,
                           'use_compositing':scene.render.use_compositing,
                           'resolution':[scene.render.resolution_x,scene.render.resolution_y],
                           'filepath':scene.render.filepath},
        'comparisons':comparisons}
(out/'vanilla-reopen.json').write_text(json.dumps(report,indent=2)+'\n')
print('HANDOFF_VANILLA_REOPEN_COMPLETE',json.dumps(report),flush=True)
