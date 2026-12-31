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

from ..branding import NAME, GITHUB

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
    ('passes.html', 'Render passes', 'Rendering and animation'),
    ('psd.html', 'PSD and PSB', 'Output formats'),
    ('rig.html', '2D Rig', 'Output formats'),
    ('blend.html', 'BLEND projects', 'Output formats'),
    ('svg.html', 'SVG', 'Output formats'),
    ('images.html', 'PNG, TIFF, JPEG and EXR', 'Output formats'),
    ('oca.html', 'OCA', 'Output formats'),
    ('troubleshooting.html', 'Troubleshooting', 'Quick lookup'),
    ('controls.html', 'All controls', 'Quick lookup'),
    ('glossary.html', 'Glossary', 'Quick lookup'),
    ('credits.html', 'Sources and credits', 'Quick lookup'),
    ('reference.html', 'Reference tables', 'Reference'),
    ('programmers.html', 'Programmers', 'Reference'),
    ('support.html', 'Support HandOff', 'Get involved'),
    ('roadmap.html', 'Roadmap', 'Get involved'),
    ('licence.html', 'Licensing', 'Licensing'),
]

EXPERIMENTAL = ('rig.html', 'oca.html')

# A mark for each output format, shown beside its name (sources in manual/images/CREDITS.md).
FORMAT_ICONS = {'psd.html': 'photoshop', 'rig.html': 'bone_data', 'blend.html': 'blender', 'svg.html': 'svg-logo',
                'images.html': 'file_image', 'oca.html': 'oca-icon'}


def format_icon(file):
    name = FORMAT_ICONS.get(file)
    return f'<i class="fmt fmt-{name}" aria-hidden="true" style="background-image:url(images/brand/formats/{name}.svg)"></i>' if name else ''

# One line per chapter for the contents list on the start page.
SUMMARIES = {
    'install.html': 'What you need, installing the ZIP and opening this manual from Blender.',
    'first-export.html': 'A small scene from View Layers to a layered PSD, step by step.',
    'how-it-works.html': 'View Layers, the File Output node, outputs and checking before you render.',
    'layers.html': 'How Collections become folders, how layer order is kept, and how files are named.',
    'naming-tags.html': 'Tags that merge, ungroup, hide or blend a layer.',
    'blend-modes.html': 'Where blends come from, how far they reach, and what each format supports.',
    'vectors.html': 'Editable Grease Pencil, curves and text, and sending the fonts with them.',
    'animation.html': 'Exporting a frame range, reused drawings and trimming.',
    're-export.html': 'Rebuilding files without rendering again, and managing saved renders.',
    'psd.html': 'Layered Photoshop documents, Smart Objects and the Video Timeline.',
    'svg.html': 'Editable vector files for Inkscape, Illustrator, Affinity and browsers.',
    'oca.html': 'Layered animation projects for Blender, After Effects and other OCA apps. Experimental.',
    'rig.html': 'Layers as a ready-placed rig for Spine, Rigby2D, DragonBones or Creature. Experimental.',
    'blend.html': 'Blender projects rebuilt from the artwork, in four setups.',
    'images.html': 'One image per layer, or a flat image, with clean file names.',
    'passes.html': 'Depth, normals and light passes beside each layer, and splitting a layer into its lights.',
    'troubleshooting.html': 'Common problems, known issues and how to report a problem.',
    'controls.html': 'Every control in one place, with where to find it and its default.',
    'reference.html': 'Tag and blend names in other apps, vector feature support and OpenEXR channels.',
    'glossary.html': 'The terms this manual uses.',
    'credits.html': 'Where the facts in this manual come from.',
    'programmers.html': 'For programmers changing the code: module map, where each change goes, house rules.',
    'licence.html': 'The GPL in plain words: what you can do with HandOff and with what it makes.',
    'roadmap.html': 'What was delivered recently and what is planned next.',
    'support.html': 'Sharing, reporting bugs, offering test projects, requests, code and donations.',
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
        ('still_frame', 'Still Frame', 'Writes one frame, chosen in Frame, even after an animation render. A single-frame render of another frame leaves it as it was.', None),
        ('use_groups', 'Use Groups', 'Turns Collections into folders. In VSE BLEND setups this is called Use Meta Strips.', 'On'),
        ('tag_profile', 'Tag Compatibility', 'Rewrites naming tags for Spine, Photoshop Generator or Krita. See Spine, Generator and Krita names.', 'No Conversion'),
        ('save_as_render', 'Save as Render', 'Applies the scene\'s view transform and look, as Blender\'s own Save as Render does.', None),
    ],
    'vector': [
        ('bake_svg_png', 'Rasterise Grease Pencil', 'PSD, SVG and OCA. Writes Grease Pencil and text as pixels instead of editable vectors.', None),
        ('svg_flat_text_material', 'Use Principled Colour for Text', 'PSD and SVG. Keeps text with a plain Principled material editable, using its Base Color.', None),
        ('keep_gp_layer_groups', 'Keep Single GP Layer Groups', 'PSD, SVG and OCA. Keeps a folder for a Grease Pencil object\'s only layer (often named "Converted Layer").', None),
    ],
    'shared': [
        ('fixed_crop', 'Fixed Crop Across Frames', 'PSD and BLEND. Gives every drawing of a layer the same crop. Shown when Trim whitespace is on.', None),
        ('number_single_drawings', 'Number Unchanging Drawings', 'OCA and BLEND. Adds a frame number to layers that never change (Hood.png becomes Hood_00001.png in OCA).', None),
        ('oca_ignore_hidden_layers', 'Ignore hidden layers', 'OCA and 2D Rig. Leaves out hidden layers instead of exporting them hidden.', None),
        ('oca_ignore_background', 'Ignore background layer', 'OCA and 2D Rig. Leaves out a View Layer you marked as the background.', None),
        ('oca_use_document_resolution', 'Use document resolution', 'OCA and 2D Rig. Stores every image at full canvas size instead of trimmed.', None),
        ('oca_scale', 'Scale', 'OCA and 2D Rig. Scales images, canvas and positions together. Enlarging does not add detail.', None),
    ],
    'psd': [
        ('psd_compression', 'PSD Compression', 'How pixel data is compressed. Automatic suits all tested apps. At 16 and 32-bit, Photopea reads only Automatic and ZIP with Prediction correctly.', None),
        ('psd_link_vectors', 'Link Vector Files', 'Smart Objects link to SVG files next to the PSD instead of storing them inside it.', None),
        ('psd_save_svg_files', 'Save SVG Files', 'Also saves each embedded SVG as a separate file.', None),
        ('svg_assets_folder', 'Assets Folder', 'Folder for saved or linked SVG files. Empty uses <document name>.assets.', 'Empty'),
    ],
    'svg': [
        ('svg_target', 'Target App', 'The app that will open the file. Sets layer names and how blend modes SVG lacks are drawn.', None),
        ('svg_frame_files', 'One SVG Per Frame', 'Writes one SVG per frame instead of one SVG holding every frame.', None),
        ('svg_root_mode', 'Root Group', 'Authored Collections uses your folders as they are. Custom Root wraps everything in one named group.', None),
    ],
    'oca': [
        ('oca_no_parent_folder', "Don't Generate OCA Parent Folder", 'Writes the OCA file and its folders straight into Directory instead of inside a <name>.oca folder.', 'Off'),
        ('oca_write_template', 'Write template image', 'Also writes a PNG of the whole picture.', None),
        ('oca_keep_png', 'Keep Alternative Artwork', 'Keeps the other version (PNG or SVG) of each drawing as a companion file.', None),
        ('oca_half_float', 'Half-float EXR (F16)', 'At 32-bit, stores EXR images as half float to save space.', None),
    ],
    'rig': [
        ('rig_target', 'Document Type', 'The rig app the file is written for: Rigby2D, Spine, DragonBones or Creature.', 'Rigby2D'),
        ('rig_spine_version', 'Spine Version', 'Spine only. Writes the file for Spine 3.8, 4.2 or 4.3.', '4.2'),
        ('rig_spine_atlas', 'Runtime Atlas', 'Spine only. Also writes the texture sheet and .atlas file a Spine runtime loads.', 'On'),
        ('rig_atlas_padding', 'Sheet Padding', 'Under Texture Sheet, for outputs that write a sheet. Clear pixels kept between pictures on the sheet.', '2 px'),
        ('rig_automesh', 'AutoMesh', 'Builds a mesh, bones and weights for each layer from the 3D scene and animates them from the rendered frames.', 'Off'),
        ('rig_automesh_mode', 'Optimise', 'With AutoMesh. Optimise based on movement keeps a picture only where the look changes; Optimise (general) keeps every rendered frame that differs.', 'Optimise based on movement'),
        ('rig_automesh_spacing', 'Grid Spacing', 'With AutoMesh. Distance in pixels between mesh points inside a layer.', '24 px'),
        ('rig_automesh_step', 'Picture Every', 'With Optimise (general). Keeps a rendered picture every this many frames, counted from the first. Bones are keyed on every frame either way.', '1 (every frame)'),
        ('rig_simplify', 'Simplify Bones', 'With AutoMesh. A bone that never moves against its parent hands its weights to that parent and is left out.', 'On'),
        ('rig_simplify_threshold', 'Movement Threshold', 'With Simplify Bones. A bone is still when nothing it carries moves further than this against its parent on any rendered frame.', '0.5 px'),
        ('rig_simplify_chains', 'Simplify Chains', 'With Simplify Bones. Also folds a still bone in the middle of a moving limb, such as a twist bone. Off folds only whole still branches, such as an unused face.', 'On'),
        ('rig_ik', 'IK Constraints', 'With AutoMesh. Limbs the 3D rig poses by IK get an IK constraint and a target bone. The baked bone keys stay too.', 'On'),
        ('rig_ik_switch', 'Follow IK/FK Switch', 'With IK Constraints. Keys the IK mix from the 3D rig: 1 while the limb follows its IK target, 0 while it is posed by FK.', 'On'),
        ('rig_key_tolerance', 'Key Tolerance', 'With AutoMesh. Leaves out keys that a straight line between their neighbours gives within this distance. 0 keeps a key on every frame.', '0.25 px'),
        ('rig_actions', 'Animations', 'How the render is divided into named animations: Automatic (NLA strips when there are any), Whole Render, NLA Strips or Timeline Markers.', 'Automatic'),
        ('rig_events', 'Markers as Events', 'Writes timeline markers and the pose markers of active actions as events.', 'On'),
    ],
    'blend': [
        ('native_configuration', 'Setup', 'Scene Contents, Layer Strips, VSE Baked or VSE Hybrid. See BLEND projects.', None),
        ('native_media_format', 'Artwork Format', 'Image format for the project\'s media. Automatic uses half-float EXR for new renders.', None),
        ('native_separate_layer_scenes', 'Separate Layers by Scene', 'Layer Strips and Hybrid: one scene per layer instead of one scene with a View Layer per layer.', None),
        ('native_keep_source_camera', 'Keep Source Camera Position', 'Scene Contents: keeps the camera where it was instead of moving it to the world centre.', None),
        ('use_folders', 'Use Folders', 'Puts media files in folders that follow your Collections.', None),
        ('use_custom_media_name', 'Custom Media Folder', 'Choose the media folder name (Media Folder). Off uses Textures.', None),
    ],
    'passes': [
        ('passes', 'Render Passes', 'Per output. Adds each View Layer\'s ticked render passes beside its layer, hidden in a Passes folder, or as extra image files.', 'Off'),
        ('passes_only', 'Passes Only', 'Shown when Render Passes is ticked. Writes only the passes to this output, visible, without the layers themselves.', 'Off'),
        ('deconstruct', 'Deconstruct Combined', 'Per output. Splits each rendered layer into its ticked light passes as Add layers that rebuild the Combined image.', 'Off'),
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
}


def label_cells(page):
    """Give every table cell its column heading, so a phone can show rows as cards."""
    def table(match):
        heads = [re.sub('<[^>]+>', '', h).strip() for h in re.findall(r'<th[^>]*>(.*?)</th>', match.group(0), re.S)]
        def row(found):
            cells = iter(heads)
            return re.sub(r'<td(?![^>]*data-label)', lambda m: '<td data-label="%s"' % escape(next(cells, ''), quote=True), found.group(0))
        return re.sub(r'<tr>(?:(?!</tr>).)*</tr>', row, match.group(0), flags=re.S) if heads else match.group(0)
    return re.sub(r'<table>.*?</table>', table, page, flags=re.S)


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
        cells = [escape(b.get('label')),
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


# The policy table's notes are written for developers. The manual says the same in an artist's words.
PLAIN_NOTES = (
    ('Current PSD writer separates', 'PSD writes the fill and the stroke as two shapes.'),
    ('Native descriptor subset', 'Simple linear and circular gradients only, and still being checked in editors. Expect pixels with the SVG source attached.'),
    ('PSD exports fitted editable outlines', 'PSD gets an editable outline of the stroke. SVG uses Inkscape PowerStroke, which other apps may show as a plain outline.'),
    ('Affine-compatible GP geometry', 'Copies that only move, turn or scale share one drawing. Any other difference makes a separate drawing.'),
    ('Automatic relative SVG source links', 'PSD can link SVG files kept beside it (Link Vector Files). Not yet tested in Photoshop.'),
)


def _plain_note(note):
    for start, plain in PLAIN_NOTES:
        if note.startswith(start):
            return plain
    return note


def vector_features():
    from ..core.policy import capabilities
    status = {'implemented': 'Yes', 'limited': 'Limited', 'unsupported': 'No', 'unverified': 'Untested', 'planned': 'Planned', 'not_implemented': 'No'}
    stock = 'Support describes this exporter'          # the policy table's default note: said once, above the table
    rows = [[escape(r['source']), escape(status.get(r['svg_writer'], r['svg_writer'])),
             escape(status.get(r['psd_writer'], r['psd_writer'])), '' if r['notes'].startswith(stock) else escape(_plain_note(r['notes']))] for r in capabilities().values()
            if not r['source'].startswith('Unsupported vector feature')]
    return table(['Blender feature', 'SVG', 'PSD', 'Limits'], rows)


def contents():
    groups = []
    for number, (part, pages) in enumerate(contents_page_list().items()):
        rows = ''.join('<tr><td>' + format_icon(f) + '<a href="' + f + '">' + escape(t) + '</a></td><td>' + escape(SUMMARIES[f]) + '</td></tr>'
                       for f, t in pages if f != 'MANUAL.html')
        if rows:
            groups.append(f'<div class="p{number % 8}"><h3 class="part-head">' + escape(part) + '</h3><table class="contents">' + rows + '</table></div>')
    return ''.join(groups)


GENERATED = {
    'contents': contents, 'tag-matrix': tag_matrix, 'tag-details': tag_details, 'blend-names': blend_names,
    'exr-channels': exr_channels, 'sources': sources, 'vector-features': vector_features,
}


# ---------------------------------------------------------------- page assembly

CSS = """:root{color-scheme:dark;--bg:#222324;--panel:#18191a;--fg:#f2f2f2;--muted:#b4b6b8;--accent:#fff;--line:#414446;--sub:#303234;--warm:#d9d9d9;--sig:#f2b98a;--butter:#ecd99a;--rose:#e9a9b4;--lilac:#d6b4e2;--sand:#cfc6b4;--part:var(--sig);--display:'Red Hat Display',system-ui,sans-serif}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:17px/1.65 system-ui,sans-serif}
a{color:var(--accent);text-underline-offset:.18em}a:focus-visible{outline:3px solid var(--accent);outline-offset:3px}
.layout{display:grid;grid-template-columns:300px minmax(0,1fr);max-width:1480px;margin:auto}
.sidebar{position:sticky;top:0;height:100vh;overflow:auto;background:var(--panel);padding:1.5rem 1.3rem 2rem 1.4rem}
.sidebar a.masthead{display:flex;align-items:center;gap:.9rem;margin:0 0 .4rem;padding:0;border:0;color:var(--fg);background:none}
.brand{font:900 2rem/1 var(--display);letter-spacing:.01em}.mark{display:block;width:84px;height:84px;flex:none;border-radius:12px}.masthead>div{flex:1;text-align:center}.version{color:var(--muted);font-size:.8rem;margin-top:.35rem;line-height:1.3}
.part{display:block;margin:1.5rem 0 .45rem;padding:.75rem 0 0;border-top:1px solid var(--line);color:var(--part);font:900 .8rem/1.2 var(--display);text-transform:uppercase;letter-spacing:.09em}
.repo+.navtoggle+.navbtn+nav>div:first-child>.part,.repo+.part{margin-top:1.1rem}.sidebar a.repo{display:flex;align-items:center;justify-content:center;gap:.5rem;margin:.6rem 0 0;padding:.4rem .7rem;border:1px solid var(--line);border-radius:999px;font-size:.84rem;color:var(--muted)}.sidebar a.repo:hover{color:#fff;border-color:var(--sig)}.repo svg{width:1.05rem;height:1.05rem;fill:currentColor;flex:none}
.sidebar a{display:block;margin-left:-.7rem;padding:.26rem .6rem .26rem calc(.7rem - 3px);text-decoration:none;font-size:.93rem;color:#dcdddd;border-left:3px solid transparent;border-radius:0 5px 5px 0}
.sidebar a:hover{background:#242526;color:#fff}
.sidebar a.current{background:var(--sub);color:#fff;font-weight:700;border-left-color:var(--part)}
.sidebar .onpage{margin:.15rem 0 .5rem;border-left:1px solid var(--line);margin-left:.25rem}
.sidebar .onpage a{margin-left:0;font-size:.82rem;color:var(--muted);padding:.16rem .6rem .16rem .8rem;border-left:0}
.p0{--part:#e2605b}.p1{--part:#f1a355}.p2{--part:#f1dc55}.p3{--part:#7bcc7b}.p4{--part:#5db6ea}.p5{--part:#8d59da}.p6{--part:#c673b8}.p7{--part:#ffffff}
.eyebrow{display:block;color:var(--part);font:900 .8rem/1.2 var(--display);text-transform:uppercase;letter-spacing:.09em;margin-bottom:.5rem}
.content{min-width:0;padding:2.2rem clamp(1rem,4vw,3.5rem)}main{max-width:920px}
h1{font:900 clamp(1.9rem,4vw,2.6rem)/1.15 var(--display);margin:.2rem 0 1rem}h2{font:800 1.5rem/1.25 var(--display);margin-top:2.6rem;border-top:1px solid var(--line);padding-top:1.5rem}
h2::before{content:'';display:inline-block;width:.5rem;height:.5rem;border-radius:50%;background:var(--part);margin-right:.6rem;vertical-align:.18em}
h3{font-size:1.1rem;margin-top:1.8rem;color:#fff}p,li{max-width:74ch}.lead{font-size:1.12rem;color:var(--fg)}
.summary{padding:1rem 1.2rem;background:var(--sub);border-left:4px solid var(--part);border-radius:6px;margin:1.3rem 0}
.note{padding:.8rem 1rem;border-left:4px solid var(--butter);background:#2b2c2d;border-radius:6px}
ol.steps>li{margin:.9rem 0;padding-left:.3rem}
.table-wrap{overflow-x:auto;margin:1.2rem 0}table{width:100%;border-collapse:collapse;font-size:.9rem;line-height:1.45}
th,td{text-align:left;vertical-align:top;padding:.6rem .7rem;border-bottom:1px solid var(--line)}th{background:var(--sub);font-size:.78rem;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);border-bottom:2px solid var(--part)}td:first-child{font-weight:600;color:#fff}td:first-child{white-space:nowrap}
.wide td:first-child{white-space:normal}
code{background:var(--sub);padding:.05rem .3rem;border-radius:3px;font-size:.92em}pre{background:var(--panel);padding:1rem;overflow:auto;border-radius:6px;line-height:1.45}pre code{background:none;padding:0}
figure{margin:1.8rem 0}img.thumb{float:right;width:96px;height:96px;margin:.2rem 0 .8rem 1.2rem;border-radius:14px}img.thumb.small{width:56px;height:56px;border-radius:9px}h2,h3{clear:right}figure.banner{margin:.9rem 0 1rem}figure.banner img{width:100%;aspect-ratio:4/1;object-fit:cover;border-radius:8px}figure img{display:block;max-width:100%;height:auto;border:1px solid var(--line);border-radius:8px}
figure.panel img{max-width:340px}figure.pair{display:flex;gap:1.2rem;flex-wrap:wrap;align-items:flex-start}figure.pair img{max-width:330px}
ol.steps>li::marker{color:var(--part);font-weight:800}.exp{display:inline-block;font:800 .68rem/1 var(--display);text-transform:uppercase;letter-spacing:.06em;color:#1b1b1c;background:var(--rose);border-radius:3px;padding:.2rem .35rem;margin-left:.35rem;vertical-align:.12em}
.rigdemo{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:.8rem;margin:1.4rem 0 .6rem}.rd-stage img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}.rd-pic .rd-stage{opacity:.55;transition:opacity .25s,border-color .25s}.rd-pic.near .rd-stage{opacity:1;border-color:var(--part)}.rd-live .rd-stage{border-color:var(--fg)}
@media(max-width:700px){.rigdemo{grid-template-columns:repeat(2,minmax(0,1fr))}}.rd-stage{position:relative;aspect-ratio:9/16;background:#3a3b3c;border:1px solid var(--line);border-radius:8px;overflow:hidden}
.rd-stage canvas{position:absolute;inset:0;width:100%;height:100%}.rd-label{font-size:.88rem;color:var(--muted);margin:.5rem 0 0;line-height:1.4}.rd-label strong{color:var(--part)}
.rd-bar{display:flex;flex-wrap:wrap;gap:.9rem;align-items:center;font-size:.9rem;max-width:620px}.rd-bar input[type=range]{flex:1;min-width:140px;accent-color:var(--sig)}.rd-bar button,.rd-bar select{background:var(--sub);color:var(--fg);border:1px solid var(--line);border-radius:5px;padding:.3rem .8rem;font:inherit}.rd-bar button{min-width:4.6rem}
.pair{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:1rem;align-items:start}.pair figure{margin:1rem 0}
.setups{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:1rem;margin:1.4rem 0 .5rem}.setup{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:.9rem .9rem 1rem;display:flex;flex-direction:column}
.setup h3{display:flex;align-items:center;gap:.4rem;margin:0 0 .7rem;font:800 1.02rem/1.2 var(--display)}.setup h3 span:first-of-type{margin-left:.15rem}.setup .ico{display:inline-block;flex:none;width:20px;height:20px;opacity:.92;background:center/contain no-repeat}.setup .shot{width:100%;border-radius:5px;border:1px solid var(--line);margin-bottom:.7rem}.setup p{font-size:.86rem;line-height:1.45;margin:0 0 .5rem;color:var(--muted)}.setup .best{margin-top:auto;color:var(--fg)}.setup .best strong{color:var(--part);font-size:.72rem;text-transform:uppercase;letter-spacing:.05em;display:block}.dflt{background:var(--butter)}
figcaption{margin-top:.5rem;font-size:.88rem;color:var(--muted);max-width:74ch}
.muted{color:var(--muted)}.clip video{display:block;width:100%;height:auto;border-radius:6px;border:1px solid var(--line);background:#111}.part-head{color:var(--part);font:900 .86rem/1.2 var(--display);text-transform:uppercase;letter-spacing:.09em;margin:2rem 0 .5rem;padding-bottom:.45rem;border-bottom:2px solid var(--part)}.fmt{display:inline-block;width:1.25em;height:1.25em;margin-right:.5em;vertical-align:-.26em;background:center/contain no-repeat}.fmt-oca-icon{background-color:var(--sand);border-radius:4px;background-size:82%}table.contents td:first-child{width:15rem;font-weight:600}table.contents td{border-bottom:1px solid var(--sub)}.contents-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:1rem}
.contents-grid section{background:var(--panel);border-radius:8px;padding:.4rem 1.1rem 1rem}.contents-grid h3{margin-top:.8rem}
.page-turn{display:flex;justify-content:space-between;gap:1rem;flex-wrap:wrap;border-top:1px solid var(--line);margin-top:3rem;padding-top:1.3rem}
footer{color:var(--muted);font-size:.85rem;margin-top:1.5rem}
.navtoggle,.navbtn{display:none}
@media(max-width:900px){.layout{display:block}.sidebar{position:static;height:auto;padding-bottom:.9rem}.content{padding:1.2rem}
.navtoggle{display:block;position:absolute;opacity:0;width:1px;height:1px}
.navbtn{display:flex;align-items:center;justify-content:space-between;margin-top:.8rem;padding:.7rem .9rem;border:1px solid var(--line);border-radius:8px;background:var(--sub);color:#fff;font-weight:600;cursor:pointer}
.navbtn::after{content:"Show";font-weight:400;color:var(--muted)}.navtoggle:checked+.navbtn::after{content:"Hide"}
.navtoggle:focus-visible+.navbtn{outline:2px solid var(--sig);outline-offset:2px}
.sidebar nav{display:none}.navtoggle:checked~nav{display:block}}
@media(max-width:700px){.table-wrap{overflow-x:visible}
.table-wrap table,.table-wrap tbody,.table-wrap tr,.table-wrap td{display:block;width:auto}
.table-wrap thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.table-wrap tr{margin:.7rem 0;padding:.7rem .9rem;border:1px solid var(--line);border-radius:8px;background:#2b2c2d}
.table-wrap td{border:0;padding:.2rem 0;white-space:normal!important;overflow-wrap:anywhere}.table-wrap td:empty{display:none}
.table-wrap td:first-child{font-size:1rem;padding-bottom:.35rem}
.table-wrap td[data-label]:not(:first-child)::before{content:attr(data-label);display:block;margin-top:.35rem;font-size:.72rem;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)}
table.contents,table.contents tbody,table.contents tr,table.contents td{display:block;width:auto}table.contents tr{padding:.55rem 0;border-bottom:1px solid var(--line)}table.contents td{border:0;padding:.1rem 0;white-space:normal!important}
pre{font-size:.85rem}h1{overflow-wrap:anywhere}}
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
        groups = list(contents_page_list())
        for number, (group, pages) in enumerate(contents_page_list().items()):
            nav.append(('</div>' if number else '') + f'<div class="p{number % 8}"><span class="part">' + escape(group) + '</span>')
            for target, label in pages:
                nav.append('<a href="' + target + '"' + (' class="current" aria-current="page"' if target == file else '')
                           + '>' + format_icon(target) + escape(label) + ('<span class="exp">exp</span>' if target in EXPERIMENTAL else '') + '</a>')
                if target == file:
                    heads = re.findall(r'<h2 id="([^"]+)">(.*?)</h2>', body)
                    if heads:
                        nav.append('<div class="onpage">' + ''.join(
                            '<a href="#' + h + '">' + re.sub('<[^>]+>', '', t) + '</a>' for h, t in heads) + '</div>')
        nav.append('</div>')
        colour = 'p%d' % (groups.index(part) % 8)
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
                '<div class="layout"><aside class="sidebar"><a class="masthead" href="MANUAL.html"><img class="mark" src="images/brand/handoff-logo.svg" alt="HandOff logo: two hands passing a cube and two sheets">'
                '<div><div class="brand">' + escape(NAME) + '</div>'
                f'<div class="version">User manual<br>version {version}</div></div></a>'
                f'<a class="repo" href="{GITHUB}"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27s1.36.09 2 .27c1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8z"/></svg>HandOff on GitHub</a>'
                '<input class="navtoggle" id="navtoggle" type="checkbox" aria-label="Show the chapter list"><label class="navbtn" for="navtoggle">Chapters</label>'
                '<nav aria-label="Chapters">' + ''.join(nav)
                + f'</nav></aside><div class="content"><main class="{colour}"><span class="eyebrow">' + escape(part) + '</span><h1>'
                + escape(title) + '</h1>' + body
                + '<nav class="page-turn" aria-label="Next and previous">' + ''.join(turn) + '</nav>'
                + f'<footer>{escape(NAME)} {version}. This manual describes the controls in this version.</footer>'
                '</main></div></div></body></html>')
        (out / file).write_text(label_cells(html), encoding='utf-8')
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
