<p align="center"><img align="left" src="handoff/manual/images/brand/handoff-logo.png" width="128" height="128" alt="HandOff logo: two hands passing a cube and two sheets"><a href="https://simonheggie.github.io/HandOff/"><img src="docs/images/manual-button.svg" height="128" alt="Open the HandOff manual"></a></p>

# HandOff

**Hit render, go home.**

[![HandOff 0.8.1 title card with a play button: watch the five-minute guide on Odysee.](docs/images/video-guide.webp)](https://odysee.com/@DigitalArtFreedom:6/HandOff-guide-v023:9)

*Watch the five-minute guide: [HandOff 0.8.1 on Odysee](https://odysee.com/@DigitalArtFreedom:6/HandOff-guide-v023:9).*

**Layered artwork and animation interchange for Blender.** HandOff extends the Compositor's **File Output** node so one render delivers the files other artists and apps need: layered Photoshop documents, 2D rigs for Spine and other rig apps, Blender projects, editable SVG, image sequences, font files and OCA animation projects. One node can write several outputs at once, and Blender's own File Output keeps working as usual.

![Layered Hatshepsut PSD showing the character and the Layers panel with separate forearm and sceptre folders, colour labels, and the Shine group set to Overlay.](handoff/manual/images/screens/psd-layers.webp)

*A layered PSD from my Hatshepsut project. The forearms and sceptres stay separate for paint-over or cut-out work, and the glint keeps its Overlay blend mode.*

## What it exports

| Output | What you get |
| --- | --- |
| **PSD / PSB** | Layered stills, or animation on Photoshop's Video Timeline with one Video Group per layer. Folders come from Collections, with blend modes and colour labels. Grease Pencil, curves and text become native shapes and text where possible, or Smart Objects holding their SVG source, embedded or linked. |
| **2D RIG** | Layers placed on bones for Spine (3.8, 4.2, 4.3), Rigby2D, DragonBones or Creature. With *AutoMesh*, each layer gets a weighted mesh that follows the 3D rig's bones. Experimental. |
| **BLEND** | A Blender project rebuilt from the artwork, in four setups: *Scene Contents* (editable planes and native Grease Pencil under a centred camera, ready for 2D rigging), and *VSE Scene Strips*, *VSE Baked* or *VSE Hybrid* in the Video Sequencer. |
| **SVG** | Layered vector documents with editable Grease Pencil strokes and fills, curve paths and live text. An animation is one SVG holding every drawing, which browsers play. *Target App* adapts names and blend modes for Inkscape, Illustrator / Affinity or web browsers. |
| **PNG / TIFF / JPEG / EXR** | One image per layer, or a flat image. Animations write numbered sequences named `Character_Body_0001.png`. |
| **FONTS** | The font files your text uses, with a list of what was found or missing, so live text looks right on another computer. |
| **OCA** | Layered stills and timed cel animation for Blender, After Effects and other OCA apps. Grease Pencil drawings are stored as SVG, other artwork as trimmed images, with OCA opacity, blend and clone settings. Experimental. |

**F12** exports the current frame. **Ctrl+F12** exports the frame range as one timed document for PSD, 2D RIG, BLEND, SVG and OCA, or as image sequences. A **Still Frame** output waits for its own frame, so stills and animation can share one node.

## Key features

### Your scene becomes the layer structure

Each View Layer is a delivered layer and the File Output input order is the stack order. Collections become folders. HandOff never reorders layers to keep a folder together, so a folder can appear twice rather than change the picture.

![The Hatshepsut scene in Blender's Compositor with Render Layers nodes feeding a File Output node and several HandOff formats enabled in the sidebar.](handoff/manual/images/screens/compositor-production.webp)

*The Hatshepsut Compositor setup sends the character's render layers to one File Output node. PSD, PNG, SVG, fonts and OCA are enabled on the same node.*

### Naming tags and blend modes

Short tags at the end of a name change how it is delivered: `.merge` (always one layer; Grease Pencil on its own stays Grease Pencil), `.ungroup`, `.ignore`, `.ref`, and blend tags such as `Shadow.multiply` or `Glow.add`. Tags never appear in delivered names. Blend modes come from two places: Grease Pencil layer blends, which work inside their View Layer, and a blend tag on the View Layer's name. *Tag Compatibility* rewrites tags for Spine, Photoshop Generator or OCA / Krita.

![The .merge, .ungroup, .ignore and .ref tags, each shown as a Blender Collection before and the delivered result after.](handoff/manual/images/diagrams/tags.png)

### Editable vectors and text

Grease Pencil, curves and text stay editable in PSD, SVG and OCA wherever the receiving format allows. *Rasterise Grease Pencil* uses rendered pixels when matching the render exactly matters more than editing.

![An exported SVG open in Inkscape. The star-shaped glint drawn in Grease Pencil is selected with its path nodes and handles showing, and the Layers and Objects panel lists FX-Shine, Shine and the character's other layers by name.](handoff/manual/images/screens/svg-inkscape.webp)

*The Hatshepsut SVG in Inkscape. The Grease Pencil glint arrives as Bezier paths you can edit node by node, in layers named as in Blender. With Rasterise Grease Pencil on, the same glint arrives as a PNG picture instead.*

### Animation with frame reuse

HandOff stores each distinct drawing once. A drawing that comes back later is reused rather than written again, holds keep their timing, and every drawing is trimmed to its own bounds while opening in the right place.

![Twelve frames of a Body layer show drawing A, then B, then A again. HandOff stores two drawings and reuses the first.](handoff/manual/images/diagrams/frame-reuse.png)

![A three-frame Hatshepsut animation exported as PSD and opened in Photopea, with one Timeline track per layer, three numbered clips on each, and Shine held as one clip.](handoff/manual/images/screens/psd-timeline.webp)

*The Hatshepsut animation as a PSD in Photopea. Each layer is a track on the Video Timeline with one clip per drawing, and Shine, which never changes, is one clip held for the whole animation.*

### BLEND projects

Rebuild the artwork as a Blender project for rigging or editing, in the setup that suits the next step.

![The four BLEND setups: Scene Contents, VSE Scene Strips, VSE Baked and VSE Hybrid, with what each contains.](handoff/manual/images/diagrams/blend-setups.png)

### 2D rigs with AutoMesh

A 2D RIG output places every layer on its own bone, where it was rendered, ready to rig. Turn on *AutoMesh* and HandOff reads the 3D scene's bones and weights, gives each layer a weighted mesh and keys the bones from the rendered frames, so a few kept pictures play the whole move. Texture sheets are packed by shape, so small pictures sit in the gaps of larger ones. The [2D Rig chapter](https://simonheggie.github.io/HandOff/latest/rig.html#demo) has a rig playing live in the page.

![The texture sheet of a Hatshepsut 2D rig: the dress in three poses, hood, sceptres, arms and smaller parts packed by shape on one sheet.](handoff/manual/images/screens/rig-atlas.webp)

### Render passes per output

Tick *Render Passes* on an output and each View Layer's ticked passes (depth, normals, light and so on) arrive beside their layer, hidden in a Passes folder, or as extra image files. *Passes Only* sends the passes alone to that output. *Deconstruct Combined* splits a rendered layer into its lights as Add layers that rebuild the same picture.

![One exported PSD shown eight ways: the layers as rendered, then its hidden Depth, Normal, Ambient Occlusion, Diffuse and Glossy passes.](handoff/manual/images/screens/passes-folder-psd.webp)

### Re-Export without rendering again

Every render is kept in a job folder. Change output settings, names or tags, then click **Re-Export** to rebuild the files from the kept render. Large exports wait for free memory instead of failing. **Check Export Status** reports folder paths, unconvertible tags and wiring problems before you render.

## Getting started

1. Download **HandOff-v*version*.zip** from [Releases](https://github.com/SimonHeggie/HandOff/releases). To read the manual without an internet connection, take **HandOff-v*version*-offline-manual.zip** instead: it is the same add-on with the manual inside. Do not use GitHub's "Source code" download: it lacks the image library HandOff needs.
2. In Blender, remove any older HandOff in **Edit > Preferences > Add-ons**, then choose **Install from Disk**, select the ZIP and enable **HandOff**.
3. Make one View Layer per layer you want delivered, add a **File Output** node in the Compositor, select it and open the sidebar's **Node** tab, **HandOff - Additional Exports**.
4. Click **Sync Inputs** to wire every View Layer to the node, then **Add Format Output** for each format you want.
5. Press **F12** for a still or **Ctrl+F12** for an animation.

The [manual](https://simonheggie.github.io/HandOff/latest/first-export.html) walks through a complete first export. **Open HandOff User Manual** in the add-on's preferences opens the manual for your installed version: online, or the bundled copy in the offline edition. Manuals for every version stay at [simonheggie.github.io/HandOff](https://simonheggie.github.io/HandOff/).

## Current limitations

- Tested with Blender 5.3 on Linux.
- 2D RIG and OCA outputs are experimental: open the file in the app that will use it before you rely on it. AutoMesh carries bones and weights across. It has no per-frame mesh corrections yet, parts that leave the camera frame can tear, and draw order does not change during an animation. See the [roadmap](docs/ROADMAP.md) for what comes next.
- 32-bit PSD holds scene-linear values, which Photopea shows dark. Use 16-bit there.
- Vector conversion covers specific Grease Pencil, curve and text features. Lighting, complex materials, masks and effects are delivered as rendered pixels. Editable SVG needs an orthographic camera and transparent film.
- Apps interpret blend modes, colour and linked artwork differently. Support for a format does not guarantee a lossless editing round trip. Linked PSD Smart Objects are untested in Photoshop.

## Documentation and support

- [Manual](https://simonheggie.github.io/HandOff/): [Your first export](https://simonheggie.github.io/HandOff/latest/first-export.html) · [Naming tags](https://simonheggie.github.io/HandOff/latest/naming-tags.html) · [Blend modes](https://simonheggie.github.io/HandOff/latest/blend-modes.html) · [2D Rig](https://simonheggie.github.io/HandOff/latest/rig.html) · [Render passes](https://simonheggie.github.io/HandOff/latest/passes.html) · [All controls](https://simonheggie.github.io/HandOff/latest/controls.html) · [Troubleshooting](https://simonheggie.github.io/HandOff/latest/troubleshooting.html)
- [Performance and cache behaviour](docs/PERFORMANCE.md) · [Development roadmap](docs/ROADMAP.md) · [Build and validation](docs/BUILDING.md) · [Parked experiments](experimental/README.md)
- [Releases and change history](https://github.com/SimonHeggie/HandOff/releases) · [Report an issue](https://github.com/SimonHeggie/HandOff/issues)

## Licensing and credits

**Short version**
'GPL' is NOT scary. You can use this for commercial projects and feel free to customise it for your studio's internal pipeline, it's your right if you choose to keep it within the studio. 

The GPL covers the addon python modules themselves, with some of the PSD modules being MIT. Essentially if you make the modified addon publically; you need to keep the source open in a repository somewhere. That's all!

**For licensing majors**

Created and maintained by **Simon Heggie**. Copyright (C) 2025-2026 Simon Heggie.

HandOff is free software: you can redistribute it and/or modify it under the terms of the [GNU General Public License](LICENSE), version 3 or (at your option) any later version (SPDX `GPL-3.0-or-later`), the licence Blender requires for add-ons. It is distributed in the hope that it will be useful, but without any warranty; see the licence for details.

The bundled `psd_tools` keeps its own [MIT licence](handoff/PSD_TOOLS_LICENSE.txt), and the bundled Pillow wheels keep theirs; both are compatible with the GPL. See [Sources and credits](https://simonheggie.github.io/HandOff/latest/credits.html) for other credits.
