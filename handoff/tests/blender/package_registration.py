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
        assert not hasattr(bpy.types.Node, 'handoff_show_exr_alpha')
        tree = bpy.data.node_groups.new(f'Native destination UI {cycle}', 'CompositorNodeTree')
        node = tree.nodes.new('CompositorNodeOutputFile')
        assert node.handoff_active is False, 'New File Output nodes must start inactive'
        item = node.blend_artwork_exports.add()
        item.enabled = True
        formats = set(item.bl_rna.properties['format'].enum_items.keys())
        assert 'BLEND' in formats, formats
        configurations = set(item.bl_rna.properties['native_configuration'].enum_items.keys())
        assert configurations == {'SCENE_CONTENTS', 'VSE_SCENE_STRIPS',
                                  'VSE_BAKED', 'VSE_HYBRID'}, configurations
        item.format = 'BLEND'
        assert handoff.cache_kind_for(item) == 'EXR32', 'BLEND Auto should retain authoritative EXR'
        assert item.use_groups is False, 'New VSE outputs default to flat strips pending playback measurements'
        assert handoff._additional_output_title(item) == 'BLEND (Baked, No Meta Strips)'
        item.use_groups = True
        assert handoff._additional_output_title(item) == 'BLEND (Baked)'
        item.native_configuration = 'SCENE_CONTENTS'
        assert handoff._additional_output_title(item) == 'BLEND (Scene Contents)'
        item.format = 'PSD'
        item.path = '/tmp'
        node.file_name = 'Artwork'
        item.use_custom_name = True
        item.custom_name = '   '
        assert handoff.actual_path(item, item.format, node).name == 'Artwork.psd'
        assert node.handoff_format_override
        item['_contextual_group_default'] = True
        del item['use_groups']
        assert item.use_groups
        slot = node.file_output_items.new('RGBA', 'Alpha contract')
        node.inputs[slot.name].handoff_exr_alpha = 'STRAIGHT'
        assert node.inputs[slot.name].handoff_exr_alpha == 'STRAIGHT'
        item.use_groups = False
        assert handoff._additional_output_title(item) == 'PSD (No Groups)'
        item.flatten = True
        assert handoff._additional_output_title(item) == 'Flat PSD'
        assert hasattr(item, 'native_simplify')
        assert item.use_folders is True, 'Existing folder structure remains the default for new BLEND media'
        other = node.blend_artwork_exports.add()
        item.name = 'Stable First Output'
        other.name = 'Stable Second Output'
        handoff._ensure_output_ids(node)
        identities = [entry.output_id for entry in node.blend_artwork_exports]
        assert handoff.move_additional_export(node, 1, -1)
        assert [entry.output_id for entry in node.blend_artwork_exports] == identities[::-1]
        assert node.blend_artwork_exports[0].name == 'Stable Second Output'
        assert not handoff.move_additional_export(node, 0, -1)
        handoff._migrate_node_activation(node)
        assert node.handoff_active is True, 'Previously configured outputs migrate active'
        node.handoff_active = False
        handoff._migrate_node_activation(node)
        assert node.handoff_active is False, 'Explicit inactive state must survive migration'
        scene = bpy.context.scene
        old_tree = getattr(scene, 'compositing_node_group', None)
        scene.compositing_node_group = tree
        before_sessions = dict(handoff.SESSIONS)
        handoff.prepare(scene)
        assert not handoff._has_active_handoff_outputs(scene, tree)
        assert handoff.SESSIONS == before_sessions
        assert list(tree.nodes) == [node], 'Inactive HandOff must not create temporary capture nodes'
        first, second = node.blend_artwork_exports
        first.format = 'BLEND'
        first.native_media_format = 'EXR32'
        second.format = 'PNG'
        second.depth = '8'
        second.path = '/tmp'
        retained = {'jobs': [
            {'node_name': node.name, 'output_id': output.output_id, 'dir': '/tmp/not-opened',
             'cache_kind': 'PNG16', 'extension': '.png', 'manifest': [], 'dest': '/tmp/legacy.png'}
            for output in (first, second)
        ]}
        filtered = handoff.refresh_cached_jobs(scene, retained)
        assert [job['format'] for job in filtered['jobs']] == ['PNG']
        assert filtered['jobs'][0]['publication_kind'] == 'PNG8'
        assert len(filtered['retry_skipped']) == 1
        assert 'matching retained job' in filtered['retry_skipped'][0]
        assert len(retained['jobs']) == 2, 'Re-Export must leave the retained manifest untouched'
        scene.compositing_node_group = old_tree
        bpy.data.node_groups.remove(tree)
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
