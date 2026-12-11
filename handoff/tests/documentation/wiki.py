"""Check generated wiki anchors, source images and disclosure preservation.

Run with the wiki tooling dependencies: beautifulsoup4 and markdownify 1.2.2.
This is separate from runtime tests; those dependencies are not bundled.
"""
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('wiki_builder',ROOT/'tools/build_wiki.py')
wiki=importlib.util.module_from_spec(spec);spec.loader.exec_module(wiki)


class WikiTests(unittest.TestCase):
    def test_real_manual_build_keeps_disclosures_images_and_anchors(self):
        with tempfile.TemporaryDirectory() as folder:
            output=Path(folder)
            wiki.render(ROOT/'manual',output)
            self.assertEqual(len(list(output.glob('*.md'))),24)
            first=(output/'Getting-started.md').read_text()
            svg=(output/'SVG-and-vector-artwork.md').read_text()
            self.assertIn('<details>',svg)
            self.assertIn('<summary>',svg)
            psd=(output/'PSD-and-PSB-colour.md').read_text()
            self.assertIn('Photopea',psd)
            self.assertIn('Cut-out-artwork#frame-selection',psd)
            self.assertIn('Capture in Job Folder',(output/'Retry-and-troubleshooting.md').read_text())
            self.assertIn('<a id="conversion-policy"></a>',svg)
            self.assertIn('raw.githubusercontent.com/wiki/SimonHeggie/HandOff/images/',first)
            self.assertEqual(len(list((output/'images').glob('*.png'))),5)
            self.assertNotIn('HANDOFFWIKIANCHOR',svg)
            self.assertNotIn('Synced from',first)

    def test_missing_image_is_reported_before_publication(self):
        with tempfile.TemporaryDirectory() as folder:
            page=Path(folder)/'page.html'
            page.write_text('<main><h2 id="x">Example</h2><img alt="Missing" src="images/missing.png"></main>')
            with self.assertRaises(FileNotFoundError):wiki.html_to_wiki(page,'Example')

    def test_escaping_paths_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            page=Path(folder)/'page.html'
            page.write_text('<main><img alt="Unsafe" src="../private.png"></main>')
            with self.assertRaises(ValueError):wiki.html_to_wiki(page,'Example')


if __name__=='__main__':unittest.main(verbosity=2)
