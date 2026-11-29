"""Three-frame Blender-only baseline with no HandOff registration."""
import os
from pathlib import Path
import sys
import traceback

import bpy


def run():
    args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
    output = Path(args[0] if args else '/tmp/handoff-native-animation-baseline')
    output.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    scene.render.resolution_x = scene.render.resolution_y = 32
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.frame_start, scene.frame_end, scene.frame_step = 1, 3, 1
    scene.render.filepath = str(output / 'baseline_')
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
    output_node = material.node_tree.nodes.new('ShaderNodeOutputMaterial')
    material.node_tree.links.new(emission.outputs[0], output_node.inputs['Surface'])
    mesh.materials.append(material)
    for frame, x in ((1, -.5), (2, 0), (3, .5)):
        obj.location.x = x
        obj.keyframe_insert(data_path='location', frame=frame)
    bpy.ops.render.render(animation=True)
    files = sorted(output.glob('baseline_*.png'))
    assert len(files) == 3, [str(path) for path in files]
    assert all(path.stat().st_size > 0 for path in files)
    print('NATIVE_ANIMATION_BASELINE_PASS: 3 Blender frames rendered; no HandOff handlers', flush=True)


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
