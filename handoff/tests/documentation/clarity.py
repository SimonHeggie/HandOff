"""Protect readable generated guides, assets and truthful build-specific controls."""
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch
from handoff.runtime.paths import PACKAGE_ROOT
from handoff.tools.manual_content import chapters, runtime_properties
from handoff.tools.manual_tables import compact, compact_html, compact_markdown, meaningful

DOC=PACKAGE_ROOT/'manual'


class TableClarity(unittest.TestCase):
    def test_empty_columns_and_whole_empty_rows_are_removed(self):
        headers,rows=compact(['Name','Nothing','Value'],[['A','-','Yes'],['','','']])
        self.assertEqual(headers,['Name','Value'])
        self.assertEqual(rows,[['A','Yes']])

    def test_unverified_is_meaningful_and_must_not_be_hidden(self):
        self.assertEqual(compact(['Status'],[['unverified']]),(['Status'],[['unverified']]))
        self.assertFalse(meaningful('<code>-</code>'))

    def test_markdown_escaped_pipes_and_html_survive(self):
        text='| Name | Empty | Syntax |\n| --- | --- | --- |\n| Item | - | A\\|B |\n'
        self.assertEqual(compact_markdown(text),'| Name | Syntax |\n| --- | --- |\n| Item | A\\|B |\n')
        text='<table><thead><tr><th>Name</th><th>Empty</th></tr></thead><tbody><tr><td><code>A</code></td><td>-</td></tr></tbody></table>'
        self.assertIn('<td><code>A</code></td>',compact_html(text))
        self.assertNotIn('<th>Empty',compact_html(text))

    def test_generated_tables_have_no_empty_columns_or_rows(self):
        for file in DOC.glob('*.html'):
            for table in re.findall(r'<table\b[^>]*>.*?</table>',file.read_text(),re.S):
                headers=re.findall(r'<th\b[^>]*>(.*?)</th>',table,re.S)
                rows=[re.findall(r'<td\b[^>]*>(.*?)</td>',row,re.S) for row in re.findall(r'<tbody>(.*?)</tbody>',table,re.S)[0].split('</tr>') if '<td' in row]
                self.assertLessEqual(len(headers),4,(file,headers))
                for i,header in enumerate(headers):self.assertTrue(any(meaningful(row[i]) for row in rows),(file,header))
                self.assertTrue(all(any(meaningful(cell) for cell in row) for row in rows),file)


class GuideClarity(unittest.TestCase):
    def test_images_are_local_real_files_with_descriptions(self):
        images=[]
        for file in DOC.glob('*.html'):
            for tag in re.findall(r'<img\b[^>]*>',file.read_text()):
                src=re.search(r'src="([^"]+)"',tag)[1]
                alt=re.search(r'alt="([^"]+)"',tag)[1]
                self.assertGreater(len(alt),30)
                self.assertTrue((DOC/src).is_file(),src)
                self.assertNotIn('..',Path(src).parts)
                images.append(src)
        self.assertEqual(len(set(images)),5)

    def test_installation_does_not_claim_absent_oca_controls(self):
        if 'oca_scale' not in runtime_properties():
            self.assertIn('does not expose',chapters()['oca.html'])
            self.assertNotIn('<td>Padding</td>',chapters()['oca.html'])

    def test_extended_build_controls_use_actual_defaults(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'runtime.py'
            path.write_text("class AdditionalExport:\n oca_scale: FloatProperty(default=100.0)\n oca_write_json: BoolProperty(default=False)\n oca_padding: IntProperty(default=1)\n")
            with patch.dict(os.environ,{'HANDOFF_DOC_RUNTIME_SOURCE':str(path)}):
                html=chapters()['oca.html']
            self.assertNotIn('<td>Write Spine JSON</td>',html)
            self.assertIn('hidden legacy setting',html)
            self.assertIn('<td>Scale</td><td>100%</td>',html)
            self.assertIn('<td>Padding</td><td>1 px</td>',html)

    def test_svg_reference_is_optional_and_first_export_is_sequential(self):
        html=(DOC/'vectors.html').read_text()
        self.assertIn('<details id="conversion-policy">',html)
        self.assertIn('<ol class="steps">',(DOC/'MANUAL.html').read_text())
        self.assertIn('Font',(DOC/'fonts.html').read_text())
