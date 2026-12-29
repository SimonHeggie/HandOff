"""Build the repository README from the manual's own sources, so the two cannot drift apart.

    python3 tools/build_readme.py /path/to/README.md

Run tools/build_manual.py first. Everything below the header comes from tools/manual_src: the About page,
the install steps, each chapter's summary and first picture, and the licence section. Links point at the
online manual's latest/ folder and pictures at handoff/manual/images in the repository."""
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
    img = re.search(r'<img[^>]*>', match.group(0))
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
    bodies = {file: manual._fragment(file) for file, _, _ in manual.PAGES}
    titles = {file: title for file, title, _ in manual.PAGES}
    about, install, credits = bodies['MANUAL.html'], bodies['install.html'], bodies['credits.html']
    lead = about[:about.index('<h2 ')]
    out = [
        '<!-- Built by handoff/tools/build_readme.py from the manual. Edit the manual, not this file. -->',
        '<p><a href="' + SITE + '"><picture><source media="(prefers-color-scheme: dark)" '
        'srcset="docs/images/readme-header-dark.svg"><img src="docs/images/readme-header-light.svg" width="100%" '
        'alt="HandOff logo, two hands passing a cube and two sheets, beside a button: open the HandOff manual"></picture></a></p>',
        '<p><a href="' + VIDEO + '"><img src="docs/images/video-guide.webp" alt="HandOff 0.8.1 title card with a play button: '
        'watch the five-minute guide on Odysee."></a></p>',
        _github(lead),
        '<h2>Who it is for</h2>', _github(_section(about, 'who')),
        '<h2>What you get</h2>', _github(_section(about, 'what-you-get')),
        '<h2>What it does not do</h2>', _github(_section(about, 'limits')),
        '<h2>Install</h2>', _github(_section(install, 'requirements')), _github(_section(install, 'install-steps')),
        '<p>Then follow <a href="' + LATEST + 'first-export.html">Your first export</a>.</p>',
        '<h2>A quick tour</h2>',
    ]
    everything = '\n'.join(bodies.values())
    for file, picture in TOUR:
        figure = _first_picture(bodies[file])
        if picture:
            named = re.search(r'<figure[^>]*>(?:(?!</figure>).)*?images/%s.*?</figure>' % re.escape(picture), everything, re.S)
            if named:
                figure = named.group(0)
            else:
                # The manual plays a clip here. A README cannot, so it shows the still diagram of the same name.
                stem = Path(picture).stem
                clip = re.search(r'<figure class="clip[^>]*><video src="images/clips/%s\.webm"[^>]*aria-label="([^"]*)"[^>]*></video>(?:<figcaption>(.*?)</figcaption>)?' % re.escape(stem), everything, re.S)
                if not clip or not (manual.PACKAGE / 'manual' / 'images' / picture).is_file():
                    raise KeyError(picture)
                figure = '<figure><img src="images/%s" alt="%s">%s</figure>' % (picture, clip.group(1), '<figcaption>' + clip.group(2) + '</figcaption>' if clip.group(2) else '')
        out.append('<h3><a href="' + LATEST + file + '">' + titles[file] + '</a></h3>')
        out.append(_github('<p>' + _summary(bodies[file]) + '</p>' + figure))
    out.append('<h2>The whole manual</h2>')
    parts = {}
    for file, title, part in manual.PAGES:
        parts.setdefault(part, []).append('<a href="' + LATEST + ('' if file == 'MANUAL.html' else file) + '">' + title + '</a>')
    out.append('<ul>' + ''.join('<li><strong>' + part + ':</strong> ' + ' · '.join(links) + '</li>' for part, links in parts.items()) + '</ul>')
    out.append('<p>For developers: <a href="docs/BUILDING.md">build and validation</a> · <a href="docs/PERFORMANCE.md">performance and cache behaviour</a> · '
               '<a href="experimental/README.md">parked experiments</a> · <a href="' + GITHUB + '/releases">releases and change history</a> · '
               '<a href="' + GITHUB + '/issues">report an issue</a></p>')
    out.append('<h2>Licensing and credits</h2>')
    out.append(_github(_section(credits, 'licence')))
    out.append('<p>See <a href="' + LATEST + 'credits.html">Licence, sources and credits</a> for other credits.</p>')
    Path(target).write_text('\n\n'.join(part for part in out if part) + '\n', encoding='utf-8')
    return target


if __name__ == '__main__':
    print('Wrote', build(sys.argv[1]))
