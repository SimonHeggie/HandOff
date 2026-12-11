"""Generate the artist-facing offline manual from XML-backed reference material.

The tag and blend registries are read-only inputs. Topic assignment changes only
where the documented functions appear, never their order or mapping.
"""

# Standalone developer tools load the package worker namespace without Blender.
if __package__ in (None, ''):
    import runpy
    from pathlib import Path as _ToolPath
    _tool_root = _ToolPath(__file__).resolve().parents[1]
    runpy.run_path(str(_tool_root/'worker.py'), run_name='handoff_tool_bootstrap')
    __package__ = _tool_root.name + '.tools'
from pathlib import Path
from html import escape
import re
import xml.etree.ElementTree as ET
from .workflow_notes import TOPICS, _inline_html
from ..branding import NAME, VERSION


OPERATIONS = ('exclude', 'reference', 'merge', 'group', 'hidden', 'folder')
GENERATOR = ('asset-format', 'asset-multiple', 'asset-scale', 'asset-dimensions', 'asset-quality', 'asset-depth')
SPINE = ('slot', 'bone', 'skin', 'mesh', 'attachment-path', 'trim', 'padding', 'rotation', 'origin', 'overlay', 'child-bones', 'child-slots', 'group-pattern')
SUFFIXES = ('blend',)
from .manual_content import PAGES, chapters, vectors, runtime_properties, runtime_version, writer_blend_rows
from .manual_tables import compact, compact_html
VERSION=runtime_version() or VERSION



def _topic(entries):
    output = []
    for kind, value in entries:
        output.append('<pre><code>' + escape(value) + '</code></pre>' if kind == 'code' else '<p>' + _inline_html(value) + '</p>')
    return ''.join(output)


def _markup_table(headers, rows, css_class=''):
    headers, rows = compact(headers, rows)
    if not headers: return ''
    heads=''.join('<th scope="col">'+escape(str(x))+'</th>' for x in headers)
    body=''.join('<tr>'+''.join('<td>'+v+'</td>' for v in row)+'</tr>' for row in rows)
    return '<div class="table-wrap '+css_class+'"><table><thead><tr>'+heads+'</tr></thead><tbody>'+body+'</tbody></table></div>'


def _syntax(entry):
    if entry is None: return '<span class="muted">-</span>'
    syntax=entry.get('syntax')
    if not syntax:
        return '<span class="muted">metadata</span>' if entry.get('equivalence')=='metadata' else '<span class="muted">-</span>'
    note = ' <small>(approx.)</small>' if entry.get('equivalence')=='approximation' else ''
    return '<code>'+escape(syntax)+'</code>'+note


def _rules(identifiers, fragments):
    parts=[]
    for ident in identifiers:
        content=fragments[ident]
        content=re.sub(r'<span class="num">[^<]+</span>\s*', '',content)
        # All 26 behaviour titles and compatibility data come from tags.xml.
        parts.append(content)
    return ''.join(parts)


def previous_next(filename):
    index = next(i for i,p in enumerate(PAGES) if p[0] == filename)
    links=[]
    if index: links.append('<a rel="prev" href="'+PAGES[index-1][0]+'">Previous: '+escape(PAGES[index-1][1])+'</a>')
    if index+1<len(PAGES): links.append('<a rel="next" href="'+PAGES[index+1][0]+'">Next: '+escape(PAGES[index+1][1])+'</a>')
    return '<nav class="page-turn" aria-label="Chapter navigation">'+' '.join(links)+'</nav>'


def readable_css():
    return """:root{color-scheme:light dark;--bg:#111923;--panel:#192330;--fg:#edf2f6;--muted:#b9c6d3;--accent:#86d8c7;--line:#3b4b5c;--sub:#253646}
+*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:18px/1.65 system-ui,sans-serif}a{color:var(--accent);text-underline-offset:.18em}a:focus-visible,summary:focus-visible{outline:3px solid var(--accent);outline-offset:4px}.layout{display:grid;grid-template-columns:260px minmax(0,1fr);max-width:1500px;margin:auto}.sidebar{position:sticky;top:0;height:100vh;overflow:auto;background:var(--panel);padding:1.5rem}.brand{font-size:1.7rem;font-weight:800}.sidebar a{display:block;padding:.3rem .65rem;text-decoration:none;font-size:.9rem}.content{min-width:0;padding:2.5rem clamp(1rem,4vw,4rem)}main{max-width:940px}.lead{font-size:1.18rem;max-width:65ch}p,li{max-width:75ch}h1{font-size:clamp(2rem,4vw,2.8rem);line-height:1.15;margin:.3rem 0 1.5rem}h2{font-size:1.45rem;line-height:1.3;margin-top:2.4rem}h3{font-size:1.15rem;margin-top:1.7rem}.eyebrow,figcaption,.footer{font-size:.88rem;color:var(--muted)}.outcome,.info{padding:1rem 1.2rem;background:var(--sub);border-left:4px solid var(--accent);border-radius:6px;margin:1.5rem 0}.steps{padding-left:1.8rem}.steps li{padding-left:.4rem;margin:1rem 0}.table-wrap{max-width:100%;overflow-x:auto;margin:1.5rem 0}table{width:100%;border-collapse:collapse;font-size:.9rem;line-height:1.45}th,td{text-align:left;vertical-align:top;padding:.75rem;border-bottom:1px solid var(--line);overflow-wrap:anywhere}th{background:var(--sub)}td:first-child{font-weight:600}code{background:var(--sub);padding:.08rem .25rem;border-radius:3px;overflow-wrap:anywhere}pre{background:var(--panel);padding:1rem;overflow:auto}pre code{background:none}details{margin:1.5rem 0;padding:1rem 1.2rem;background:var(--panel);border:1px solid var(--line);border-radius:8px}summary{cursor:pointer;font-weight:650}details[open]>summary{margin-bottom:1rem}figure{margin:2rem 0}figure img{display:block;width:100%;height:auto;border:1px solid var(--line);border-radius:10px}figcaption{margin-top:.65rem}.page-turn{display:flex;justify-content:space-between;gap:1rem;flex-wrap:wrap;border-top:1px solid var(--line);margin-top:3rem;padding-top:1.5rem}.footer{border-top:1px solid var(--line);margin-top:2rem;padding-top:1.2rem}.chip{font-size:.8rem;color:var(--muted)}.caution{border-left:3px solid #e6bd71;padding-left:1rem}h2,h3,section,details{scroll-margin-top:1.5rem}.muted{color:var(--muted)}.mobile-nav{display:none}@media(max-width:900px){.layout{display:block}.sidebar{display:none}.content{padding:1.25rem}.mobile-nav{display:block}.mobile-nav a{display:block;padding:.3rem 0}body{font-size:17px}}@media(prefers-reduced-motion:reduce){*{scroll-behavior:auto!important}}@media print{.sidebar,.mobile-nav,.page-turn{display:none}.layout{display:block}body{background:white;color:black}.content{padding:0}details{break-inside:avoid}a{color:inherit}figure img{max-height:100mm;object-fit:contain}}
+""".replace('\n+','\n')


def generate_pages(out, combined_html, stylesheet, behavior_sections, source_table):
    out=Path(out)
    root=Path(__file__).resolve().parents[1]/'compatibility'
    tags=ET.parse(root/'tags.xml').getroot()
    blends=ET.parse(root/'blend_modes.xml').getroot()
    behaviors=sorted(tags.findall('./behaviors/behavior'), key=lambda e:int(e.get('rank')))
    fragments={}
    for fragment in behavior_sections:
        hit=re.search(r'<section[^>]*id="tag-([^" ]+)"', fragment)
        if hit:fragments[hit.group(1)]=fragment
    assert len(behaviors)==len(fragments)==26
    assert set(fragments)==set(OPERATIONS+GENERATOR+SPINE+SUFFIXES)

    # The cross-format matrix follows tags.xml's authored common-function order.
    destinations=('spine','generator','oca')
    rows=[]
    for behavior in behaviors:
        ident=behavior.get('id')
        dest=next((page for group,page in ((OPERATIONS,'tags-operations.html'), (GENERATOR,'generator.html'), (SPINE,'tags-spine.html'), (SUFFIXES,'exr-suffixes.html')) if ident in group),None)
        mapping={t.get('profile'):t for t in behavior.findall('target')}
        rows.append([f'<a href="{dest}#tag-{escape(ident)}">{escape(behavior.get("label"))}</a>']
                    + [_syntax(mapping.get(profile)) for profile in destinations])
    matrix=_markup_table(['Function', 'Spine PSD', 'Photoshop Generator', 'OCA / Krita'],rows,'tag-quick')

    # Exact tokens remain accessible as an appendix. They do not replace the
    # side-by-side cross-ecosystem matrix.
    token_links={ident:page for ids,page in ((OPERATIONS,'tags-operations.html'),(GENERATOR,'generator.html'),(SPINE,'tags-spine.html'),(SUFFIXES,'exr-suffixes.html')) for ident in ids}
    for ident,page in token_links.items():
        source_table=source_table.replace('href="#tag-'+ident+'"', 'href="'+page+'#tag-'+ident+'"')
    token_index='<details id="token-index"><summary>Exact recognised tokens</summary>'+source_table+'</details>'

    # Preserve source names and equivalences in the detailed pages, removing
    # numeric badges that previously divided reference sections arbitrarily.
    pages={
      'psd.html': ('<section class="chapter" id="psd-color"><h2>PSD and PSB colour handling</h2>'+_topic(TOPICS[3][1])+'</section>'),
      'tags.html': ('<section class="chapter" id="tags"><h2>Tag compatibility across formats</h2><p>Functions are ordered by shared workflow purpose. Cells show the authored syntax used by each destination; metadata entries are stored as document properties. A dash indicates that no direct syntax is available.</p>'
                   +matrix+'<h3 id="token-notes">Exact source tokens</h3><p>{product} matches recognised tokens from its compatibility registry. Parameterised tokens contain a value field.</p>'+token_index+'</section>'),
      'tags-operations.html': ('<section class="chapter" id="operations"><h2>Group and export directives</h2><p>{product} reads the supported Collection and output-name directives when assembling the export. The detailed entries below show how the same functions are represented in Spine, Photoshop Generator and OCA.</p>'
                   +_topic(TOPICS[2][1])+_rules(OPERATIONS,fragments)+'</section>'),
      'tags-spine.html': ('<section class="chapter" id="spine-tags"><h2>Spine directives</h2><p>The bracketed tokens in this section are interpreted by the Spine PSD importer. {product} applies the corresponding conversion only when the destination selects Spine compatibility.</p>'
                   +_rules(SPINE,fragments)+'</section>'),
      'generator.html': ('<section class="chapter" id="generator"><h2>Photoshop Generator</h2><p>Photoshop Generator uses layer and group filenames to specify image assets. Select Generator tag compatibility for destinations that require that syntax.</p>'
                    +_rules(GENERATOR,fragments)+'</section>'),
      'exr-suffixes.html': ('<section class="chapter" id="suffixes"><h2>EXR-style dot suffixes</h2><p>{product} accepts dot suffixes on authored names, including blend modes such as <code>.add</code> and <code>.multiply</code>. They use a dot-separated naming pattern familiar from OpenEXR channels. Their behaviour is defined by {product}.</p>'
                    +_topic(TOPICS[1][1])
                    +'<h3 id="blend-rules">Blend-mode authoring and conversion</h3>'+_rules(SUFFIXES,fragments)
                    +'<h3 id="blend-common">Blend-mode compatibility</h3><p>The main table is read from HandOff’s actual writer mappings. The optional reference compares OCA, Krita and Photoshop names. Blend-mode calculations and colour handling can vary between applications.</p>'),
      'openexr.html': ('<section class="chapter" id="exr"><h2>OpenEXR channels and passes</h2><p>OpenEXR stores named image channels, conventionally grouped using <code>Layer.Channel</code>. The <a href="exr-suffixes.html">{product} dot suffixes</a> are interpreted during layered-document export.</p></section>'),
      'sources.html': ('<section class="chapter" id="credits"><h2>Sources and credits</h2><ul>'+''.join('<li><a href="'+escape(s.get('url',''),quote=True)+'">'+escape(s.get('by',''))+'</a>: '+escape(s.get('title',''))+'</li>' for s in tags.findall('./sources/source'))+'</ul></section>'),
    }

    mode_rows=[]
    for mode in sorted(blends.findall('./modes/mode'),key=lambda x:int(x.get('rank'))):
        apps={a.get('id'):a for a in mode.findall('app')}
        ps=apps.get('photoshop');ae=apps.get('after-effects')
        ae_label=ae.get('name') if ae is not None else None
        if ae is not None and ae.get('status')=='approximation':ae_label=(ae_label or '')+' (approx.)'
        def cell(v):return '<code>'+escape(v)+'</code>' if v else '<span class="muted">-</span>'
        mode_rows.append([cell(mode.get('oca')),cell(mode.get('krita')),cell(ps.get('name') if ps is not None else None)])
    assert len(mode_rows)==111
    blend_headers=['OCA', 'Krita', 'Photoshop']
    from ..core.policy import capabilities
    features=list(capabilities().values())
    pages['exr-suffixes.html'] += (
        '<h3 id="vse-multiply">VSE-only temporary Multiply substitution</h3>'
        '<p>Blender’s VSE Multiply can remove artwork in lower channels. HandOff sets '
        'the native strip to Darken and retains the authored Multiply mode for other formats. '
        'Darken can change the overlap and lose foreground over transparency. '
        'See <a href="https://projects.blender.org/blender/blender/issues/160912">Blender issue #160912</a> '
        'and <a href="https://projects.blender.org/blender/blender/pulls/162854">proposed fix #162854</a>.</p>'
        '<h3 id="add-light">Add-mode layers and added light</h3>'
        '<p>Blender renders added light over a transparent background as colour with no alpha, which a '
        'PNG or PSD layer cannot store on its own. This happens for a View Layer whose drawn Grease Pencil '
        'layers all use the Add blend, and for a View Layer name ending in <code>.add</code>. HandOff '
        'captures that light over black, then stores it with alpha taken from its brightness.</p>'
        '<p>The View Layer name sets how the layer blends in the exported file. Add between Grease Pencil '
        'layers only builds the drawing inside its View Layer, so <code>Shine.overlay</code> is exported as '
        'Overlay. Without a blend name, Add light is exported as Add: Linear Dodge (Add) in PSD, '
        '<code>add</code> in OCA and Add in Blend Baked. Scene Contents and OpenEXR keep the original '
        'light.</p>'
        '<p class="caution"><strong>Caution:</strong> 8-bit and 16-bit PNG, PSD and OCA files store display '
        'values from 0 to 1. Light brighter than the view transform can show is clipped there. Use OpenEXR '
        'or Scene Contents to keep values above 1.0.</p>')
    pages['exr-suffixes.html']+=_markup_table(['Blend','OCA output','PSD/PSB output'],writer_blend_rows())
    pages['exr-suffixes.html']+='<details id="blend-extended"><summary>Additional blend modes ('+str(len(mode_rows))+')</summary>'+_markup_table(blend_headers,mode_rows)+'</details></section>'

    exr=tags.find('exrConventions')
    assert exr is not None
    pages['openexr.html']=pages['openexr.html'].replace('</section>',
        '<h3 id="exr-channels">Channel names</h3>'+
        _markup_table(['Channel','Category','Meaning','Status'],[[ '<code>'+escape(c.get('name',''))+'</code>',escape(c.get('kind','')),escape(c.get('meaning','')),escape(c.get('status',''))] for c in exr.findall('./channels/channel')])+
        '<h3 id="exr-patterns">Layer and channel patterns</h3>'+
        _markup_table(['Pattern','Meaning'],[[ '<code>'+escape(p.get('syntax',''))+'</code>',escape(p.get('meaning',''))] for p in exr.findall('./patterns/pattern')])+
        '<h3 id="exr-passes">Blender render passes</h3>'+
        _markup_table(['Category','Pass'],[[escape(p.get('category','')),'<code>'+escape(p.get('name',''))+'</code>'] for p in exr.findall('./blenderPasses/pass')])+
        '</section>')

    pages['sources.html'] += '<section id="example-credits"><h2>Visual examples</h2><p>Hatshepsut project exports were supplied by Simon Heggie. Documentation diagrams and the forearm animation example use that actual exported artwork. Diagrams are labelled as diagrams. These illustrations do not change the artwork’s licence.</p></section>'
    pages.update(chapters())
    pages['vectors.html'] = vectors(features)
    pages['tags-spine.html'] = pages['tags-spine.html'].replace('<h2>Spine directives</h2>', '<h2>Spine naming compatibility</h2><div class="outcome">Optional reference for another application. HandOff does not export a Spine skeletal rig.</div>')
    pages['tags-spine.html'] += '<section><h2>Shared cut-out preparation</h2><p>See <a href="cutouts.html">Cut-out artwork and animation</a> for asset bounds, placement and frame reuse. These are shared workflow concepts, not a native Spine rig exporter.</p></section>'
    pages['generator.html'] = pages['generator.html'].replace('<h2>Photoshop Generator</h2>', '<h2>Photoshop Generator names</h2><div class="outcome">Optional naming compatibility. HandOff does not run Photoshop Generator; Photoshop interprets these expressions after opening the document.</div>')
    pages['exr-suffixes.html'] = pages['exr-suffixes.html'].replace('<h2>EXR-style dot suffixes</h2>', '<h2>Layer blend modes</h2>')
    pages['exr-suffixes.html'] = pages['exr-suffixes.html'].replace('<h3 id="blend-common">Blend-mode compatibility</h3>', '<h3 id="blend-common">Blend-mode compatibility reference</h3><p><strong>The table below lists the modes this writer maps.</strong> The larger cross-application table is a reference, not a list of modes HandOff writes. Check the target document and conversion notices.</p>')
    labels={file:(title,section) for file,title,section in PAGES}
    known=set(labels)
    # Remove old numeric-partition pages, now replaced by subject pages.
    for obsolete in ('tags-2.html','tags-3.html','tag-tokens.html','blends.html'):
        (out/obsolete).unlink(missing_ok=True)

    stylesheet = readable_css()
    css=stylesheet+'''
.sidebar a.page-link.current{background:var(--sub);font-weight:750;border-left:3px solid var(--accent)}
.sidebar a.section-link{font-size:.83rem;padding:.14rem .7rem .14rem 1.3rem;color:var(--muted)}
.sidebar a.section-link.active{background:var(--sub);color:var(--accent);font-weight:750;border-left:3px solid var(--accent)}
.sidebar .small-head{display:block;margin-top:1rem;font-size:.72rem;color:var(--muted);font-weight:700;text-transform:uppercase;letter-spacing:.07em}
.sidebar .page-category{display:block;margin-top:1.1rem;margin-left:.65rem;color:var(--muted);font-size:.72rem;font-weight:700;text-transform:uppercase;letter-spacing:.05em}
.mobile-nav{display:none}@media(max-width:900px){.mobile-nav{display:block;margin:1rem 0}.mobile-nav a{margin-right:1rem;display:inline-block}}
'''
    script='''<script>(function(){
 const links=[...document.querySelectorAll('a.section-link')];
 const targets=links.map(a=>document.getElementById(a.hash.slice(1)));
 function update(){let selected=-1;for(let i=0;i<targets.length;i++){if(targets[i]&&targets[i].getBoundingClientRect().top<=innerHeight*.33)selected=i}
 if(selected<0&&targets.length)selected=0;links.forEach((a,i)=>{a.classList.toggle('active',i===selected);if(i===selected)a.setAttribute('aria-current','location');else a.removeAttribute('aria-current')})}
 addEventListener('scroll',update,{passive:true});addEventListener('hashchange',update);addEventListener('load',update);update();
})();</script>'''
    for filename,_,_ in PAGES:
        content=compact_html(pages[filename])
        page_nav=[];last_group=None;advanced_open=False
        for target,label,group in PAGES:
            if group!=last_group:
                if advanced_open:
                    page_nav.append('</details>');advanced_open=False
                if group=='Advanced reference':
                    page_nav.append('<details class="advanced-nav"'+(' open' if labels[filename][1]==group else '')+'><summary>Advanced reference</summary>');advanced_open=True
                page_nav.append('<span class="page-category">'+escape(group)+'</span>');last_group=group
            page_nav.append('<a class="page-link'+(' current' if target==filename else '')+'" href="'+target+'">'+escape(label)+'</a>')
        if advanced_open:page_nav.append('</details>')
        headings=re.findall(r'<(?:section|h2|h3|details)\b[^>]*\bid="([^"]+)"[^>]*>(?:\s*<[^>]+>)*',content)
        section_names={b.get('id'):b.get('label') for b in behaviors}
        sections=[]
        for anchor in dict.fromkeys(headings):
            title=section_names.get(anchor[4:]) if anchor.startswith('tag-') else None
            if not title:title=anchor.replace('-', ' ').capitalize()
            if anchor=='blend-common':title='Blend modes'
            if anchor=='token-index':title='Exact tokens'
            sections.append('<a class="section-link" href="#'+escape(anchor)+'">'+escape(title)+'</a>')
        nav=''.join(page_nav)+'<span class="small-head">On this page</span>'+''.join(sections)
        mobile=''.join('<a href="'+target+'">'+escape(label)+'</a>' for target,label,_ in PAGES)
        title=labels[filename][0]
        html=('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
              '<title>{product} | '+escape(title)+'</title><style>'+css+'</style></head>'
              '<body><div class="layout"><aside class="sidebar"><div class="brand">{product}</div><small>User Manual | v{version}</small><nav aria-label="Manual pages">'+nav+'</nav></aside>'
              '<div class="content"><main><div class="eyebrow">{product} documentation</div><h1>'+escape(title)+'</h1>'
              '<details class="mobile-nav"><summary>Choose a chapter</summary>'+mobile+'</details>'+content+previous_next(filename)+
              '<footer class="footer">{product} v{version} Alpha. Controls follow this documentation build’s source. <a href="sources.html">Sources and credits</a>.</footer></main></div></div>'+script+'</body></html>')
        (out/filename).write_text(html.replace('{product}',escape(NAME)).replace('{version}',VERSION),encoding='utf-8')
    # Searchable Markdown index without an outdated alternative full manual.
    (out/'MANUAL.md').write_text('# '+NAME+' User Manual\n\nOffline HTML pages:\n\n'+
        '\n'.join('- ['+title+']('+file+')' for file,title,_ in PAGES)+'\n\n'+
        'The compatibility page compares functions across supported destinations.\n',encoding='utf-8')
    print('Generated',len(PAGES),'topical HTML pages from unchanged XML registries')
    for name,title,anchor in [('OCA_CONTROLS.md','OCA destination controls','oca-controls'),('OCA_VECTORS.md','OCA artwork representations','oca-export'),('OCA_AUTHORING.md','OCA authoring and compatibility','oca-controls')]:
        (out/name).write_text('# '+title+'\n\nRead [Animation (.OCA)](oca.html#'+anchor+') for the controls and limitations in this build.\n\nThe canonical chapter is generated from actual source properties; saved settings may differ from defaults.\n', encoding='utf-8')
