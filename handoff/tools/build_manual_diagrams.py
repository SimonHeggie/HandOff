"""Draw the manual's explanatory diagrams as SVG, then export PNG copies with Inkscape.

Developer tool, not used by the add-on at runtime:
    python3 tools/build_manual_diagrams.py [--no-png]
The SVG sources and PNG exports are written to manual/images/diagrams/.
"""
import argparse
import shutil
import subprocess
from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / 'manual' / 'images' / 'diagrams'

# The manual's palette: near-black card, grey boxes, and the pastels of its parts, used to tell things apart.
BG = '#18191a'
BOX = '#2e3032'
BOX2 = '#3a3d40'
BOX3 = '#222324'
LINE = '#7d8185'
TEXT = '#f5f5f5'
MUTED = '#c2c4c6'
PEACH, BUTTER, ROSE, LILAC, SAND = '#f2b98a', '#ecd99a', '#e9a9b4', '#d6b4e2', '#cfc6b4'
ACCENT = PEACH                    # headings and the main flow arrows
WARM = BUTTER                     # the second thing in a picture: results, reused drawings, notes
RED = ROSE                        # boundaries and limits
FONT = "font-family='Noto Sans, DejaVu Sans, sans-serif'"


class Drawing:
    def __init__(self, width, height, title):
        self.w, self.h, self.title = width, height, title
        self.parts = []

    def icon(self, x, y, size, name, tile=None):
        """A format mark from manual/images/brand/formats, embedded so the SVG stands alone."""
        import base64
        data = base64.b64encode((OUT.parent / 'brand' / 'formats' / (name + '.svg')).read_bytes()).decode()
        if tile:
            self.rect(x - 2, y - 2, size + 4, size + 4, fill=tile, stroke='none', r=4)
        self.parts.append(f'<image x="{x}" y="{y}" width="{size}" height="{size}" href="data:image/svg+xml;base64,{data}" xlink:href="data:image/svg+xml;base64,{data}"/>')

    def rect(self, x, y, w, h, fill=BOX, stroke=LINE, r=8, dash=None, sw=1.5):
        extra = f" stroke-dasharray='{dash}'" if dash else ''
        self.parts.append(f"<rect x='{x}' y='{y}' width='{w}' height='{h}' rx='{r}' fill='{fill}' "
                          f"stroke='{stroke}' stroke-width='{sw}'{extra}/>")

    def text(self, x, y, value, size=15, fill=TEXT, anchor='start', weight='normal', mono=False):
        family = "font-family='Noto Sans Mono, DejaVu Sans Mono, monospace'" if mono else FONT
        self.parts.append(f"<text x='{x}' y='{y}' {family} font-size='{size}' fill='{fill}' "
                          f"text-anchor='{anchor}' font-weight='{weight}'>{escape(value)}</text>")

    def lines(self, x, y, values, size=15, gap=21, **kw):
        for i, v in enumerate(values):
            self.text(x, y + i * gap, v, size=size, **kw)

    def arrow(self, x1, y1, x2, y2, color=ACCENT, dash=None, sw=2):
        extra = f" stroke-dasharray='{dash}'" if dash else ''
        self.parts.append(f"<line x1='{x1}' y1='{y1}' x2='{x2}' y2='{y2}' stroke='{color}' stroke-width='{sw}' "
                          f"marker-end='url(#head{color[1:]})'{extra}/>")

    def line(self, x1, y1, x2, y2, color=LINE, sw=1.5, dash=None):
        extra = f" stroke-dasharray='{dash}'" if dash else ''
        self.parts.append(f"<line x1='{x1}' y1='{y1}' x2='{x2}' y2='{y2}' stroke='{color}' stroke-width='{sw}'{extra}/>")

    def poly(self, points, fill, stroke='none', opacity=1):
        pts = ' '.join(f'{x},{y}' for x, y in points)
        self.parts.append(f"<polygon points='{pts}' fill='{fill}' stroke='{stroke}' opacity='{opacity}'/>")

    def circle(self, cx, cy, r, fill, stroke='none', opacity=1):
        self.parts.append(f"<circle cx='{cx}' cy='{cy}' r='{r}' fill='{fill}' stroke='{stroke}' opacity='{opacity}'/>")

    def svg(self):
        markers = ''.join(
            f"<marker id='head{c[1:]}' viewBox='0 0 10 10' refX='9' refY='5' markerWidth='7' markerHeight='7' "
            f"orient='auto-start-reverse'><path d='M0,0 L10,5 L0,10 z' fill='{c}'/></marker>"
            for c in dict.fromkeys((ACCENT, WARM, MUTED, RED, LILAC, SAND, TEXT)))
        return (f"<svg xmlns='http://www.w3.org/2000/svg' xmlns:xlink='http://www.w3.org/1999/xlink' width='{self.w}' height='{self.h}' "
                f"viewBox='0 0 {self.w} {self.h}' role='img'><title>{escape(self.title)}</title>"
                f"<defs>{markers}</defs><rect width='100%' height='100%' rx='12' fill='{BG}'/>"
                + ''.join(self.parts) + '</svg>')


def tree(d, x, y, rows, gap=24, size=14):
    """rows: (depth, label, kind) where kind is folder, layer, file or note."""
    icons = {'folder': ('▾ ', ACCENT), 'layer': ('▭ ', TEXT), 'file': ('', TEXT), 'note': ('', MUTED),
             'hidden': ('▭ ', MUTED), 'smart': ('◇ ', WARM)}
    for i, (depth, label, kind) in enumerate(rows):
        icon, colour = icons[kind]
        d.text(x + depth * 18, y + i * gap, icon + label, size=size, fill=colour, mono=kind == 'file')


def pipeline():
    d = Drawing(960, 330, 'How HandOff turns one render into several files')
    d.rect(15, 40, 240, 250, stroke=SAND, sw=2)
    d.text(135, 70, 'Blender scene', 17, SAND, 'middle', 'bold')
    names = ['Glow.add', 'Head', 'Body', 'Shadow.multiply', 'Background']
    for i, name in enumerate(names):
        d.rect(30, 88 + i * 38, 210, 30, fill=BOX3, stroke='none', r=5)
        d.text(42, 108 + i * 38, 'View Layer', 11, MUTED)
        d.text(110, 108 + i * 38, name, 13, weight='bold')
    d.arrow(257, 165, 268, 165)
    d.rect(270, 40, 210, 250, stroke=BUTTER, sw=2)
    d.text(375, 70, 'Compositor', 17, BUTTER, 'middle', 'bold')
    d.text(375, 95, 'Render Layers nodes', 13, MUTED, 'middle')
    d.rect(295, 115, 160, 150, fill=BOX3, stroke=BUTTER, sw=1)
    d.text(375, 140, 'File Output node', 14, anchor='middle', weight='bold')
    for i, name in enumerate(names):
        d.text(312, 165 + i * 20, str(i + 1), 13, BUTTER, weight='bold')
        d.text(330, 165 + i * 20, name, 13)
    d.arrow(482, 165, 528, 165)
    d.rect(530, 40, 170, 250, fill=BOX2, stroke=PEACH, sw=2.5)
    d.text(615, 70, 'HandOff', 18, PEACH, 'middle', 'bold')
    d.lines(615, 105, ['keeps the render', 'in a job folder,', 'then builds each', 'output you added'], 13, 20, anchor='middle')
    d.lines(615, 205, ['Re-Export rebuilds', 'them later without', 'rendering again'], 13, 20, fill=MUTED, anchor='middle')
    outs = [('PSD / PSB', 'layers, folders, timeline', LILAC, 'photoshop'), ('2D RIG', 'Spine, Rigby2D and more', LILAC, 'bone_data'),
            ('BLEND', 'Blender project', LILAC, 'blender'), ('SVG', 'editable vectors', LILAC, 'svg-logo'),
            ('PNG, TIFF, JPEG, EXR', 'one image per layer', SAND, 'file_image'), ('Fonts', 'font files', SAND, 'font_data'),
            ('OCA', 'animation project', LILAC, 'oca-icon')]
    for i, (a, b, colour, mark) in enumerate(outs):
        y = 40 + i * 36
        d.arrow(702, 165, 745, y + 15, color=colour, sw=1.4)
        d.rect(748, y, 192, 31, stroke=colour)
        d.rect(748, y, 6, 31, fill=colour, stroke='none', r=2)
        d.icon(762, y + 6, 19, mark, tile=SAND if mark == 'oca-icon' else None)
        d.text(790, y + 13, a, 12, weight='bold')
        d.text(790, y + 26, b, 10, MUTED)
    d.text(480, 318, 'The order of the File Output inputs is the layer order, top to bottom.', 13, MUTED, 'middle')
    return d


def layers_map():
    d = Drawing(960, 440, 'From Blender Collections and View Layers to document layers')
    d.text(30, 35, 'Outliner (Collections)', 15, ACCENT, weight='bold')
    tree(d, 30, 65, [(0, 'Character', 'folder'), (1, 'Head', 'folder'), (1, 'Body', 'folder'), (0, 'FX', 'folder'),
                     (1, 'Shadow', 'folder'), (1, 'Glow', 'folder'), (0, 'Background', 'folder')])
    d.text(30, 270, 'Each View Layer renders', 13, MUTED)
    d.text(30, 290, 'one of these Collections.', 13, MUTED)
    d.text(330, 35, 'File Output inputs (top first)', 15, ACCENT, weight='bold')
    rows = ['Glow.add', 'Head', 'Body', 'Shadow.multiply', 'Background']
    for i, r in enumerate(rows):
        d.rect(330, 50 + i * 42, 220, 32, fill=BOX3)
        d.text(345, 71 + i * 42, f'{i + 1}  {r}', 14)
    d.text(640, 35, 'Exported PSD (Use Groups on)', 15, ACCENT, weight='bold')
    tree(d, 640, 65, [(0, 'FX-Glow', 'folder'), (1, 'Glow  (Add)', 'folder'), (2, 'Glow', 'layer'),
                      (0, 'Character', 'folder'), (1, 'Head', 'folder'), (2, 'Head', 'layer'),
                      (1, 'Body', 'folder'), (2, 'Body', 'layer'),
                      (0, 'FX-Shadow', 'folder'), (1, 'Shadow  (Multiply)', 'folder'), (2, 'Shadow', 'layer'),
                      (0, 'Background', 'folder'), (1, 'Background', 'layer')])
    for i in range(5):
        d.arrow(552, 66 + i * 42, 630, 60 + [2, 5, 7, 10, 12][i] * 24, color=MUTED, sw=1.2)
    d.text(480, 405, 'FX appears twice because Head and Body sit between Glow and Shadow in the stack.', 13, MUTED, 'middle')
    d.text(480, 426, 'HandOff never reorders layers to keep a folder together.', 13, MUTED, 'middle')
    return d


def tags():
    d = Drawing(960, 330, 'What each naming tag does')
    cols = [('.merge', [(0, 'Hair.merge', 'folder'), (1, 'Fringe', 'layer'), (1, 'Back', 'layer')],
             [(0, 'Hair', 'layer')], 'One painted layer'),
            ('.ungroup', [(0, 'Arm.ungroup', 'folder'), (1, 'Hand', 'layer'), (1, 'Sleeve', 'layer')],
             [(0, 'Hand', 'layer'), (0, 'Sleeve', 'layer')], 'Folder removed'),
            ('.ignore', [(0, 'Notes.ignore', 'folder'), (1, 'Sketch', 'layer')],
             [(0, '(nothing exported)', 'note')], 'Left out'),
            ('.ref', [(0, 'Rough.ref', 'folder'), (1, 'Pose', 'layer')],
             [(0, 'Rough', 'folder'), (1, 'Pose  (hidden guide)', 'hidden')], 'Kept as a hidden guide')]
    for i, (tag, before, after, note) in enumerate(cols):
        x = 20 + i * 235
        d.rect(x, 20, 220, 290)
        d.text(x + 110, 50, tag, 20, ACCENT, 'middle', 'bold', mono=True)
        d.text(x + 15, 82, 'In Blender', 12, MUTED)
        tree(d, x + 15, 106, before)
        d.arrow(x + 110, 180, x + 110, 205)
        d.text(x + 15, 228, 'Exported', 12, MUTED)
        tree(d, x + 15, 252, after)
        d.text(x + 110, 300, note, 12, WARM, 'middle')
    return d


def blend_scope():
    d = Drawing(960, 360, 'Where a blend mode reaches')
    for i, (name, inner, note) in enumerate([
            ('View Layer: Head', ['GP object: Face', '   layer Blush  (Multiply)', '   layer Skin  (Normal)',
                                  'GP object: Hair', '   layer Hair  (Normal)'],
             'Blush multiplies over Skin and over Hair below it: same View Layer, even across objects.'),
            ('View Layer: Body', ['GP object: Body', '   layer Coat  (Normal)'],
             'Blush does not reach Body: a View Layer is a closed group.')]):
        y = 20 + i * 190
        d.rect(20, y, 600, 170 if i == 0 else 110, stroke=ACCENT if i == 0 else LINE, sw=2)
        d.text(40, y + 30, name, 16, ACCENT, weight='bold')
        for j, row in enumerate(inner):
            indent = 24 if row.startswith('   ') else 0
            d.text(60 + indent, y + 60 + j * 22, row.strip(), 14, MUTED if indent else TEXT)
        words = note.split(': ')
        d.lines(640, y + 45, [words[0] + ':', words[1]] if len(words) > 1 else [note], 13, 20, fill=MUTED)
    d.arrow(330, 76, 330, 142, color=WARM)
    d.text(340, 112, 'Blush reaches down to Hair', 12, WARM)
    d.line(20, 200, 620, 200, RED, 2, '6 4')
    d.text(630, 205, 'boundary', 12, RED)
    d.text(480, 345, 'To blend a whole View Layer over the ones below, tag its name, for example Head.multiply.', 13, MUTED, 'middle')
    return d


def folder_blend():
    d = Drawing(960, 260, 'How folders treat blend modes')
    d.rect(20, 20, 450, 220)
    d.text(40, 50, 'Folder with several layers', 16, ACCENT, weight='bold')
    tree(d, 40, 85, [(0, 'Lights  (Pass Through)', 'folder'), (1, 'Rim  (Add)', 'layer'), (1, 'Shade  (Multiply)', 'layer')])
    d.lines(40, 175, ['Each layer keeps its own blend and', 'still blends with everything below the folder.'], 13, 20, fill=MUTED)
    d.rect(490, 20, 450, 220)
    d.text(510, 50, 'Folder with one blended layer', 16, ACCENT, weight='bold')
    tree(d, 510, 85, [(0, 'Shadow  (Multiply)', 'folder'), (1, 'Shadow  (Normal)', 'layer')])
    d.lines(510, 175, ['The folder takes the blend and the layer becomes', 'Normal inside it. The picture is the same.'], 13, 20, fill=MUTED)
    return d


def frame_reuse():
    d = Drawing(960, 330, 'Frame reuse: twelve rendered frames, two stored drawings')
    d.text(30, 40, 'Rendered frames of the Body layer', 15, ACCENT, weight='bold')
    shapes = 'AAAABBBBAAAA'
    for i, s in enumerate(shapes):
        x = 30 + i * 74
        d.rect(x, 55, 66, 66, fill=BOX if s == 'A' else BOX3)
        d.text(x + 33, 95, s, 22, TEXT if s == 'A' else WARM, 'middle', 'bold')
        d.text(x + 33, 140, str(i + 1), 12, MUTED, 'middle')
    d.text(30, 185, 'What HandOff stores', 15, ACCENT, weight='bold')
    for x0, n, s, label in ((30, 4, 'A', 'Body_00001, held 4 frames'), (326, 4, 'B', 'Body_00005, held 4 frames'),
                            (622, 4, 'A', 'Body_00001 again, held 4 frames')):
        d.rect(x0, 200, n * 74 - 8, 50, fill=BOX if s == 'A' else BOX3)
        d.text(x0 + 12, 230, label, 13, TEXT if s == 'A' else WARM)
    d.lines(30, 285, ['Frames 2 to 4 match frame 1, so they extend its exposure. Frame 9 matches the first drawing,',
                      'so it reuses Body_00001 instead of storing a third drawing. This is the real result from the demo scene.'],
            13, 20, fill=MUTED)
    return d


def trim():
    d = Drawing(960, 300, 'Trimming keeps each drawing in place')
    d.rect(30, 30, 260, 240, fill='#0f1011')
    d.text(160, 22, 'Full canvas: 1080 x 1080', 12, MUTED, 'middle')
    d.circle(170, 120, 45, '#cfd0d1')
    d.rect(130, 70, 82, 100, fill='none', stroke=WARM, r=0, dash='5 4')
    d.text(160, 290, 'Mostly empty pixels', 12, MUTED, 'middle')
    d.arrow(300, 150, 360, 150)
    d.rect(370, 60, 120, 140, fill='#0f1011', stroke=WARM)
    d.circle(430, 130, 45, '#cfd0d1')
    d.text(430, 225, 'Stored image: just the drawing', 12, MUTED, 'middle')
    d.text(430, 245, '(plus Padding)', 12, MUTED, 'middle')
    d.arrow(500, 150, 560, 150)
    d.rect(570, 30, 260, 240, fill='#0f1011')
    d.circle(710, 120, 45, '#cfd0d1')
    d.line(570, 120, 665, 120, WARM, 1, '4 4')
    d.line(710, 30, 710, 75, WARM, 1, '4 4')
    d.text(700, 290, 'Opened in the receiving app: same place on the canvas', 12, MUTED, 'middle')
    d.lines(845, 110, ['Each file', 'stores its', 'position.'], 12, 18, fill=MUTED)
    return d


def svg_animation():
    d = Drawing(960, 330, 'Inside an animated SVG')
    tree(d, 30, 50, [(0, 'Character', 'folder'), (1, 'Body', 'folder'), (2, 'Frames 0001-0004   visible', 'folder'),
                     (3, 'drawing (paths)', 'layer'), (2, 'Frames 0005-0008   hidden', 'folder'),
                     (3, 'drawing (paths)', 'layer'), (2, 'Frames 0009-0012   hidden', 'folder'),
                     (3, 'clone of Frames 0001-0004', 'smart'), (1, 'Head', 'folder'), (2, '...', 'note')], 26, 15)
    d.rect(520, 30, 420, 270)
    d.text(540, 60, 'What this means', 16, ACCENT, weight='bold')
    d.lines(540, 95, ['Each layer holds one group per drawing.', 'The group name gives the frames it covers.',
                      'Only the first drawing is visible when', 'you open the file.', '',
                      'A drawing that comes back is a clone,', 'so it is stored once.', '',
                      'Browsers play it at the scene frame rate.', 'Inkscape shows it as layers you can',
                      'show and hide.'], 14, 18, fill=MUTED)
    return d


def psd_vectors():
    d = Drawing(960, 290, 'Embedded or linked SVG sources in a PSD')
    d.rect(20, 20, 450, 250)
    d.text(40, 50, 'Default: embedded', 16, ACCENT, weight='bold')
    tree(d, 40, 85, [(0, 'Character.psd', 'file'), (1, 'contains every SVG source', 'note')])
    d.lines(40, 160, ['Send the PSD on its own.', 'Turn on Save SVG Files if you also want', 'loose copies in Character.assets/.'],
            13, 20, fill=MUTED)
    d.rect(490, 20, 450, 250)
    d.text(510, 50, 'Link Vector Files on', 16, ACCENT, weight='bold')
    tree(d, 510, 85, [(0, 'Character.psd', 'file'), (0, 'Character.assets/', 'file'), (1, 'FX/', 'file'),
                      (2, 'Glow/', 'file'), (3, 'Glow.svg', 'file')])
    d.lines(510, 215, ['Keep the folder beside the PSD.', 'Subfolders follow your Collections.'], 13, 20, fill=MUTED)
    return d


def blend_setups():
    d = Drawing(960, 330, 'The four BLEND setups')
    cols = [('Scene Contents', ['Artwork rebuilt in 3D:', 'image planes and native', 'Grease Pencil, ordered', 'in depth, camera at the',
                                'world centre.', '', 'Best for: rigging and', 'editing the artwork', 'in Blender.']),
            ('Layer Strips', ['Video Sequencer project.', 'Each layer is a Scene', 'Strip that renders the', 'artwork live.', '',
                                  'Best for: editing timing', 'while keeping scenes', 'editable.']),
            ('VSE Baked', ['Video Sequencer project', 'built from the rendered', 'images. Grease Pencil', 'becomes pixels.', '',
                           'Best for: a portable', 'project that opens', 'anywhere. (Default)']),
            ('VSE Hybrid', ['Image strips, with live', 'scenes for sources that', 'can transfer, such as', 'verified Grease Pencil.', '',
                            'Best for: mixing both', 'approaches.'])]
    for i, (name, lines) in enumerate(cols):
        x = 20 + i * 235
        d.rect(x, 20, 220, 290, fill=BOX2 if i == 0 else BOX)
        d.text(x + 110, 52, name, 16, ACCENT, 'middle', 'bold')
        d.lines(x + 15, 90, lines, 13, 21, fill=MUTED)
    return d


def camera_rig():
    d = Drawing(960, 320, 'Scene Contents camera, seen from the side')
    d.line(40, 180, 920, 180, LINE, 1, '4 6')
    d.text(925, 185, 'Y', 13, MUTED)
    d.poly([(70, 160), (130, 170), (130, 190), (70, 200)], '#5a5d60')
    d.text(100, 225, 'Camera', 13, anchor='middle')
    d.text(100, 243, 'at Y = -near', 11, MUTED, 'middle')
    d.arrow(135, 180, 230, 180)
    for i, (x, name) in enumerate(((260, 'Glow'), (380, 'Head'), (500, 'Body'), (620, 'Shadow'), (740, 'Background'))):
        d.line(x, 90, x, 270, ACCENT if i else WARM, 4)
        d.text(x, 80, name, 13, anchor='middle')
    d.text(260, 295, 'nearest artwork at Y = 0', 12, WARM, 'middle')
    d.text(500, 295, 'further layers sit deeper', 12, MUTED, 'middle')
    d.rect(560, 20, 380, 46, fill=BOX3)
    d.text(575, 40, 'Artwork and "<Collection> Root" Empties are', 12)
    d.text(575, 58, 'parented to the camera: move it, the picture follows.', 12)
    return d


def reexport():
    d = Drawing(960, 260, 'Re-Export reuses the render')
    boxes = [(20, 'Render', 'F12 or Ctrl+F12'), (250, 'Job folder', 'the captured layers'), (480, 'Outputs', 'PSD, SVG, OCA ...')]
    for x, a, b in boxes:
        d.rect(x, 40, 200, 70)
        d.text(x + 100, 70, a, 16, anchor='middle', weight='bold')
        d.text(x + 100, 93, b, 12, MUTED, 'middle')
    d.arrow(222, 75, 248, 75)
    d.arrow(452, 75, 478, 75)
    d.rect(710, 40, 230, 70, fill=BOX2)
    d.text(825, 70, 'Change settings', 15, anchor='middle', weight='bold')
    d.text(825, 93, 'names, tags, formats', 12, MUTED, 'middle')
    d.arrow(825, 112, 825, 160, color=WARM)
    d.rect(480, 160, 460, 60, fill=BOX3)
    d.text(710, 195, 'Re-Export: builds the outputs again from the job folder', 13, anchor='middle')
    d.arrow(478, 190, 352, 112, color=WARM)
    d.text(240, 245, 'Changed poses, drawings or lighting need a new render.', 13, MUTED, 'middle')
    return d


def modules():
    d = Drawing(960, 470, 'How the HandOff source fits together')
    d.rect(15, 40, 215, 230, stroke=SAND, sw=2)
    d.text(122, 68, 'Inside Blender', 16, SAND, 'middle', 'bold')
    for i, (name, note) in enumerate([('__init__.py', 'panel, settings, render hooks'), ('blender/', 'cache nodes, View Layers, passes'),
                                      ('runtime/', 'paths, job folders, memory'), ('sources/', 'Collections, names, colours')]):
        d.rect(28, 84 + i * 45, 189, 38, fill=BOX3, stroke='none', r=5)
        d.text(38, 100 + i * 45, name, 13, weight='bold', mono=True)
        d.text(38, 115 + i * 45, note, 10.5, MUTED)
    d.arrow(232, 155, 258, 155)
    d.rect(260, 95, 130, 120, stroke=BUTTER, sw=2)
    d.text(325, 122, 'Job folder', 16, BUTTER, 'middle', 'bold')
    d.lines(325, 148, ['the kept render', 'and a job file', 'listing outputs'], 12, 18, fill=MUTED, anchor='middle')
    d.arrow(392, 155, 418, 155)
    d.rect(420, 40, 190, 230, fill=BOX2, stroke=PEACH, sw=2.5)
    d.text(515, 68, 'Outside Blender', 16, PEACH, 'middle', 'bold')
    d.rect(433, 84, 164, 38, fill=BOX3, stroke='none', r=5)
    d.text(443, 100, 'worker.py', 13, weight='bold', mono=True)
    d.text(443, 115, 'started for each export', 10.5, MUTED)
    d.rect(433, 132, 164, 122, fill=BOX3, stroke='none', r=5)
    d.text(443, 150, 'exports/pipeline.py', 13, weight='bold', mono=True)
    d.lines(443, 170, ['reads the job, builds', 'the layer list, then calls', 'one assemble function', 'per output'], 11, 17, fill=MUTED)
    outs = [('formats/psd/', 'PSD, PSB  (vendor/psd_tools)'), ('formats/rig/', 'Spine and other rig apps'),
            ('animation/', 'BLEND projects'), ('formats/svg/', 'SVG'), ('formats/oca/', 'OCA'),
            ('images/', 'PNG, TIFF, JPEG, EXR'), ('fonts/', 'font files')]
    for i, (name, note) in enumerate(outs):
        y = 40 + i * 33.5
        d.arrow(612, 155, 655, y + 14, color=LILAC, sw=1.4)
        d.rect(658, y, 287, 28, stroke=LILAC)
        d.text(668, y + 18, name, 12, weight='bold', mono=True)
        d.text(775, y + 18, note, 10.5, MUTED)
    d.rect(15, 300, 930, 122, stroke=LINE, dash='5 4')
    d.text(30, 326, 'Shared by everything above', 14, MUTED, weight='bold')
    shared = [('core/', 'layer tree, tags, merging, blends'), ('vectors/', 'Grease Pencil, curves, text'), ('images/', 'bounds, trimming, PNG depth'),
              ('compatibility/', 'tag and blend tables (XML, CSV)'), ('branding.py', 'name and version'), ('tests/', 'unit, Blender, documentation')]
    for i, (name, note) in enumerate(shared):
        x, y = 30 + (i % 3) * 305, 340 + (i // 3) * 40
        d.rect(x, y, 290, 33, fill=BOX3, stroke='none', r=5)
        d.text(x + 10, y + 21, name, 12, weight='bold', mono=True)
        d.text(x + 122, y + 21, note, 10.5, MUTED)
    d.text(480, 452, 'Blender only renders and writes the job. Every file is built by the worker, so Re-Export never needs Blender to render.', 12, MUTED, 'middle')
    return d


DIAGRAMS = {
    'pipeline': pipeline, 'layers-map': layers_map, 'tags': tags, 'blend-scope': blend_scope,
    'folder-blend': folder_blend, 'frame-reuse': frame_reuse, 'trim': trim, 'svg-animation': svg_animation,
    'psd-vectors': psd_vectors, 'blend-setups': blend_setups, 'camera-rig': camera_rig, 'reexport': reexport,
    'modules': modules,
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-png', action='store_true')
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    inkscape = shutil.which('inkscape')
    for name, build in DIAGRAMS.items():
        svg = OUT / (name + '.svg')
        svg.write_text(build().svg(), encoding='utf-8')
        if not args.no_png:
            if not inkscape:
                raise SystemExit('Inkscape is needed to export PNG diagrams')
            subprocess.run([inkscape, str(svg), '--export-type=png', '--export-dpi=144',
                            '--export-filename=' + str(svg.with_suffix('.png'))], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print('Diagram', name)


if __name__ == '__main__':
    main()
