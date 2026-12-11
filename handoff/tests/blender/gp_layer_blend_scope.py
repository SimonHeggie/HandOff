"""Does a GP layer blend mode composite over other scene objects under EEVEE?

Usage: blender -b --factory-startup --python gp_layer_blend_scope.py -- OUTPUT_DIR
A mid-grey emissive plane behind a GP fill square of colour (0.8, 0.4, 0.2). For each GP layer mode,
renders once and reports the centre pixel. If MULTIPLY darkens the grey, layer blends reach the
scene behind the GP object. Prints GP_LAYER_BLEND_SCOPE and a JSON result.
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np

out = Path(sys.argv[sys.argv.index('--') + 1]).resolve(); out.mkdir(parents=True, exist_ok=True)
bpy.ops.wm.read_homefile(use_empty=True)
scene = bpy.context.scene
scene.render.engine = 'BLENDER_EEVEE'
scene.eevee.taa_render_samples = 1
scene.render.resolution_x = scene.render.resolution_y = 32
scene.render.film_transparent = False
scene.view_settings.view_transform = 'Standard'
camera = bpy.data.objects.new('Camera', bpy.data.cameras.new('Camera'))
camera.data.type = 'ORTHO'; camera.data.ortho_scale = 4
camera.location = (0, -10, 0); camera.rotation_euler = (1.5707963, 0, 0)
scene.collection.objects.link(camera); scene.camera = camera

mesh = bpy.data.meshes.new('Plane')
mesh.from_pydata([(-3, 1, -3), (3, 1, -3), (3, 1, 3), (-3, 1, 3)], [], [(0, 1, 2, 3)])
plane = bpy.data.objects.new('Plane', mesh); scene.collection.objects.link(plane)
material = bpy.data.materials.new('Grey'); material.use_nodes = True
nodes = material.node_tree.nodes; nodes.clear()
emission = nodes.new('ShaderNodeEmission'); emission.inputs[0].default_value = (0.5, 0.5, 0.5, 1)
output = nodes.new('ShaderNodeOutputMaterial')
material.node_tree.links.new(emission.outputs[0], output.inputs[0])
mesh.materials.append(material)

data = bpy.data.grease_pencils.new('GP')
gp = bpy.data.objects.new('GP', data); scene.collection.objects.link(gp)
gp_material = bpy.data.materials.new('Fill')
bpy.data.materials.create_gpencil_data(gp_material)
gp_material.grease_pencil.show_fill = True
gp_material.grease_pencil.fill_color = (0.8, 0.4, 0.2, 1)
gp_material.grease_pencil.color = (0.8, 0.4, 0.2, 1)
data.materials.append(gp_material)
layer = data.layers.new('Ink')
frame = layer.frames.new(1)
drawing = frame.drawing
drawing.add_strokes([4])
stroke = drawing.strokes[0]
for point, co in zip(stroke.points, ((-1, 0, -1), (1, 0, -1), (1, 0, 1), (-1, 0, 1))):
    point.position = co; point.radius = 0.01; point.opacity = 1.0
stroke.cyclic = True; stroke.material_index = 0
if hasattr(stroke, 'fill_opacity'):
    stroke.fill_opacity = 1.0
drawing.tag_positions_changed()
scene.frame_set(1)

results = {}
for mode in ('REGULAR', 'MULTIPLY', 'ADD', 'HARDLIGHT', 'SUBTRACT', 'DIVIDE'):
    layer.blend_mode = mode
    scene.render.filepath = str(out / f'{mode}.png')
    bpy.ops.render.render(write_still=True)
    image = bpy.data.images.load(scene.render.filepath, check_existing=False)
    pixels = np.empty(32 * 32 * 4, np.float32); image.pixels.foreach_get(pixels)
    results[mode] = [round(float(value) * 255) for value in pixels.reshape(32, 32, 4)[16, 16, :3]]
    bpy.data.images.remove(image)
(out / 'result.json').write_text(json.dumps(results, indent=1))
print('GP_LAYER_BLEND_SCOPE', json.dumps(results))
