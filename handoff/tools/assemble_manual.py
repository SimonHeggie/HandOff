"""Generate offline topic pages from the XML registries used by the exporter.

Run standalone with Python 3.13 after generate_manual.py, or imported by it.
No Markdown viewer, third-party parser or internet required.
"""

# Standalone developer tools load the package worker namespace without Blender.
if __package__ in (None, ''):
    import runpy
    from pathlib import Path as _ToolPath
    _tool_root = _ToolPath(__file__).resolve().parents[1]
    runpy.run_path(str(_tool_root/'worker.py'), run_name='handoff_tool_bootstrap')
    __package__ = _tool_root.name + '.tools'
from pathlib import Path
from html import escape as esc
from .workflow_notes import as_html
import xml.etree.ElementTree as ET
import re

root=Path(__file__).resolve().parents[1] / 'compatibility'
import sys
sys.path.insert(0, str(root.parent))
from ..branding import VERSION, NAME as BRAND_NAME, SUBTITLE as BRAND_SUBTITLE, TAGLINE as BRAND_TAGLINE, OVERVIEW as BRAND_OVERVIEW

product=esc(BRAND_NAME)
version=VERSION
import os
out=Path(os.environ.get('HANDOFF_DOC_OUTPUT') or root.parent/'manual')
tags=ET.parse(root/'tags.xml').getroot()
blends=ET.parse(root/'blend_modes.xml').getroot()
behaviors=sorted(tags.findall('./behaviors/behavior'),key=lambda b:int(b.get('rank')))
modes=sorted(blends.findall('./modes/mode'),key=lambda x:int(x.get('rank')))
sources={x.get('id'): x for x in tags.findall('./sources/source')}
profiles={'spine':'Spine','generator':'Photoshop Generator','oca':'OCA / Krita'}
assert tags.get('schema')=='explicit-tag-mapping-v1'
assert len(behaviors)==26 and len(modes)==111


def e(t):return esc(str(t if t is not None else '-'),quote=True)
def code(t):return f'<code>{e(t)}</code>' if t not in (None,'','-') else '<span class="muted">-</span>'
def badge(t):
    t=t or 'none';return f'<span class="chip chip-{e(t)}">{e(t)}</span>'
def desc(t):return e(t).replace('\n','<br>')

def profile_syntax(b,profile):
    for x in b.findall('./target'):
        if x.get('profile')==profile:
            return code(x.get('syntax'))
    return '<span class="muted">-</span>'

def table(headers, rows, cls=''):
    th=''.join('<th scope="col">'+e(x)+'</th>' for x in headers)
    body=''.join('<tr>'+''.join('<td>'+val+'</td>' for val in row)+'</tr>' for row in rows)
    return f'<div class="table-wrap {cls}"><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'

quick=[]
for b in behaviors:
    quick.append([f'<a href="#tag-{e(b.get("id"))}">{e(b.get("label"))}</a>',
            profile_syntax(b,'spine'), profile_syntax(b,'generator'),profile_syntax(b,'oca')])
quick_table=table(['Function - most common first','Spine','Photoshop Generator','OCA / Krita'],quick,'tag-quick')

beh_sections=[]
for b in behaviors:
    targets=b.findall('./target')
    rows=[]
    for t in targets:
        rows.append([f'<strong>{e(profiles.get(t.get("profile"), t.get("profile")))}</strong>',
                     badge(t.get('equivalence')),code(t.get('syntax')),
                     desc(t.get('note'))])
    author=b.find('./authoring');caution=b.findtext('./caution')
    note=(f'<p><strong>Blender authoring:</strong> {code(author.get("syntax"))}</p>' if author is not None else '')
    if caution: note+=f'<p class="caution"><strong>Caution:</strong> {desc(caution)}</p>'
    beh_sections.append(f'''<section class="rule" id="tag-{e(b.get('id'))}">
<h3><span class="num">{e(b.get('rank'))}</span> {e(b.get('label'))}</h3>
<p>{desc(b.get('description'))} <span class="muted">Scope: {e(b.get('scope'))}.</span></p>
{table(['Destination','Support','Actual tag / syntax','Notes'],rows)}
{note}</section>''')

source_rules=tags.findall('./sourceTokens/token')
srcrows=[]
for t in sorted(source_rules,key=lambda r:(int(next((b.get('rank') for b in behaviors if b.get('id')==r.get('behavior')),'999')),r.get('profile',''),r.get('template',''))):
    srcrows.append([code(t.get('template')),e(t.get('profile')),f'<a href="#tag-{e(t.get("behavior"))}">{e(t.get("behavior"))}</a>',e(t.get('scope'))])

grammar_rows=[]
for t in tags.findall('./generatorGrammar/rule'):
    grammar_rows.append([e(t.get('profile')),code(t.get('example')),e(t.get('id')),desc(t.get('description'))])

# Keep the long tail of blend modes available without making the page endless.
mode_rows=[]
for m in modes:
    apps={a.get('id'):a for a in m.findall('app')}
    ae=apps.get('after-effects');ps=apps.get('photoshop')
    ps_val=code(ps.get('name')) if ps is not None else '<span class="muted">No vetted mapping</span>'
    ae_val=code(ae.get('name')) if ae is not None else '<span class="muted">No vetted mapping</span>'
    if ae is not None and ae.get('status')=='approximation': ae_val+=' '+badge('approximation')
    mode_rows.append([code(m.get('oca')),code(m.get('krita')),ps_val,ae_val])

from .paginate_manual import generate_pages
source_table=table(['Authored token','Origin','Function','Scope'],srcrows)
generate_pages(out,'','',beh_sections,source_table)
print('Generated manual from',len(behaviors),'tag functions and',len(modes),'blend modes')
