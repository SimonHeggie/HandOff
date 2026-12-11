"""Build, reopen and pixel-check isolated Blender-native animation documents.

Run with Blender 5.3's bundled Python. All Blender work runs in supervised
background child processes; outputs are written to HANDOFF_ANIMATION_TEST_DIR
or a fresh temporary directory.
"""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
import hashlib
import json
import os
import signal
import runpy
import subprocess
import sys
import tempfile
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT.parent))
runpy.run_path(str(ROOT / "worker.py"), run_name="handoff_animation_authoring_bootstrap")
from handoff.animation.model import (AnimationDocument, AnimationTrack,
    ArtworkResource, Exposure, FrameRange, Group, LogicalLayer)

from handoff.images.pillow import ensure_pillow
ensure_pillow()
from PIL import Image

BLENDER = Path(os.environ.get("BLENDER_BIN", "/home/simon/.Applications/Blender/beta/blender/blender"))
WORKER = Path(__file__).with_name("animation_authoring_worker.py")
requested = os.environ.get("HANDOFF_ANIMATION_TEST_DIR")
if requested:
    OUT = Path(requested).expanduser().resolve()
    OUT.mkdir(parents=True, exist_ok=False)
else:
    OUT = Path(tempfile.mkdtemp(prefix="handoff-animation-authoring-"))
ASSETS = OUT / "assets"
ASSETS.mkdir()
WIDTH, HEIGHT = 16, 12


def image(name, array):
    path = ASSETS / name
    Image.fromarray(array.astype(np.uint8), "RGBA").save(path)
    return path


body = np.zeros((HEIGHT, WIDTH, 4), np.uint8)
body[1:11, 2:14] = (48, 96, 144, 255)
eyes = np.zeros((2, 4, 4), np.uint8)
eyes[:, 0] = (255, 255, 255, 255)
eyes[:, 1] = (0, 0, 0, 255)
eyes[:, 2] = (0, 0, 0, 255)
eyes[:, 3] = (255, 255, 255, 255)
blink = np.zeros((1, 4, 4), np.uint8)
blink[0, :] = (255, 255, 255, 255)
smile = np.zeros((2, 3, 4), np.uint8)
smile[:, :] = (220, 32, 24, 255)
frown = np.zeros((2, 3, 4), np.uint8)
frown[:, :] = (24, 180, 48, 255)
multiply = np.zeros((2, 2, 4), np.uint8)
multiply[:, :] = (0, 0, 0, 255)
for name, pixels in (("body.png", body), ("eyes.png", eyes), ("blink.png", blink),
                     ("smile.png", smile), ("frown.png", frown), ("multiply.png", multiply)):
    image(name, pixels)
(ASSETS / "logo.svg").write_text(
    '<svg xmlns="http://www.w3.org/2000/svg" width="4" height="3" viewBox="0 0 4 3">'
    '<path fill="#ffcc00" d="M0 0h4v3H0z"/></svg>')

resources = (
    ArtworkResource("body", "assets/body.png", "raster", WIDTH, HEIGHT, "uint8", {"colorspace": "sRGB"}),
    ArtworkResource("eyes-open", "assets/eyes.png", "raster", 4, 2, "uint8", {"colorspace": "sRGB"}, exact_identity="eyes-open-v1"),
    ArtworkResource("eyes-blink", "assets/blink.png", "raster", 4, 1, "uint8", {"colorspace": "sRGB"}, exact_identity="eyes-blink-v1"),
    ArtworkResource("mouth-smile", "assets/smile.png", "raster", 3, 2, "uint8", {"colorspace": "sRGB"}, exact_identity="mouth-smile-v1"),
    ArtworkResource("mouth-frown", "assets/frown.png", "raster", 3, 2, "uint8", {"colorspace": "sRGB"}, exact_identity="mouth-frown-v1"),
    ArtworkResource("multiply-patch", "assets/multiply.png", "raster", 2, 2, "uint8", {"colorspace": "sRGB"}),
    ArtworkResource("logo-vector", "assets/logo.svg", "vector", 4, 3, "svg"),
)
layers = (
    LogicalLayer("mouth", "Mouth", 0, "face-inner", "normal"),
    LogicalLayer("multiply", "Ink Shadow", 1, "face", "multiply"),
    LogicalLayer("eyes", "Eyes", 2, "face", "normal"),
    LogicalLayer("body", "Body", 3, "character", "normal"),
)
tracks = (
    AnimationTrack("mouth-track", "mouth", "Mouth", 0, (
        Exposure(-2, 0, "mouth-smile", source_start=-2, position=(6, 8)),
        Exposure(0, 2, None, source_start=0),
        Exposure(2, 3, "mouth-frown", source_start=2, position=(6, 8)),
        Exposure(3, 6, "mouth-smile", source_start=3, position=(6, 8)),
    )),
    AnimationTrack("multiply-track", "multiply", "Ink Shadow", 0,
        (Exposure(-2, 6, "multiply-patch", position=(4, 3)),)),
    AnimationTrack("eyes-track", "eyes", "Eyes", 0, (
        Exposure(-2, 0, "eyes-open", source_start=-2, position=(5, 3), opacity=.8),
        Exposure(0, 1, "eyes-blink", source_start=0, position=(5, 3), opacity=.4),
        Exposure(1, 3, "eyes-open", source_start=1, position=(5, 3), opacity=.8),
        Exposure(3, 5, "eyes-open", source_start=3, position=(6, 3), opacity=.8),
        Exposure(5, 6, None, source_start=5),
    )),
    AnimationTrack("body-track", "body", "Body", 0,
        (Exposure(-2, 6, "body", source_start=-2),)),
)
document = AnimationDocument("stage-b-character-fixture", WIDTH, HEIGHT,
    Fraction(24000, 1001), FrameRange(-2, 6), FrameRange(-2, 6),
    groups=(Group("character", "Character", 0), Group("face", "Face", 0, "character"),
            Group("face-inner", "Face", -1, "face")),
    layers=layers, tracks=tracks, resources=resources, blender_fps=24,
    blender_fps_base=Fraction(1001, 1000), frame_step=1,
    provenance={"fixture": "procedural", "expected_images": "independent straight-alpha NumPy compositor"})
MODEL = OUT / "animation.json"
MODEL.write_text(document.to_json())
vse_layers = tuple(layer for layer in layers if layer.blend_mode == "normal")
vse_layer_ids = {layer.id for layer in vse_layers}
vse_tracks = tuple(track for track in tracks if track.layer_id in vse_layer_ids)
vse_resource_ids = {e.resource_id for track in vse_tracks for e in track.exposures if e.resource_id}
vse_resources = tuple(resource for resource in resources
                      if resource.id in vse_resource_ids or resource.kind == "vector")
vse_document = AnimationDocument(document.id + "-vse-verified", WIDTH, HEIGHT,
    document.fps, document.source_range, document.playback_range,
    groups=document.groups, layers=vse_layers, tracks=vse_tracks,
    resources=vse_resources, blender_fps=document.blender_fps,
    blender_fps_base=document.blender_fps_base, frame_step=document.frame_step,
    provenance={**document.provenance, "subset": "verified normal-alpha VSE branch"})
VSE_MODEL = OUT / "animation-vse.json"
VSE_MODEL.write_text(vse_document.to_json())


def composite_reference(doc, frame, include_multiply=True):
    result = np.zeros((doc.height, doc.width, 4), np.float32)
    resource_map = {r.id: r for r in doc.resources}
    layer_map = {l.id: l for l in doc.layers}
    for track in sorted(doc.tracks, key=lambda t: layer_map[t.layer_id].order, reverse=True):
        layer = layer_map[track.layer_id]
        if layer.blend_mode == "multiply" and not include_multiply:
            continue
        active = next((e for e in track.exposures if e.start <= frame < e.end), None)
        if not active or not active.resource_id or not active.visible or not layer.visible:
            continue
        resource = resource_map[active.resource_id]
        pixels = np.asarray(Image.open(OUT / resource.uri).convert("RGBA"), np.float32) / 255.0
        top, left = int(active.position[1]), int(active.position[0])
        y0, x0 = max(0, top), max(0, left)
        y1, x1 = min(doc.height, top + pixels.shape[0]), min(doc.width, left + pixels.shape[1])
        if x1 <= x0 or y1 <= y0:
            continue
        front = pixels[y0-top:y1-top, x0-left:x1-left].copy()
        back = result[y0:y1, x0:x1]
        af = front[..., 3:4] * float(layer.opacity) * float(active.opacity)
        ab = back[..., 3:4]
        if layer.blend_mode == "multiply":
            blended = front[..., :3] * back[..., :3]
        else:
            blended = front[..., :3]
        ao = af + ab * (1.0 - af)
        rgb = (front[..., :3] * af * (1.0 - ab) + back[..., :3] * ab * (1.0 - af)
               + blended * af * ab)
        np.divide(rgb, ao, out=rgb, where=ao > 1e-8)
        rgb[ao[..., 0] <= 1e-8] = 0
        back[..., :3], back[..., 3:4] = rgb, ao
    return np.rint(np.clip(result, 0, 1) * 255).astype(np.uint8)


def create_scene_model():
    """Image-plane backend supports normal mode in this proof only."""
    scene_layers = tuple(layer for layer in layers if layer.blend_mode == "normal")
    scene_tracks = tuple(track for track in tracks if track.layer_id in {layer.id for layer in scene_layers})
    scene_resource_ids = {e.resource_id for track in scene_tracks for e in track.exposures if e.resource_id}
    scene_resources = tuple(resource for resource in resources if resource.id in scene_resource_ids)
    scene_group_ids = {layer.group_id for layer in scene_layers if layer.group_id}
    group_by_id = {group.id: group for group in document.groups}
    pending = list(scene_group_ids)
    while pending:
        parent_id = group_by_id[pending.pop()].parent_id
        if parent_id and parent_id not in scene_group_ids:
            scene_group_ids.add(parent_id)
            pending.append(parent_id)
    scene_groups = tuple(group for group in document.groups if group.id in scene_group_ids)
    return AnimationDocument(document.id + "-scene", WIDTH, HEIGHT, document.fps,
        document.source_range, document.playback_range, groups=scene_groups,
        layers=scene_layers, tracks=scene_tracks, resources=scene_resources,
        blender_fps=document.blender_fps, blender_fps_base=document.blender_fps_base,
        frame_step=document.frame_step, provenance=document.provenance)


def supervise(mode, model_path, blend_path, *extra):
    command = [str(BLENDER), "-b", "--factory-startup", "--python", str(WORKER), "--",
               mode, str(model_path), str(blend_path), *map(str, extra)]
    started = time.perf_counter()
    print(f"Starting Blender worker: {mode}", flush=True)
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, start_new_session=True)
    peak_rss = 0
    deadline = started + 90
    while process.poll() is None:
        status = Path(f"/proc/{process.pid}/status")
        if status.exists():
            for line in status.read_text(errors="replace").splitlines():
                if line.startswith("VmRSS:"):
                    peak_rss = max(peak_rss, int(line.split()[1]) * 1024)
                    break
        if time.perf_counter() > deadline:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            output, _ = process.communicate()
            raise TimeoutError(f"Blender authoring worker timed out ({mode}):\n{output}")
        time.sleep(.05)
    output, _ = process.communicate()
    summary = None
    for line in reversed(output.splitlines()):
        try:
            parsed = json.loads(line)
        except ValueError:
            continue
        if isinstance(parsed, dict) and "stage" in parsed:
            summary = parsed
            break
    record = {"mode": mode, "command": command, "seconds": time.perf_counter()-started,
              "peak_rss_bytes": peak_rss, "exit_code": process.returncode,
              "worker_summary": summary, "output": output}
    if process.returncode:
        raise RuntimeError(json.dumps(record, indent=2))
    print(f"Blender worker complete: {mode} ({record['seconds']:.3f}s, peak RSS {peak_rss/1024/1024:.1f} MiB)", flush=True)
    return record


blend = OUT / "character-vse.blend"
create = supervise("author", VSE_MODEL, blend)
vse_out = OUT / "vse-render"
render = supervise("render", VSE_MODEL, blend, vse_out)

# Adjacent changing drawings on Eyes are a single native ImageStrip sequence.
# The first eye drawing is held twice, blink is a one-frame drawing, open eyes
# return for four frames, with a placement change at the second exposure. A
# genuine gap follows. Verify the writer expresses this as one strip and a
# repeated filename sequence rather than one strip per drawing.
render_summary = render.get("worker_summary") or {}
eye_strips = [row for row in render_summary.get("strip_state", [])
              if row.get("name", "").startswith("Eyes") and row.get("type") == "IMAGE"]
if len(eye_strips) != 1:
    raise AssertionError(f"Expected one continuous Eyes image sequence, found {eye_strips}")
eye_elements = eye_strips[0].get("elements", [])
if len(eye_elements) != 7 or len(set(eye_elements)) != 2:
    raise AssertionError(f"Unexpected held A-B-A sequence elements: {eye_elements}")
if eye_strips[0].get("duration") != 7:
    raise AssertionError(f"Unexpected Eyes strip duration: {eye_strips[0]}")
eye_curves = (render_summary.get("animated_strip_properties", {})
              .get(eye_strips[0]["name"], {}))
alpha_keys = eye_curves.get("blend_alpha", [])
if [(round(row["frame"]), round(row["value"], 3)) for row in alpha_keys] != [
        (0, .8), (2, .4), (3, .8)]:
    raise AssertionError(f"Animated exposure opacity keys were not preserved: {eye_curves}")
offset_keys = eye_curves.get("offset_x", [])
if len(offset_keys) < 2 or offset_keys[0]["value"] == offset_keys[-1]["value"]:
    raise AssertionError(f"Animated exposure placement keys were not preserved: {eye_curves}")

# Keep authored Multiply in the shared model while the VSE-only compatibility
# table selects Blender's temporary native Darken substitution. The dedicated
# mixed-alpha VSE regression independently checks its appearance and backdrop.
from handoff.animation.native_vse_blends import blender_vse_blend
multiply_layer = next(layer for layer in layers if layer.blend_mode == "multiply")
if multiply_layer.blend_mode != "multiply" or blender_vse_blend(multiply_layer.blend_mode) != "DARKEN":
    raise AssertionError("VSE Multiply compatibility substitution changed its authored model semantics")

# Compare against independently generated compositor frames.
vse_metrics = []
for frame in vse_document.playback_range.frames():
    actual_path = vse_out / f"frame_{frame:+06d}.png"
    expected = composite_reference(vse_document, frame)
    Image.fromarray(expected, "RGBA").save(OUT / f"reference_{frame:+06d}.png")
    actual = np.asarray(Image.open(actual_path).convert("RGBA"))
    delta = np.abs(actual.astype(np.int16) - expected.astype(np.int16))
    vse_metrics.append({"frame": frame, "shape": list(actual.shape),
        "exact": bool(np.array_equal(actual, expected)), "max_abs": int(delta.max()),
        "mean_abs": float(delta.mean()), "rms": float(np.sqrt(np.mean(delta.astype(np.float64)**2))),
        "different_channel_samples": int(np.count_nonzero(delta)),
        "nonempty_alpha_pixels": int(np.count_nonzero(actual[..., 3]))})
if any(not row['exact'] for row in vse_metrics):
    raise AssertionError(f"Native VSE sequence differs from independent compositor frames: {vse_metrics}")

# Probe the scene-object reconstruction on the same supported normal-mode subset.
scene_doc = create_scene_model()
scene_model_path = OUT / "animation-scene.json"
scene_model_path.write_text(scene_doc.to_json())
scene_blend = OUT / "character-image-planes.blend"
scene_create = supervise("probe-scene", scene_model_path, scene_blend)
scene_out = OUT / "scene-render"
scene_render = supervise("render", scene_model_path, scene_blend, scene_out)
scene_metrics = []
for frame in scene_doc.playback_range.frames():
    actual_path = scene_out / f"frame_{frame:+06d}.png"
    expected = composite_reference(scene_doc, frame, include_multiply=False)
    actual = np.asarray(Image.open(actual_path).convert("RGBA"))
    delta = np.abs(actual.astype(np.int16) - expected.astype(np.int16))
    scene_metrics.append({"frame": frame, "shape": list(actual.shape),
        "exact": bool(np.array_equal(actual, expected)), "max_abs": int(delta.max()),
        "mean_abs": float(delta.mean()), "rms": float(np.sqrt(np.mean(delta.astype(np.float64)**2))),
        "different_channel_samples": int(np.count_nonzero(delta)),
        "nonempty_alpha_pixels": int(np.count_nonzero(actual[..., 3]))})

result = {
    "schema": "handoff-stage-b-authoring-test-1", "blender_binary": str(BLENDER),
    "blender_version": create["worker_summary"].get("blender", "unknown"),
    "candidate": str(ROOT.parents[1]), "output_directory": str(OUT),
    "model": str(MODEL), "vse_blend": str(blend), "scene_blend": str(scene_blend),
    "vse_strips_expected": sum(bool(e.resource_id) for t in vse_tracks for e in t.exposures),
    "authored_multiply_preserved": multiply_layer.blend_mode == "multiply",
    "vse_multiply_temporary_native_mode": blender_vse_blend(multiply_layer.blend_mode),
    "frames": list(document.playback_range.frames()),
    "steps": {"vse_author": {k: v for k, v in create.items() if k != "output"},
              "vse_reopen_render": {k: v for k, v in render.items() if k != "output"},
              "scene_author": {k: v for k, v in scene_create.items() if k != "output"},
              "scene_reopen_render": {k: v for k, v in scene_render.items() if k != "output"}},
    "continuous_sequence": {"strip_count": len(eye_strips),
        "strip_name": eye_strips[0]["name"], "duration": eye_strips[0]["duration"],
        "elements": eye_elements, "unique_resources": len(set(eye_elements)),
        "opacity_keys": alpha_keys, "placement_x_keys": offset_keys},
    "vse_pixel_comparison": vse_metrics, "scene_pixel_comparison": scene_metrics,
    "limitations": ["Vector resources are represented in the model but the VSE writer explicitly rejects a vector exposure; this fixture keeps the SVG resource unreferenced.",
        "VSE Multiply is temporarily mapped to native Darken for Blender issue #160912; image-plane reconstruction supports normal/alpha-over only.",
        "Blender workers are terminated by os._exit after saving/rendering because Blender 5.3 Beta headless shutdown can stall in PulseAudio/mainloop teardown; files are verified in a separate worker before termination."]}
report_path = OUT / "report.json"
report_path.write_text(json.dumps(result, indent=2) + "\n")
print(json.dumps(result, indent=2))
print("REPORT", report_path)
