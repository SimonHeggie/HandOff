"""Generated BLEND output settings, verified on the files Blender writes (brief sections 9 and 10).

Usage: blender -b --factory-startup --python native_output_files.py -- OUTPUT_DIR
For each configuration (Scene Contents, Scene Strips, Hybrid, VSE Baked) the real publication worker
authors a synthetic two-layer document at 24000/1001 fps. The saved BLEND is reopened, frame 1 of the
active scene is rendered with its saved settings, and the written file is inspected: five-digit name,
single-part OpenEXR, RGBA half float, ZIP, no stamp metadata. Every other generated scene must have the
same format and its own folder. No generated scene may be called Artwork.
Prints NATIVE_OUTPUT_FILES_PASS.
"""
import json
import struct
import sys
from fractions import Fraction
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PACKAGE_ROOT.parent))

import bpy
import numpy as np

from handoff.animation.blender_publish_worker import author
from handoff.animation.model import (AnimationDocument, AnimationTrack, ArtworkResource, Exposure,
                                     FrameRange, LogicalLayer)
from handoff.animation.native_output import valid_render_output, describe_render_output

out = Path(sys.argv[sys.argv.index('--') + 1]).resolve(); out.mkdir(parents=True, exist_ok=True)
W, H = 64, 48


def save_png(path, colour, box):
    pixels = np.zeros((H, W, 4), np.float32)
    x0, y0, x1, y1 = box
    pixels[y0:y1, x0:x1] = colour
    image = bpy.data.images.new(path.stem, W, H, alpha=True)
    image.pixels.foreach_set(np.flipud(pixels).ravel())
    image.filepath_raw = str(path); image.file_format = 'PNG'; image.save()
    bpy.data.images.remove(image)


def exr_header(path):
    data = Path(path).read_bytes()
    if data[:4] != b'\x76\x2f\x31\x01':
        raise ValueError('not OpenEXR')
    version = struct.unpack('<I', data[4:8])[0]
    position, header = 8, {}
    while data[position] != 0:
        end = data.index(b'\0', position); name = data[position:end].decode(); position = end + 1
        end = data.index(b'\0', position); kind = data[position:end].decode(); position = end + 1
        size = struct.unpack('<i', data[position:position + 4])[0]; position += 4
        header[name] = (kind, data[position:position + size]); position += size
    channels, raw = [], header['channels'][1]
    index = 0
    while raw[index] != 0:
        end = raw.index(b'\0', index); name = raw[index:end].decode(); index = end + 1
        pixel_type = struct.unpack('<i', raw[index:index + 4])[0]; index += 16
        channels.append((name, {0: 'uint', 1: 'half', 2: 'float'}[pixel_type]))
    return dict(multipart=bool(version & 0x1000), channels=channels,
                compression={0: 'NONE', 1: 'RLE', 2: 'ZIPS', 3: 'ZIP', 4: 'PIZ'}.get(header['compression'][1][0]),
                attributes=sorted(header))


art = out / 'art'; art.mkdir(exist_ok=True)
save_png(art / 'back.png', (0.2, 0.4, 0.8, 1), (0, 0, W, H))
save_png(art / 'mark.png', (0.9, 0.7, 0.1, 1), (10, 10, 30, 30))
resources = tuple(ArtworkResource(f'r-{name}', str(art / f'{name}.png'), 'raster', W, H, precision='uint8',
                                  colour={'interpretation': 'display-referred-png', 'alpha_association': 'straight'})
                  for name in ('back', 'mark'))
layers = (LogicalLayer('l-mark', 'Mark', 0, blend_mode='multiply'), LogicalLayer('l-back', 'Back', 1))
tracks = (AnimationTrack('t-mark', 'l-mark', 'Mark', 0, (Exposure(1, 4, 'r-mark'),)),
          AnimationTrack('t-back', 'l-back', 'Back', 1, (Exposure(1, 4, 'r-back'),)))
span = FrameRange(1, 4)
document = AnimationDocument('outputs', W, H, Fraction(24000, 1001), span, span, layers=layers, tracks=tracks,
                             resources=resources, blender_fps=24, blender_fps_base=Fraction(1001, 1000),
                             provenance={'document_name': 'Hatshepsut', 'render_output': '//render/Hatshepsut_#####'})
model = out / 'model.json'; model.write_text(document.to_json())

failures, report = [], {}
for configuration in ('SCENE_CONTENTS', 'VSE_SCENE_STRIPS', 'VSE_HYBRID', 'VSE_BAKED'):
    folder = out / configuration.lower()
    blend = folder / 'Character.blend'
    author(str(model), str(blend), configuration)
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    scene = bpy.context.window.scene if bpy.context.window else bpy.context.scene
    names = [s.name for s in bpy.data.scenes]
    row = dict(scenes=names, active=scene.name, outputs={s.name: describe_render_output(s) for s in bpy.data.scenes})
    expected_scenes = {'SCENE_CONTENTS': ['Hatshepsut'], 'VSE_SCENE_STRIPS': ['Comp', 'Document']}.get(configuration, ['Comp'])
    if sorted(names) != expected_scenes:
        failures.append(f'{configuration}: scenes {names}, expected {expected_scenes}')
    if any(name == 'Artwork' or name.startswith('Artwork.') for name in names):
        failures.append(f'{configuration}: generated scene still called Artwork: {names}')
    for other in bpy.data.scenes:
        if not valid_render_output(other):
            failures.append(f'{configuration}: {other.name} output {describe_render_output(other)}')
    prefixes = [s.render.filepath for s in bpy.data.scenes]
    if len(set(prefixes)) != len(prefixes):
        failures.append(f'{configuration}: scenes share a render folder {prefixes}')
    if (scene.render.fps, round(scene.render.fps_base, 6)) != (24, 1.001):
        failures.append(f'{configuration}: fps {scene.render.fps}/{scene.render.fps_base}')
    # Artists render frames with Render Animation, which substitutes the ##### frame number.
    row['frame_path'] = bpy.path.relpath(scene.render.frame_path(frame=scene.frame_start), start=str(folder))
    scene.frame_end = scene.frame_start
    bpy.ops.render.render(animation=True)
    written = sorted(p.relative_to(folder).as_posix() for p in folder.rglob('*.exr'))
    row['written'] = written
    # The Document scene owns the document's frames; a VSE master beside it is named by
    # its scene (artist direction 2026-12-10).
    if 'Document' in names and bpy.data.scenes['Document'].render.filepath != '//render/Hatshepsut_#####':
        failures.append(f'{configuration}: Document scene output {bpy.data.scenes["Document"].render.filepath}')
    stem = 'Hatshepsut_Comp' if 'Document' in names and scene.name != 'Document' else 'Hatshepsut'
    expected = f'render/{stem}_{scene.frame_start:05d}.exr'
    if written != [expected]:
        failures.append(f'{configuration}: wrote {written}, expected {expected}')
    else:
        header = exr_header(folder / expected)
        row['exr'] = header
        if (header['multipart'] or sorted(name for name, _ in header['channels']) != ['A', 'B', 'G', 'R']
                or {kind for _, kind in header['channels']} != {'half'} or header['compression'] != 'ZIP'):
            failures.append(f'{configuration}: EXR {header}')
        if any('stamp' in attribute.lower() or attribute in ('Date', 'Time', 'RenderTime', 'Note')
               for attribute in header['attributes']):
            failures.append(f'{configuration}: stamp metadata {header["attributes"]}')
    report[configuration] = row

(out / 'report.json').write_text(json.dumps(dict(report=report, failures=failures), indent=2, default=str))
for configuration, row in report.items():
    print(configuration, row['scenes'], row.get('written'), row.get('exr', {}).get('compression'))
if failures:
    print('NATIVE_OUTPUT_FILES_FAIL', *failures, sep='\n'); sys.exit(1)
print('NATIVE_OUTPUT_FILES_PASS')
