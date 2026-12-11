"""Task-focused manual copy, shared by the offline manual and generated wiki."""
import ast
from html import escape
import os
from pathlib import Path
from ..runtime.paths import PACKAGE_ROOT

PAGES = [
    ('MANUAL.html', 'Your first export', 'Start here'),
    ('formats.html', 'Choose a format', 'Start here'),
    ('groups.html', 'Collections and layers', 'Organise artwork'),
    ('tags-operations.html', 'Export directives', 'Organise artwork'),
    ('exr-suffixes.html', 'Layer blend modes', 'Organise artwork'),
    ('cutouts.html', 'Cut-out artwork and animation', 'Organise artwork'),
    ('oca.html', 'Animation (.OCA)', 'Export'),
    ('vectors.html', 'Vector artwork (.SVG)', 'Export'),
    ('fonts.html', 'Deliver fonts', 'Export'),
    ('recovery.html', 'Retry and troubleshooting', 'Recover'),
    ('psd.html', 'PSD and PSB stills and animation', 'Export'),
    ('tags.html', 'Naming compatibility', 'Advanced reference'),
    ('tags-spine.html', 'Spine naming reference', 'Advanced reference'),
    ('generator.html', 'Photoshop Generator names', 'Advanced reference'),
    ('openexr.html', 'OpenEXR channels', 'Advanced reference'),
    ('sources.html', 'Sources and credits', 'Reference'),
]


def runtime_properties():
    source = Path(os.environ.get('HANDOFF_DOC_RUNTIME_SOURCE') or PACKAGE_ROOT/'__init__.py')
    tree = ast.parse(source.read_text())
    fields = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == 'AdditionalExport':
            for field in node.body:
                if isinstance(field, ast.AnnAssign) and isinstance(field.annotation, ast.Call):
                    options = {}
                    for kw in field.annotation.keywords:
                        try: options[kw.arg] = ast.literal_eval(kw.value)
                        except (ValueError, TypeError): pass
                    fields[field.target.id] = options
    return fields


def runtime_version():
    source=Path(os.environ.get('HANDOFF_DOC_RUNTIME_SOURCE') or PACKAGE_ROOT/'__init__.py')
    for node in ast.parse(source.read_text()).body:
        if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='bl_info' for t in node.targets):
            try:
                info=ast.literal_eval(node.value)
                return '.'.join(map(str,info['version']))
            except (ValueError,TypeError,KeyError):pass
    return None


def writer_blend_rows():
    path=PACKAGE_ROOT/'exports/pipeline.py'
    if not path.is_file():path=PACKAGE_ROOT/'psd_worker.py'
    mapping={}
    for node in ast.parse(path.read_text()).body:
        if isinstance(node,ast.Assign):
            for target in node.targets:
                if isinstance(target,ast.Name) and target.id in ('BLENDS','OCA_BLENDS'):
                    mapping[target.id]=ast.literal_eval(node.value)
    rows=[];seen=set()
    for name,mode in mapping.get('OCA_BLENDS',{}).items():
        if mode in seen:continue
        seen.add(mode)
        ps=mapping.get('BLENDS',{}).get(name,'')
        rows.append([name.replace('_',' ').title(),'<code>'+escape(mode)+'</code>',ps.replace('_',' ').title()])
    return rows


def figure(name, alt, caption):
    return f'<figure><img src="images/{name}.png" alt="{escape(alt, quote=True)}" loading="lazy"><figcaption>{caption}</figcaption></figure>'


def table(headers, rows):
    return '<div class="table-wrap"><table><thead><tr>'+''.join('<th scope="col">'+escape(x)+'</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+x+'</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table></div>'


def chapters():
    fields = runtime_properties()
    extended = 'oca_scale' in fields
    pages = {}
    pages['MANUAL.html'] = '''<section id="first-export"><h2>Make one layered file first</h2>
<p class="lead">HandOff turns the image inputs on a Blender <strong>File Output</strong> node into deliverables such as layered PSD, BLEND, SVG and OCA documents.</p>
<div class="outcome"><strong>Goal:</strong> render once and find a layered document in your chosen folder.</div>
<ol class="steps"><li><strong>Install:</strong> Preferences → Add-ons → Install from Disk. Select <code>HandOff-v#.zip</code>. Enable HandOff.</li>
<li><strong>Open the Compositor.</strong> Connect the artwork images you want to a File Output node. A Render Layers node supplies each source image.</li>
<li><strong>Select that File Output node.</strong> Open its Node sidebar, expand <strong>HandOff - Additional Exports</strong> and switch <strong>HandOff</strong> on.</li>
<li><strong>Add one destination.</strong> Press <strong>Add Format Output</strong>, select <strong>.PSD</strong>, and choose its <strong>Directory</strong>. Enable <strong>Use Groups</strong> to retain Collection folders. Leave <strong>Flatten Image</strong> off for separate layers.</li>
<li><strong>Check the result before rendering.</strong> Open <strong>Additional Output Paths</strong> and use <strong>Check Export Status</strong> to review the path and layer grouping.</li>
<li><strong>Render an image (F12).</strong> Wait for conversion to finish, then open the PSD from the displayed path.</li></ol>
<p><strong>Expected result:</strong> a PSD containing the connected artwork. The native File Output continues writing its own configured files.</p>'''+figure('export-workflow','Hatshepsut artwork flowing through compositor inputs to PSD, SVG and OCA deliverables.','Workflow diagram using an actual Hatshepsut export. It is not a Blender UI screenshot.')+'''
<h2 id="next-step">Choose your next task</h2><ul>
<li><a href="groups.html">Put layers into useful folders.</a></li><li><a href="formats.html">Choose a different deliverable.</a></li>
<li><a href="psd.html">Export a layered still or PSD animation.</a></li><li><a href="oca.html">Export an OCA animation.</a></li><li><a href="recovery.html">Fix a failed export or retry cached pixels.</a></li></ul>
</section>'''
    pages['formats.html'] = '<section id="formats"><h2>Choose by what you need to edit</h2>'+table(['You need','Choose','What to keep together'],[
        ['Layered paint or supported native vector/text artwork','<strong>.PSD</strong>','The PSD. Its SVG sources are embedded in it. PSD switches to PSB when its limits require it.'],
        ['A large Photoshop document','<strong>.PSB</strong>','The PSB, with its SVG sources embedded.'],
        ['Layered animation with a PSD Video Timeline','<strong>.PSD / .PSB</strong>','The PSD or PSB, with its SVG sources embedded.'],
        ['Layered animation interchange','<strong>.OCA</strong>','The OCA document and every referenced asset folder.'],
        ['Editable Blender scenes or sequencer projects','<strong>.BLEND</strong>','The generated BLEND and its adjacent media folder.'],
        ['Editable supported GP/Curve/Text paths','<strong>.SVG</strong>','The SVG; raster fallbacks are embedded. Font files may still be required for live text.'],
        ['Ordinary images','<strong>.PNG / .TIFF / .JPEG</strong>','The exported image files. JPEG discards transparency.'],
        ['HDR pixels or render passes','<strong>.EXR</strong>','The EXR files; verify how your receiving application interprets the channels.'],
        ['Fonts used by Blender text','<strong>FONTS</strong>','The <code>.fonts.json</code> inventory and companion <code>.fonts</code> folder.'],
    ])+'''<p><strong>Start with 8-bit output</strong> for normal character artwork. Choose higher precision when you need it, and check the file in your receiving application. A format’s theoretical features are not a promise that HandOff writes all of them.</p>
<h2 id="layers-or-flat">Separate layers or a composite?</h2><p><strong>Flatten Image</strong> makes a composite. Leave it off to preserve available layers. <strong>Use Groups</strong> retains the Collection-derived hierarchy where the destination supports it.</p></section>'''
    pages['groups.html'] = '''<section id="collection-groups"><h2>Collections become document folders</h2>
<p>File Output inputs select the artwork and its stack order. Source Collections supply folder names and colour labels. HandOff traces the connected source; renaming a socket alone does not change which Blender objects it renders.</p>'''+figure('collection-layers','Hatshepsut artwork pieces alongside their Collection-derived folders and paint layers.','Actual Hatshepsut assets, arranged to show the difference between a folder and a paint layer.')+'''
<ol><li>Organise the source objects into Collections.</li><li>Connect each desired artwork image to the File Output node.</li><li>Enable <strong>Use Groups</strong> on the destination.</li><li>Use <strong>Check Export Status</strong> to inspect the proposed hierarchy.</li></ol>
<p><strong>Expected result:</strong> the exported document contains the retained Collection folders and their artwork. A group and its child paint layer may legitimately share a name.</p>
<details><summary>Repeated groups and ambiguous sources</summary><p>Interleaved compositor inputs can split a Collection into separate group runs to retain paint order. HandOff uses a relevant child name when a repeated folder needs distinguishing. An input covering several Collections can remain at the root rather than being assigned by guesswork.</p></details>
<h2 id="collection-colours">Colour labels are organisational</h2><p>Paint layers follow their owning Collection. An explicitly untagged Collection stops ancestor colour inheritance. SVG highlights use white for untagged content; PSD uses its native Grey label. The receiving application decides which labels it displays, especially for groups. A missing Krita group swatch alone does not prove that the PSD metadata is absent.</p>
<p>To merge, remove or hide selected exported containers, use the <a href="tags-operations.html">export directives</a>.</p></section>'''
    oca = '''<section id="oca-export"><h2>Export the rendered frame range</h2><div class="outcome"><strong>Goal:</strong> one OCA project with ordered layers and a sequence of frame assets.</div>
<ol class="steps"><li>Add an <strong>.OCA</strong> destination and choose its Directory.</li><li>Enable <strong>Use Groups</strong> when you need Collection folders. Leave Flatten Image off for separate layers.</li><li>Set Blender’s animation start, end and frame rate.</li><li>Use <strong>Render Animation</strong> (Ctrl+F12). Render Image (F12) exports the current still instead.</li><li>Move or share the <strong>whole project</strong>, including all referenced assets, then import its OCA document in the receiving application.</li></ol>
<p><strong>Expected result:</strong> each published artwork layer has frames in the rendered range. Each enabled destination uses its selected mode and any Still Frame setting.</p>'''+figure('animation-frames','Three Hatshepsut ForeArm_L frames at their exported OCA canvas positions.','Actual Hatshepsut OCA assets reconstructed at their saved frame positions. Each retained image can have different bounds; the canvas and placement remain consistent.')+'''
<h2 id="oca-trimming">Trim whitespace without moving the artwork</h2><p><strong>Trim Whitespace</strong> removes pixels outside occupied alpha bounds. The OCA frame stores its centre in document coordinates, so a smaller image stays in the correct place. RGB hidden under zero alpha does not define the occupied area. <strong>Save as Render</strong> controls colour handling, not cropping.</p><p>When Trim Whitespace is enabled, native BLEND and PSD animation trim each drawing to its own visible bounds, and a drawing that only moves keeps one image. In a Scene Contents BLEND, a changing position or crop size becomes stepped Location or Scale keys in the <strong>Crop placement</strong> group, so the artwork keeps its original pixel density. To move or scale trimmed artwork, transform a parent Empty or rig: the keys are local and follow it. PSD Timeline stores the same placement on its clips. Enable <strong>Fixed Crop Across Frames</strong> on an output when every drawing of a layer should share one crop size. It stores more pixels and adds no placement keys.</p>'''+figure('alpha-trimming','An actual ForeArm_R export in its full canvas and the same occupied rectangle with smaller bounds.','Bounds diagram derived from the exported ForeArm_R alpha channel. Dimensions shown here describe this example, not every scene.')
    if extended:
        defs = [
            ('oca_no_parent_folder',"Don't Generate OCA Parent Folder",'Off creates a self-contained Character.oca project folder; on uses the legacy document plus sibling artwork layout.'),
            ('oca_ignore_hidden_layers','Ignore hidden layers','Omit hidden layers and hidden descendants; otherwise retain their visibility metadata.'),
            ('oca_ignore_background','Ignore background layer','Omit only explicitly marked backgrounds. Combined and the bottom layer are not background by assumption.'),
            ('oca_write_template','Write template image','Write a reference composite of eligible visible artwork.'),
            ('trim_empty_pixels','Trim whitespace','Crop each frame to occupied alpha bounds; retain placement.'),
            ('oca_padding','Padding','Visible only with Trim whitespace enabled. Add transparent pixels around the cropped, scaled artwork without moving its centre.'),
            ('oca_scale','Scale','Resize artwork, canvas and positions together. Range: greater than 0% through 400%. Values over 100% enlarge pixels; this is ordinary resampling, not AI detail recovery.'),
            ('bake_svg_png','Rasterise Grease Pencil','Use rendered pixels instead of supported editable vectors.'),
            ('oca_keep_png','Keep Alternative Artwork','Keep the unselected representation as a companion.'),
            ('oca_half_float','Half-float EXR (F16)','For 32-bit destinations only, store half-float EXR artwork.'),
        ]
        if 'oca_use_document_resolution' in fields:
            defs=[row for row in defs if row[0] not in ('trim_empty_pixels','oca_padding')]
            defs.insert(4,('oca_use_document_resolution','Use document resolution','Retain full-canvas raster cels without resampling; off allows shared trimming.'))
        rows=[]
        for key,label,description in defs:
            default=False if key=='oca_no_parent_folder' else fields.get(key,{}).get('default','Check this build')
            if isinstance(default,bool): default='On' if default else 'Off'
            elif key=='oca_scale': default=f'{default:g}%'
            elif key=='oca_padding': default=f'{default} px'
            rows.append([label,str(default),description])
        oca+='<h2 id="oca-controls">Destination controls</h2><p>Defaults below come from this source build’s actual property definitions. Saved projects can retain other values. Write Spine JSON is a hidden legacy setting, not an available OCA destination control.</p>'+table(['Control','Default','Use it to'],rows)
        oca+='''<h2 id="oca-vectors">SVG or rendered pixels?</h2><p>Supported GP sources can produce individual SVG-backed vector layers. Compositor processing or unsupported visual features retain raster output. <strong>Rasterise Grease Pencil</strong> requests the rendered representation.</p><p>Leave <strong>Keep Alternative Artwork</strong> off for one representation per logical layer. When enabled, extra source/preview files are non-displaying companions, not a second visible layer. Companion folders are HandOff’s convention; they are not required OCA layer types.</p>
<details id="oca-authoring"><summary>Advanced OCA authoring and shared artwork</summary><p>In View Layer Properties, HandOff OCA Authoring exposes Export Opacity, Frame Opacity, Inherit Alpha, OCA Blend, Keep Independent, Source View Layer, Nested OCA Document and OCA Background. Reference controls include Source Layer ID, Time Offset and Reference Offset. Collection Properties exposes HandOff OCA Group with opacity, alpha inheritance, blend and group isolation. A background layer is marked by the View Layer custom property <code>handoff_oca_background=True</code>. These settings author document metadata, not rendered alpha. Confirm importer behaviour before relying on them. Ordinary independent layers are not clones merely because they look alike.</p><p>OCA 1.3 does not provide a full Blender rig, interpolated rotation/scale animation or native mask/effect objects. Extra properties used by an importer are extensions, not proof of general OCA compatibility.</p></details>'''
    else:
        oca+='''<h2 id="oca-controls">Controls in this installed build</h2><p>This package has <strong>Trim Whitespace</strong>, the shared destination controls and rendered frame sequences. It does not expose the extended seven-control OCA panel or OCA SVG/clone/nested-document authoring. GitHub’s newer source contains additional controls despite using the same version number; follow documentation for the code you installed.</p><p>Do not look for a Scale, Padding or Write Spine JSON checkbox in this build. They are not hidden behind Tag Compatibility.</p>'''
    oca+='''<h2 id="oca-project">Keep asset links intact</h2><p>A legacy layout places <code>Character.oca</code> beside an asset directory named <code>Character/</code>. Builds offering project-directory output can use <code>Character.oca/Character.oca</code>. The OCA document’s relative file paths determine where its assets belong. Neither layout requires ZIP packaging.</p>
<details><summary>Timing, precision and disabled renders</summary><p>Frame Step becomes exposure duration. Each frame can have different bounds. 8/16-bit PNG and 32-bit floating-point EXR follow the selected depth; verify high precision in your reader. A disabled source uses a compatible previous render when available, otherwise a hidden placeholder. Missing pixels cannot be recovered by changing an export checkbox.</p><p><a href="recovery.html">Re-Export</a> can apply supported current settings to retained frames. A new source render is still needed when the artwork itself changed.</p></details></section>'''
    oca=oca.replace('<details><summary>Timing, precision and disabled renders</summary>', '''<h2 id="frame-selection">Frame selection (Output Properties)</h2>
<p>Open <strong>Output Properties &gt; Frame Range &gt; HandOff - Frame Selection</strong>. These scene-wide settings control <strong>selective sequencing</strong>: artwork reuse in OCA, PSD Timeline and BLEND publication. Blender still renders the requested frame range.</p><ul><li><strong>Off:</strong> retain each rendered frame image.</li><li><strong>Exact duplicates:</strong> reuse identical visible artwork.</li><li><strong>Visual tolerance (default):</strong> reuse insignificant appearance differences while extending the retained artwork exposure. The comparison uses the last retained artwork, not simply the preceding sampled frame.</li></ul>
<p><strong>Frame Difference Sensitivity</strong> defaults to 50%, equivalent to 25% in v0.7.58/59 and a 3% mean visible-artwork tolerance. Lower values permit more reuse; 100% requires exact visible artwork. The slider is not a literal percentage of changed pixels. Saved values retain their effective thresholds; right-click the slider and choose Reset to Default Value to restore exactly 50%. Local contrast, alpha and independently attributed motion/deformation limits protect meaningful changes. Compositor sources with incomplete spatial attribution use bounded outlier area and canvas-normalised local contrast checks. The two Advanced limits default to 0.1 projected pixels each. Unattributed compositor motion may defer to appearance when attribution is incomplete; zero in either limit retains strict motion checks. Evaluated motion is evidence, not a reconstructed rig.</p>
<p>In the three-frame Hatshepsut test, 21 layers produced 37 resources instead of 63 in PNG destinations. Frame selection reduces the number of delivered artwork resources after rendering. A drawing reused within tolerance stays one exposure on the timeline; the job's <code>sequence-analysis</code> report records which frames were reused exactly and which within tolerance.</p>
<p>Destinations from the same render reach the same decisions when their inputs match. 32-bit EXR captures keep bright scene-linear highlights that 8-bit PNG clips, so a BLEND destination can keep a few more drawings than PSD or OCA from the same render. Matching destinations in one publication share the comparison work instead of repeating it.</p>
<h2 id="render-optimisation">Experimental rendering options</h2><p>Render Properties contains the <strong>HandOff (Experimental)</strong> panel, including <strong>Use HandOff Scheduler (EXPERIMENTAL)</strong>. It is off by default and requires Preferences &gt; Interface &gt; Developer Extras. With Developer Extras off, the scheduler does not run even if a project saved the checkbox on. Ordinary Ctrl+F12 uses Blender animation rendering when the scheduler is unavailable or disabled. Supported experimental jobs can selectively acquire sources and replay cached compositor inputs; an unsupported preflight falls back to native rendering. An error after scheduling begins is not automatically retried as a native render. No general speedup is claimed.</p>
<p><strong>Use AutoCrop RenderRegion (EXPERIMENTAL)</strong> estimates a single camera-space union across enabled View Layers and adds compositor margins. Minimum Pixel Savings (default 20%) is a geometric area threshold, not a measured speed gain. Unsupported effects or insufficient savings use the existing render region. The feature preserves the canvas and restores the original render border; it does not guarantee smaller full-canvas caches. A recent Hatshepsut run fell back on all reported frames. Benchmark on/off before relying on it.</p>
<details><summary>Timing, precision and disabled renders</summary>''')
    trim_start=oca.index('<h2 id="oca-trimming">')
    # The illustration and trim text are followed by the destination control section.
    trim_end=oca.index('<h2 id="oca-controls">',trim_start)
    trim_section=oca[trim_start:trim_end]
    anim_start=oca.index('<h2 id="frame-selection">')
    anim_end=oca.index('<details><summary>Timing, precision and disabled renders</summary>',anim_start)
    anim_section=oca[anim_start:anim_end]
    # Keep the actual forearm example with shared concepts; retain OCA workflow steps.
    fig_start=oca.index('<figure')
    fig_end=oca.index('</figure>',fig_start)+len('</figure>')
    frames_figure=oca[fig_start:fig_end]
    oca=oca[:anim_start]+('<h2 id="frame-selection">Frame selection</h2><p>See <a href="cutouts.html#frame-selection">shared frame selection and artwork reuse</a>.</p><p id="render-optimisation">See <a href="cutouts.html#render-optimisation">experimental rendering options</a>.</p>')+oca[anim_end:]
    oca=oca[:trim_start]+('<h2 id="oca-trimming">Artwork bounds and placement</h2><p>See <a href="cutouts.html#oca-trimming">shared cut-out trimming, placement and padding</a>.</p>')+oca[trim_end:]
    oca=oca[:fig_start]+oca[fig_end:]
    pages['cutouts.html']='<section id="cutouts"><h2>Cut-out artwork, placement and frame reuse</h2><p>Cut-out animation uses separately addressable artwork, canvas positions and timed exposures. These concepts apply to layered animation and skeletal workflows. OCA, PSD Timeline and BLEND use shared artwork comparison. Each format stores its own timing and placement.</p>'+frames_figure+trim_section+'<p>Padding adds transparent pixels around trimmed artwork; Scale resamples both artwork and placement. In OCA, padding is inactive when Trim whitespace is disabled or Use document resolution is on.</p><h2 id="compact-cache">Shared artwork preparation</h2><p>Trim whitespace and Padding share a row below Completion Chime Volume in the File Output node sidebar. PNG, JPEG and standalone TIFF default to Use document resolution on; OCA defaults off. PSD and SVG retain document coordinates. Native EXR and font delivery are unchanged.</p><p>During publication, supported RGBA PNG cache images are compacted independently of the output crop preference. The job’s compact-raster/manifest.json records source and derivative digests, original canvas dimensions and bounds. Native colour PNGs use occupied alpha bounds. Other cache resources preserve all samples. Exact compact PNG resources share content-addressed storage across frames and positions. Native captures retain every sample for recovery. Compaction reduces working raster dimensions during publication; native render writes remain full-canvas. New compact resources use generic Layer folders and short resource suffixes. Full checksums and original canvas positions remain in the manifest. Renaming authored artwork does not rename its retained cache resources. Experimental alpha-island analysis is disabled by default; existing segmented resources remain readable. Parts are reassembled for destinations requiring one image. Internal cache layout does not change layer names or exposures. The development cache audit tests sample-exact native capture retirement on private replay copies. Exported layer structure remains artist-authored. Full-canvas outputs are reconstructed as needed. Linux publication isolates captured Grease Pencil source preparation from document writers and runs one destination per worker. Each process releases its memory on exit. Resolved SVG source paths are shared across destinations. Matching direct Grease Pencil raster recovery can save both native PNG bit depths from one Render Result. Private direct Grease Pencil snapshots restrict unrelated View Layers before frame evaluation when dependency checks permit; all scene objects remain available. The worker keeps an unrestricted path for unsupported dependencies. Recovered GP PNGs enter the compact working cache during preparation. Separate colour policies and frames retain separate recovery. Exact artwork returns can reuse a resource without merging nonadjacent exposures. Linux systems may grant a temporary sleep inhibitor during HandOff rendering and conversion; system power settings are not changed.</p>'+anim_section+'</section>'
    pages['oca.html']=oca
    pages['fonts.html']='''<section id="fonts"><h2>Send the actual font files</h2><ol class="steps"><li>Add a <strong>FONTS</strong> destination and choose its Directory.</li><li>If a font is missing, enable <strong>Find Missing Font Files</strong> and select its Font Search Folder.</li><li>Run the export and deliver the manifest together with its companion folder.</li></ol>
<pre><code>Character.fonts.json
Character.fonts/
  recovered-font-file.otf</code></pre>
<p><strong>The JSON is an inventory, not the font.</strong> It records which fonts were found or missing and where the delivered files live. The companion folder holds recoverable font files. Blender’s built-in Bfont can be delivered in its original form and, when its recorded source matches, as the bundled OpenType companion.</p>
<p>Live SVG or PSD text may need the same font installed in the receiving editor. HandOff cannot reconstruct an unavailable font from its name alone. Check the font’s redistribution terms before sending its files.</p></section>'''
    pages['recovery.html']='''<section id="retry"><h2>Changed export settings? Try the cache first</h2><ol class="steps"><li>Open <strong>Cache</strong>.</li><li>Select the retained <strong>Job Folder</strong> for the render you want.</li><li>Change the supported output settings, names or Collection tags.</li><li>Choose <strong>Re-Export</strong> and wait for conversion.</li></ol>
<p><strong>Expected result:</strong> a new deliverable from the retained render, without rerendering the scene. Compatible vector sources may be refreshed where the writer supports it.</p>
<h2 id="render-again">Render again when the source changed</h2><p>Changed pose, lighting, geometry, source pixels or an uncaptured animation frame requires a new render. Retry does not manufacture missing cache images.</p>
<h2 id="problems">Find the next useful action</h2>'''+table(['What you see','What to check next'],[
        ['Exporting assets…','Conversion follows rendering. Check the selected output path and wait for a completion status.'],
        ['Export failed / partial','Expand Diagnostics and read the first relevant error. Keep the retained job and conversion log.'],
        ['Pillow/dependency unavailable','Install the complete platform-compatible HandOff ZIP. Restart Blender; do not substitute the GitHub source archive.'],
        ['An OCA asset is missing after moving it','Move the entire project and preserve the relative asset directories.'],
        ['Artwork is flattened unexpectedly','Turn off Flatten Image; check whether a source Collection has .merge.'],
        ['A vector remains pixels','Check the camera, Film Transparent, Rasterise Grease Pencil, and unsupported compositor/material effects.'],
        ['A group label looks different in Krita','Check the actual exported metadata and another reader before changing Collection tags.'],
    ])+'''<h2 id="internal-properties">Internal node properties</h2><p>HandOff stores internal <code>_handoff_*</code> metadata for source synchronisation and persistent output identity. These records are not export controls. Manage sources using Sync and inspect issues using Check Export Status.</p><details id="cache"><summary>Clear Cache safely</summary><p><strong>Clear Cache</strong> removes older retained jobs but preserves the selected job. <strong>Clear all</strong> includes the selected job. Active jobs are protected. Finished deliverables outside the cache are unaffected.</p></details></section>'''
    pages['formats.html'] += '''<section id="blend-setups"><h2>Choose a BLEND setup</h2>
<p>Use <strong>Add Format Output</strong>, select <strong>BLEND</strong>, then choose a <strong>Setup</strong>. Open the generated project with its matching media folder.</p>
<ul><li><strong>Scene Contents</strong> creates editable artwork planes and supported native Grease Pencil collections, rendered with EEVEE using Blended materials. Normal, Add, Multiply, Screen and Hard Light blend in scene-linear light. Other modes use the closest available material blend (for example Overlay as Hard Light, Darken as Multiply, Lighten as Screen), and each substitution is listed in the notices. Over transparent areas, Add, Screen and Multiply keep Blender's transparency instead of PSD coverage.</li>
<li><strong>VSE Scene Strips</strong> opens an editable sequencer project with Scene Strips. Compatible raster layers share a scene with separate View Layers. <strong>Separate Layers by Scene</strong> requests independent scenes.</li>
<li><strong>VSE Baked</strong> creates image strips and sequences from captured pixels. It uses raster media for Grease Pencil.</li>
<li><strong>VSE Hybrid</strong> combines image strips with native scenes for eligible sources such as verified Grease Pencil.</li></ul>
<p>Native Grease Pencil transfer requires verified dependencies and matching camera and canvas settings. VSE uses Darken for Multiply. Some native Grease Pencil blends use Alpha Over to preserve foreground coverage. Review the notices for substitutions. Use F12 for a still or Ctrl+F12 for the animation range.</p>
<p>Portable media can use PNG or supported scene-linear OpenEXR. PNG uses display or render colour settings. EXR retains linear samples with a recorded alpha association. Keep the media path beside the project. Use Folders controls its directory hierarchy. </p>
<p>When Scene Contents transfers native Grease Pencil, the camera is placed at the centre of the world: X and Z are 0, it looks along +Y, and the nearest artwork sits at Y = 0 with further layers deeper. Each Grease Pencil Collection is parented to an Empty named <code>&lt;Collection&gt; Root</code>, and those Empties and the artwork planes are parented to the camera, so moving the camera moves the whole picture. This suits Spine and other 2D rigs. The render does not change. If any object has a constraint, the camera stays where it was, because a constraint can depend on world position. Enable <strong>Keep Source Camera Position</strong> to keep the camera where it was in the source scene; the original position is also stored on the camera as a custom property.</p>
<p>Every setup renders single-layer OpenEXR (RGBA, half float, ZIP, scene-linear) with minimal metadata, at the source resolution, frame range and frame rate, including fractional rates such as 23.976. Renders go to <code>render/&lt;document name&gt;_#####</code> beside the BLEND, written by the Document scene where there is one (Scene Strips, Hybrid). The VSE master beside it and other generated scenes add their scene name, for example <code>render/&lt;document name&gt;_Comp_#####</code>, so they never overwrite those frames. Multilayer EXR and other formats remain available in Blender's Output Properties.</p></section>'''
    pages['psd.html'] = '''<section id="psd-export"><h2>Layered stills and Video Timeline</h2>
<p>Add a PSD or PSB output. With <strong>Still Frame</strong> enabled, choose a captured frame for a layered still. For an animation, leave Still Frame and <strong>Flatten Image</strong> off and render the frame range. <strong>Use Groups</strong> keeps Collection folders where supported.</p>
<h2 id="psd-timeline">Drawings and timing</h2>
<p>Video Groups retain logical layer names. PSD drawing clips in a multi-drawing track use zero-based five-digit names such as <code>ForeArm_L_00000</code>. Single held drawings and still layers keep their logical names. Clip names identify instances. Compatible repetitions can share physical artwork. Held opacity keys and hidden references are retained separately from the clip timing.</p>
<p>The playhead starts at the first exported frame. Duration, work area and frame step follow the exported range and timing. The receiving editor controls Timeline zoom, ruler units and canvas framing. See <a href="cutouts.html#frame-selection">Frame Selection</a> for thresholds and artwork reuse.</p>
<h2 id="psd-color">Precision, colour and editable vector sources</h2>
<p>Video Timeline uses 8-bit or 16-bit display-referred artwork and an embedded ICC profile. A layered still can also use 32-bit linear HDR when supported by its source. PSD and PSB share colour and blend handling. Blend appearance can vary by application and by the artwork underneath a layer.</p>
<p>Supported gradient artwork can use an SVG Smart Object. By default the SVG source is embedded in the PSD, so no folder is needed beside it. Enable <strong>Save SVG Files</strong> to also save each SVG in the Assets Folder. Enable <strong>Link Vector Files</strong> to link each Smart Object to its SVG file instead of embedding it; keep the Assets Folder beside the PSD. Saved and linked files go in subfolders named after your Collections (blend and export tags removed, <code>.ungroup</code> skipped), for example <code>Hatshepsut.assets/FX/Shine/Glow.svg</code>. Linked Smart Objects use Photoshop's external link record. PhotoCraft shows the stored preview and does not open the linked file; linking has not been tested in Photoshop itself. A source that cannot be embedded is always saved, and the export says so. Its saved preview uses straight alpha. A viewer may display the saved preview or redraw the SVG when editing or relinking. Keep the original native render for features that require Blender shading or ramp interpolation. See <a href="vectors.html">Vector artwork</a> and <a href="exr-suffixes.html">Layer blend modes</a>.</p>
<p>A Grease Pencil layer's blend reaches everything drawn before it in the same View Layer, as in Blender, so a blended Grease Pencil object is a Pass Through group. A Grease Pencil object with one drawing layer is written as the object itself, carrying that layer's blend and opacity, without a group named after the layer (Blender names converted drawings "Converted Layer"). Enable <strong>Keep Single GP Layer Groups</strong> to keep those groups.</p>
<h2 id="psd-reader-compatibility">Receiving applications</h2>
<p>Photopea was tested interactively with the three-frame timing and enabled drawing layers. Direct Photoshop compatibility is unverified. The tested Krita and PhotoCraft importers show multiple drawings together because they do not interpret Video Timeline intervals. Use a Still Frame PSD for layered still artwork. For animation in Krita, use OCA, which is the recommended animated interchange format for Krita. Native KRA export is not currently implemented or scheduled.</p>
<p>Read the <a href="https://docs.krita.org/en/general_concepts/file_formats/file_psd.html">Krita PSD documentation</a> and the <a href="https://github.com/storytold/photocraft/issues/4114">PhotoCraft Timeline import issue</a> for application-specific context.</p></section>'''
    pages['recovery.html'] += '''<section id="capture-format"><h2>Capture format and managed media</h2>
<p><strong>Format Override</strong> lets HandOff prepare compatible capture formats. <strong>Capture in Job Folder</strong> can route qualifying native File Output images into the managed capture. Review the chosen Job Folder before cleaning it. Keep the retained source files if you plan to Re-Export.</p>
<p>On Linux, publication supervises one destination worker at a time. If available host memory is low, Re-Export can wait for the same admission reserve with Blender open. When the wait ends without enough free memory, the status says publication is held. Your render is kept: close other applications or projects to free memory, then choose Re-Export. No new render is needed. An explicitly separate-process job has its own startup requirements.</p>
<p>Matching BLEND destinations can reuse verified crop and encode work from the same attempt. BLEND and PSD destinations with matching inputs share frame selection decisions. After each render is handed to conversion, HandOff releases its own unused memory and records the process memory in the job's lifecycle log; artist data and the Render Result are kept. PNG artwork uses compact cached derivatives where supported. A compatible GP derivative can supply a preview without a new source render. Re-Export preserves the captured pixels and applies supported output changes.</p></section>'''
    return pages


def vectors(features):
    status = {'implemented':'Written', 'limited':'Limited', 'unsupported':'Not written', 'unverified':'Unverified', 'planned':'Planned'}
    rows=[]
    for row in features:
        rows.append([escape(row['source']),escape(status.get(row['svg_writer'],row['svg_writer'])),
                     escape(status.get(row['psd_writer'],row['psd_writer'])),escape(row['notes'])])
    return '''<section id="vectors"><h2>Keep supported artwork editable</h2><ol class="steps"><li>Use an <strong>orthographic camera</strong> and enable <strong>Film Transparent</strong>.</li><li>Connect the relevant Render Layers Image output to the File Output node. Compositor processing can require rendered pixels.</li><li>Add <strong>.SVG</strong>. Leave <strong>Rasterise Grease Pencil</strong> and Flatten Image off for editable content.</li><li>Render, open the SVG, and inspect a path or text object in your editor.</li></ol>
<p><strong>Expected result:</strong> supported GP strokes, 2D Curves and Text remain editable. Incompatible content uses raster fallback where supported. A successfully written SVG is not proof of an exact visual match.</p>'''+figure('vector-raster','Actual Hatshepsut shine artwork shown as an editable SVG source and a PNG preview rendered from that SVG.','The same exported shine asset, shown as vector source and a raster preview. This PNG was rendered from the SVG; it is not evidence of an exact match to Blender’s render.')+'''
<h2 id="vector-camera">When to use rendered pixels</h2><p>Choose <strong>Rasterise Grease Pencil</strong> when the exact Blender render matters more than editable paths. Lighting, complex materials, masks and compositor effects may need pixels. Compare gradients, transparency and blends in the receiving editor.</p>
<h2 id="vector-instances">Edit shared artwork once</h2><p>Supported Blender objects sharing a GP datablock can become linked SVG clones. In Inkscape, use <strong>Edit &gt; Clone &gt; Select Original</strong>, then edit the shared source. <strong>Unlink Clone</strong> makes one copy independent. Incompatible geometry, styling or transforms can require separate vectors instead.</p>
<h2 id="vector-text">Keep text editable</h2><p>Use a constant Emission material for predictable flat colour. <strong>Use Principled Colour for Editable Text</strong> keeps eligible Principled text editable with a flat fill from its constant Base Color and Alpha, without lighting. Textures, unsupported layouts and other effects may require rendered pixels. Render with F12 after changing this setting. Deliver required fonts using <a href="fonts.html">FONTS</a>.</p>
<h2 id="svg-target">Target App and blend modes</h2><p>SVG has 16 blend modes. A Blender blend outside them is drawn with the nearest one, and the authored mode is kept in the file's <code>data-handoff</code> metadata. Nothing is silently drawn as Normal. Choose the application that will open the file with <strong>Target App</strong>:</p><ul><li><strong>Inkscape</strong> (default): Inkscape layer names. Add is drawn as Screen, the nearest mode Inkscape has.</li><li><strong>Illustrator / Affinity</strong>: element IDs follow your authored names, which these applications show as layer names. Add is drawn as Screen.</li><li><strong>Web Browser</strong>: Add is drawn as a true additive blend (<code>plus-lighter</code>). Editors do not support it.</li></ul>'''+table(['Blender blend','SVG blend'],[['Add','Screen (Web Browser: true Add)'],['Subtract','Difference'],['Divide','Colour Dodge'],['Linear Light, Vivid Light, Pin Light','Hard Light'],['Linear Burn','Multiply'],['Multiply, Screen, Overlay, Darken, Lighten, Hard Light, Soft Light, Colour Dodge, Colour Burn, Difference, Exclusion, Hue, Saturation, Colour, Luminosity','The same mode']])+'''<p>A Grease Pencil layer's blend reaches everything drawn before it in the same View Layer, including other Grease Pencil objects, as it does in Blender. The View Layer is where the blend stops: its group is isolated, so a blend never reaches the View Layers below.</p>
<h2 id="svg-layer-groups">One-layer Grease Pencil objects</h2><p>A Grease Pencil object with one drawing layer is written as the object itself. Its paths are named after the object, and the layer's blend and opacity move onto the object. The layer name, often Blender's "Converted Layer", is kept as metadata only. Objects with several layers keep a group per layer with its authored name. Enable <strong>Keep Single GP Layer Groups</strong> (SVG, PSD and OCA) to keep a group for every layer.</p>
<h2 id="svg-animation">Animation in one SVG</h2><p>When you render an animation to SVG, HandOff writes one layered file. Each layer holds a group per drawing, named <code>Frame 0001</code> or <code>Frames 0001-0004</code> for a held drawing. Only the first frame is visible; show and hide the frame groups to step through the animation in Inkscape. A drawing that returns later is a clone of its first appearance, not a second copy, which keeps the file small. Web browsers play the file at the scene frame rate. Inkscape does not play animation. Enable <strong>One SVG Per Frame</strong> to write a separate layered SVG for each frame instead.</p>
<h2 id="psd-vector-source">When the destination is PSD/PSB</h2><p>The writer tries supported native shapes, gradients and text before fallback. For incompatible artwork it can keep rendered pixels with an editable SVG Smart Object, embedded in the PSD by default. The embedded SVG uses your authored names as element IDs, which Photoshop-family editors show as layer names. See <a href="psd.html">PSD and PSB</a> for Save SVG Files and Link Vector Files.</p>
<details id="vector-modifiers"><summary>Modifiers, pressure strokes and GP layer blends</summary><p>Supported modifiers produce editable evaluated paths, not a live Blender modifier stack. Supported varying-width strokes can use Inkscape PowerStroke plus a portable outline. Other readers may show the outline only. Complex pressure, opacity, brush or lighting combinations can require raster fallback.</p><p>Blend modes drawn with a nearest SVG mode, and nonlinear colour transforms, can differ between Blender and SVG readers. Approximations are listed in the conversion log. Use the rendered representation when the difference matters.</p></details>
<details id="source-identity"><summary>SVG names, source IDs and scripting fields</summary><p>Visible labels keep authored names. Unique element IDs and inert <code>data-asset-*</code> attributes retain source identity where possible. Third-party editors may remove metadata, and automatic round-trip importing is not implemented. SVG event fields such as onclick are scripting hooks; HandOff does not fill them with action scripts.</p></details>
<details id="conversion-policy"><summary>Detailed writer capability reference</summary><p><strong>Written</strong> describes implementation, not universal visual equivalence or validated editing in every application. <strong>Limited</strong> requires the feature-specific conditions below. Format support and reader validation remain separate facts in the shared <code>compatibility/vector_features.csv</code> registry. Do not treat the preferred representation as an automatic conversion guarantee.</p>'''+table(['Source feature','SVG writer','PSD/PSB writer','Limits'],rows)+'''</details></section>'''
