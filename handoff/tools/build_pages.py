"""Build the online manual site for GitHub Pages: one folder per version.

Run with Python: tools/build_pages.py /absolute/path/to/site-folder

The site folder is the content of the gh-pages branch. Running this adds or replaces the folder
for the current version (for example 0.9.0/) and rewrites the start page, which lists every
version folder found and sends visitors to the newest, and latest/, a copy of the newest manual
for links that should always point at the current one. Older version folders are left alone.
"""
import argparse
import ast
import html
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def current_version():
    for node in ast.parse((ROOT / 'branding.py').read_text()).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == 'VERSION_INFO':
            return '.'.join(map(str, ast.literal_eval(node.value)))
    raise ValueError('branding.VERSION_INFO not found')


def version_key(name):
    return tuple(int(part) for part in name.split('.'))


def build(site):
    site = Path(site).expanduser().resolve()
    if site == ROOT or ROOT in site.parents:
        raise ValueError('The site folder must be outside the add-on source')
    version = current_version()
    site.mkdir(parents=True, exist_ok=True)
    target = site / version
    staging = site / (version + '.writing')
    shutil.rmtree(staging, ignore_errors=True)
    shutil.copytree(ROOT / 'manual', staging)
    shutil.copyfile(staging / 'MANUAL.html', staging / 'index.html')
    if target.exists():
        shutil.rmtree(target)
    staging.rename(target)
    (site / '.nojekyll').write_text('')
    versions = sorted((p.name for p in site.iterdir() if p.is_dir() and re.fullmatch(r'\d+(\.\d+)+', p.name)),
                      key=version_key, reverse=True)
    # latest/ is a copy of the newest manual, so links from the README never go stale.
    shutil.rmtree(site / 'latest', ignore_errors=True)
    shutil.copytree(site / versions[0], site / 'latest')
    rows = '\n'.join(f'<li><a href="{html.escape(v)}/">HandOff {html.escape(v)}</a>{" (newest)" if v == versions[0] else ""}</li>'
                     for v in versions)
    (site / 'index.html').write_text(f'''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>HandOff manual</title>
<meta http-equiv="refresh" content="0; url={versions[0]}/">
<style>body{{background:#222324;color:#f2f2f2;font:17px/1.6 system-ui,sans-serif;max-width:40em;margin:3em auto;padding:0 1em}}a{{color:#f2b98a}}</style>
<h1>HandOff manual</h1><p>Opening the manual for HandOff {versions[0]}. Manuals by version:</p><ul>
{rows}
</ul></html>''', encoding='utf-8')
    print(f'{target} ({sum(1 for _ in target.rglob("*"))} files); versions: {", ".join(versions)}')
    return target


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('site_folder')
    build(parser.parse_args().site_folder)
