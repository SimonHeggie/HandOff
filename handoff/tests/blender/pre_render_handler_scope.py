"""Focused checks for inert known handlers and direct static GP profiles.

This fixture does not render. Run with Blender's bundled Python:
  blender -b --factory-startup --python pre_render_handler_scope.py
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import bpy

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from handoff.performance.pre_render import (  # noqa: E402
    _external_handler_reason,
    _grease_pencil_profile,
)


def _handler(module, name):
    def callback(_scene):
        return None
    callback.__module__ = module
    callback.__name__ = name
    return callback


def _stroke(frame, x):
    frame.drawing.add_strokes([2])
    points = frame.drawing.attributes['position'].data
    points[0].vector = (x, 0.0, 0.0)
    points[1].vector = (x + 1.0, 0.0, 0.0)


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    layer = scene.view_layers[0]
    gp_data = bpy.data.grease_pencils.new('Static GP data')
    gp_obj = bpy.data.objects.new('Static GP', gp_data)
    scene.collection.objects.link(gp_obj)
    bpy.context.view_layer.update()
    assert gp_obj.name in layer.objects, (gp_obj.type, [obj.name for obj in layer.objects])
    gp_layer = gp_data.layers.new('Ink', set_active=True)
    _stroke(gp_layer.frames.new(1), 0.0)

    gp_profile = _grease_pencil_profile(scene, layer, (1, 2, 3))
    assert gp_profile['eligible'] and gp_profile['method'] == 'direct_static_gp_data', gp_profile
    assert gp_profile['objects']['Static GP']['classification'] == 'STATIC', gp_profile

    _stroke(gp_layer.frames.new(3), 2.0)
    changed_profile = _grease_pencil_profile(scene, layer, (1, 2, 3))
    assert not changed_profile['eligible'], changed_profile
    assert changed_profile['objects']['Static GP']['drawing_changed'], changed_profile

    callbacks = [
        ('frame_change_post', _handler('bluik_plus.tex_anim', 'update_image_handler')),
        ('frame_change_post', _handler('bluik_plus.object_selector', 'update_object_handler')),
        ('frame_change_post', _handler('bluik_plus.cam_linker', 'update_camera_links')),
        ('frame_change_post', _handler('bl_ext.blender_org.dynamic_render_border_se', 'dynamic_border_handler')),
        ('render_pre', _handler('bl_ext.blender_org.dynamic_render_border_se', 'dynamic_border_render_pre')),
    ]
    added = []
    try:
        for handler_name, callback in callbacks:
            getattr(bpy.app.handlers, handler_name).append(callback)
            added.append((handler_name, callback))
        assert _external_handler_reason(scene, layer) is None
        unknown = _handler('third_party.unknown', 'mutate_scene')
        bpy.app.handlers.frame_change_post.append(unknown)
        added.append(('frame_change_post', unknown))
        reason = _external_handler_reason(scene, layer)
        assert reason and 'Unresolved external' in reason, reason
    finally:
        for handler_name, callback in reversed(added):
            getattr(bpy.app.handlers, handler_name).remove(callback)

    print('PASS: direct GP exposure/state checks and scoped inert-handler eligibility', flush=True)
    print('HANDOFF_HANDLER_SCOPE_COMPLETE', flush=True)


if __name__ == '__main__':
    main()
