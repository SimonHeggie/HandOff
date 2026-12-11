"""Build the offline HandOff manual (manual/*.html) from the chapter sources in tools/manual_src.

Developer tool, no Blender needed:
    python3 tools/build_manual.py
Chapters are HTML fragments. These markers are replaced while building:
    <!--controls:NAME-->   a table of controls, defaults read from the add-on source
    <!--tag-matrix-->      Spine / Generator / OCA names for each tag function
    <!--tag-details-->     the full description of each tag function
    <!--blend-names-->     the blend-mode name table (OCA, Krita, Photoshop)
    <!--exr-channels-->    OpenEXR channel and pass names
    <!--sources-->         credited sources
    <!--vector-features--> what the SVG and PSD writers support
"""

# Standalone developer tools load the package worker namespace without Blender.
if __package__ in (None, ''):
    import runpy
    from pathlib import Path as _ToolPath
    _tool_root = _ToolPath(__file__).resolve().parents[1]
    runpy.run_path(str(_tool_root / 'worker.py'), run_name='handoff_tool_bootstrap')
    __package__ = _tool_root.name + '.tools'

import ast
import json
import os
import re
from html import escape
from pathlib import Path
import xml.etree.ElementTree as ET

from ..branding import NAME

PACKAGE = Path(__file__).resolve().parents[1]
SOURCE = Path(__file__).resolve().parent / 'manual_src'
OUT = Path(os.environ.get('HANDOFF_DOC_OUTPUT') or PACKAGE / 'manual')

# (file, title, part). MANUAL.html is the start page: Blender's Open Documentation opens it.
PAGES = [
    ('MANUAL.html', 'About HandOff', 'Getting started'),
    ('install.html', 'Install HandOff', 'Getting started'),
    ('first-export.html', 'Your first export', 'Getting started'),
    ('how-it-works.html', 'How HandOff works', 'Setting up your scene'),
    ('layers.html', 'Layers, folders and order', 'Setting up your scene'),
    ('naming-tags.html', 'Naming tags', 'Setting up your scene'),
    ('blend-modes.html', 'Blend modes', 'Setting up your scene'),
    ('vectors.html', 'Vectors, text and fonts', 'Setting up your scene'),
    ('animation.html', 'Animation and frame reuse', 'Rendering and animation'),
    ('re-export.html', 'Re-Export and the cache', 'Rendering and animation'),
    ('psd.html', 'PSD and PSB', 'Output formats'),
    ('svg.html', 'SVG', 'Output formats'),
    ('oca.html', 'OCA', 'Output formats'),
    ('blend.html', 'BLEND projects', 'Output formats'),
    ('images.html', 'PNG, TIFF, JPEG and EXR', 'Output formats'),
    ('troubleshooting.html', 'Troubleshooting', 'Quick lookup'),
    ('controls.html', 'All controls', 'Quick lookup'),
    ('glossary.html', 'Glossary', 'Quick lookup'),
    ('credits.html', 'Sources and credits', 'Quick lookup'),
]

# One line per chapter for the contents list on the start page.
SUMMARIES = {
    'install.html': 'What you need, installing the ZIP and opening this manual from Blender.',
    'first-export.html': 'A small scene from View Layers to a layered PSD, step by step.',
    'how-it-works.html': 'View Layers, the File Output node, outputs and checking before you render.',
    'layers.html': 'How Collections become folders and how layer order is kept.',
    'naming-tags.html': 'Tags that merge, ungroup, hide or blend, and names for Spine, Generator and Krita.',
    'blend-modes.html': 'Where blends come from, how far they reach, and what each format supports.',
    'vectors.html': 'Editable Grease Pencil, curves and text, and sending the fonts with them.',
    'animation.html': 'Exporting a frame range, reused drawings, trimming and file names.',
    're-export.html': 'Rebuilding files without rendering again, and managing saved renders.',
    'psd.html': 'Layered Photoshop documents, Smart Objects and the Video Timeline.',
    'svg.html': 'Editable vector files for Inkscape, Illustrator, Affinity and browsers.',
    'oca.html': 'Layered animation projects for Krita and other OCA apps.',
    'blend.html': 'Blender projects rebuilt from the artwork, in four setups.',
    'images.html': 'One image per layer, or a flat image, with clean file names.',
    'troubleshooting.html': 'Common problems, known issues and how to report a problem.',
    'controls.html': 'Every control in one place, with where to find it and its default.',
    'glossary.html': 'The terms this manual uses.',
    'credits.html': 'Where the facts in this manual come from.',
}


# ---------------------------------------------------------------- control tables

def _literal(node):
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError):
        return None


def property_definitions():
    """Every bpy property call in the add-on's __init__.py, keyed by attribute name."""
    tree = ast.parse((PACKAGE / '__init__.py').read_text(encoding='utf-8'))
    found = {}

    def record(name, call):
        if not (isinstance(call, ast.Call) and getattr(call.func, 'id', '').endswith('Property')):
            return
        options = {kw.arg: _literal(kw.value) for kw in call.keywords}
        options['kind'] = call.func.id
        found.setdefault(name, options)

    for node in ast.walk(tree):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            record(node.target.id, node.annotation)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Attribute):
                    record(target.attr, node.value)
    return found


def _default(prop, override=None):
    if override is not None:
        return override
    kind = prop.get('kind')
    value = prop.get('default')
    if kind == 'BoolProperty':
        return 'On' if value else 'Off'
    if kind == 'EnumProperty':
        for item in prop.get('items') or ():
            if item[0] == value:
                return item[1]
        raise ValueError(f'Enum default {value!r} has no readable label; give the row a default override')
    if kind == 'FloatProperty':
        if prop.get('subtype') == 'PERCENTAGE':
            return f'{value:g}%'
        return f'{value:g}'
    if kind == 'IntProperty':
        return str(value)
    if kind == 'StringProperty':
        return 'Empty' if not value else value
    return '' if value is None else str(value)


# Each row: (property, label as shown in Blender, what it does for an artist, default override or None).
# Labels are checked against the add-on's own text by the documentation tests.
CONTROLS = {
    'node': [
        ('handoff_active', 'HandOff', 'Turns HandOff on for this File Output node. Blender keeps writing its own files either way.', None),
        ('sync_inputs', 'Sync Inputs', 'Adds one input per View Layer, connected to a Render Layers node, and renames inputs whose View Layer was renamed. Existing links and order are kept.', '(button)'),
        ('blend_psd_chime_volume', 'Completion Chime Volume', 'Volume of the sound played when an export finishes. 0 turns it off.', None),
        ('handoff_trim_whitespace', 'Trim whitespace', 'Crops each layer to its visible pixels and stores where it sits, so it opens in the same place.', None),
        ('handoff_padding', 'Padding', 'Transparent pixels kept around trimmed artwork.', '1 px'),
        ('add_output', 'Add Format Output', 'Adds an output. Each output writes one format to one folder.', '(button)'),
    ],
    'output': [
        ('path', 'Directory', 'Folder for this output. // means next to the saved .blend file.', '//'),
        ('use_custom_name', 'Custom Name', 'Name the file yourself instead of using the File Output node\'s file name.', None),
        ('format', 'File Format', 'The format this output writes.', '.PSD'),
        ('depth', 'Color Depth', '8-bit suits most artwork. 16-bit and 32-bit keep more precision where the format supports it.', None),
        ('flatten', 'Flatten Image', 'Writes one combined image instead of layers.', None),
        ('still_frame', 'Still Frame', 'Writes one frame, chosen in Frame, even after an animation render.', None),
        ('use_groups', 'Use Groups', 'Turns Collections into folders. In VSE BLEND setups this is called Use Meta Strips.', 'On'),
        ('tag_profile', 'Tag Compatibility', 'Rewrites naming tags for Spine, Photoshop Generator or Krita. See Spine, Generator and Krita names.', 'No Conversion'),
        ('save_as_render', 'Save as Render', 'Applies the scene\'s view transform and look, as Blender\'s own Save as Render does.', None),
    ],
    'psd': [
        ('fixed_crop', 'Fixed Crop Across Frames', 'Gives every drawing of a layer the same crop. Shown when Trim whitespace is on.', None),
        ('psd_compression', 'PSD Compression', 'How pixel data is compressed. Automatic suits all tested apps.', None),
        ('bake_svg_png', 'Rasterise Grease Pencil', 'Writes Grease Pencil and text as pixels instead of editable vectors.', None),
        ('svg_flat_text_material', 'Use Principled Colour for Text', 'Keeps text with a plain Principled material editable, using its Base Color.', None),
        ('psd_link_vectors', 'Link Vector Files', 'Smart Objects link to SVG files next to the PSD instead of storing them inside it.', None),
        ('psd_save_svg_files', 'Save SVG Files', 'Also saves each embedded SVG as a separate file.', None),
        ('svg_assets_folder', 'Assets Folder', 'Folder for saved or linked SVG files. Empty uses <document name>.assets.', 'Empty'),
        ('keep_gp_layer_groups', 'Keep Single GP Layer Groups', 'Keeps a folder for a Grease Pencil object\'s only layer (often named "Converted Layer").', None),
    ],
    'svg': [
        ('bake_svg_png', 'Rasterise Grease Pencil', 'Writes Grease Pencil and text as pixels instead of editable paths.', None),
        ('svg_flat_text_material', 'Use Principled Colour for Text', 'Keeps text with a plain Principled material editable, using its Base Color.', None),
        ('svg_target', 'Target App', 'The app that will open the file. Sets layer names and how blend modes SVG lacks are drawn.', None),
        ('svg_frame_files', 'One SVG Per Frame', 'Writes one SVG per frame instead of one SVG holding every frame.', None),
        ('svg_root_mode', 'Root Group', 'Authored Collections uses your folders as they are. Custom Root wraps everything in one named group.', None),
        ('keep_gp_layer_groups', 'Keep Single GP Layer Groups', 'Keeps a group for a Grease Pencil object\'s only layer.', None),
    ],
    'oca': [
        ('oca_no_parent_folder', "Don't Generate OCA Parent Folder", 'Writes the OCA file and its folders straight into Directory instead of inside a <name>.oca folder.', 'Off'),
        ('oca_ignore_hidden_layers', 'Ignore hidden layers', 'Leaves out hidden layers instead of exporting them hidden.', None),
        ('oca_ignore_background', 'Ignore background layer', 'Leaves out a View Layer you marked as the OCA background.', None),
        ('oca_write_template', 'Write template image', 'Also writes a PNG of the whole picture.', None),
        ('oca_use_document_resolution', 'Use document resolution', 'Stores every image at full canvas size instead of trimmed.', None),
        ('oca_scale', 'Scale', 'Scales images, canvas and positions together. Enlarging does not add detail.', None),
        ('bake_svg_png', 'Rasterise Grease Pencil', 'Uses rendered images instead of SVG drawings for Grease Pencil.', None),
        ('oca_keep_png', 'Keep Alternative Artwork', 'Keeps the other version (PNG or SVG) of each drawing as a companion file.', None),
        ('oca_half_float', 'Half-float EXR (F16)', 'At 32-bit, stores EXR images as half float to save space.', None),
        ('keep_gp_layer_groups', 'Keep Single GP Layer Groups', 'Keeps a group for a Grease Pencil object\'s only layer.', None),
        ('number_single_drawings', 'Number Unchanging Drawings', 'Adds a frame number to layers that never change (Hood.png becomes Hood_00000.png).', None),
    ],
    'blend': [
        ('native_configuration', 'Setup', 'Scene Contents, VSE Scene Strips, VSE Baked or VSE Hybrid. See BLEND projects.', None),
        ('native_media_format', 'Artwork Format', 'Image format for the project\'s media. Automatic uses half-float EXR for new renders.', None),
        ('native_separate_layer_scenes', 'Separate Layers by Scene', 'VSE Scene Strips and Hybrid: one scene per layer instead of one scene with a View Layer per layer.', None),
        ('native_keep_source_camera', 'Keep Source Camera Position', 'Scene Contents: keeps the camera where it was instead of moving it to the world centre.', None),
        ('use_folders', 'Use Folders', 'Puts media files in folders that follow your Collections.', None),
        ('use_custom_media_name', 'Custom Media Folder', 'Choose the media folder name (Media Folder). Off uses Textures.', None),
        ('fixed_crop', 'Fixed Crop Across Frames', 'Gives every drawing of a layer the same crop. Shown when Trim whitespace is on.', None),
        ('number_single_drawings', 'Number Unchanging Drawings', 'Adds a frame number to layers that never change.', None),
    ],
    'images': [
        ('use_document_resolution', 'Use document resolution', 'PNG, TIFF and JPEG: keeps the full canvas. Off trims each image to its visible pixels.', None),
    ],
    'fonts': [
        ('use_font_directory', 'Find Missing Font Files', 'Looks in Font Search Folder for fonts Blender cannot find. It never swaps in a different font.', None),
        ('font_directory', 'Font Search Folder', 'Where to look for missing fonts. Starts at your system font folder.', 'System fonts'),
    ],
    'cache': [
        ('handoff_format_override', 'Format Override', 'Lets HandOff switch the File Output to the precision it needs while rendering.', None),
        ('handoff_job_directory', 'Capture in Job Folder', 'Writes the File Output\'s own images into HandOff\'s job folder instead of its directory.', None),
        ('blend_psd_retry_folder', 'Job Folder', 'The saved render to rebuild from. Each render fills this in with its own job folder.', 'Latest render'),
        ('retry', 'Re-Export', 'Builds every enabled output again from the job folder, without rendering.', '(button)'),
        ('clear_cache', 'Clear Cache', 'Deletes older job folders. The selected one is kept unless Clear all is on.', '(button)'),
        ('blend_psd_cache_clear_all', 'Clear all', 'Clear Cache also deletes the selected job folder.', None),
    ],
    'frames': [
        ('sequence_filter_mode', 'Frame Selection', 'Off keeps every frame. Exact duplicates reuses identical drawings. Visual tolerance also reuses drawings that only differ by tiny render noise.', None),
        ('sequence_sensitivity_display', 'Frame Difference Sensitivity', 'How different a frame must look to count as a new drawing. Lower reuses more; 100% only reuses exact matches.', None),
        ('sequence_motion_tolerance', 'Max Projected Motion (px)', 'Movement on screen larger than this always counts as a new drawing.', '0.1'),
        ('sequence_deformation_tolerance', 'Max Deformation (px)', 'Shape changes larger than this always count as a new drawing.', '0.1'),
    ],
    'experimental': [
        ('enable_pre_render_scheduler', 'Use HandOff Scheduler (EXPERIMENTAL)', 'Renders only the frames and layers that changed, for supported OCA scenes. Needs Developer Extras.', None),
        ('render_region', 'Use AutoCrop RenderRegion (EXPERIMENTAL)', 'Renders only the area that contains artwork. Benchmark it before relying on it.', 'Off'),
    ],
}


def controls_table(name):
    props = property_definitions()
    rows = []
    for prop_id, label, text, override in CONTROLS[name]:
        if prop_id not in props and override is None:
            raise KeyError(f'{name}: no add-on property {prop_id!r}; give the row a default override')
        prop = props.get(prop_id, {})
        rows.append(['<strong>' + escape(label) + '</strong>', escape(_default(prop, override)), escape(text)])
    return table(['Control', 'Default', 'What it does'], rows)


# ---------------------------------------------------------------- shared tables

def table(headers, rows, cls=''):
    head = ''.join('<th scope="col">' + escape(h) + '</th>' for h in headers)
    body = ''.join('<tr>' + ''.join('<td>' + c + '</td>' for c in row) + '</tr>' for row in rows)
    return f'<div class="table-wrap {cls}"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _code(value):
    return '<code>' + escape(value) + '</code>' if value else '<span class="muted">none</span>'


def _registry():
    root = PACKAGE / 'compatibility'
    tags = ET.parse(root / 'tags.xml').getroot()
    blends = ET.parse(root / 'blend_modes.xml').getroot()
    behaviours = sorted(tags.findall('./behaviors/behavior'), key=lambda b: int(b.get('rank')))
    modes = sorted(blends.findall('./modes/mode'), key=lambda m: int(m.get('rank')))
    return tags, behaviours, modes


PROFILE = {'spine': 'Spine', 'generator': 'Photoshop Generator', 'oca': 'Krita (OCA)'}


def tag_matrix():
    _, behaviours, _ = _registry()
    rows = []
    for b in behaviours:
        targets = {t.get('profile'): t for t in b.findall('target')}
        authoring = b.find('authoring')
        cells = ['<a href="#tag-' + escape(b.get('id')) + '">' + escape(b.get('label')) + '</a>',
                 _code(authoring.get('syntax') if authoring is not None else '')]
        for profile in ('spine', 'generator', 'oca'):
            t = targets.get(profile)
            cells.append(_code(t.get('syntax') if t is not None else ''))
        rows.append(cells)
    return table(['Function', 'In Blender', 'Spine', 'Generator', 'Krita (OCA)'], rows, 'wide')


def tag_details():
    _, behaviours, _ = _registry()
    parts = []
    for b in behaviours:
        authoring = b.find('authoring')
        rows = []
        for t in b.findall('target'):
            rows.append([escape(PROFILE.get(t.get('profile'), t.get('profile'))), _code(t.get('syntax')),
                         escape(t.get('note') or '')])
        caution = b.findtext('caution')
        parts.append('<section id="tag-' + escape(b.get('id')) + '"><h3>' + escape(b.get('label')) + '</h3><p>'
                     + escape(b.get('description') or '') + '</p>'
                     + ('<p>In Blender: ' + _code(authoring.get('syntax')) + '</p>' if authoring is not None else '')
                     + table(['App', 'Written as', 'Notes'], rows)
                     + ('<p class="note"><strong>Note:</strong> ' + escape(caution) + '</p>' if caution else '')
                     + '</section>')
    return ''.join(parts)


def blend_names():
    _, _, modes = _registry()
    rows = []
    for m in modes:
        apps = {a.get('id'): a for a in m.findall('app')}
        ps = apps.get('photoshop')
        rows.append([_code(m.get('oca')), _code(m.get('krita')), _code(ps.get('name') if ps is not None else '')])
    return table(['OCA', 'Krita', 'Photoshop'], rows)


def exr_channels():
    tags, _, _ = _registry()
    exr = tags.find('exrConventions')
    channels = table(['Channel', 'Kind', 'Meaning'], [[_code(c.get('name')), escape(c.get('kind') or ''),
                                                       escape(c.get('meaning') or '')] for c in exr.findall('./channels/channel')])
    patterns = table(['Pattern', 'Meaning'], [[_code(p.get('syntax')), escape(p.get('meaning') or '')]
                                              for p in exr.findall('./patterns/pattern')])
    passes = table(['Pass family', 'Blender pass'], [[escape(p.get('category') or ''), _code(p.get('name'))]
                                                     for p in exr.findall('./blenderPasses/pass')])
    return ('<h3 id="exr-channel-names">Channel names</h3>' + channels + '<h3 id="exr-patterns">Layer and channel patterns</h3>'
            + patterns + '<h3 id="exr-passes">Blender render passes</h3>' + passes)


def sources():
    tags, _, _ = _registry()
    items = ''.join('<li><a href="' + escape(s.get('url', ''), quote=True) + '">' + escape(s.get('by', '')) + '</a>: '
                    + escape(s.get('title', '')) + '</li>' for s in tags.findall('./sources/source'))
    return '<ul>' + items + '</ul>'


def vector_features():
    from ..core.policy import capabilities
    status = {'implemented': 'Yes', 'limited': 'Limited', 'unsupported': 'No', 'unverified': 'Untested', 'planned': 'Planned'}
    rows = [[escape(r['source']), escape(status.get(r['svg_writer'], r['svg_writer'])),
             escape(status.get(r['psd_writer'], r['psd_writer'])), escape(r['notes'])] for r in capabilities().values()]
    return table(['Blender feature', 'SVG', 'PSD', 'Limits'], rows)


def contents():
    groups = []
    for part, pages in contents_page_list().items():
        rows = ''.join('<tr><td><a href="' + f + '">' + escape(t) + '</a></td><td>' + escape(SUMMARIES[f]) + '</td></tr>'
                       for f, t in pages if f != 'MANUAL.html')
        if rows:
            groups.append('<h3>' + escape(part) + '</h3><table class="contents">' + rows + '</table>')
    return ''.join(groups)


GENERATED = {
    'contents': contents, 'tag-matrix': tag_matrix, 'tag-details': tag_details, 'blend-names': blend_names,
    'exr-channels': exr_channels, 'sources': sources, 'vector-features': vector_features,
}


# ---------------------------------------------------------------- page assembly

CSS = """:root{color-scheme:dark;--bg:#111923;--panel:#192330;--fg:#edf2f6;--muted:#b9c6d3;--accent:#86d8c7;--line:#3b4b5c;--sub:#253646;--warm:#e6bd71}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:17px/1.65 system-ui,sans-serif}
a{color:var(--accent);text-underline-offset:.18em}a:focus-visible{outline:3px solid var(--accent);outline-offset:3px}
.layout{display:grid;grid-template-columns:270px minmax(0,1fr);max-width:1480px;margin:auto}
.sidebar{position:sticky;top:0;height:100vh;overflow:auto;background:var(--panel);padding:1.4rem 1.1rem}
.brand{font-size:1.6rem;font-weight:800}.version{color:var(--muted);font-size:.85rem}
.part{display:block;margin:1.2rem 0 .3rem .5rem;color:var(--muted);font-size:.72rem;font-weight:700;text-transform:uppercase;letter-spacing:.06em}
.sidebar a{display:block;padding:.22rem .55rem;text-decoration:none;font-size:.92rem;border-left:3px solid transparent}
.sidebar a.current{background:var(--sub);font-weight:700;border-left-color:var(--accent)}
.sidebar .onpage a{font-size:.82rem;color:var(--muted);padding-left:1.4rem}
.content{min-width:0;padding:2.2rem clamp(1rem,4vw,3.5rem)}main{max-width:920px}
h1{font-size:clamp(1.9rem,4vw,2.6rem);line-height:1.15;margin:.2rem 0 1rem}h2{font-size:1.4rem;margin-top:2.4rem;border-top:1px solid var(--line);padding-top:1.4rem}
h3{font-size:1.12rem;margin-top:1.8rem}p,li{max-width:74ch}.lead{font-size:1.12rem;color:var(--fg)}
.summary{padding:1rem 1.2rem;background:var(--sub);border-left:4px solid var(--accent);border-radius:6px;margin:1.3rem 0}
.note{padding:.8rem 1rem;border-left:4px solid var(--warm);background:#2a2a22;border-radius:6px}
ol.steps>li{margin:.9rem 0;padding-left:.3rem}
.table-wrap{overflow-x:auto;margin:1.2rem 0}table{width:100%;border-collapse:collapse;font-size:.9rem;line-height:1.45}
th,td{text-align:left;vertical-align:top;padding:.6rem .7rem;border-bottom:1px solid var(--line)}th{background:var(--sub)}td:first-child{white-space:nowrap}
.wide td:first-child{white-space:normal}
code{background:var(--sub);padding:.05rem .3rem;border-radius:3px;font-size:.92em}pre{background:var(--panel);padding:1rem;overflow:auto;border-radius:6px;line-height:1.45}pre code{background:none;padding:0}
figure{margin:1.8rem 0}figure img{display:block;max-width:100%;height:auto;border:1px solid var(--line);border-radius:8px}
figure.panel img{max-width:340px}figure.pair{display:flex;gap:1.2rem;flex-wrap:wrap;align-items:flex-start}figure.pair img{max-width:330px}
figcaption{margin-top:.5rem;font-size:.88rem;color:var(--muted);max-width:74ch}
.muted{color:var(--muted)}table.contents td:first-child{width:15rem;font-weight:600}table.contents td{border-bottom:1px solid var(--sub)}.contents-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:1rem}
.contents-grid section{background:var(--panel);border-radius:8px;padding:.4rem 1.1rem 1rem}.contents-grid h3{margin-top:.8rem}
.page-turn{display:flex;justify-content:space-between;gap:1rem;flex-wrap:wrap;border-top:1px solid var(--line);margin-top:3rem;padding-top:1.3rem}
footer{color:var(--muted);font-size:.85rem;margin-top:1.5rem}
@media(max-width:900px){.layout{display:block}.sidebar{position:static;height:auto}.content{padding:1.2rem}}
@media print{.sidebar,.page-turn{display:none}.layout{display:block}body{background:#fff;color:#000}}
"""


def _fragment(filename):
    text = (SOURCE / filename).read_text(encoding='utf-8')
    for name in GENERATED:
        marker = '<!--' + name + '-->'
        if marker in text:
            text = text.replace(marker, GENERATED[name]())
    text = re.sub(r'<!--controls:([a-z]+)-->', lambda m: controls_table(m.group(1)), text)
    if '<!--' in text:
        raise ValueError(f'{filename}: unknown marker ' + re.search(r'<!--[^>]*-->', text).group(0))
    return text.replace('{product}', NAME)


def _version():
    for node in ast.parse((PACKAGE / '__init__.py').read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and any(getattr(t, 'id', '') == 'bl_info' for t in node.targets):
            return '.'.join(map(str, _literal(node.value)['version']))
    raise ValueError('bl_info not found')


def contents_page_list():
    parts = {}
    for file, title, part in PAGES:
        parts.setdefault(part, []).append((file, title))
    return parts


def build(out=OUT):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    version = _version()
    bodies = {file: _fragment(file) for file, _, _ in PAGES}
    for index, (file, title, part) in enumerate(PAGES):
        body = bodies[file]
        nav = []
        for group, pages in contents_page_list().items():
            nav.append('<span class="part">' + escape(group) + '</span>')
            for target, label in pages:
                nav.append('<a href="' + target + '"' + (' class="current" aria-current="page"' if target == file else '')
                           + '>' + escape(label) + '</a>')
                if target == file:
                    heads = re.findall(r'<h2 id="([^"]+)">(.*?)</h2>', body)
                    if heads:
                        nav.append('<div class="onpage">' + ''.join(
                            '<a href="#' + h + '">' + re.sub('<[^>]+>', '', t) + '</a>' for h, t in heads) + '</div>')
        turn = []
        if index:
            prev = PAGES[index - 1]
            turn.append('<a rel="prev" href="' + prev[0] + '">Previous: ' + escape(prev[1]) + '</a>')
        if index + 1 < len(PAGES):
            nxt = PAGES[index + 1]
            turn.append('<a rel="next" href="' + nxt[0] + '">Next: ' + escape(nxt[1]) + '</a>')
        html = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
                '<meta name="viewport" content="width=device-width,initial-scale=1">'
                f'<title>{escape(NAME)} manual | {escape(title)}</title><style>{CSS}</style></head><body>'
                '<div class="layout"><aside class="sidebar"><div class="brand">' + escape(NAME) + '</div>'
                f'<div class="version">User manual, version {version}</div><nav aria-label="Chapters">' + ''.join(nav)
                + '</nav></aside><div class="content"><main><h1>' + escape(title) + '</h1>' + body
                + '<nav class="page-turn" aria-label="Next and previous">' + ''.join(turn) + '</nav>'
                + f'<footer>{escape(NAME)} {version} alpha. This manual describes the controls in this version.</footer>'
                '</main></div></div></body></html>')
        (out / file).write_text(html, encoding='utf-8')
    (out / 'contents.json').write_text(json.dumps([dict(file=f, title=t, part=p) for f, t, p in PAGES], indent=1),
                                       encoding='utf-8')
    (out / 'README.md').write_text(
        '# ' + NAME + ' user manual\n\nOpen [MANUAL.html](MANUAL.html) in a web browser. In Blender, the add-on\'s '
        'preferences have an Open ' + NAME + ' User Manual button that does the same.\n\n'
        + '\n'.join('- [' + t + '](' + f + ')' for f, t, _ in PAGES) + '\n', encoding='utf-8')
    # Pages from the previous manual layout, kept as links to their new home.
    for old, new in OLD_PAGES.items():
        title = next(t for f, t, _ in PAGES if f == new)
        (out / old).write_text('<!doctype html><html lang="en"><head><meta charset="utf-8">'
                               f'<meta http-equiv="refresh" content="0; url={new}"><title>{escape(title)}</title></head>'
                               f'<body><p>This page moved to <a href="{new}">{escape(title)}</a>.</p></body></html>',
                               encoding='utf-8')
    print('Built', len(PAGES), 'manual pages in', out)


# Old file name -> new file, so links saved from the previous manual still work.
OLD_PAGES = {
    'formats.html': 'MANUAL.html', 'groups.html': 'layers.html', 'tags-operations.html': 'naming-tags.html',
    'exr-suffixes.html': 'blend-modes.html', 'cutouts.html': 'animation.html', 'recovery.html': 're-export.html',
    'tags.html': 'naming-tags.html', 'tags-spine.html': 'naming-tags.html', 'generator.html': 'naming-tags.html',
    'naming-compatibility.html': 'naming-tags.html', 'blend-names.html': 'blend-modes.html', 'fonts.html': 'vectors.html', 'openexr.html': 'images.html', 'sources.html': 'credits.html',
}


if __name__ == '__main__':
    build()
