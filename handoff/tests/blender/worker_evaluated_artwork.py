"""Compare actual deferred-worker SVG geometry with live evaluated GP output."""
import json
import os
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import bpy

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from handoff.formats.svg.hybrid import export_hybrid_svg, queue_hybrid_svg
from handoff.images.pillow import ensure_pillow
from handoff.tests.fixtures.oca_scene import fixture


def geometry(path):
    # Compare projected paths and enclosing transforms, including SVG placement.
    rows = []

    def visit(node, transforms):
        if node.get('transform'):
            transforms += (node.get('transform'),)
        shape = node.get('d') or node.get('points')
        if shape:
            rows.append((shape, transforms))
        for child in node:
            visit(child, transforms)
    visit(ET.parse(path).getroot(), ())
    assert rows, path
    return rows


def main():
    ensure_pillow()
    from PIL import Image
    scene, _, _ = fixture(bpy)
    view = scene.view_layers['First']
    bpy.context.window.view_layer = view
    layer = bpy.data.objects['First'].data.layers[0]
    drawing = layer.frames.new(2).drawing
    drawing.add_strokes([4])
    for point, xy in zip(drawing.strokes[0].points, ((0, 0), (.3, .5), (.6, .2), (.3, -.4))):
        point.position = (*xy, 0)
        point.radius = .03
        point.opacity = 1

    root = Path(os.environ['HANDOFF_TEST_OUTPUT'])
    jobs = []
    expected = []
    for frame in (0, 1, 2):
        scene.frame_set(frame)
        target = root / str(frame)
        target.mkdir(parents=True)
        live = target / 'live.svg'
        queued = target / 'queued.svg'
        assert export_hybrid_svg(scene, view, live)[0]
        expected.append(geometry(live))
        assert queue_hybrid_svg(scene, view, queued)[0]
        Image.new('RGBA', (64, 64)).save(target / 'ink0000.png')
        jobs.append(dict(format='SVG', depth=8, cache_kind='PNG8', extension='.png',
                         dir=str(target), dest=str(target / 'published.svg'), overwrite=True,
                         manifest=[dict(name='First', slug='ink', vector_svg=str(queued))]))
    assert expected[0] != expected[1], 'Inherited drawing with keyed translation did not move'
    assert expected[1] != expected[2], 'New drawing did not change geometry'
    manifest = root / 'jobs.json'
    manifest.write_text(json.dumps({'jobs': jobs}))
    subprocess.run([bpy.app.binary_path, '-b', '--factory-startup', '-noaudio',
                    '--disable-depsgraph-on-file-load', '--python', str(ROOT / 'handoff/worker.py'),
                    '--', str(manifest)], check=True, timeout=35)
    report = json.loads((root / 'result.json').read_text())
    assert (report['succeeded'], report['failed']) == (3, 0), report
    for frame, job in enumerate(jobs):
        assert geometry(Path(job['dir']) / 'queued.svg') == expected[frame], frame
        assert geometry(job['dest']) == expected[frame], frame
    print('PASS: deferred worker published all three live-evaluated SVG geometries', flush=True)


if __name__ == '__main__':
    main()
