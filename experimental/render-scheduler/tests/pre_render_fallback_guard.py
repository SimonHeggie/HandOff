"""Ensure strict scheduler tests never fall through to native animation render.

Run in a disposable Blender process:
  blender -b --factory-startup --python pre_render_fallback_guard.py
"""
import sys
import tempfile
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
import handoff as addon
from handoff.performance import pre_render


def main():
    addon.register()
    scene = bpy.context.scene
    settings = scene.blend_psd_sequence_settings
    saved_enabled = settings.enable_pre_render_scheduler
    saved_range = (scene.frame_start, scene.frame_end)
    saved_engine = scene.render.engine
    saved_path = scene.render.filepath
    saved_resolution = (scene.render.resolution_x, scene.render.resolution_y,
                        scene.render.resolution_percentage)
    original = pre_render.render_animation

    def expect_cancelled(strict=True):
        try:
            result = bpy.ops.handoff.render_optimized_animation(fail_on_unsupported=strict)
        except RuntimeError as exc:
            # Blender's background operator wrapper raises when an operator
            # reports ERROR and returns CANCELLED.
            assert any(token in str(exc) for token in (
                'Pre-render schedule unavailable', 'Pre-render schedule failed',
                'Test guard: scheduler disabled or Developer Extras off')), str(exc)
            return
        assert result == {'CANCELLED'}, result

    with tempfile.TemporaryDirectory(prefix='handoff-strict-render-test-') as temp:
        output = Path(temp) / 'native_'
        try:
            bpy.context.preferences.view.show_developer_ui = True
            settings.enable_pre_render_scheduler = True
            scene.render.engine = 'BLENDER_WORKBENCH'
            scene.render.filepath = str(output)
            scene.render.resolution_x = scene.render.resolution_y = 16
            scene.render.resolution_percentage = 100
            scene.frame_start = scene.frame_end = scene.frame_current

            pre_render.render_animation = lambda *_args, **_kwargs: (None, 'sentinel unsupported graph')
            expect_cancelled()
            assert not list(Path(temp).glob('native_*')), 'Unsupported preflight launched a native render'

            def fail(*_args, **_kwargs):
                raise RuntimeError('sentinel scheduler failure')
            pre_render.render_animation = fail
            expect_cancelled()
            assert not list(Path(temp).glob('native_*')), 'Scheduler exception launched a native render'

            settings.enable_pre_render_scheduler = False
            expect_cancelled()
            assert not list(Path(temp).glob('native_*')), 'Disabled scheduler guard launched a native render'

            scene.render.engine = 'CYCLES'
            scene.cycles.samples = 1
            scene.cycles.use_denoising = False
            bpy.context.preferences.view.show_developer_ui = True
            settings.enable_pre_render_scheduler = True
            expect_cancelled(strict=False)
            assert not list(Path(temp).glob('native_*')), 'Runtime failure restarted animation'
            for enabled in (False, True):
                settings.enable_pre_render_scheduler = enabled
                pre_render.render_animation = lambda *_a, **_k: (None, 'unsupported preflight')
                scene.render.filepath = str(Path(temp) / f'ordinary_{enabled}_')
                expected = Path(scene.render.frame_path(frame=scene.frame_current))
                assert bpy.ops.handoff.render_optimized_animation() == {'FINISHED'}
                assert expected.is_file() and expected.stat().st_size > 0, expected
        finally:
            pre_render.render_animation = original
            settings.enable_pre_render_scheduler = saved_enabled
            scene.frame_start, scene.frame_end = saved_range
            scene.render.engine = saved_engine
            scene.render.filepath = saved_path
            (scene.render.resolution_x, scene.render.resolution_y,
             scene.render.resolution_percentage) = saved_resolution
    print('PASS: strict scheduler guard cancels unsupported, failed, and disabled cases without native rendering')


if __name__ == '__main__':
    main()
