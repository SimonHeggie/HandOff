"""Clean Blender reopen/render check for direct native VSE authoring."""
from pathlib import Path
import json
import sys

import bpy
import numpy as np

args = sys.argv[sys.argv.index('--') + 1:]
blend, out, expected_overlay, expected_backdrop = map(Path, args)
if 'handoff' in sys.modules:
    raise RuntimeError('Vanilla reopen process unexpectedly imported HandOff')
bpy.ops.wm.open_mainfile(filepath=str(blend), load_ui=True)
scene = bpy.context.scene
if not scene.sequence_editor:
    raise RuntimeError('Receiving project has no Sequencer')
all_strips = tuple(scene.sequence_editor.strips_all)
if any(strip.type == 'COMPOSITOR' for strip in all_strips):
    raise RuntimeError('Receiving VSE contains generated Compositor Strips')
if any(strip.name == 'Composition' for strip in all_strips):
    raise RuntimeError('Receiving VSE contains a document-wide implementation Meta')
if any(strip.type == 'IMAGE' and strip.elements and
       'transparent' in strip.elements[0].filename.lower() for strip in all_strips):
    raise RuntimeError('Receiving VSE contains a transparent placeholder strip')
window = bpy.context.window
if window is None or window.scene != scene or window.workspace.name != 'Video Editing':
    raise RuntimeError('Project does not open on Blender’s native Video Editing workspace')
areas = [a for a in window.screen.areas if a.type == 'SEQUENCE_EDITOR']
if not any(a.spaces.active.view_type == 'PREVIEW' and a.spaces.active.use_zoom_to_fit for a in areas):
    raise RuntimeError('Native Video Editing Preview is missing or not fitted')
if not any(a.spaces.active.view_type == 'SEQUENCER' for a in areas):
    raise RuntimeError('Native Sequencer editor is missing')
if not scene.render.use_sequencer or scene.render.use_compositing:
    raise RuntimeError('Master output has incorrect Sequencer/Compositing settings')

metas = [s for s in all_strips if s.type == 'META']
foreground = next((s for s in all_strips if s.type == 'IMAGE' and
                   s.name.startswith('Foreground')), None)
if foreground is None:
    foreground = next((s for s in all_strips if s.type == 'SCENE' and
                       s.name.startswith('Foreground')), None)
backdrop = next((s for s in all_strips if s.type in ('IMAGE', 'SCENE') and
                 s.name.startswith('Backdrop')), None)
overlay_group = next((s for s in scene.sequence_editor.strips
                      if s.type == 'META' and s.name == 'Overlay Group'), None)
if overlay_group is None or foreground is None or backdrop is None:
    raise RuntimeError('Authored collection and layer artwork are not visible as native strips')
if overlay_group.blend_type != 'OVERLAY' or abs(overlay_group.blend_alpha - .5) > 1e-6:
    raise RuntimeError('Authored collection blend or opacity was not assigned natively')
if foreground.blend_type != 'ALPHA_OVER' or foreground.mute:
    raise RuntimeError('Artwork strip is not an ordinary, active native image strip')
expected_group_end = 3 if foreground.type == 'SCENE' else 2
if (overlay_group.frame_final_start != 1 or
        overlay_group.frame_final_end != expected_group_end):
    raise RuntimeError('Overlay Meta timing does not match the routed artwork exposure')

def pixels(path):
    image = bpy.data.images.load(str(path), check_existing=False)
    image.colorspace_settings.name = 'Non-Color'
    values = np.empty(len(image.pixels), dtype=np.float32)
    image.pixels.foreach_get(values)
    result = np.rint(np.clip(values.reshape(49, 64, 4), 0, 1) * 255).astype(np.uint8)
    bpy.data.images.remove(image)
    return result

def render(frame, stem):
    scene.frame_set(frame)
    scene.render.filepath = str(out / stem)
    bpy.ops.render.render(write_still=True)
    return pixels(Path(scene.render.filepath + '.png'))

def difference(actual, expected):
    delta = np.abs(actual.astype(np.int16) - expected.astype(np.int16))
    visible = (actual[..., 3] > 0) | (expected[..., 3] > 0)
    premultiplied = np.abs(actual[..., :3].astype(float) * actual[..., 3:4] / 255 -
                           expected[..., :3].astype(float) * expected[..., 3:4] / 255)
    return {'max_alpha': int(delta[..., 3].max(initial=0)),
            'mean_alpha': float(delta[..., 3].mean()),
            'max_visible_rgb': int(delta[..., :3][visible].max(initial=0)),
            'mean_visible_rgb': float(delta[..., :3][visible].mean()) if visible.any() else 0.0,
            'max_premultiplied_rgb': float(premultiplied.max(initial=0)),
            'nonempty_alpha': int(np.count_nonzero(actual[..., 3]))}

overlay_actual = render(1, 'native_overlay')
backdrop_actual = render(2, 'native_gap')
overlay_stats = difference(overlay_actual, pixels(expected_overlay))
gap_stats = difference(backdrop_actual, pixels(expected_backdrop))
if overlay_stats['nonempty_alpha'] == 0:
    raise RuntimeError('Native Overlay produced an empty preview')
if gap_stats['max_alpha'] != 0 or gap_stats['max_premultiplied_rgb'] > 2.01:
    raise RuntimeError(f'Native interval gap did not reveal the backdrop: {gap_stats}')

# Standard artist operation: mute one authored strip and verify the lower image
# is revealed. The strip stays a normal editable Image Strip, not a dependency.
foreground.mute = True
edited = render(1, 'native_edit_check')
foreground.mute = False
edit_stats = difference(edited, pixels(expected_backdrop))
if edit_stats['max_alpha'] != 0 or edit_stats['max_premultiplied_rgb'] > 2.01:
    raise RuntimeError(f'Muting artwork did not reveal the underlying VSE strip: {edit_stats}')

media = [strip.elements[0].filename for strip in all_strips
         if strip.type == 'IMAGE' and strip.elements]
if any('|' in name or 'ViewLayer' in name for name in media):
    raise RuntimeError(f'Generated implementation labels remain in VSE filenames: {media}')
report = {'blender': bpy.app.version_string, 'handoff_imported': False,
          'blend': str(blend), 'opened_cleanly': True,
          'top_level': [{'name': s.name, 'type': s.type,
                         'blend_type': getattr(s, 'blend_type', None)}
                        for s in scene.sequence_editor.strips],
          'meta_groups': [{'name': s.name, 'blend_type': s.blend_type,
                           'blend_alpha': s.blend_alpha,
                           'start': s.frame_final_start, 'end': s.frame_final_end}
                          for s in metas],
          'image_media': media, 'transparent_placeholders': 0,
          'compositor_strips': 0,
          'native_overlay_vs_reference': overlay_stats,
          'native_gap_vs_backdrop': gap_stats,
          'mute_edit_check_vs_backdrop': edit_stats}
(out / 'native-vse-reopen.json').write_text(json.dumps(report, indent=2) + '\n')
print('HANDOFF_NATIVE_VSE_REOPEN_COMPLETE', json.dumps(report), flush=True)
