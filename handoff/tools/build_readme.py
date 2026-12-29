"""Build the repository README from the manual's own sources, so the two cannot drift apart.

    python3 tools/build_readme.py /path/to/README.md

The README is a copy of the manual's About page (tools/manual_src/MANUAL.html). Links point at the online
manual's latest/ folder and pictures at handoff/manual/images in the repository."""
import re
import sys
from pathlib import Path

if __package__ in (None, ''):
    import runpy
    _root = Path(__file__).resolve().parents[1]
    runpy.run_path(str(_root / 'worker.py'), run_name='handoff_tool_bootstrap')
    __package__ = _root.name + '.tools'

from ..branding import NAME, GITHUB
from . import build_manual as manual

SITE = 'https://simonheggie.github.io/HandOff/'
LATEST = SITE + 'latest/'
VIDEO = 'https://odysee.com/@DigitalArtFreedom:6/HandOff-guide-v023:9'
# Chapters shown with their summary and one picture: a named picture from anywhere in the manual, or the chapter's first.
TOUR = (('layers.html', None), ('naming-tags.html', 'diagrams/tags.png'), ('vectors.html', 'screens/svg-inkscape.webp'),
        ('animation.html', 'diagrams/frame-reuse.png'), ('psd.html', 'screens/psd-timeline.webp'),
        ('blend.html', 'diagrams/blend-setups.png'), ('rig.html', 'screens/rig-atlas.webp'),
        ('passes.html', 'screens/passes-folder-psd.webp'), ('re-export.html', None))


def _section(body, ident):
    """The inner HTML of one <h2 id=...> section, without its heading."""
    match = re.search(r'<h2 id="%s">.*?</h2>(.*?)(?=<h2 |\Z)' % re.escape(ident), body, re.S)
    if not match:
        raise KeyError(ident)
    return match.group(1).strip()


def _figure(match):
    img = re.search(r'(<a [^>]*>)?<img[^>]*>(</a>)?', match.group(0))
    cap = re.search(r'<figcaption>(.*?)</figcaption>', match.group(0), re.S)
    if not img:
        return ''
    return '<p>' + img.group(0) + '</p>' + ('\n<p><em>' + cap.group(1) + '</em></p>' if cap else '')


def _github(html):
    """Manual HTML as GitHub shows it: plain tags, absolute links, repository image paths."""
    html = html.replace('{product}', NAME)
    html = re.sub(r'<figure[^>]*class="clip[^>]*>.*?</figure>', '', html, flags=re.S)
    html = re.sub(r'<figure.*?</figure>', _figure, html, flags=re.S)
    html = re.sub(r'<span class="exp">(.*?)</span>', r'(\1)', html)
    html = re.sub(r'<div class="table-wrap">(.*?)</div>', r'\1', html, flags=re.S)
    html = re.sub(r'<(div|p) class="(summary|lead|note)">(.*?)</\1>', r'<p>\3</p>', html, flags=re.S)
    html = re.sub(r' (class|scope|data-[a-z-]+)="[^"]*"', '', html)
    html = re.sub(r'href="(?!https?:|#|mailto:)([^"]+)"', lambda m: 'href="' + LATEST + m.group(1) + '"', html)
    html = re.sub(r'src="images/', 'src="handoff/manual/images/', html)
    return html.strip()


def _summary(body):
    match = re.search(r'<div class="summary">(.*?)</div>', body, re.S)
    return match.group(1) if match else ''


def _first_picture(body):
    for figure in re.finditer(r'<figure(?P<attrs>[^>]*)>.*?</figure>', body, re.S):
        if 'panel' in figure.group('attrs') or 'clip' in figure.group('attrs') or 'banner' in figure.group('attrs'):
            continue
        return figure.group(0)
    return ''


def build(target):
    about = manual._fragment('MANUAL.html')
    text = '<!-- Built by handoff/tools/build_readme.py: a copy of the manual\'s About page. Edit the manual, not this file. -->\n\n'
    Path(target).write_text(text + _github(about) + '\n', encoding='utf-8')
    return target


if __name__ == '__main__':
    print('Wrote', build(sys.argv[1]))
