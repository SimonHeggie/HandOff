"""Register, import each organised backend and re-enable from a clean install.

Set HANDOFF_TEST_PACKAGE to a ZIP-extracted handoff/ directory to exercise the
installer, not the development checkout. This fixture does not save preferences.
"""
import importlib
import os
from pathlib import Path
import sys
import traceback

ROOT = Path(os.environ.get('HANDOFF_TEST_PACKAGE') or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(ROOT.parent))


def run():
    import bpy
    import handoff
    from handoff.images.pillow import ensure_pillow
    from handoff.core.tags import check
    from handoff.fonts.builtin import embedded_bfont, compatible_bfont
    assert Path(handoff.__file__).resolve().parent == ROOT.resolve()
    ensure_pillow()
    import PIL.Image
    assert PIL.Image.new('RGBA', (1, 1)).size == (1, 1)
    assert check() == (26, 40, 111)
    assert compatible_bfont(embedded_bfont(bpy.app.binary_path))
    for folder in ('animation', 'blender', 'core', 'exports', 'fonts', 'formats', 'images',
                   'runtime', 'sources', 'vectors'):
        for module in (ROOT / folder).rglob('*.py'):
            name = '.'.join(module.relative_to(ROOT).with_suffix('').parts)
            importlib.import_module('handoff.' + name)
    handlers = ('render_init', 'render_pre', 'render_post', 'render_complete',
                'render_cancel', 'load_post', 'frame_change_post')
    for cycle in range(2):
        handoff.register()
        for name in handlers:
            own = [f for f in getattr(bpy.app.handlers, name) if f.__module__ == 'handoff']
            assert len(own) == 1, (name, own)
        assert hasattr(bpy.types.Node, 'blend_artwork_exports')
        handoff.unregister()
        for name in handlers:
            assert not any(f.__module__ == 'handoff' for f in getattr(bpy.app.handlers, name))
        assert not hasattr(bpy.types.Node, 'blend_artwork_exports')
        handoff = importlib.reload(handoff)
    print('PACKAGE_REGISTRATION_PASS: all backends/resources, Pillow, exact Bfont, two enable/disable cycles, no duplicate handlers', flush=True)


if __name__ == '__main__':
    try:
        run()
    except BaseException:
        traceback.print_exc()
        sys.stdout.flush(); sys.stderr.flush(); os._exit(1)
