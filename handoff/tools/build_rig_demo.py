#!/usr/bin/env python3
"""Build the live 2D Rig demo that the manual's 2D Rig chapter plays.

    build_rig_demo.py VIEWER_FOLDER [BUILD_ID] [STEPS_ID]

Reads one build and its "steps" column from the rig viewer (prototypes/rig2d/viewer) and writes into manual/demo/:
    hatshepsut-rig.js      the rig (skeleton JSON, atlas text, atlas page) as one script, so it loads from file://
    (manual/images/demo/) steps-02.webp ...   the rendered frames the rig keeps
    rigby2d-runtime.js     Rigby2D's runtime (MIT OR Apache-2.0), with RIGBY2D-LICENSE-MIT.txt beside it
and manual/images/screens/rig-atlas.webp, a small picture of the atlas page.
rig-demo.js (the player) is hand-written and lives in manual/demo/ already.
"""
import base64, io, json, shutil, sys
from pathlib import Path
from PIL import Image

viewer = Path(sys.argv[1]); build = sys.argv[2] if len(sys.argv) > 2 else '149'; steps = sys.argv[3] if len(sys.argv) > 3 else 'steps-2-8-13'
manual = Path(__file__).resolve().parents[1] / 'manual'; demo = manual / 'demo'; demo.mkdir(exist_ok=True)
pictures = manual / 'images' / 'demo'; pictures.mkdir(exist_ok=True)


def data(name):
    text = (viewer / 'data' / (name + '.js')).read_text()
    return json.loads(text[text.index('= {') + 2:].rstrip().rstrip(';'))


def picture(url): return Image.open(io.BytesIO(base64.b64decode(url.split(',', 1)[1])))


def trim(skeleton, atlas, sheets):
    """Drop mesh triangles that sit wholly on clear pixels: they draw nothing and only slow the rig down."""
    import numpy as np
    regions = {}; page = None; lines = atlas.splitlines()
    for i, line in enumerate(lines):
        if line.strip().endswith('.png') and ':' not in line: page = line.strip()
        elif line.strip().startswith('bounds:'): regions[lines[i - 1].strip()] = (page, *map(int, line.split(':')[1].split(',')))
    alpha = {name: np.array(image)[:, :, 3] for name, image in sheets.items()}
    before = after = 0
    for slot in skeleton['skins'][0]['attachments'].values():
        for name, mesh in slot.items():
            if mesh.get('type') != 'mesh': continue
            page, x, y, w, h = regions[mesh.get('path', name)]
            a = alpha[page][y:y + h, x:x + w]; uv = np.array(mesh['uvs']).reshape(-1, 2) * (w, h); keep = []
            for i in range(0, len(mesh['triangles']), 3):
                corner = uv[mesh['triangles'][i:i + 3]]
                c0, r0 = np.floor(corner.min(0)).astype(int) - 2; c1, r1 = np.ceil(corner.max(0)).astype(int) + 3
                if a[max(r0, 0):r1, max(c0, 0):c1].any(): keep += mesh['triangles'][i:i + 3]
            before += len(mesh['triangles']) // 3; after += len(keep) // 3; mesh['triangles'] = keep
    print('triangles', before, '->', after)


def repack(skeleton, atlas, sheets):
    """Put every picture the rig uses on one sheet with the add-on's own shape packer. Returns (atlas text, sheet)."""
    import importlib.util
    import numpy as np
    from PIL import ImageDraw, ImageFilter
    spec = importlib.util.spec_from_file_location('handoff_atlas', Path(__file__).resolve().parents[1] / 'formats' / 'rig' / 'atlas.py')
    packer = importlib.util.module_from_spec(spec); spec.loader.exec_module(packer)
    regions = {}; page = None; lines = atlas.splitlines()
    for i, line in enumerate(lines):
        if line.strip().endswith('.png') and ':' not in line: page = line.strip()
        elif line.strip().startswith('bounds:'): regions[lines[i - 1].strip()] = (page, *map(int, line.split(':')[1].split(',')))
    pictures = {}; masks = {}
    for slot in skeleton['skins'][0]['attachments'].values():
        for name, part in slot.items():
            key = part.get('path', name); page, x, y, w, h = regions[key]
            pictures[key] = sheets[page].crop((x, y, x + w, y + h))
            if part.get('type') != 'mesh': masks[key] = np.ones((h, w), bool); continue      # a plain image draws its whole rectangle
            cover = Image.new('L', (w, h), 0); draw = ImageDraw.Draw(cover)
            xy = [(part['uvs'][i] * w, part['uvs'][i + 1] * h) for i in range(0, len(part['uvs']), 2)]
            for i in range(0, len(part['triangles']), 3): draw.polygon([xy[k] for k in part['triangles'][i:i + 3]], fill=255, outline=255)
            masks[key] = masks.get(key, False) | (np.asarray(cover.filter(ImageFilter.MaxFilter(5))) > 0)
    for key, mask in masks.items():
        # A sheet that is already packed by shape has other parts' pixels inside this part's rectangle: keep only what its mesh draws.
        if not mask.all(): pixels = np.array(pictures[key]); pixels[~mask] = 0; pictures[key] = Image.fromarray(pixels)
    width, height, placed = packer.nest(masks, 2)
    sheet = Image.new('RGBA', (width, height), (0, 0, 0, 0)); text = ['Hatshepsut.png', 'size: %d, %d' % (width, height), 'filter: Linear, Linear']
    for key in sorted(placed):
        sheet.alpha_composite(pictures[key], placed[key]); text += [key, 'bounds: %d, %d, %d, %d' % (*placed[key], *pictures[key].size)]
    before = sum(p.width * p.height for p in pictures.values()); print('needed pixels %.2f MP, of which plain images %.2f MP' % (sum(m.sum() for m in masks.values()) / 1e6, sum(m.sum() for m in masks.values() if m.all()) / 1e6))
    print('sheet %d x %d (%.2f MP) for %d pictures of %.2f MP' % (width, height, width * height / 1e6, len(placed), before / 1e6))
    return '\n'.join(text) + '\n', sheet


rig = data(build)
pages = [line.strip() for line in rig['atlas'].splitlines() if line.strip().endswith('.png') and ':' not in line]
sheets = {page: picture(rig['pages'][page]).convert('RGBA') for page in pages}
skeleton = json.loads(rig['json']); trim(skeleton, rig['atlas'], sheets)
atlas, sheet = repack(skeleton, rig['atlas'], sheets)
out = {'json': json.dumps(skeleton, separators=(',', ':')), 'atlas': atlas, 'pages': {}}
buffer = io.BytesIO()
sheet.save(buffer, 'WEBP', quality=88, alpha_quality=100, exact=True, method=6)   # small enough to ship; exact keeps colour under clear pixels
out['pages']['Hatshepsut.png'] = 'data:image/webp;base64,' + base64.b64encode(buffer.getvalue()).decode()
small = sheet.copy(); small.thumbnail((1100, 1100), Image.LANCZOS)
card = Image.new('RGBA', small.size, (48, 50, 52, 255)); card.alpha_composite(small)
card.convert('RGB').save(manual / 'images' / 'screens' / 'rig-atlas.webp', 'WEBP', quality=86, method=6)
import gzip
# The rig is 2.9 MB of numbers; gzipped it is a fraction of that, and every current browser can unpack it.
packed = base64.b64encode(gzip.compress(out['json'].encode(), 9, mtime=0)).decode()
(demo / 'hatshepsut-rig.js').write_text('window.HANDOFF_RIG_DEMO = ' + json.dumps({'gzip': packed, 'atlas': out['atlas']}, separators=(',', ':')) + ';\n')
(demo / 'hatshepsut-atlas.js').write_text('window.HANDOFF_RIG_PAGES = ' + json.dumps(out['pages'], separators=(',', ':')) + ';\n')
frames = data(steps)['frames']
KEPT = (2, 8, 13)                                                                # the frames the moving parts keep
for number, url in enumerate(frames):
    if number not in KEPT: continue
    picture(url).convert('RGBA').save(pictures / ('steps-%02d.webp' % number), 'WEBP', quality=90, method=6)
shutil.copyfile(viewer / 'rigby2d-runtime.js', demo / 'rigby2d-runtime.js')
print('rig', (demo / 'hatshepsut-rig.js').stat().st_size, 'bytes; atlas', (demo / 'hatshepsut-atlas.js').stat().st_size, 'bytes')
