"""Verify a cancelled HandOff render keeps completed layer caches and records state."""
import json
import os
from pathlib import Path
import sys
import traceback


def run():
    import bpy
    package = Path(os.environ['HANDOFF_TEST_PACKAGE'])
    sys.path[:0] = [str(package.parent), str(package), str(package / 'vendor')]
    import handoff as addon

    output = Path(os.environ['LAYERED_TEST_OUTPUT'])
    job_root = output / 'jobs'
    output.mkdir(parents=True, exist_ok=True)
    job_root.mkdir(parents=True, exist_ok=True)
    os.environ['HANDOFF_JOB_ROOT'] = str(job_root)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    addon.register()
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    scene.render.resolution_x = scene.render.resolution_y = 32
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.frame_start, scene.frame_end = 1, 1
    camera_data = bpy.data.cameras.new('Camera')
    camera = bpy.data.objects.new('Camera', camera_data)
    scene.collection.objects.link(camera)
    camera.location = (0, 0, 10)
    camera_data.type = 'ORTHO'
    camera_data.ortho_scale = 3
    scene.camera = camera
    mesh = bpy.data.meshes.new('Artwork')
    mesh.from_pydata([(-.5, -.5, 0), (.5, -.5, 0), (.5, .5, 0), (-.5, .5, 0)], [], [(0, 1, 2, 3)])
    obj = bpy.data.objects.new('Artwork', mesh)
    scene.collection.objects.link(obj)
    material = bpy.data.materials.new('Emission')
    material.use_nodes = True
    material.node_tree.nodes.clear()
    emission = material.node_tree.nodes.new('ShaderNodeEmission')
    output_material = material.node_tree.nodes.new('ShaderNodeOutputMaterial')
    material.node_tree.links.new(emission.outputs['Emission'], output_material.inputs['Surface'])
    mesh.materials.append(material)

    tree = bpy.data.node_groups.new('Cancel cache test', 'CompositorNodeTree')
    scene.compositing_node_group = tree
    node = tree.nodes.new('CompositorNodeOutputFile')
    node.directory = str(output / 'native')
    source = tree.nodes.new('CompositorNodeRLayers')
    source.scene, source.layer = scene, scene.view_layers[0].name
    node.file_output_items.new('RGBA', 'Artwork')
    tree.links.new(source.outputs['Image'], node.inputs[0])
    export = node.blend_artwork_exports.add()
    export.format, export.enabled = 'OCA', True
    export.depth, export.path, export.relative_path = '8', str(output / 'exports'), False
    export.use_groups = True
    export.oca_layout = 'LEGACY'
    export.oca_padding = 0

    # Simulate cancellation after one fully completed frame: retain the real
    # render_post/cache path but defer render_complete dispatch.
    complete_handlers = bpy.app.handlers.render_complete
    if addon.after_render in complete_handlers:
        complete_handlers.remove(addon.after_render)
    bpy.ops.render.render(animation=True, write_still=False)
    assert scene.as_pointer() in addon.SESSIONS
    session = addon.SESSIONS[scene.as_pointer()]
    frame = scene.frame_current
    expected = addon._frame_cache_summary(session, frame)
    assert expected['expected_files'] > 0 and expected['complete_files'] == expected['expected_files'], expected
    root = Path(session['root'])
    assert root.is_dir()
    addon.cancel_render(scene)
    assert root.is_dir(), f'cancel removed cache directory {root}'
    snapshot = json.loads((root / 'render-session.json').read_text())
    marker = json.loads((root / 'interrupted-render.json').read_text())
    assert snapshot['state'] == 'cancelled', snapshot
    assert frame in snapshot['completed_frames'], snapshot
    assert marker['completed_frames'] == [frame], marker
    cached = [Path(job['dir']) / f"{entry['slug']}{frame:04d}{job.get('extension', '.png')}"
              for job in session['jobs'] for entry in job.get('manifest', [])
              if not entry.get('render_disabled') and entry.get('slug')]
    assert all(path.is_file() and path.stat().st_size > 0 for path in cached), cached
    assert expected['complete_files'] > 0
    events = [json.loads(line) for line in (root / 'lifecycle.jsonl').read_text().splitlines()]
    stages = [event['stage'] for event in events]
    assert 'render_post.exit' in stages and 'render_cancel.cache_preserved' in stages, stages
    print(f'RENDER_CANCEL_PRESERVES_CACHE_PASS: {expected["complete_files"]} layer caches retained at {root}', flush=True)


if __name__ == '__main__':
    try:
        run()
    except BaseException:
        traceback.print_exc()
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(1)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)
