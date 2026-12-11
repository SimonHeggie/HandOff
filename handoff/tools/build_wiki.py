#!/usr/bin/env python3
"""Build a navigable GitHub Wiki mirror from HandOff's existing manual.

Source of truth: handoff/manual/*.html and the two Markdown reference tables.
The generated pages are publication artifacts, never independently edited.

Dependencies: beautifulsoup4==4.14.3, markdownify==1.2.2.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from markdownify import MarkdownConverter
import shutil

WIKI = 'https://github.com/SimonHeggie/HandOff/wiki'
REPOSITORY = 'https://github.com/SimonHeggie/HandOff'
PAGES = [
 ('MANUAL.html','Getting-started','Your first export'),
 ('formats.html','Choose-a-format','Choose a format'),
 ('groups.html','Collection-hierarchy','Collections and layers'),
 ('tags-operations.html','Group-and-export-directives','Export directives'),
 ('exr-suffixes.html','EXR-suffixes-and-blending','Layer blend modes'),
 ('cutouts.html','Cut-out-artwork','Cut-out artwork and animation'),
 ('oca.html','OCA-export','Animation (.OCA)'),
 ('vectors.html','SVG-and-vector-artwork','Vector artwork (.SVG)'),
 ('fonts.html','Font-delivery','Deliver fonts'),
 ('recovery.html','Retry-and-troubleshooting','Retry and troubleshooting'),
 ('psd.html','PSD-and-PSB-colour','PSD and PSB stills and animation'),
 ('tags.html','Tag-compatibility','Naming compatibility'),
 ('tags-spine.html','Spine-directives','Spine naming reference'),
 ('generator.html','Photoshop-Generator','Photoshop Generator names'),
 ('openexr.html','OpenEXR-channels','OpenEXR channels'),
 ('sources.html','Sources-and-credits','Sources and credits'),
]
REFERENCE_PAGES = [('LAYER_TAGS.md','Layer-tag-reference','Layer-tag reference'),('BLEND_MODES.md','Blend-mode-reference','Blend-mode reference')]
LINKS={name:slug for name,slug,_ in PAGES+REFERENCE_PAGES}
LEGACY={'OCA-controls':'oca-controls','OCA-vector-artwork':'oca-export','OCA-authoring':'oca-controls'}


class WikiConverter(MarkdownConverter):
    def convert_details(self,el,text,parent_tags):
        return '\n\n<details>\n'+text.strip()+'\n\n</details>\n\n'
    def convert_summary(self,el,text,parent_tags):
        return '<summary>'+text.strip()+'</summary>\n\n'
    def convert_figcaption(self,el,text,parent_tags):
        return '\n\n*'+text.strip()+'*\n\n'


def md(value,**options):
    return WikiConverter(**options).convert(value)


def converted_href(value: str) -> str:
    """Turn relative chapter/document links into cross-wiki links."""
    if not value or value.startswith('#'):
        return value
    parts = urlsplit(value)
    if parts.scheme or parts.netloc or value.startswith('//'):
        return value
    # Manual chapter links are sibling filenames; keep fragment IDs unchanged.
    relative = Path(parts.path).name
    slug = LINKS.get(relative)
    if slug:
        return f'{WIKI}/{slug}' + (f'#{parts.fragment}' if parts.fragment else '')
    # Any non-wiki local reference stays linked to its canonical source in Git.
    return f'{REPOSITORY}/blob/main/handoff/manual/{parts.path}' + (f'#{parts.fragment}' if parts.fragment else '')


def html_to_wiki(source: Path, title: str) -> str:
    html = BeautifulSoup(source.read_text(encoding='utf-8'), 'html.parser')
    main = html.find('main')
    if main is None:
        raise ValueError(f'{source}: missing main element')
    for element in main.select('nav, footer, .eyebrow, h1, .mobile-nav'):
        element.decompose()
    for a in main.find_all('a',href=True):
        a['href'] = converted_href(a['href'])
    for img in main.find_all('img',src=True):
        relative=Path(img['src'])
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError(f'Unsafe image path: {relative}')
        if not (source.parent/relative).is_file():
            raise FileNotFoundError(source.parent/relative)
        img['src']='https://raw.githubusercontent.com/wiki/SimonHeggie/HandOff/'+relative.as_posix()
    # Retain all explicit HTML section/heading IDs, including those referenced
    # from other chapters. markdownify drops empty anchor elements, so insert
    # protected plaintext markers and restore them after conversion.
    markers = {}
    for i, node in enumerate(main.find_all(id=True)):
        marker = f'HANDOFFWIKIANCHOR{i}TOKEN'
        markers[marker] = node['id']
        node.insert_before(html.new_string('\n\n' + marker + '\n\n'))
    result = md(str(main), heading_style='ATX', bullets='-', table_infer_header=True,
                escape_underscores=False, escape_asterisks=False)
    for marker, anchorid in markers.items():
        result = result.replace(marker, f'<a id="{anchorid}"></a>')
    result = re.sub(r'\n{4,}', '\n\n\n', result).strip()
    return (f'# {title}\n\n'
            ''
            f'{result}\n')


def render(source_dir: Path, output_dir: Path) -> None:
    source_dir=Path(source_dir).resolve();output_dir=Path(output_dir).resolve()
    if source_dir==output_dir or source_dir in output_dir.parents:
        raise ValueError('Wiki output must be outside the source manual')
    output_dir.mkdir(parents=True,exist_ok=True)
    home='# HandOff manual\n\nMake one export first, then choose the chapter for your next task.\n\n'
    for title,rows in [('Start here',PAGES[:2]),('Organise artwork',PAGES[2:5]),('Export and recover',PAGES[5:10]),('Advanced reference',PAGES[10:])]:
        home+='## '+title+'\n\n'+''.join('- ['+label+']('+slug+')\n' for _,slug,label in rows)+'\n'
    home+='## Downloads\n\n[Installable HandOff releases]('+REPOSITORY+'/releases). Use the complete add-on ZIP; GitHub source archives do not install binary dependencies.\n'
    (output_dir/'Home.md').write_text(home)
    for name,slug,title in PAGES:
        (output_dir/(slug+'.md')).write_text(html_to_wiki(source_dir/name,title),encoding='utf-8')
    for name,slug,title in REFERENCE_PAGES:
        original=(source_dir/name).read_text()
        original=re.sub(r'\]\(([^)#]+\.(?:md|html))(#[^)]+)?\)',lambda m:']('+converted_href(m[1]+(m[2] or ''))+')',original)
        (output_dir/(slug+'.md')).write_text(original,encoding='utf-8')
    for slug,anchor in LEGACY.items():
        (output_dir/(slug+'.md')).write_text('# OCA reference\n\nSee [Animation (.OCA)]('+WIKI+'/OCA-export#'+anchor+') for the build-specific controls and limitations.\n')
    sidebar='**[HandOff manual](Home)**\n\n'
    for title,rows in [('Start',PAGES[:2]),('Organise',PAGES[2:5]),('Export / recover',PAGES[5:10]),('Advanced',PAGES[10:])]:
        sidebar+='**'+title+'**\n\n'+''.join('- ['+label+']('+slug+')\n' for _,slug,label in rows)+'\n'
    sidebar+='**Full references**\n\n'+''.join('- ['+title+']('+slug+')\n' for _,slug,title in REFERENCE_PAGES)
    (output_dir/'_Sidebar.md').write_text(sidebar)
    (output_dir/'_Footer.md').write_text('[Source manual]('+REPOSITORY+'/tree/main/handoff/manual) · [Report a documentation problem]('+REPOSITORY+'/issues)\n\nGenerated from the shared manual source. Controls depend on the installed build; format support is not universal reader validation.\n')
    shutil.copytree(source_dir/'images',output_dir/'images',dirs_exist_ok=True)
    # Reject unresolved links before this directory is offered for publication.
    for page in output_dir.glob('*.md'):
        text=page.read_text()
        for slug,anchor in re.findall(re.escape(WIKI)+r'/([^\s)#]+)(?:#([^\s)]+))?',text):
            target=output_dir/(slug+'.md')
            if not target.is_file():raise ValueError(str(page)+': missing wiki target '+slug)
            if anchor and ('id="'+anchor+'"') not in target.read_text():
                raise ValueError(str(page)+': missing anchor '+slug+'#'+anchor)
    print('Generated wiki pages and copied verified image assets to',output_dir)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path('handoff/manual'))
    parser.add_argument('--output', type=Path, default=Path('.wiki-build'))
    args = parser.parse_args()
    render(args.source,args.output)
