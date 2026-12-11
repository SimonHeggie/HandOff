"""Developer fixture: SVG extraction over the artist's GP compatibility atlas (GPTestScene).

Usage: blender -b COPY_OF_Remake_v39.blend --python gp_test_scene.py -- OUTPUT_DIR [PACKAGE_PARENT]
Always run on a private copy of the production file; nothing is saved back.
Frames the atlas with an orthographic camera, extracts hybrid SVG (vector objects, whole-object
raster fallback disabled so unsupported cases are reported, not rendered), then writes the
delivered variants (Inkscape, Illustrator, Web; layer groups kept or not) when the finishing pass
exists. Writes summary.json: per-object classification and SVG structure counts, for comparing
two builds. Prints GP_TEST_SCENE_DONE.
"""
import json
import sys
from pathlib import Path

args = sys.argv[sys.argv.index('--') + 1:]
out = Path(args[0]).resolve(); out.mkdir(parents=True, exist_ok=True)
if len(args) > 1 and not args[1].startswith('--'):
    sys.path.insert(0, args[1])
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import bpy
from mathutils import Vector

scene = bpy.data.scenes['GPTestScene']
view_layer = scene.view_layers[0]
view_layer.update()
graph = view_layer.depsgraph
points = []
for obj in scene.objects:
    if obj.type in ('GREASEPENCIL', 'FONT', 'CURVE') and not obj.hide_render:
        evaluated = obj.evaluated_get(graph)
        points += [evaluated.matrix_world @ Vector(c) for c in evaluated.bound_box]
low = Vector([min(p[i] for p in points) for i in range(3)])
high = Vector([max(p[i] for p in points) for i in range(3)])
size = high - low
camera = bpy.data.objects.new('FixtureCamera', bpy.data.cameras.new('FixtureCamera'))
scene.collection.objects.link(camera)
camera.data.type = 'ORTHO'
camera.data.clip_end = 1000
from math import pi
camera.location = ((low.x + high.x) / 2, low.y - 50, (low.z + high.z) / 2)
camera.rotation_euler = (pi / 2, 0, 0)
scene.camera = camera
scene.render.film_transparent = True
aspect = max(size.x, 1e-3) / max(size.z, 1e-3)
scene.render.resolution_x = 1600
scene.render.resolution_y = max(16, round(1600 / aspect))
camera.data.ortho_scale = max(size.x, size.z) * 1.05
view_layer.update()

from handoff.formats.svg import hybrid
from handoff.formats.svg.export import encode_svg  # noqa: F401  (import check)
source = out / 'GPTestScene.svg'
result = hybrid.export_hybrid_svg(scene, view_layer, source, allow_raster=False)
summary = {'export_result': [str(x) for x in result] if isinstance(result, tuple) else str(result),
           'objects': {}}
model_path = source.with_suffix('.vectors.json')
if model_path.is_file():
    model = json.loads(model_path.read_text())
    for obj in model.get('objects', []):
        summary['objects'][obj['name']] = dict(
            kind=obj.get('svg_kind', 'GP'),
            layers=[(layer.get('name'), layer.get('blend_mode', 'REGULAR'), len(layer.get('strokes', [])))
                    for layer in obj.get('layers', [])])
from xml.etree import ElementTree as ET
SVG = '{http://www.w3.org/2000/svg}'
INK = '{http://www.inkscape.org/namespaces/inkscape}'


def structure(path):
    root = ET.parse(path).getroot()
    groups = list(root.iter(SVG + 'g'))
    return dict(groups=len(groups), paths=len(list(root.iter(SVG + 'path'))),
                uses=len(list(root.iter(SVG + 'use'))),
                converted_layer_labels=sum(1 for e in root.iter() if e.get(INK + 'label') == 'Converted Layer'),
                layer_wrappers=sum(1 for g in groups if g.get('data-handoff-layer') is not None and
                                   g.get('data-handoff-object') is None),
                blends=sorted({part.split(':', 1)[1] for e in root.iter()
                               for part in (e.get('style') or '').split(';') if part.startswith('mix-blend-mode')}),
                isolated=sum(1 for e in root.iter() if 'isolation:isolate' in (e.get('style') or '')))


if source.is_file():
    summary['source'] = structure(source)
    try:
        from handoff.formats.svg.finish import finish
    except ImportError:
        finish = None
    if finish is not None:
        for target in ('INKSCAPE', 'ILLUSTRATOR', 'WEB'):
            for keep in (False, True):
                root = ET.parse(source).getroot()
                finish(root, target=target, keep_layer_groups=keep)
                path = out / f'GPTestScene-{target.lower()}{"-kept" if keep else ""}.svg'
                ET.ElementTree(root).write(path, encoding='utf-8', xml_declaration=True)
                summary[path.stem] = structure(path)
if '--render' in args:
    # Blender's own render of the same framing, the reference for SVG renderers.
    scene.render.engine = 'BLENDER_EEVEE'
    scene.render.image_settings.file_format = 'PNG'
    scene.render.image_settings.color_mode = 'RGBA'
    scene.render.filepath = str(out / 'GPTestScene-blender.png')
    bpy.ops.render.render(write_still=True, scene=scene.name)
(out / 'summary.json').write_text(json.dumps(summary, indent=1))
print('GP_TEST_SCENE_DONE', json.dumps({k: v for k, v in summary.items() if k != 'objects'}))
