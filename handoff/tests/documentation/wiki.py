"""Check the generated wiki: every chapter, old addresses, images and anchors.

Run with the wiki tooling dependencies: beautifulsoup4 and markdownify 1.2.2.
This is separate from runtime tests; those dependencies are not bundled.
"""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('wiki_builder', ROOT / 'tools/build_wiki.py')
wiki = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wiki)


class WikiTests(unittest.TestCase):
    def test_real_manual_build(self):
        chapters = json.loads((ROOT / 'manual/contents.json').read_text())
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            wiki.render(ROOT / 'manual', output)
            pages = {p.stem for p in output.glob('*.md')}
            expected = {'Home', '_Sidebar', '_Footer'} | {wiki.slug(c['title']) for c in chapters[1:]} | set(wiki.MOVED)
            self.assertEqual(pages, expected)
            home = (output / 'Home.md').read_text()
            self.assertTrue(home.startswith('# HandOff user manual'))
            self.assertIn('/releases', home)
            sidebar = (output / '_Sidebar.md').read_text()
            for chapter in chapters[1:]:
                self.assertIn('(' + wiki.slug(chapter['title']) + ')', sidebar)
            layers = (output / 'Layers-folders-and-order.md').read_text()
            self.assertIn('<a id="split-folders"></a>', layers)
            self.assertIn(wiki.RAW + 'images/diagrams/layers-map.png', layers)
            self.assertNotIn('HANDOFFWIKIANCHOR', layers)
            self.assertNotIn('<details', ''.join(p.read_text() for p in output.glob('*.md')))
            moved = (output / 'Cut-out-artwork.md').read_text()
            self.assertIn(wiki.WIKI + '/Animation-and-frame-reuse', moved)
            self.assertTrue((output / 'images/screens/panel-psd.png').is_file())

    def test_missing_image_is_reported_before_publication(self):
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / 'page.html'
            page.write_text('<main><h2 id="x">Example</h2><img alt="Missing" src="images/missing.png"></main>')
            with self.assertRaises(FileNotFoundError):
                wiki.html_to_wiki(page, 'Example', {})

    def test_escaping_paths_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder) / 'page.html'
            page.write_text('<main><img alt="Unsafe" src="../private.png"></main>')
            with self.assertRaises(ValueError):
                wiki.html_to_wiki(page, 'Example', {})


if __name__ == '__main__':
    unittest.main(verbosity=2)
