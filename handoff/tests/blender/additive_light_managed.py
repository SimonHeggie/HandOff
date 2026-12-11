"""Add-mode light with a HandOff-managed File Output (review 2026-12-11).

Usage: blender -b --factory-startup --python additive_light_managed.py -- OUTPUT_DIR
The artist's File Output writes PNG itself (Override Format, job directory). Its PNG would store
added light with zero alpha, so an Add-mode socket must get a private over-black companion while
the Normal socket still shares the managed PNG. Same synthetic scene as additive_light.py.
Prints ADDITIVE_LIGHT_MANAGED_PASS.
"""
import json
import os
import runpy
import sys
import traceback
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
base = runpy.run_path(str(HERE / 'additive_light.py'), run_name='additive_light_base')


def run():
    import bpy
    import numpy as np
    import handoff as addon
    out = Path(sys.argv[sys.argv.index('--') + 1]).resolve(); out.mkdir(parents=True, exist_ok=True)
    os.environ['HANDOFF_JOB_ROOT'] = str(out / 'jobs')
    scene, tree, node, views = base['build'](bpy)
    base['reference_over_black'](bpy, scene, tree, views, out / 'reference')
    addon.register()
    node.directory = str(out / 'native'); scene.render.filepath = str(out / 'render_')
    node.format.media_type = 'IMAGE'; node.format.file_format = 'PNG'
    node.format.color_mode = 'RGBA'; node.format.color_depth = '8'
    node.handoff_format_override = True; node.handoff_job_directory = True
    item = node.blend_artwork_exports.add(); item.format = 'PSD'; item.depth = '8'
    item.path = str(out / 'exports'); item.relative_path = False
    item.use_custom_name = True; item.custom_name = 'Light'; item.bake_svg_png = True
    names_before = {n.name for n in tree.nodes}
    with patch.object(bpy.app.timers, 'register', side_effect=lambda fn, **kw: None):
        bpy.ops.render.render(write_still=False)
    assert {n.name for n in tree.nodes} == names_before, sorted({n.name for n in tree.nodes} - names_before)
    assert node.handoff_format_override, 'managed File Output not restored'
    base['wait'](addon, out, 'capture')
    job = next((out / 'jobs').glob('layered_render_*'))
    psd_job = json.loads((job / 'jobs.json').read_text())['jobs'][0]
    entries = {e['name']: e for e in psd_job['manifest']}
    folder = Path(psd_job['dir'])
    assert not folder.name.startswith('native-'), f'Add-mode socket shared the managed PNG: {folder}'
    assert entries['Glow.overlay']['additive_capture'] == 'over_black'
    assert entries['Spec.add']['additive_capture'] == 'over_black'
    report = {'capture_folder': folder.name}
    for name, short in (('Glow.overlay', 'Glow'), ('Spec.add', 'Spec')):
        pixels = base['rgba'](sorted(folder.glob(entries[name]['slug'] + '*.png'))[-1])
        reference = base['rgba'](next((out / 'reference').glob(f'ref_{short}*.png')))
        error = np.abs(base['light'](pixels) - reference[..., :3]).max()
        assert pixels[..., 3].max() > 0 and error <= 2.0, f'{short}: light error {error}'
        report[short] = dict(max_alpha=int(pixels[..., 3].max()), light_error=float(error))
    result = json.loads((job / 'result.json').read_text())
    assert (result['succeeded'], result['failed']) == (1, 0), result
    from psd_tools import PSDImage
    from psd_tools.constants import BlendMode
    layers = {layer.name: layer for layer in PSDImage.open(out / 'exports' / 'Light.psd')}
    for name, mode in (('Glow', BlendMode.OVERLAY), ('Spec', BlendMode.LINEAR_DODGE)):
        assert layers[name].blend_mode == mode, (name, layers[name].blend_mode)
        assert np.asarray(layers[name].composite().convert('RGBA'))[..., 3].max() > 0, name
    assert layers['Card'].blend_mode == BlendMode.NORMAL
    assert not list((out / 'exports').glob('*.assets')), 'assets folder written for embedded sources'
    (out / 'result.json').write_text(json.dumps(report, indent=2))
    addon.MONITORS.clear()
    print('ADDITIVE_LIGHT_MANAGED_PASS', json.dumps(report), flush=True)


if __name__ == '__main__':
    try:
        sys.path.insert(0, str(base['ROOT'] / 'vendor'))
        run()
    except BaseException:
        traceback.print_exc(); sys.stdout.flush(); sys.stderr.flush(); os._exit(1)
    sys.stdout.flush(); sys.stderr.flush(); os._exit(0)
