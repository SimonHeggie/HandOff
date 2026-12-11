"""Repeated HandOff render cycles: RSS per cycle and the post-dispatch release step.

Headless and small (OCA fixture scene, 1 Cycles sample). The worker launch is
patched out, as in oca_clean.py, so only the UI-process side is measured.
Output directory: HANDOFF_TEST_OUTPUT or the first argument after "--".
"""
import json, os, sys, traceback
from pathlib import Path
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT.parent), str(ROOT), str(ROOT/'vendor'), str(ROOT/'tests/blender')]
CYCLES = int(os.environ.get('HANDOFF_MEMORY_CYCLES', '5'))


def run():
    import bpy
    import handoff as addon
    from handoff.tests.fixtures.oca_scene import fixture
    from handoff.performance.memory import _proc_kib
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    out = Path(os.environ.get('HANDOFF_TEST_OUTPUT') or args[0]); out.mkdir(parents=True, exist_ok=True)
    os.environ['HANDOFF_JOB_ROOT'] = str(out/'jobs')
    addon.register(); scene, tree, node = fixture(bpy)
    scene.cycles.device = 'CPU'; scene.cycles.samples = 1; scene.cycles.use_denoising = False
    scene.render.filepath = str(out/'native/render_'); node.directory = str(out/'native'); node.file_name = 'Cycle'
    item = node.blend_artwork_exports.add(); item.format = 'OCA'; item.enabled = True; item.depth = '8'
    item.path = str(out/'exports'); item.relative_path = False
    rows = []
    launched = []
    with patch.object(addon, 'launch_worker', side_effect=lambda scene, path, *a, **k: launched.append(Path(path))):
        for cycle in range(CYCLES):
            before = _proc_kib('VmRSS')
            bpy.ops.render.render(animation=True)
            rows.append(dict(cycle=cycle, rss_before_mib=round(before / 1024, 1),
                             rss_after_mib=round(_proc_kib('VmRSS') / 1024, 1)))
    assert len(launched) == CYCLES, launched
    events = []
    for path in sorted(out.rglob('*.jsonl')):
        for line in path.read_text(encoding='utf-8').splitlines():
            row = json.loads(line)
            if row.get('stage', '').endswith('memory_release'):
                events.append(row)
    assert len(events) == CYCLES, (len(events), [p.name for p in out.rglob('*.jsonl')])
    assert all('error' not in e['details'] for e in events), events
    for row, event in zip(rows, events):
        row['release'] = event['details']
    # Artist data and the Render Result are untouched by the release step.
    assert 'Render Result' in bpy.data.images
    assert {o.name for o in bpy.data.objects} >= {'First', 'Second'}
    addon.unregister()
    growth = rows[-1]['rss_after_mib'] - rows[0]['rss_after_mib']
    (out/'result.json').write_text(json.dumps(dict(cycles=rows, growth_after_first_mib=round(growth, 1)), indent=2))
    print(json.dumps(rows[-1]), flush=True)
    print('RENDER_MEMORY_CYCLES_PASS', flush=True)


if __name__ == '__main__':
    try:
        run()
    except BaseException:
        traceback.print_exc(); raise
