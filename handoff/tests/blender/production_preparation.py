"""Non-destructive preparation check for a production .blend loaded by Blender.

Run with --disable-autoexec and HANDOFF_TEST_OUTPUT set outside the add-on.
Never render or save the production file; destinations and cache are redirected
in memory. Synthetic fixtures separately exercise actual rendering/conversion.
"""
import json
import os
from pathlib import Path
import sys
import traceback

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT.parent))


def run():
    import bpy
    import handoff
    output = Path(os.environ['HANDOFF_TEST_OUTPUT'])
    output.mkdir(parents=True, exist_ok=True)
    os.environ['HANDOFF_JOB_ROOT'] = str(output / 'jobs')
    source = Path(bpy.data.filepath)
    assert source.is_file(), 'Load a production .blend with --disable-autoexec'
    stat = (source.stat().st_size, source.stat().st_mtime_ns)
    handoff.register()
    scene = bpy.context.scene
    scene.blend_psd_chime_volume = 0
    tree = handoff.scene_tree(scene)
    assert tree is not None
    count = 0
    for node in tree.nodes:
        if node.bl_idname != 'CompositorNodeOutputFile':
            continue
        node.directory = str(output / 'native')
        for item in node.blend_artwork_exports:
            if item.enabled:
                count += 1
            item.relative_path = False
            item.path = str(output / 'exports')
    assert count, 'No enabled HandOff destinations in this file'
    original_nodes = set(n.name for n in tree.nodes)
    handoff.prepare(scene)
    session = handoff.SESSIONS.get(scene.as_pointer())
    assert session and session['jobs'], scene.blend_psd_status
    jobs = session['jobs']
    assert all(Path(job['dest']).is_relative_to(output) for job in jobs)
    for job in jobs:
        for entry in job['manifest']:
            if entry.get('vector_svg'):
                assert Path(entry['vector_svg']).is_file()
    (output / 'preparation.json').write_text(json.dumps({
        'source': str(source), 'formats': [job['format'] for job in jobs],
        'layer_counts': [len(job['manifest']) for job in jobs],
        'jobs': jobs,
    }, indent=2))
    handoff.cleanup(scene)
    assert set(n.name for n in tree.nodes) == original_nodes
    handoff.unregister()
    assert stat == (source.stat().st_size, source.stat().st_mtime_ns)
    print('PRODUCTION_PREPARATION_PASS: current destinations, Collection mapping, vector snapshots, temporary-node cleanup; source file unchanged', flush=True)


if __name__ == '__main__':
    try:
        run()
    except BaseException:
        traceback.print_exc()
        sys.stdout.flush(); sys.stderr.flush(); os._exit(1)
    sys.stdout.flush(); sys.stderr.flush(); os._exit(0)
