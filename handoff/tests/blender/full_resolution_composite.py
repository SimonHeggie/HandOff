"""Full-resolution receiving composite against the original Blender render.

Arguments after "--": PUBLISHED_BLEND REFERENCE_DIR OUTPUT_JSON [FRAMES] [JOBS_JSON]
REFERENCE_DIR holds the capture's Combined pass as layer_L0000_<frame:04d>.exr.
With JOBS_JSON, the captured layers are also composited (manifest order, bottom
up; .add and .multiply suffixes applied, other modes as normal over) as a second
reference. The Combined pass is a separate render, so the difference between it
and its own layers is reported as well: that part is capture-side, not publication.
Opens the published project as an artist would (factory settings, no HandOff),
renders each frame with its saved settings into a temporary folder and compares
the scene-linear RGBA with the reference: max and mean absolute error, the
99.9th percentile, and the fraction of pixels whose 8-bit sRGB display code
differs by more than 1 and by more than 4. Rendered images are deleted after
measurement; only statistics are kept.
"""
import json
import sys
import tempfile
import time
import traceback
from pathlib import Path


def pixels(bpy, np, path):
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        image.colorspace_settings.name = 'Non-Color'  # raw scene-linear values
        width, height = image.size
        buffer = np.empty(width * height * 4, dtype=np.float32)
        image.pixels.foreach_get(buffer)
        return buffer.reshape(height, width, 4)
    finally:
        bpy.data.images.remove(image)


def display(np, linear):
    rgb = np.clip(linear[..., :3], 0, 1)
    srgb = np.where(rgb <= 0.0031308, rgb * 12.92, 1.055 * np.power(rgb, 1 / 2.4) - 0.055)
    return np.round(np.concatenate([srgb, np.clip(linear[..., 3:], 0, 1)], -1) * 255)


def layer_stack(bpy, np, reference, manifest, frame):
    entries = [e for e in manifest if e['name'] != 'Combined' and not e.get('oca_background')]
    out = None
    for entry in reversed(entries):
        layer = pixels(bpy, np, reference / f"{entry['slug']}{frame:04d}.exr")
        if out is None:
            out = np.zeros_like(layer)
        alpha = layer[..., 3:4]
        mode = entry['name'].rsplit('.', 1)[-1] if '.' in entry['name'] else 'normal'
        if mode == 'add':
            out[..., :3] += layer[..., :3]
        elif mode == 'multiply':
            colour = np.where(alpha > 0, layer[..., :3] / np.maximum(alpha, 1e-6), 1)
            out[..., :3] *= 1 - alpha + alpha * colour
        else:
            out[..., :3] = layer[..., :3] + out[..., :3] * (1 - alpha)
            out[..., 3:] = alpha + out[..., 3:] * (1 - alpha)
        del layer
    return out


def statistics(np, rendered, expected):
    difference = np.abs(rendered - expected)
    codes = np.abs(display(np, rendered) - display(np, expected)).max(-1)
    return dict(max_abs=float(difference.max()), mean_abs=float(difference.mean()),
                p999_abs=float(np.quantile(difference.max(-1), 0.999)),
                alpha_max_abs=float(difference[..., 3].max()),
                display_max_code=int(codes.max()),
                display_over_1_fraction=float((codes > 1).mean()),
                display_over_4_fraction=float((codes > 4).mean()))


def run():
    import bpy
    import numpy as np
    args = sys.argv[sys.argv.index('--') + 1:]
    blend, reference, output = Path(args[0]), Path(args[1]), Path(args[2])
    frames = [int(f) for f in args[3].split(',')] if len(args) > 3 else [0, 1, 2]
    manifest = None
    if len(args) > 4:
        import json as _json
        manifest = _json.loads(Path(args[4]).read_text())['jobs'][0]['oca_frames'][0]['manifest']
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    scene = bpy.context.scene
    settings = dict(engine=scene.render.engine, resolution=[scene.render.resolution_x, scene.render.resolution_y,
                    scene.render.resolution_percentage], file_format=scene.render.image_settings.file_format,
                    use_sequencer=scene.render.use_sequencer,
                    sequencer=bool(scene.sequence_editor and len(scene.sequence_editor.strips_all)))
    rows = []
    with tempfile.TemporaryDirectory(prefix='handoff-composite-') as temporary:
        for frame in frames:
            scene.frame_set(frame)
            target = Path(temporary) / f'frame_{frame:04d}.exr'
            scene.render.filepath = str(target)
            scene.render.use_file_extension = False
            started = time.perf_counter()
            bpy.ops.render.render(write_still=True)
            seconds = time.perf_counter() - started
            rendered = pixels(bpy, np, target)
            expected = pixels(bpy, np, reference / f'layer_L0000_{frame:04d}.exr')
            if rendered.shape != expected.shape:
                rows.append(dict(frame=frame, error=f'shape {rendered.shape} != {expected.shape}'))
                continue
            row = dict(frame=frame, render_seconds=round(seconds, 2), shape=list(rendered.shape),
                       against_combined=statistics(np, rendered, expected))
            if manifest is not None:
                stack = layer_stack(bpy, np, reference, manifest, frame)
                row['against_layer_stack'] = statistics(np, rendered, stack)
                row['combined_against_layer_stack'] = statistics(np, expected, stack)
                del stack
            rows.append(row)
            target.unlink()
            del rendered, expected
    output.write_text(json.dumps(dict(blend=str(blend), settings=settings, frames=rows), indent=2))
    print('FULL_RESOLUTION_COMPOSITE_DONE', flush=True)


if __name__ == '__main__':
    try:
        run()
    except BaseException:
        traceback.print_exc(); raise
