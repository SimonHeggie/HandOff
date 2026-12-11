"""Does a GP layer blend mode reach other GP objects, and the mesh scene, in Blender?

Usage: blender -b --factory-startup --python gp_cross_object_blend.py -- OUTPUT_DIR
Positive controls (review of 5f2d529): two overlapping fill squares A (0.2, 0.4, 0.6) behind
and B (0.3, 0.2, 0.1) in front, drawn (a) as two layers of one GP object and (b) as two GP objects,
with B's layer Regular, Add and Multiply; (c) B alone over an emissive mesh plane. Standard view,
EEVEE and Cycles. Reports the overlap pixel. Prints GP_CROSS_OBJECT_BLEND and a JSON result.
"""
import json
import sys
from pathlib import Path

import bpy
import numpy as np

out = Path(sys.argv[sys.argv.index('--') + 1]).resolve(); out.mkdir(parents=True, exist_ok=True)
A, B, GREY = (0.2, 0.4, 0.6, 1), (0.3, 0.2, 0.1, 1), (0.5, 0.5, 0.5, 1)


def material(name, colour):
    m = bpy.data.materials.new(name); bpy.data.materials.create_gpencil_data(m)
    m.grease_pencil.show_stroke = False; m.grease_pencil.show_fill = True
    m.grease_pencil.fill_color = colour
    return m


def square(data, layer_name, colour, x0, mode):
    data.materials.append(material(layer_name, colour))
    layer = data.layers.new(layer_name, set_active=True); layer.use_lights = False; layer.blend_mode = mode
    drawing = layer.frames.new(1).drawing; drawing.add_strokes([4]); drawing.set_types(type='POLY')
    stroke = drawing.strokes[0]; stroke.cyclic = True; stroke.fill_id = 1
    stroke.material_index = len(data.materials) - 1
    for point, co in zip(stroke.points, ((x0, -1, 0), (x0 + 2, -1, 0), (x0 + 2, 1, 0), (x0, 1, 0))):
        point.position = co; point.radius = 0.01; point.opacity = 1


def gp_object(scene, name, z):
    data = bpy.data.grease_pencils.new(name); obj = bpy.data.objects.new(name, data)
    scene.collection.objects.link(obj); obj.location.z = z; obj.use_grease_pencil_lights = False
    return data


def build(case, mode, engine):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = engine
    if engine == 'CYCLES':
        scene.cycles.device = 'CPU'; scene.cycles.samples = 4; scene.cycles.use_denoising = False
    else:
        scene.eevee.taa_render_samples = 1
    scene.render.film_transparent = True
    scene.render.resolution_x, scene.render.resolution_y = 40, 20
    scene.view_settings.view_transform = 'Standard'
    camera = bpy.data.objects.new('Camera', bpy.data.cameras.new('Camera'))
    scene.collection.objects.link(camera); scene.camera = camera
    camera.location = (0, 0, 10); camera.data.type = 'ORTHO'; camera.data.ortho_scale = 6
    if case == 'one_object':
        data = gp_object(scene, 'GP', 1)
        square(data, 'A', A, -1.5, 'REGULAR'); square(data, 'B', B, -0.5, mode)
    elif case == 'two_objects':
        square(gp_object(scene, 'GP_A', 1), 'A', A, -1.5, 'REGULAR')
        square(gp_object(scene, 'GP_B', 2), 'B', B, -0.5, mode)
    else:  # B over an emissive mesh
        mesh = bpy.data.meshes.new('Plane')
        mesh.from_pydata([(-3, -3, 0), (3, -3, 0), (3, 3, 0), (-3, 3, 0)], [], [(0, 1, 2, 3)])
        plane = bpy.data.objects.new('Plane', mesh); scene.collection.objects.link(plane)
        m = bpy.data.materials.new('Grey'); m.use_nodes = True; nodes = m.node_tree.nodes; nodes.clear()
        emission = nodes.new('ShaderNodeEmission'); emission.inputs[0].default_value = GREY
        m.node_tree.links.new(emission.outputs[0], nodes.new('ShaderNodeOutputMaterial').inputs[0])
        mesh.materials.append(m)
        square(gp_object(scene, 'GP_B', 2), 'B', B, -0.5, mode)
    scene.frame_set(1)
    return scene


results = {}
for engine in ('BLENDER_EEVEE', 'CYCLES'):
    for case in ('one_object', 'two_objects', 'mesh_backdrop'):
        for mode in ('REGULAR', 'ADD', 'MULTIPLY'):
            scene = build(case, mode, engine)
            path = out / f'{engine}-{case}-{mode}.png'
            scene.render.filepath = str(path)
            scene.render.image_settings.color_depth = '16'
            bpy.ops.render.render(write_still=True)
            image = bpy.data.images.load(str(path), check_existing=False)
            pixels = np.empty(40 * 20 * 4, np.float32); image.pixels.foreach_get(pixels)
            # Overlap of A (x -1.5..0.5) and B (x -0.5..1.5): world x = 0 is pixel column 20.
            results[f'{engine}/{case}/{mode}'] = [round(float(v), 3) for v in pixels.reshape(20, 40, 4)[10, 18]]
(out / 'result.json').write_text(json.dumps(results, indent=1))
print('GP_CROSS_OBJECT_BLEND', json.dumps(results))
# 2026-12-11, Blender 5.3: a GP layer blend composes with everything already drawn in the View
# Layer (other GP objects and meshes), exactly as if both drawings were layers of one object.
expected = {'two_objects/ADD': (0.5, 0.6, 0.7), 'two_objects/MULTIPLY': (0.06, 0.08, 0.06),
            'mesh_backdrop/ADD': (0.8, 0.7, 0.6), 'mesh_backdrop/MULTIPLY': (0.15, 0.1, 0.05)}
failures = [f'{engine}/{key}: {results[engine + "/" + key][:3]} != {value}'
            for engine in ('BLENDER_EEVEE', 'CYCLES') for key, value in expected.items()
            if max(abs(a - b) for a, b in zip(results[engine + '/' + key], value)) > 0.01]
failures += [f'{engine}/{mode}: one object and two objects differ'
             for engine in ('BLENDER_EEVEE', 'CYCLES') for mode in ('REGULAR', 'ADD', 'MULTIPLY')
             if results[f'{engine}/one_object/{mode}'] != results[f'{engine}/two_objects/{mode}']]
if failures:
    print('GP_CROSS_OBJECT_BLEND_FAIL', *failures, sep='\n'); sys.exit(1)
print('GP_CROSS_OBJECT_BLEND_PASS')
