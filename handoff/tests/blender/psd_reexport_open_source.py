"""Run registered Re-Export on a saved retained fixture with the source open."""
import json
import os
from pathlib import Path
import shutil
import sys
import time
from unittest.mock import patch

import bpy

args = sys.argv[sys.argv.index('--')+1:]
fixture, retained, output = map(Path, args[:3])
production = args[3:] == ['--production']
output.mkdir()
capture = output/'retained'
shutil.copytree(retained, capture, ignore=shutil.ignore_patterns(
    'publication-*', 'blend-publication-*', 'conversion*', 'result*.json', 'compact-raster'))
for name in ('jobs.json', 'render-session.json'):
    path = capture/name
    if path.exists():
        path.write_text(path.read_text().replace(str(retained), str(capture)))
bpy.ops.wm.open_mainfile(filepath=str(fixture), use_scripts=False)
import handoff
expected = Path(os.environ['BLENDER_USER_SCRIPTS'])/'addons'/'handoff'
assert Path(handoff.__file__).resolve().parent == expected.resolve(), handoff.__file__
if not hasattr(bpy.types.Scene, 'blend_psd_retry_folder'):
    bpy.ops.preferences.addon_enable(module='handoff')
scene = bpy.context.scene
scene.blend_psd_retry_folder = str(capture)
scene.blend_psd_chime_volume = .35
# The fixture saved before its first capture assigned persistent output IDs.
captured = json.loads((capture/'jobs.json').read_text())['jobs']
if not production:
    for job in captured:
        node = scene.compositing_node_group.nodes[job['node_name']]
        node.blend_artwork_exports[job['export_index']].output_id = job['output_id']
total = 0
for scene_node in scene.compositing_node_group.nodes:
    if scene_node.type != 'OUTPUT_FILE':
        continue
    for item in scene_node.blend_artwork_exports:
        item.enabled = item.format == 'PSD' and not item.still_frame
        if item.enabled:
            total += 1
            item.relative_path = False
            item.path = str(output/'review')
assert total == 1
callbacks = []
notifications = []
with patch.object(bpy.app.timers, 'register', side_effect=lambda fn, **_: callbacks.append(fn)), \
     patch.object(handoff, 'notify_success', side_effect=lambda s: notifications.append(s.blend_psd_chime_volume)):
    assert bpy.ops.blend_psd.retry_job() == {'FINISHED'}, scene.blend_psd_status
    deadline = time.monotonic()+(200 if production else 90)
    while handoff.MONITORS and time.monotonic() < deadline:
        assert not bpy.app.is_job_running('RENDER')
        for fn in callbacks[:]:
            if fn() is None:
                callbacks.remove(fn)
        time.sleep(.15)
assert not handoff.MONITORS and 'successful' in scene.blend_psd_status, scene.blend_psd_status
assert len(notifications) == 1 and abs(notifications[0]-.35) < 1e-6, notifications
report = json.loads((capture/'result.json').read_text())
assert report['succeeded'] == 1 and report['failed'] == 0, report
assert Path(report['details'][0]['dest']).is_file()
manifest = json.loads((capture/'jobs-retry.json').read_text())
assert abs(manifest['completion_volume']-.35) < 1e-6
events = [json.loads(line) for line in (capture/'lifecycle.jsonl').read_text().splitlines()]
dispatch = next(event for event in reversed(events) if event['stage']=='worker.dispatched')
(output/'reexport.json').write_text(json.dumps({
    'source_pid':os.getpid(), 'source_file_open':bpy.data.filepath,
    'installed_package':str(Path(handoff.__file__)), 'status':scene.blend_psd_status,
    'dispatch':dispatch, 'publication':report, 'completion_volumes':notifications,
}, indent=2))
