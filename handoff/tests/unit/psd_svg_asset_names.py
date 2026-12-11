import tempfile
import unittest
from pathlib import Path

from handoff.formats.psd.svg_links import (OWNERS, asset_path, finish_assets, keeps_svg_files,
                                           reset_asset_names)


class _Document:
    """Stand-in for a saved PSD: the filenames of its embedded SVG sources."""
    def __init__(self, names):
        self.names = set(names)


def _finish(job, embedded):
    from unittest.mock import patch
    with patch('handoff.formats.psd.svg_links.embedded_names', lambda document: document.names):
        return finish_assets(job, _Document(embedded))


def _stage(job, label, owner, text='<svg xmlns="http://www.w3.org/2000/svg"><rect width="1" height="1"/></svg>'):
    path = asset_path(job, label, owner)
    path.write_text(text)
    return path


class SvgAssetNames(unittest.TestCase):
    """SVGs are named after the authored layer (artist direction 2026-12-09). The PSD embeds them,
    so loose files beside it are opt-in (artist decision 2026-12-11)."""

    def test_authored_name_and_collisions(self):
        with tempfile.TemporaryDirectory() as folder:
            job = {'dest': str(Path(folder) / 'Hatshepsut.psd'), '_publication_directory': folder}
            first = asset_path(job, 'Shine', ('node', 'Shine', 'a'))
            self.assertEqual(first.name, 'Shine.svg')
            self.assertFalse(first.is_relative_to(Path(folder) / 'Hatshepsut.assets'))
            self.assertEqual(asset_path(dict(job), 'Shine', ('node', 'Shine', 'a')), first)
            self.assertEqual(asset_path(dict(job), 'Shine', ('node', 'Shine', 'b')).name, 'Shine_2.svg')
            # A later publication of the document starts its names afresh.
            reset_asset_names(job['dest'])
            self.assertEqual(asset_path(job, 'Shine', ('node', 'Shine', 'b')).name, 'Shine.svg')
            reset_asset_names(job['dest'])

    def test_embedded_sources_leave_no_assets_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            job = {'dest': str(Path(folder) / 'Hatshepsut.psd'), '_publication_directory': folder}
            self.assertFalse(keeps_svg_files(job))
            staged = _stage(job, 'Shine', 'a')
            leftover = _stage(job, 'Shine', 'rolled-back attempt')
            job['_publication'] = [dict(source_svg=str(staged), representation='LINKED_SMART_OBJECT')]
            self.assertEqual(_finish(job, {staged.name}), [])
            self.assertFalse((Path(folder) / 'Hatshepsut.assets').exists())
            self.assertFalse(staged.exists() or leftover.exists())
            self.assertEqual(job['_publication'][0]['source_svg'], 'embedded in the PSD: Shine.svg')

    def test_source_that_could_not_be_embedded_is_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            job = {'dest': str(Path(folder) / 'Hatshepsut.psd'), '_publication_directory': folder}
            staged = _stage(job, 'Shine', 'a')
            job['_publication'] = [dict(source_svg=str(staged), representation='RASTER_WITH_SOURCE')]
            delivered = _finish(job, set())
            self.assertEqual(delivered, [Path(folder) / 'Hatshepsut.assets' / 'Shine.svg'])
            self.assertTrue(delivered[0].is_file())
            self.assertEqual(job['_publication'][0]['source_svg'], str(delivered[0]))
            self.assertTrue(any('could not be embedded' in text for text in job['_notices']))

    def test_opt_in_custom_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            job = {'dest': str(Path(folder) / 'Hatshepsut.psd'), 'svg_assets_folder': 'Vectors',
                   'psd_save_svg_files': True, '_publication_directory': folder}
            staged = _stage(job, 'Eyes', 'x')
            self.assertEqual(_finish(job, {staged.name})[0].parent, Path(folder) / 'Vectors')
            job['svg_assets_folder'] = '../escape'
            staged = _stage(job, 'Eyes', 'y')
            self.assertEqual(_finish(job, {staged.name})[0].parent.parent, Path(folder))

    def test_shared_folder_keeps_each_documents_sources(self):
        # RC3 review: two PSDs with Assets Folder = Assets both took Assets/Shine.svg.
        with tempfile.TemporaryDirectory() as folder:
            first = {'dest': str(Path(folder) / 'A.psd'), 'svg_assets_folder': 'Assets',
                     'psd_save_svg_files': True, '_publication_directory': folder}
            second = dict(first, dest=str(Path(folder) / 'B.psd'))
            staged = _stage(first, 'Shine', 'a')
            self.assertEqual(_finish(first, {staged.name})[0].name, 'Shine.svg')
            staged = _stage(second, 'Shine', 'b')
            self.assertEqual(_finish(second, {staged.name})[0].name, 'Shine_2.svg')
            # Re-publishing A keeps its own name.
            reset_asset_names(first['dest'])
            staged = _stage(first, 'Shine', 'a')
            self.assertEqual(_finish(first, {staged.name})[0].name, 'Shine.svg')
            self.assertTrue((Path(folder) / 'Assets' / OWNERS).is_file())

    def test_names_taken_from_another_document_do_not_collide_within_one(self):
        # Review 2026-12-11: with B owning Shine.svg, A's staged Shine and Shine_2
        # both resolved to Shine_2.svg and one overwrote the other.
        with tempfile.TemporaryDirectory() as folder:
            first = {'dest': str(Path(folder) / 'A.psd'), 'svg_assets_folder': 'Assets',
                     'psd_save_svg_files': True, '_publication_directory': folder}
            second = dict(first, dest=str(Path(folder) / 'B.psd'))
            staged = _stage(second, 'Shine', 'b')
            _finish(second, {staged.name})
            one = _stage(first, 'Shine', 'a1', '<svg xmlns="http://www.w3.org/2000/svg" id="one"/>')
            two = _stage(first, 'Shine', 'a2', '<svg xmlns="http://www.w3.org/2000/svg" id="two"/>')
            delivered = _finish(first, {one.name, two.name})
            self.assertEqual(len({path.name for path in delivered}), 2)
            texts = {path.read_text() for path in delivered}
            self.assertEqual(len(texts), 2)
            self.assertIn('rect', (Path(folder) / 'Assets' / 'Shine.svg').read_text())  # B's file intact

    def test_omitted_layer_keeps_its_svg_and_says_why(self):
        with tempfile.TemporaryDirectory() as folder:
            job = {'dest': str(Path(folder) / 'A.psd'), '_publication_directory': folder, '_notices': []}
            staged = _stage(job, 'Shine', 'a')
            job['_publication'] = [{'representation': 'FAILED', 'source_svg': str(staged)}]
            self.assertEqual([p.name for p in _finish(job, set())], ['Shine.svg'])
            self.assertTrue(any('left out of the PSD' in text for text in job['_notices']), job['_notices'])

    def test_failed_publication_leaves_no_staging(self):
        from handoff.formats.psd.svg_links import _STAGING, discard_staging
        with tempfile.TemporaryDirectory() as folder:
            job = {'dest': str(Path(folder) / 'A.psd'), '_publication_directory': folder}
            staged = _stage(job, 'Shine', 'a')
            self.assertTrue(staged.parent.is_dir())
            discard_staging(job['dest'])
            self.assertFalse(staged.parent.exists())
            self.assertNotIn(str(Path(job['dest']).resolve()), _STAGING)


class LinkedVectorFiles(unittest.TestCase):
    """Link Vector Files and Collection subfolders (Simon, 2026-12-11)."""

    def test_saved_files_follow_the_authored_collections(self):
        with tempfile.TemporaryDirectory() as folder:
            job = {'dest': str(Path(folder) / 'Hat.psd'), 'psd_save_svg_files': True,
                   '_publication_directory': folder,
                   '_publication_collection_path': 'Assets.ungroup/FX.add/Shine'}
            staged = _stage(job, 'Glow', 'a')
            delivered = _finish(job, {staged.name})
            self.assertEqual(delivered, [Path(folder) / 'Hat.assets' / 'FX' / 'Shine' / 'Glow.svg'])
            reset_asset_names(job['dest'])

    def test_psd_links_to_the_delivered_file(self):
        import numpy as np
        from psd_tools import PSDImage
        from psd_tools.constants import Tag
        from handoff.formats.psd.svg_links import create_linked_svg
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8" width="8" height="8">'
               '<path d="M1 1L7 1L7 7Z" fill="#ff0000"/></svg>')
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / 'Hat.psd'
            job = {'dest': str(dest), 'psd_link_vectors': True, '_publication_directory': folder,
                   '_publication_collection_path': 'Body/Arms'}
            staged = _stage(job, 'Arm', 'a', svg)
            document = PSDImage.new('RGBA', (8, 8))
            pixels = np.zeros((8, 8, 4), np.float32); pixels[2:6, 2:6] = 1
            create_linked_svg(document, pixels, staged, dest, (8, 8))
            document.save(dest)
            reopened = PSDImage.open(dest)
            self.assertIsNone(reopened.tagged_blocks.get_data(Tag.LINKED_LAYER2))
            record = reopened.tagged_blocks.get_data(Tag.LINKED_LAYER_EXTERNAL)[0]
            self.assertEqual(record.linked_file[b'relPath'].value.rstrip('\x00'), 'Hat.assets/Body/Arms/Arm.svg')
            self.assertEqual(reopened[0].kind, 'smartobject')
            delivered = finish_assets(job, reopened)
            self.assertEqual(delivered, [Path(folder) / 'Hat.assets' / 'Body' / 'Arms' / 'Arm.svg'])
            self.assertEqual(delivered[0].read_text(), svg)
            self.assertFalse(any('could not be embedded' in text for text in job.get('_notices', ())))
            reset_asset_names(job['dest'])

    def test_link_to_a_renamed_file_is_delivered(self):
        # Review v0.8.0 #1: another document owns Arm.svg, so the link names Arm_2.svg.
        import json
        import numpy as np
        from psd_tools import PSDImage
        from handoff.formats.psd.svg_links import create_linked_svg, OWNERS
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8" width="8" height="8">'
               '<path d="M1 1L7 1L7 7Z" fill="#ff0000"/></svg>')
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / 'Hat.psd'
            assets = Path(folder) / 'Hat.assets'; assets.mkdir()
            (assets / OWNERS).write_text(json.dumps({'Arm.svg': str(Path(folder) / 'Other.psd')}))
            job = {'dest': str(dest), 'psd_link_vectors': True, '_publication_directory': folder}
            staged = _stage(job, 'Arm', 'a', svg)
            document = PSDImage.new('RGBA', (8, 8))
            pixels = np.zeros((8, 8, 4), np.float32); pixels[2:6, 2:6] = 1
            create_linked_svg(document, pixels, staged, dest, (8, 8))
            document.save(dest)
            delivered = finish_assets(job, PSDImage.open(dest))
            self.assertEqual(delivered, [assets / 'Arm_2.svg'])
            self.assertEqual(delivered[0].read_text(), svg)
            reset_asset_names(job['dest'])


    def test_failed_copy_changes_no_delivered_file(self):
        # Review v0.8.0: prepare before the PSD is replaced; a failure leaves the old files.
        import numpy as np
        from unittest import mock
        from psd_tools import PSDImage
        from handoff.formats.psd.svg_links import create_linked_svg, prepare_assets
        svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8" width="8" height="8">'
               '<path d="M1 1L7 1L7 7Z" fill="#ff0000"/></svg>')
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / 'Hat.psd'
            old = Path(folder) / 'Hat.assets' / 'Arm.svg'
            old.parent.mkdir(); old.write_text('old')
            job = {'dest': str(dest), 'psd_link_vectors': True, '_publication_directory': folder}
            staged = _stage(job, 'Arm', 'a', svg)
            document = PSDImage.new('RGBA', (8, 8))
            pixels = np.zeros((8, 8, 4), np.float32); pixels[2:6, 2:6] = 1
            create_linked_svg(document, pixels, staged, dest, (8, 8))
            with mock.patch('shutil.copyfile', side_effect=OSError('disk full')):
                with self.assertRaises(OSError):
                    prepare_assets(job, document)
            self.assertEqual(old.read_text(), 'old')
            self.assertEqual(sorted(p.name for p in old.parent.iterdir() if not p.name.startswith('.handoff-assets')),
                             ['Arm.svg'])
            reset_asset_names(job['dest'])


    def test_layer_named_like_a_temporary_file_is_delivered(self):
        with tempfile.TemporaryDirectory() as folder:
            job = {'dest': str(Path(folder) / 'Hat.psd'), 'psd_save_svg_files': True,
                   '_publication_directory': folder}
            staged = _stage(job, 'Glow.writing', 'a')
            delivered = _finish(job, {staged.name})
            self.assertEqual(delivered, [Path(folder) / 'Hat.assets' / 'Glow.writing.svg'])
            reset_asset_names(job['dest'])

    def test_failed_rename_restores_the_previous_delivery(self):
        # Review of d5150b8: PSD and SVG files are replaced together or not at all.
        import os
        from unittest import mock
        from handoff.formats.psd.svg_links import prepare_assets
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder) / 'Hat.psd'
            dest.write_text('old psd')
            assets = Path(folder) / 'Hat.assets'; assets.mkdir()
            (assets / 'A.svg').write_text('old a'); (assets / 'B.svg').write_text('old b')
            job = {'dest': str(dest), 'psd_save_svg_files': True, '_publication_directory': folder}
            a = _stage(job, 'A', 'a'); b = _stage(job, 'B', 'b')
            with mock.patch('handoff.formats.psd.svg_links.embedded_names', lambda document: document.names):
                delivery = prepare_assets(job, _Document({a.name, b.name}))
            self.assertEqual(len(delivery.plan), 2)
            staging = Path(folder) / 'Hat.new'; staging.write_text('new psd')
            real = os.replace
            def failing(source, target):
                if str(target).endswith('B.svg') and not str(source).endswith('.bak'):
                    raise OSError('rename failed')
                return real(source, target)
            with mock.patch('os.replace', side_effect=failing):
                with self.assertRaises(OSError):
                    delivery.publish(staging, dest)
            self.assertEqual(dest.read_text(), 'old psd')
            self.assertEqual((assets / 'A.svg').read_text(), 'old a')
            self.assertEqual((assets / 'B.svg').read_text(), 'old b')
            self.assertEqual(sorted(p.name for p in assets.iterdir() if p.suffix == '.svg'), ['A.svg', 'B.svg'])
            self.assertFalse([p for p in Path(folder).rglob('*.bak')])
            reset_asset_names(job['dest'])


if __name__ == '__main__':
    unittest.main()
