"""Regression checks for the XML-derived, paginated user manual."""
import re
import unittest
from pathlib import Path
from html.parser import HTMLParser
import xml.etree.ElementTree as ET

from handoff.runtime.paths import PACKAGE_ROOT
ROOT=PACKAGE_ROOT/'compatibility'
DOC=ROOT.parent/'manual'
EXPECTED={'MANUAL.html','groups.html','psd.html','vectors.html','tags.html',
          'tags-operations.html','tags-spine.html','generator.html',
          'exr-suffixes.html','openexr.html','sources.html','formats.html','oca.html','fonts.html','recovery.html','cutouts.html'}

class HTMLLinks(HTMLParser):
    def __init__(self):
        super().__init__();self.ids=set();self.hrefs=[]
    def handle_starttag(self, tag, attrs):
        data=dict(attrs)
        if data.get('id'):self.ids.add(data['id'])
        if tag=='a' and data.get('href'):self.hrefs.append(data['href'])

class ManualTests(unittest.TestCase):
    def test_topics_and_links(self):
        self.assertEqual(EXPECTED,{p.name for p in DOC.glob('*.html')})
        parsed={}
        for file in EXPECTED:
            data=(DOC/file).read_text(encoding='utf-8')
            self.assertNotIn('—',data,file)
            self.assertNotIn('For the first test, create',data,file)
            self.assertNotIn('Emission template',data,file)
            parser=HTMLLinks();parser.feed(data);parsed[file]=parser
        for filename, parser in parsed.items():
            for ref in parser.hrefs:
                if ref.startswith(('http:','https:','mailto:')):continue
                page, _, anchor=ref.partition('#');page=page or filename
                self.assertIn(page,parsed,(filename,ref))
                if anchor:self.assertIn(anchor,parsed[page].ids,(filename,ref))

    def test_comparison_stays_xml_order(self):
        xml=ET.parse(ROOT/'tags.xml').getroot()
        ids=[b.get('id') for b in sorted(xml.findall('./behaviors/behavior'),key=lambda x:int(x.get('rank')))]
        html=(DOC/'tags.html').read_text(encoding='utf-8')
        self.assertIn('Spine PSD',html)
        self.assertIn('Photoshop Generator',html)
        self.assertIn('OCA / Krita',html)
        matrix=html.split('<div class="table-wrap tag-quick">',1)[1].split('</table>',1)[0]
        actual=re.findall(r'<a href="(?:tags-operations|generator|tags-spine|exr-suffixes)\.html#tag-([^"]+)">',matrix)
        self.assertEqual(ids,actual)
        self.assertEqual(len(actual),26)

    def test_blend_mappings_and_section(self):
        self.assertEqual(len(ET.parse(ROOT/'blend_modes.xml').getroot().findall('./modes/mode')),111)
        html=(DOC/'exr-suffixes.html').read_text()
        self.assertIn('Blend-mode compatibility',html)
        self.assertIn('Additional blend modes (111)',html)
        self.assertIn('dot-separated naming pattern',html)
        self.assertNotIn('No standard EXR tags',html)
        self.assertIn('VSE-only temporary Multiply substitution', html)
        self.assertIn('projects.blender.org/blender/blender/issues/160912', html)
        compatibility = (DOC/'BLEND_MODES.md').read_text(encoding='utf-8')
        self.assertIn('VSE-only temporary Multiply substitution', compatibility)
        self.assertIn('projects.blender.org/blender/blender/pulls/162854', compatibility)

if __name__=='__main__':unittest.main()
