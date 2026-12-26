# HandOff

**Hit render, go home.**

[![HandOff 0.8.1 title card with a play button: watch the five-minute guide on Odysee.](handoff/manual/images/screens/video-guide.webp)](https://odysee.com/@DigitalArtFreedom:6/HandOff-guide-v023:9)

*Watch the five-minute guide: [HandOff 0.8.1 on Odysee](https://odysee.com/@DigitalArtFreedom:6/HandOff-guide-v023:9).*

**Layered artwork and animation interchange for Blender.** HandOff extends the Compositor's **File Output** node so one render delivers the files other artists and apps need: layered Photoshop documents, editable SVG, OCA animation projects for Krita, Blender projects, image sequences and font files. One node can write several outputs at once, and Blender's own File Output keeps working as usual.

![Layered Hatshepsut PSD showing the character and the Layers panel with separate forearm and sceptre folders, colour labels, and the Shine group set to Overlay.](handoff/manual/images/screens/psd-layers.webp)

*A layered PSD from my Hatshepsut project. The forearms and sceptres stay separate for paint-over or cut-out work, and the glint keeps its Overlay blend mode.*

**Alpha software.** Check exports in the app where you'll use them before relying on them in production.

## What it exports

| Output | What you get |
| --- | --- |
| **PSD / PSB** | Layered stills, or animation on Photoshop's Video Timeline with one Video Group per layer. Folders come from Collections, with blend modes and colour labels. Grease Pencil, curves and text become native shapes and text where possible, or Smart Objects holding their SVG source, embedded or linked. |
| **SVG** | Layered vector documents with editable Grease Pencil strokes and fills, curve paths and live text. An animation is one SVG holding every drawing, which browsers play. *Target App* adapts names and blend modes for Inkscape, Illustrator / Affinity or web browsers. |
| **OCA** | Layered stills and timed cel animation for Krita (with the OCA plug-in) and other OCA apps. Grease Pencil drawings are stored as SVG, other artwork as trimmed images, with OCA opacity, blend and clone settings. |
| **BLEND** | A Blender project rebuilt from the artwork, in four setups: *Scene Contents* (editable planes and native Grease Pencil under a centred camera, ready for 2D rigging), and *VSE Scene Strips*, *VSE Baked* or *VSE Hybrid* in the Video Sequencer. |
| **PNG / TIFF / JPEG / EXR** | One image per layer, or a flat image. Animations write numbered sequences named `Character_Body_0001.png`. |
| **FONTS** | The font files your text uses, with a list of what was found or missing, so live text looks right on another computer. |

**F12** exports the current frame. **Ctrl+F12** exports the frame range as one timed document for PSD, SVG, OCA and BLEND, or as image sequences.

## Key features

### Your scene becomes the layer structure

Each View Layer is a delivered layer and the File Output input order is the stack order. Collections become folders. HandOff never reorders layers to keep a folder together, so a folder can appear twice rather than change the picture.

![The Hatshepsut scene in Blender's Compositor with Render Layers nodes feeding a File Output node and several HandOff formats enabled in the sidebar.](handoff/manual/images/screens/compositor-production.webp)

*The Hatshepsut Compositor setup sends the character's render layers to one File Output node. PSD, PNG, SVG, fonts and OCA are enabled on the same node.*

### Naming tags and blend modes

Short tags at the end of a name change how it is delivered: `.merge`, `.ungroup`, `.ignore`, `.ref`, and blend tags such as `Shadow.multiply` or `Glow.add`. Tags never appear in delivered names. Blend modes compose as Blender draws them, within each View Layer. *Tag Compatibility* rewrites tags for Spine, Photoshop Generator or Krita.

![The .merge, .ungroup, .ignore and .ref tags, each shown as a Blender Collection before and the delivered result after.](handoff/manual/images/diagrams/tags.png)

### Editable vectors and text

Grease Pencil, curves and text stay editable in PSD, SVG and OCA wherever the receiving format allows. *Rasterise Grease Pencil* uses rendered pixels when matching the render exactly matters more than editing.

![The Hatshepsut glint shown as editable SVG paths and as a rendered preview.](handoff/manual/images/vector-raster.png)

*The glint from the same project as editable paths and a rendered preview.*

### Animation with frame reuse

HandOff stores each distinct drawing once. A drawing that comes back later is reused rather than written again, holds keep their timing, and every drawing is trimmed to its own bounds while opening in the right place.

![Twelve frames of a Body layer show drawing A, then B, then A again. HandOff stores two drawings and reuses the first.](handoff/manual/images/diagrams/frame-reuse.png)

![A three-frame Hatshepsut animation exported as PSD and opened in Photopea, with one Timeline track per layer, three numbered clips on each, and Shine held as one clip.](handoff/manual/images/screens/psd-timeline.webp)

*The Hatshepsut animation as a PSD in Photopea. Each layer is a track on the Video Timeline with one clip per drawing, and Shine, which never changes, is one clip held for the whole animation.*

### BLEND projects

Rebuild the artwork as a Blender project for rigging or editing, in the setup that suits the next step.

![The four BLEND setups: Scene Contents, VSE Scene Strips, VSE Baked and VSE Hybrid, with what each contains.](handoff/manual/images/diagrams/blend-setups.png)

### Re-Export without rendering again

Every render is kept in a job folder. Change output settings, names or tags, then click **Re-Export** to rebuild the files from the kept render. Large exports wait for free memory instead of failing. **Check Export Status** reports folder paths, unconvertible tags and wiring problems before you render.

## Getting started

1. Download **HandOff-v*version*.zip** from [Releases](https://github.com/SimonHeggie/HandOff/releases). Do not use GitHub's "Source code" download: it lacks the image library HandOff needs.
2. In Blender, remove any older HandOff in **Edit > Preferences > Add-ons**, then choose **Install from Disk**, select the ZIP and enable **HandOff**.
3. Make one View Layer per layer you want delivered, add a **File Output** node in the Compositor, select it and open the sidebar's **Node** tab, **HandOff - Additional Exports**.
4. Click **Sync Inputs** to wire every View Layer to the node, then **Add Format Output** for each format you want.
5. Press **F12** for a still or **Ctrl+F12** for an animation.

The [user manual](https://github.com/SimonHeggie/HandOff/wiki) walks through a complete first export. It also ships inside the add-on: **Open HandOff User Manual** in the add-on's preferences opens the copy that matches your installed version.

## Current limitations

- Tested with Blender 5.3 on Linux.
- HandOff delivers artwork, drawings, timing and position. It does not yet transfer armatures, bone weights or object animation as a rig. Render passes and transform capture, the next milestones on the [roadmap](docs/ROADMAP.md), start that work.
- Vector conversion covers specific Grease Pencil, curve and text features. Lighting, complex materials, masks and effects are delivered as rendered pixels. Editable SVG needs an orthographic camera and transparent film.
- Apps interpret blend modes, colour and linked artwork differently. Support for a format does not guarantee a lossless editing round trip. Linked PSD Smart Objects are untested in Photoshop.

## Documentation and support

- [User manual](https://github.com/SimonHeggie/HandOff/wiki): [Your first export](https://github.com/SimonHeggie/HandOff/wiki/Your-first-export) · [Naming tags](https://github.com/SimonHeggie/HandOff/wiki/Naming-tags) · [Blend modes](https://github.com/SimonHeggie/HandOff/wiki/Blend-modes) · [All controls](https://github.com/SimonHeggie/HandOff/wiki/All-controls) · [Troubleshooting](https://github.com/SimonHeggie/HandOff/wiki/Troubleshooting)
- [Performance and cache behaviour](docs/PERFORMANCE.md) · [Development roadmap](docs/ROADMAP.md) · [Build and validation](docs/BUILDING.md)
- [Releases and change history](https://github.com/SimonHeggie/HandOff/releases) · [Report an issue](https://github.com/SimonHeggie/HandOff/issues)

## Licensing and credits

**Short version**
'GPL' is NOT scary. You can use this for commercial projects and feel free to customise it for your studio's internal pipeline, it's your right if you choose to keep it within the studio. 

The GPL covers the addon python modules themselves, with some of the PSD modules being MIT. Essentially if you make the modified addon publically; you need to keep the source open in a repository somewhere. That's all!

**For licensing majors**

Created and maintained by **Simon Heggie**. Copyright (C) 2025-2026 Simon Heggie.

HandOff is free software: you can redistribute it and/or modify it under the terms of the [GNU General Public License](LICENSE), version 3 or (at your option) any later version (SPDX `GPL-3.0-or-later`), the licence Blender requires for add-ons. It is distributed in the hope that it will be useful, but without any warranty; see the licence for details.

The bundled `psd_tools` keeps its own [MIT licence](handoff/PSD_TOOLS_LICENSE.txt), and the bundled Pillow wheels keep theirs; both are compatible with the GPL. See [Sources and credits](https://github.com/SimonHeggie/HandOff/wiki/Sources-and-credits) for other credits.
