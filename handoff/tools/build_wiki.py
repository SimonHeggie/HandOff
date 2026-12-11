#!/usr/bin/env python3
"""Build the GitHub Wiki mirror of HandOff's user manual.

Source of truth: handoff/manual/*.html and handoff/manual/contents.json, both
written by tools/build_manual.py. Wiki pages are generated, never edited.

Dependencies: beautifulsoup4==4.14.3, markdownify==1.2.2.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
from markdownify import MarkdownConverter

WIKI = 'https://github.com/SimonHeggie/HandOff/wiki'
REPOSITORY = 'https://github.com/SimonHeggie/HandOff'
RAW = 'https://raw.githubusercontent.com/wiki/SimonHeggie/HandOff/'
HOME_SOURCE = 'MANUAL.html'

# Wiki pages from earlier manuals. The wiki sync never deletes pages, so each
# old address keeps a short page pointing to where its content lives now.
MOVED = {
    'Getting-started': ('first-export.html', ''),
    'Choose-a-format': ('MANUAL.html', 'what-you-get'),
    'Collection-hierarchy': ('layers.html', ''),
    'Group-and-export-directives': ('naming-tags.html', ''),
    'EXR-suffixes-and-blending': ('blend-modes.html', ''),
    'Cut-out-artwork': ('animation.html', ''),
    'OCA-export': ('oca.html', ''),
    'SVG-and-vector-artwork': ('vectors.html', ''),
    'Font-delivery': ('vectors.html', 'fonts'),
    'Fonts': ('vectors.html', 'fonts'),
    'Recovery-and-troubleshooting': ('troubleshooting.html', ''),
    'Retry-and-troubleshooting': ('troubleshooting.html', ''),
    'PSD-and-PSB-colour': ('psd.html', 'colour'),
    'Tag-compatibility': ('naming-tags.html', 'other-apps'),
    'Spine-directives': ('naming-tags.html', 'matrix'),
    'Photoshop-Generator': ('naming-tags.html', 'generator-syntax'),
    'OpenEXR-channels': ('images.html', 'exr'),
    'Layer-tag-reference': ('naming-tags.html', ''),
    'Blend-mode-reference': ('blend-modes.html', 'names'),
    'OCA-controls': ('oca.html', 'options'),
    'OCA-vector-artwork': ('oca.html', 'vectors'),
    'OCA-authoring': ('oca.html', 'authoring'),
}


def slug(title: str) -> str:
    return re.sub(r'[^A-Za-z0-9]+', '-', title).strip('-')


def chapters(source_dir: Path) -> list[dict]:
    pages = json.loads((source_dir / 'contents.json').read_text(encoding='utf-8'))
    for page in pages:
        page['slug'] = 'Home' if page['file'] == HOME_SOURCE else slug(page['title'])
    return pages


class WikiConverter(MarkdownConverter):
    def convert_figcaption(self, el, text, parent_tags):
        return '\n\n*' + text.strip() + '*\n\n'


def converted_href(value: str, links: dict[str, str]) -> str:
    """Turn links between chapters into wiki links."""
    if not value or value.startswith('#'):
        return value
    parts = urlsplit(value)
    if parts.scheme or parts.netloc or value.startswith('//'):
        return value
    fragment = f'#{parts.fragment}' if parts.fragment else ''
    target = links.get(Path(parts.path).name)
    if target:
        return f'{WIKI}/{target}{fragment}'
    return f'{REPOSITORY}/blob/main/handoff/manual/{parts.path}{fragment}'


def html_to_wiki(source: Path, title: str, links: dict[str, str]) -> str:
    html = BeautifulSoup(source.read_text(encoding='utf-8'), 'html.parser')
    main = html.find('main')
    if main is None:
        raise ValueError(f'{source}: missing main element')
    for element in main.select('nav, footer, h1'):
        element.decompose()
    for a in main.find_all('a', href=True):
        a['href'] = converted_href(a['href'], links)
    for img in main.find_all('img', src=True):
        relative = Path(img['src'])
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError(f'Unsafe image path: {relative}')
        if not (source.parent / relative).is_file():
            raise FileNotFoundError(source.parent / relative)
        img['src'] = RAW + relative.as_posix()
    # markdownify drops empty anchors, so keep every id with a placeholder and
    # restore it after conversion; chapters link to each other's sections.
    markers = {}
    for i, node in enumerate(main.find_all(id=True)):
        marker = f'HANDOFFWIKIANCHOR{i}TOKEN'
        markers[marker] = node['id']
        node.insert_before(html.new_string('\n\n' + marker + '\n\n'))
    result = WikiConverter(heading_style='ATX', bullets='-', table_infer_header=True,
                           escape_underscores=False, escape_asterisks=False).convert(str(main))
    for marker, anchor in markers.items():
        result = result.replace(marker, f'<a id="{anchor}"></a>')
    result = re.sub(r'\n{4,}', '\n\n\n', result).strip()
    # GitHub already shows the page name as its title; only pass a title to add a different heading.
    return (f'# {title}\n\n' if title else '') + result + '\n'


def render(source_dir: Path, output_dir: Path) -> None:
    source_dir = Path(source_dir).resolve()
    output_dir = Path(output_dir).resolve()
    if source_dir == output_dir or source_dir in output_dir.parents:
        raise ValueError('Wiki output must be outside the source manual')
    output_dir.mkdir(parents=True, exist_ok=True)
    pages = chapters(source_dir)
    links = {page['file']: page['slug'] for page in pages}
    titles = {page['file']: page['title'] for page in pages}
    for page in pages:
        title = 'HandOff user manual' if page['slug'] == 'Home' else ''
        text = html_to_wiki(source_dir / page['file'], title, links)
        if page['slug'] == 'Home':
            text += ('\n## Download\n\n[HandOff releases](' + REPOSITORY + '/releases). Install the release ZIP; '
                     "GitHub's source download does not include the add-on's dependencies.\n")
        (output_dir / (page['slug'] + '.md')).write_text(text, encoding='utf-8')
    for old, (file, anchor) in MOVED.items():
        if old in links.values():
            raise ValueError(f'Moved page {old} collides with a current chapter')
        target = f'{WIKI}/{links[file]}' + (f'#{anchor}' if anchor else '')
        (output_dir / (old + '.md')).write_text(
            f'# This page has moved\n\nSee [{titles[file]}]({target}).\n', encoding='utf-8')
    sidebar = '**[HandOff manual](Home)**\n\n'
    part = None
    for page in pages:
        if page['part'] != part:
            part = page['part']
            sidebar += f'\n**{part}**\n\n'
        sidebar += f'- [{page["title"]}]({page["slug"]})\n'
    (output_dir / '_Sidebar.md').write_text(sidebar, encoding='utf-8')
    (output_dir / '_Footer.md').write_text(
        '[Manual source](' + REPOSITORY + '/tree/main/handoff/manual) · [Report a documentation problem]('
        + REPOSITORY + '/issues)\n\nGenerated from the manual that ships with HandOff. '
        'It describes the controls in that version.\n', encoding='utf-8')
    shutil.copytree(source_dir / 'images', output_dir / 'images', dirs_exist_ok=True)
    # Reject unresolved links before this directory is offered for publication.
    for page in output_dir.glob('*.md'):
        text = page.read_text(encoding='utf-8')
        for target_slug, anchor in re.findall(re.escape(WIKI) + r'/([^\s)#]+)(?:#([^\s)]+))?', text):
            target = output_dir / (target_slug + '.md')
            if not target.is_file():
                raise ValueError(f'{page}: missing wiki target {target_slug}')
            if anchor and f'id="{anchor}"' not in target.read_text(encoding='utf-8'):
                raise ValueError(f'{page}: missing anchor {target_slug}#{anchor}')
        for image in re.findall(re.escape(RAW) + r'([^\s)"]+)', text):
            if not (output_dir / image).is_file():
                raise ValueError(f'{page}: missing image {image}')
    print('Generated wiki pages and copied verified image assets to', output_dir)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=Path('handoff/manual'))
    parser.add_argument('--output', type=Path, default=Path('.wiki-build'))
    args = parser.parse_args()
    render(args.source, args.output)
