"""Reproduce native OCA checks without changing production Blender preferences.

Usage: python3 tests/run_blender.py --blender /path/to/blender
Functional assertions and natural process shutdown are reported separately.
The runner returns nonzero if either fails; it never masks a shutdown failure.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import time
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--blender', required=True)
    parser.add_argument('--results', required=True, help='External directory for logs, render caches and outputs')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    output = Path(args.results).resolve()
    if output==root or root in output.parents:raise ValueError('Native test outputs must be outside the add-on package')
    output.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    for key, folder in (('BLENDER_USER_CONFIG', 'config'), ('BLENDER_USER_SCRIPTS', 'scripts'),
                        ('BLENDER_USER_EXTENSIONS', 'extensions'), ('LAYERED_EXPORT_CACHE', 'pillow')):
        env[key] = str(output / '.runtime' / folder)
    cases = [
        ('startup-control', ['--python-expr', "print('BASELINE_EXIT_CONTROL', flush=True)"], 'BASELINE_EXIT_CONTROL'),
        ('controls', ['--python', str(root/'tests/blender/oca_controls.py')], 'OCA_SEVEN_CONTROLS_NATIVE_PASS'),
        ('precision', ['--python', str(root/'tests/blender/oca_precision.py')], 'OCA_NATIVE_PRECISION_PASS'),
        ('sequence', ['--python', str(root/'tests/blender/oca_animation.py')], 'OCA_ANIMATION_NATIVE_PASS'),
        ('render-memory', ['--python', str(root/'tests/blender/render_memory_cycles.py')], 'RENDER_MEMORY_CYCLES_PASS'),
    ]
    # v0.7.72 artist-regression fixtures (each writes into its own output folder).
    for name, marker in (('gp_collection_hierarchy', 'GP_COLLECTION_HIERARCHY_PASS'),
                         ('raster_collection_hierarchy', 'RASTER_COLLECTION_HIERARCHY_PASS'),
                         ('scene_contents_blends', 'SCENE_CONTENTS_BLENDS_PASS'),
                         ('per_frame_trim', 'PER_FRAME_TRIM_PASS'),
                         ('mixed_full_canvas_trim', 'MIXED_FULL_CANVAS_TRIM_PASS'),
                         ('native_output_files', 'NATIVE_OUTPUT_FILES_PASS'),
                         ('gp_plane_depth', 'GP_PLANE_DEPTH_PASS'),
                         ('additive_light', 'ADDITIVE_LIGHT_PASS'),
                         ('additive_light_managed', 'ADDITIVE_LIGHT_MANAGED_PASS'),
                         ('gp_cross_object_blend', 'GP_CROSS_OBJECT_BLEND_PASS'),
                         ('rig_layers', 'RIG_LAYERS_PASS'),
                         ('rig_animation', 'RIG_ANIMATION_PASS'),
                         ('rig_passes', 'RIG_PASSES_PASS'),
                         ('rig_automesh', 'RIG_AUTOMESH_PASS'),
                         ('rig_ik_actions', 'RIG_IK_ACTIONS_PASS'),
                         ('psd_text_layout', 'PSD_TEXT_LAYOUT_PASS'),
                         ('disabled_layers', 'DISABLED_NATIVE_PASS'),
                         ('svg_text', 'PASS: GP naming'),
                         ('font_groups', 'PASS: two font outputs')):
        cases.append((name, ['--python', str(root/'tests/blender'/(name+'.py')), '--', str(output/name)], marker))
    results = []
    for name, command, marker in cases:
        log = output / (name+'.log')
        env['LAYERED_EXPORT_JOB_ROOT'] = str(output/(name+'-jobs'))
        env['HANDOFF_JOB_ROOT'] = str(output/(name+'-jobs'))
        env['HANDOFF_TEST_OUTPUT'] = str(output/name)
        env['LAYERED_TEST_OUTPUT'] = str(output/name)
        arguments = [str(Path(args.blender).resolve()), '--factory-startup', '--disable-autoexec',
                     '-b', '-noaudio', '--python-exit-code', '1', *command]
        started = time.monotonic(); finished_at = None; timed_out = False
        with log.open('w') as stream:
            process = subprocess.Popen(arguments, cwd=root, env=env, stdout=stream,
                                       stderr=subprocess.STDOUT, start_new_session=True)
            while process.poll() is None:
                now = time.monotonic()
                if marker in log.read_text(errors='replace') and finished_at is None:
                    finished_at = now
                if now-started > float(os.environ.get('HANDOFF_TEST_CASE_SECONDS', 60)) or (finished_at is not None and now-finished_at > 5):
                    timed_out = True
                    os.killpg(process.pid, signal.SIGTERM)
                    try: process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL); process.wait()
                    break
                time.sleep(.2)
        entry = dict(case=name, functional_assertions_passed=marker in log.read_text(errors='replace'),
                     clean_shutdown=process.returncode == 0 and not timed_out,
                     returncode=process.returncode, timed_out=timed_out, log=str(log), command=arguments)
        results.append(entry)
        print(json.dumps(entry), flush=True)
        (output/'process-results.json').write_text(json.dumps(results, indent=2))
    return int(any(not r['functional_assertions_passed'] or not r['clean_shutdown'] for r in results))


if __name__ == '__main__':
    raise SystemExit(main())
