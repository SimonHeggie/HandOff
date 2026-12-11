"""Child entry point for isolated VSE authoring and reopen/render passes."""
from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PACKAGE_ROOT.parent))

import bpy
from handoff.animation.blender_authoring import create_vse_scene, save_generated_blend
from handoff.animation.model import AnimationDocument


def _fatal_exit(exc_type, exc, tb):
    traceback.print_exception(exc_type, exc, tb)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(1)


sys.excepthook = _fatal_exit


def _action_curves(scene):
    animation = scene.animation_data
    action = animation.action if animation else None
    if action is None:
        return []
    if hasattr(action, 'layers') and action.layers:
        slot = getattr(animation, 'action_slot', None)
        handle = getattr(slot, 'handle', None)
        return [curve for layer in action.layers for action_strip in layer.strips
                for bag in getattr(action_strip, 'channelbags', ())
                if handle is None or bag.slot_handle == handle
                for curve in bag.fcurves]
    return list(getattr(action, 'fcurves', ()))


args = sys.argv[sys.argv.index("--") + 1:]
mode, model_path, blend_path, *rest = args
document = AnimationDocument.from_json(Path(model_path).read_text())
if mode == "author":
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    create_vse_scene(document, scene=scene,
                     base_directory=Path(model_path).parent)
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "8"
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
    scene.render.filepath = str(Path(blend_path).parent / "unused")
    save_generated_blend(blend_path)
    print(json.dumps({"stage": "saved", "blender": bpy.app.version_string,
                      "scene": scene.name, "strips": len(scene.sequence_editor.strips),
                      "frame_start": scene.frame_start, "frame_end": scene.frame_end}), flush=True)
elif mode == "render":
    bpy.ops.wm.open_mainfile(filepath=blend_path)
    scene = bpy.context.scene
    output_dir = Path(rest[0]); output_dir.mkdir(parents=True, exist_ok=True)
    strips = list(scene.sequence_editor.strips) if scene.sequence_editor else []
    strips_all = list(scene.sequence_editor.strips_all) if scene.sequence_editor else []
    if not strips and not scene.objects:
        raise RuntimeError("Reopened .blend contains neither VSE strips nor scene objects")
    if len(rest) > 1 and rest[1] == "body-only":
        for strip in strips:
            strip.mute = not strip.name.startswith("Body ")
    elif len(rest) > 1 and rest[1] == "no-multiply":
        for strip in strips:
            strip.mute = strip.name.startswith("Ink Shadow ")
    rendered = []
    for frame in document.playback_range.frames():
        blender_frame = frame + int(scene.get("handoff_frame_offset", 0))
        scene.frame_set(blender_frame)
        scene.render.filepath = str(output_dir / f"frame_{frame:+06d}")
        bpy.ops.render.render(write_still=True)
        rendered.append(frame)
    curves = _action_curves(scene)
    animated_strip_properties = {}
    for strip in strips_all:
        properties = {'blend_alpha': strip.path_from_id('blend_alpha')}
        if strip.type == 'IMAGE':
            properties.update({
                'offset_x': strip.transform.path_from_id('offset_x'),
                'offset_y': strip.transform.path_from_id('offset_y'),
            })
        matched = {}
        for name, data_path in properties.items():
            curve = next((item for item in curves if item.data_path == data_path), None)
            if curve is not None:
                matched[name] = [{'frame': float(point.co.x), 'value': float(point.co.y),
                                  'interpolation': point.interpolation}
                                 for point in curve.keyframe_points]
        if matched:
            animated_strip_properties[strip.name] = matched
    print(json.dumps({"stage": "reopened_and_rendered", "blender": bpy.app.version_string,
                      "strips": len(strips), "objects": len(scene.objects),
                      "scene_frame_start": scene.frame_start, "scene_frame_end": scene.frame_end,
                      "frame_offset": scene.get("handoff_frame_offset", 0),
                      "use_sequencer": scene.render.use_sequencer,
                      "strip_state": [{"name": s.name, "type": s.type, "channel": s.channel,
                          "start": s.frame_final_start, "duration": s.frame_final_duration,
                          "blend": s.blend_type, "alpha": s.blend_alpha,
                          "mute": s.mute, "offset": [s.transform.offset_x, s.transform.offset_y],
                          "filepath": getattr(s, "directory", ""),
                          "elements": ([element.filename for element in s.elements]
                                       if s.type == 'IMAGE' else [])} for s in strips_all],
                      "animated_strip_properties": animated_strip_properties,
                      "frames": rendered}), flush=True)
elif mode == "probe-scene":
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    from handoff.animation.blender_authoring import create_image_plane_scene
    create_image_plane_scene(document, scene=scene,
                             base_directory=Path(model_path).parent)
    scene.render.use_sequencer = False
    save_generated_blend(blend_path)
    print(json.dumps({"stage": "scene_saved", "blender": bpy.app.version_string,
                      "objects": len(scene.objects),
                      "collections": len(bpy.data.collections)}), flush=True)
elif mode == "scene-contents":
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    from handoff.animation.blender_authoring import create_scene_contents
    create_scene_contents(document, scene=scene,
                          base_directory=Path(model_path).parent,
                          media_directory=Path(blend_path).parent / 'media')
    save_generated_blend(blend_path)
    print(json.dumps({"stage": "scene_contents_saved", "blender": bpy.app.version_string,
                      "objects": len(scene.objects),
                      "gp_objects": sum(obj.type == 'GREASEPENCIL' for obj in scene.objects),
                      "collections": len(bpy.data.collections),
                      "materials": len(bpy.data.materials)}), flush=True)
else:
    raise ValueError(f"Unknown authoring worker mode {mode}")

# Blender 5.3 Beta in this headless host can stall in PulseAudio/mainloop
# shutdown after completing file operations. This is a disposable worker; all
# outputs are flushed and saved before exiting to guarantee no orphan process.
sys.stdout.flush()
sys.stderr.flush()
if os.environ.get('HANDOFF_TEST_NORMAL_SHUTDOWN') != '1' and mode != 'scene-contents':
    os._exit(0)
