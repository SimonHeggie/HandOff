"""Reopen, render, and inspect clean Scene Contents in vanilla Blender."""
from pathlib import Path
import json
import sys

import bpy
import numpy as np

args = sys.argv[sys.argv.index('--') + 1:]
blend, output, report_path = map(Path, args)
if any(name == 'handoff' or name.startswith('handoff.') for name in sys.modules):
    raise RuntimeError('HandOff was imported before opening the receiving project')
bpy.ops.wm.open_mainfile(filepath=str(blend), load_ui=True)
scene = bpy.context.scene
if scene.render.use_sequencer:
    raise RuntimeError('Scene Contents unexpectedly depends on VSE evaluation')
window = bpy.context.window
if window is None or window.scene != scene:
    raise RuntimeError('Saved UI does not open on the reconstructed artwork scene')
scene.frame_set(scene.frame_start)
bpy.context.view_layer.update()
scene.render.filepath = str(output)
bpy.ops.render.render(write_still=True)
rendered_path = output if output.suffix else output.with_suffix('.png')
if not rendered_path.is_file():
    rendered_path = Path(str(output) + '.png')
if not rendered_path.is_file():
    raise RuntimeError('Clean Scene Contents did not write its rendered image')
image = bpy.data.images.load(str(rendered_path), check_existing=False)
if image.size[0] <= 0 or image.size[1] <= 0:
    raise RuntimeError('Clean Scene Contents produced an empty image')
pixels = np.empty(len(image.pixels), dtype=np.float32)
image.pixels.foreach_get(pixels)
pixels = pixels.reshape(image.size[1], image.size[0], 4)
alpha = pixels[..., 3]
if not np.isfinite(pixels).all() or not np.any(alpha > 0):
    raise RuntimeError('Clean Scene Contents rendered no finite visible artwork')
report = {
    'blender': bpy.app.version_string,
    'hand_off_imported': False,
    'blend': str(blend),
    'scene': scene.name,
    'frame': scene.frame_current,
    'render': str(rendered_path),
    'dimensions': list(image.size),
    'nonempty_alpha_pixels': int(np.count_nonzero(alpha > 0)),
    'finite_pixels': bool(np.isfinite(pixels).all()),
    'saved_project_opened': True,
}
output.parent.mkdir(parents=True, exist_ok=True)
report_path.parent.mkdir(parents=True, exist_ok=True)
report_path.write_text(json.dumps(report, indent=2) + '\n')
print('HANDOFF_SCENE_CONTENTS_CLEAN_REOPEN', json.dumps(report), flush=True)
