<!-- Built by handoff/tools/build_readme.py from the manual. Edit the manual, not this file. -->

<p><a href="https://simonheggie.github.io/HandOff/"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/readme-header-dark.svg"><img src="docs/images/readme-header-light.svg" width="100%" alt="HandOff logo, two hands passing a cube and two sheets, beside a button: open the HandOff manual"></picture></a></p>

<p><a href="https://odysee.com/@DigitalArtFreedom:6/HandOff-guide-v023:9"><img src="docs/images/video-guide.webp" alt="HandOff 0.8.1 title card with a play button: watch the five-minute guide on Odysee."></a></p>

<p>HandOff is a Blender add-on that turns one render into the files other artists and apps need: layered Photoshop documents, 2D rigs for Spine and other rig apps, Blender projects, editable SVG, image sequences, font files and OCA animation projects. One node can write several outputs at once, and Blender's own File Output keeps working as usual.</p>
<p>Prefer to watch? The <a href="https://odysee.com/@DigitalArtFreedom:6/HandOff-guide-v023:9">five-minute guide on Odysee</a> shows HandOff 0.8.1 at work.</p>

<p><img src="handoff/manual/images/diagrams/pipeline.png" alt="Diagram: Blender View Layers feed Render Layers nodes, which connect to a File Output node. HandOff keeps the render and builds PSD, 2D Rig, BLEND, SVG, image, font and OCA outputs from it."></p>
<p><em>One render, several outputs. Every chapter in this manual builds on this picture.</em></p>

<div><p><img src="handoff/manual/images/screens/about-character.webp" alt="A stylised 3D character, an Egyptian queen with crossed sceptres, in Blender's viewport over a transparent background."></p>
<p><em>A character in Blender, split into 21 View Layers.</em></p><p><img src="handoff/manual/images/screens/colour-labels-psd.webp" alt="The same character open as a layered PSD in Photopea, with a folder per part, colour labels and an animation timeline."></p>
<p><em>One render later: the layered, animated PSD in Photopea.</em></p></div>

<h2>Who it is for</h2>

<p>Artists and technical artists who draw or build artwork in Blender and hand it to someone working in another app: a painter in Photoshop, an animator rigging in Spine, an editor in Blender's Video Sequencer, or a designer in Inkscape or Illustrator.</p>
<p>HandOff works from Blender's Compositor. Each layer you want in the delivered file is a View Layer, connected to a <strong>File Output</strong> node. HandOff adds a panel to that node where you choose the formats you want. When you render, it writes them all.</p>

<h2>What you get</h2>

<table><thead><tr><th>You want</th><th>Use</th><th>Chapter</th></tr></thead><tbody>
<tr><td>Layers and folders to paint over or animate in Photoshop</td><td>PSD or PSB</td><td><a href="https://simonheggie.github.io/HandOff/latest/psd.html">PSD and PSB</a></td></tr>
<tr><td>Layers placed on bones for Spine, Rigby2D, DragonBones or Creature</td><td>2D Rig (experimental)</td><td><a href="https://simonheggie.github.io/HandOff/latest/rig.html">2D Rig</a></td></tr>
<tr><td>A Blender project built from the artwork, for rigging or editing</td><td>BLEND</td><td><a href="https://simonheggie.github.io/HandOff/latest/blend.html">BLEND projects</a></td></tr>
<tr><td>Editable vector shapes and text in Inkscape, Illustrator or Affinity</td><td>SVG</td><td><a href="https://simonheggie.github.io/HandOff/latest/svg.html">SVG</a></td></tr>
<tr><td>One image per layer, or a flat image</td><td>PNG, TIFF, JPEG, EXR</td><td><a href="https://simonheggie.github.io/HandOff/latest/images.html">PNG, TIFF, JPEG and EXR</a></td></tr>
<tr><td>The font files your text uses</td><td>FONTS</td><td><a href="https://simonheggie.github.io/HandOff/latest/vectors.html#fonts">Vectors, text and fonts</a></td></tr>
<tr><td>A layered animation for After Effects or another OCA app</td><td>OCA (experimental)</td><td><a href="https://simonheggie.github.io/HandOff/latest/oca.html">OCA</a></td></tr>
</tbody></table>

<h2>What it does not do</h2>

<p>HandOff delivers artwork: layers, drawings, their timing and their position. A <a href="https://simonheggie.github.io/HandOff/latest/rig.html">2D Rig</a> output places each layer on its own bone, ready for you to rig in Spine or Rigby2D. Its experimental <a href="https://simonheggie.github.io/HandOff/latest/rig.html#automesh">AutoMesh</a> option also carries the 3D rig's bones and weights across as a meshed 2D rig. Other outputs do not transfer armatures or bone weights.</p>
<p>Check delivered files in the app that will use them before you send them on.</p>

<h2>Install</h2>

<ul><li>Blender 5.3. HandOff is tested on Linux with Blender 5.3.</li>
<li>The <strong>HandOff-v<em>version</em>.zip</strong> file attached to a <a href="https://github.com/SimonHeggie/HandOff/releases">release</a>. Do not use GitHub's "Source code" download: it lacks the image library HandOff needs.</li>
<li>To read the manual without an internet connection, take <strong>HandOff-v<em>version</em>-offline-manual.zip</strong> instead: it is the same add-on with the manual inside.</li></ul>

<ol>
<li>If an older HandOff is installed, open <strong>Edit &gt; Preferences &gt; Add-ons</strong>, find it, and remove it.</li>
<li>Choose <strong>Install from Disk</strong> in the same window and select the ZIP.</li>
<li>Tick the checkbox next to <strong>HandOff</strong> to enable it.</li>
<li>Restart Blender if you removed an older version.</li>
</ol>
<p>To check it worked, open the Compositor, select a File Output node and press <kbd>N</kbd>. The sidebar's <strong>Node</strong> tab now has a <strong>HandOff - Additional Exports</strong> panel.</p>

<p>Then follow <a href="https://simonheggie.github.io/HandOff/latest/first-export.html">Your first export</a>.</p>

<h2>A quick tour</h2>

<h3><a href="https://simonheggie.github.io/HandOff/latest/layers.html">Layers, folders and order</a></h3>

<p>Input order sets the layer order. Collections set the folders. Names come from the inputs, with tags removed.</p><p><img src="handoff/manual/images/diagrams/layers-map.png" alt="Diagram: Collections in the Outliner, File Output inputs in order, and the resulting PSD folders and layers."></p>
<p><em>How the example scene's Collections and inputs become PSD folders and layers.</em></p>

<h3><a href="https://simonheggie.github.io/HandOff/latest/naming-tags.html">Naming tags</a></h3>

<p>Add a short tag to the end of a Collection or View Layer name to change how it is delivered. Tags never appear in the delivered names.</p><p><img src="handoff/manual/images/diagrams/tags.png" alt="Diagram of the .merge, .ungroup, .ignore and .ref tags, each shown as a Blender Collection before and the delivered result after."></p>
<p><em>The four folder tags, before and after export.</em></p>

<h3><a href="https://simonheggie.github.io/HandOff/latest/vectors.html">Vectors, text and fonts</a></h3>

<p>Grease Pencil, 2D curves and text can arrive as editable shapes and live text in SVG and PSD, not just pixels.</p><p><img src="handoff/manual/images/screens/svg-inkscape.webp" alt="An exported SVG open in Inkscape. A star-shaped glow drawn in Grease Pencil is selected with its path nodes showing, and the Layers and Objects panel lists FX-Shine, Shine and the character's other layers by name."></p>
<p><em>A production SVG in Inkscape. The Grease Pencil glow arrives as paths you can edit node by node, in layers named as in Blender.</em></p>

<h3><a href="https://simonheggie.github.io/HandOff/latest/animation.html">Animation and frame reuse</a></h3>

<p>Press Ctrl+F12 to export the frame range. HandOff stores each different drawing once, holds it for as long as it stays the same, and trims it to its own size without moving it.</p><p><img src="handoff/manual/images/diagrams/frame-reuse.png" alt="Animation: Blender renders five frames one by one; HandOff keeps three drawings and marks two of them as reused."></p>
<p><em>Five rendered frames, three stored drawings: the two repeats reuse a drawing already stored. From the HandOff guide video.</em></p>

<h3><a href="https://simonheggie.github.io/HandOff/latest/psd.html">PSD and PSB</a></h3>

<p>PSD gives a painter or animator your layers, folders, blend modes and colour labels, with editable vectors and text where possible. Animations become a Photoshop Video Timeline.</p><p><img src="handoff/manual/images/screens/psd-timeline.webp" alt="Screen recording: the three-frame Hatshepsut PSD playing on the Video Timeline in Photopea, the playhead crossing one clip per drawing."></p>
<p><em>A three-frame animation from the Hatshepsut project playing in Photopea. Each animated layer is a Video Group with one clip per drawing, shown as its own track in the Timeline. Shine never changes, so it is one clip held for the whole animation. From the HandOff guide video.</em></p>

<h3><a href="https://simonheggie.github.io/HandOff/latest/blend.html">BLEND projects</a></h3>

<p>A BLEND output builds a new Blender project from your artwork: a scene you can rig, or a Video Sequencer project you can edit. It opens in plain Blender, without HandOff.</p><p><img src="handoff/manual/images/diagrams/blend-setups.png" alt="Screen recording: the same three-frame animation opened as VSE Scene Strips, VSE Baked and VSE Hybrid projects in Blender, each playing in the Sequencer."></p>
<p><em>The VSE setups playing in Blender. Each layer is a strip on its own channel, in layer order, with its media in folders that follow your Collections. From the HandOff guide video.</em></p>

<h3><a href="https://simonheggie.github.io/HandOff/latest/rig.html">2D Rig</a></h3>

<p>2D Rig writes your layers as a rig file for Spine, Rigby2D, DragonBones or Creature: every layer on its own bone, placed where it was rendered and ready to rig. It is experimental.</p><p><img src="handoff/manual/images/screens/rig-atlas.webp" alt="The rig's texture sheet: the dress in three poses, the hood, sceptres, forearms and upper arms in three poses each, the head, neck, collar and smaller parts. Small parts sit in the gaps between larger ones."></p>
<p><em>The example's texture sheet, packed by shape. Parts that move carry three pictures each; parts that never change carry one.</em></p>

<h3><a href="https://simonheggie.github.io/HandOff/latest/passes.html">Render passes</a></h3>

<p>Render Passes adds each View Layer's ticked passes (depth, normals, light and so on) beside its layer. Deconstruct Combined splits a rendered layer into its lights, as Add layers that rebuild the same picture.</p><p><img src="handoff/manual/images/screens/passes-folder-psd.webp" alt="Eight pictures of the same model on a plinth, taken from one exported PSD: the layers as rendered, then the hidden Depth, Normal, Ambient Occlusion, Diffuse Color, Diffuse Direct, Diffuse Indirect and Glossy Direct passes."></p>
<p><em>One PSD from this version. The first picture is what you see when it opens. The others are passes that wait, hidden, in <code>Body_Passes</code> and <code>Plinth_Passes</code>: turn one on to see it.</em></p>

<h3><a href="https://simonheggie.github.io/HandOff/latest/re-export.html">Re-Export and the cache</a></h3>

<p>HandOff keeps each render in a job folder. Re-Export rebuilds your files from it, so changing names, tags or output settings never needs a new render.</p><p><img src="handoff/manual/images/diagrams/reexport.png" alt="Diagram: a render fills a job folder, which builds the outputs. After changing settings, Re-Export builds the outputs again from the same job folder."></p>
<p><em>Re-Export goes back to the job folder instead of rendering again.</em></p>

<h2>The whole manual</h2>

<ul><li><strong>Getting started:</strong> <a href="https://simonheggie.github.io/HandOff/latest/">About HandOff</a> · <a href="https://simonheggie.github.io/HandOff/latest/install.html">Install HandOff</a> · <a href="https://simonheggie.github.io/HandOff/latest/first-export.html">Your first export</a></li><li><strong>Setting up your scene:</strong> <a href="https://simonheggie.github.io/HandOff/latest/how-it-works.html">How HandOff works</a> · <a href="https://simonheggie.github.io/HandOff/latest/layers.html">Layers, folders and order</a> · <a href="https://simonheggie.github.io/HandOff/latest/naming-tags.html">Naming tags</a> · <a href="https://simonheggie.github.io/HandOff/latest/blend-modes.html">Blend modes</a> · <a href="https://simonheggie.github.io/HandOff/latest/vectors.html">Vectors, text and fonts</a></li><li><strong>Rendering and animation:</strong> <a href="https://simonheggie.github.io/HandOff/latest/animation.html">Animation and frame reuse</a> · <a href="https://simonheggie.github.io/HandOff/latest/re-export.html">Re-Export and the cache</a> · <a href="https://simonheggie.github.io/HandOff/latest/passes.html">Render passes</a></li><li><strong>Output formats:</strong> <a href="https://simonheggie.github.io/HandOff/latest/psd.html">PSD and PSB</a> · <a href="https://simonheggie.github.io/HandOff/latest/rig.html">2D Rig</a> · <a href="https://simonheggie.github.io/HandOff/latest/blend.html">BLEND projects</a> · <a href="https://simonheggie.github.io/HandOff/latest/svg.html">SVG</a> · <a href="https://simonheggie.github.io/HandOff/latest/images.html">PNG, TIFF, JPEG and EXR</a> · <a href="https://simonheggie.github.io/HandOff/latest/oca.html">OCA</a></li><li><strong>Quick lookup:</strong> <a href="https://simonheggie.github.io/HandOff/latest/troubleshooting.html">Troubleshooting</a> · <a href="https://simonheggie.github.io/HandOff/latest/controls.html">All controls</a> · <a href="https://simonheggie.github.io/HandOff/latest/glossary.html">Glossary</a> · <a href="https://simonheggie.github.io/HandOff/latest/credits.html">Licence, sources and credits</a></li><li><strong>Reference:</strong> <a href="https://simonheggie.github.io/HandOff/latest/reference.html">Reference tables</a></li><li><strong>Get involved:</strong> <a href="https://simonheggie.github.io/HandOff/latest/support.html">Support HandOff</a> · <a href="https://simonheggie.github.io/HandOff/latest/roadmap.html">Roadmap</a></li></ul>

<p>For developers: <a href="docs/BUILDING.md">build and validation</a> · <a href="docs/PERFORMANCE.md">performance and cache behaviour</a> · <a href="experimental/README.md">parked experiments</a> · <a href="https://github.com/SimonHeggie/HandOff/releases">releases and change history</a> · <a href="https://github.com/SimonHeggie/HandOff/issues">report an issue</a></p>

<h2>Licensing and credits</h2>

<p><strong>Short version</strong></p>
<p>Tell your lawyer friends to chill ;) 'GPL' is not a boogey man. You're free to use this for ANY commercial use. The art you make with it is YOURS: we claim no rights over anything HandOff exports.</p>
<p>Now if you want to CHANGE HandOff, that depends on which part you change. Most of the Python modules are GPL: make your own secret version inside your studio for all we care. But the moment you give or sell it to anyone outside your company, they get the source code and the GPL license with it, and the same freedoms you got ;)</p>
<p>The EXCEPTION is the bundled <code>psd_tools</code> library, which is MIT. Do your own version of that and you don't even have to release your source, just keep its copyright and licence notice with it. For the rest of my addon, you do ;)</p>
<p>No warranty comes with any of this, so check your files before you deliver them. This is a friendly summary: the licence text is what counts.</p>
<p><strong>For licensing majors</strong></p>
<p>Created and maintained by <strong>Simon Heggie and CO</strong>. Copyright (C) 2025-2026 Simon Heggie and contributors.</p>
<p>HandOff is free software: you can redistribute it and/or modify it under the terms of the <a href="https://github.com/SimonHeggie/HandOff/blob/main/LICENSE">GNU General Public License</a>, version 3 or (at your option) any later version (SPDX <code>GPL-3.0-or-later</code>). Blender asks that published add-ons be shared under a GPL-compatible licence, and this is the one its Extensions platform uses. HandOff is distributed in the hope that it will be useful, but without any warranty; see the licence for details.</p>
<p>Third-party parts keep their own licences, all compatible with the GPL: the bundled <code>psd_tools</code> (Copyright (c) 2019 Kota Yamaguchi) under the <a href="https://github.com/SimonHeggie/HandOff/blob/main/handoff/PSD_TOOLS_LICENSE.txt">MIT licence</a>, the bundled Pillow wheels under Pillow's MIT-CMU licence, and the bundled copy of Blender's built-in text font, Bfont, under the <a href="https://github.com/SimonHeggie/HandOff/blob/main/handoff/vendor/fonts/Bfont-LICENSE.txt">terms in its notice</a>.</p>
<p>Contributors keep the copyright in what they write and release it under the same licence.</p>

<p>See <a href="https://simonheggie.github.io/HandOff/latest/credits.html">Licence, sources and credits</a> for other credits.</p>
