"""The user manual: built from tools/manual_src, cohesive, and true to the add-on."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from handoff.runtime.paths import PACKAGE_ROOT

DOC = PACKAGE_ROOT / 'manual'
TOOLS = PACKAGE_ROOT / 'tools'
sys.path.insert(0, str(TOOLS))
import build_manual  # noqa: E402


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.hrefs, self.images = set(), [], []

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if data.get('id'):
            self.ids.add(data['id'])
        if tag == 'a' and data.get('href'):
            self.hrefs.append(data['href'])
        if tag == 'img':
            self.images.append((data.get('src', ''), data.get('alt', '')))


def chapters():
    return json.loads((DOC / 'contents.json').read_text(encoding='utf-8'))


class ManualTests(unittest.TestCase):
    def test_committed_manual_matches_its_source(self):
        with tempfile.TemporaryDirectory() as folder:
            subprocess.run([sys.executable, str(TOOLS / 'build_manual.py')], check=True, capture_output=True,
                           env={**os.environ, 'HANDOFF_DOC_OUTPUT': folder})
            built = {p.name: p.read_text(encoding='utf-8') for p in Path(folder).iterdir()}
        for name, text in built.items():
            self.assertEqual(text, (DOC / name).read_text(encoding='utf-8'),
                             name + ' is out of date: run tools/build_manual.py')

    def test_every_chapter_is_listed_and_every_link_resolves(self):
        listed = [c['file'] for c in chapters()]
        self.assertEqual(listed[0], 'MANUAL.html')
        self.assertEqual(len(listed), len(set(listed)))
        stubs = set(build_manual.OLD_PAGES)
        on_disk = {p.name for p in DOC.glob('*.html')}
        self.assertEqual(on_disk, set(listed) | stubs, 'unexpected or missing manual pages')
        pages = {}
        for name in on_disk:
            parser = Page()
            parser.feed((DOC / name).read_text(encoding='utf-8'))
            pages[name] = parser
        for name, parser in pages.items():
            for ref in parser.hrefs:
                if ref.startswith(('http:', 'https:', 'mailto:')):
                    continue
                target, _, anchor = ref.partition('#')
                target = target or name
                self.assertIn(target, pages, (name, ref))
                if anchor:
                    self.assertIn(anchor, pages[target].ids, (name, ref))

    def test_chapters_are_plain_open_text(self):
        for chapter in chapters():
            html = (DOC / chapter['file']).read_text(encoding='utf-8')
            self.assertNotIn('—', html, chapter['file'])
            self.assertNotIn('<details', html, chapter['file'] + ': no hidden sections')
            self.assertNotIn('{product}', html, chapter['file'])
            self.assertIsNone(re.search(r'<!--\s*[a-z-]+(:[a-z]+)?\s*-->', html), chapter['file'])
            self.assertNotIn('(.', chapter['title'], 'chapter titles name the topic, not a file extension')

    def test_images_exist_and_are_described(self):
        used = set()
        for chapter in chapters():
            parser = Page()
            parser.feed((DOC / chapter['file']).read_text(encoding='utf-8'))
            for src, alt in parser.images:
                self.assertNotIn('..', Path(src).parts, src)
                self.assertTrue((DOC / src).is_file(), src)
                self.assertGreater(len(alt), 30, (chapter['file'], src))
                used.add(src)
        self.assertTrue(any(s.startswith('images/diagrams/') for s in used))
        self.assertTrue(any(s.startswith('images/screens/') for s in used))

    def test_control_tables_use_real_properties_and_labels(self):
        props = build_manual.property_definitions()
        source = (PACKAGE_ROOT / '__init__.py').read_text(encoding='utf-8')
        shown = source.replace("' + BRAND_NAME + '", 'HandOff')
        for section, rows in build_manual.CONTROLS.items():
            for prop, label, text, default in rows:
                if prop not in props:
                    # Buttons and controls drawn under another label: the exact label must be in the UI code.
                    self.assertIsNotNone(default, (section, prop))
                    self.assertIn(label, shown, (section, label))
                    continue
                self.assertTrue(label in shown or props[prop].get('name') == label, (section, label))
                self.assertNotIn('—', text)

    def test_version_matches_the_add_on(self):
        from handoff.branding import VERSION_INFO
        version = '.'.join(map(str, VERSION_INFO))
        for chapter in chapters():
            self.assertIn('version ' + version, (DOC / chapter['file']).read_text(encoding='utf-8'), chapter['file'])

    def test_known_facts_stay_in_the_manual(self):
        blends = (DOC / 'blend-modes.html').read_text(encoding='utf-8')
        self.assertIn('projects.blender.org/blender/blender/issues/160912', blends)
        self.assertIn('Darken', blends)
        self.assertIn('Open HandOff User Manual', (DOC / 'install.html').read_text(encoding='utf-8'))
        self.assertIn('Body_00005.svg', (DOC / 'oca.html').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
