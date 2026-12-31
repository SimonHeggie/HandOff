<p align="center"><img src="manual/images/brand/handoff-logo.png" width="160" alt="HandOff logo: two hands passing a cube and two sheets"></p>

# HandOff for Blender

**Hit render, go home.**

By **Simon Heggie and CO**. This folder is the Python add-on package installed as `handoff`. HandOff extends Blender's compositor **File Output** node with configurable, independent **Additional Outputs**. The existing native File Output still operates normally.

The installable ZIP bundles the runtime dependencies for offline use. The source
layout separates format writers, shared layer logic, Blender integration and
development tools; see [Architecture](ARCHITECTURE.md).

## Quick start

1. Install the release ZIP in **Edit > Preferences > Add-ons > Install from Disk** and enable HandOff.
2. In the Compositor, select a **File Output** node. In the **Node** sidebar, open **HandOff - Additional Exports**.
3. Click **Sync Inputs** to connect one input per View Layer, then **Add Format Output** and choose a format and folder.
4. Press **F12** for a still or **Ctrl+F12** for an animation.

The [user manual](https://simonheggie.github.io/HandOff/) explains everything step by step, with a manual for each released version. Blender opens it from the add-on preferences with **Open HandOff User Manual**. The offline manual download bundles a copy for working without internet.

## Formats

| Format | Purpose |
| --- | --- |
| `.PSD`, `.PSB` | Layered artwork with folders, blend modes, editable vectors and text; animations as a Video Timeline |
| `2D RIG` | Layers placed on bones for Spine (3.8, 4.2, 4.3), Rigby2D, DragonBones or Creature (experimental) |
| `.BLEND` | A new Blender project: Scene Contents or one of three Video Sequencer setups |
| `.SVG` | Editable Grease Pencil, curves and text; animations as one SVG |
| `.PNG`, `.TIFF`, `.JPEG`, `.EXR` | One image per layer, or one flattened image |
| `FONTS` | The font files your text uses, with a list |
| `.OCA` | Layered animation with timing, for Blender, After Effects and other OCA importers (experimental) |

## Development

- [Source architecture and development commands](ARCHITECTURE.md)
- [Conversion feature matrix](compatibility/vector_features.csv)
- The manual is built from `tools/manual_src/` by `tools/build_manual.py`.

## Upgrade warning

Do not enable the old `blend_psd_tools` and new `handoff` packages together: they can register duplicate render handlers. Some existing `blend_psd.*` Blender property and operator IDs intentionally remain unchanged to preserve saved projects and scripts. Restart Blender after replacing an installed package so cached modules are refreshed.

## Current development status

Render passes and the experimental 2D Rig output arrived in v0.9.0; v0.9.1 gave the 2D Rig named animations, IK and Simplify Bones (see the manual's Render passes and 2D Rig chapters). Transform capture is the next milestone; Lottie export comes later. See the [development roadmap](https://github.com/SimonHeggie/HandOff/blob/main/docs/ROADMAP.md). Verify output appearance and structure in the receiving application before relying on it.

HandOff was designed and is maintained by **Simon Heggie and CO**. Copyright (C) 2025-2026 Simon Heggie and contributors. HandOff is free software, licensed under the [GNU General Public License v3.0 or later](LICENSE) (SPDX `GPL-3.0-or-later`), the licence Blender requires for add-ons. Vendored `psd_tools` keeps its own [MIT licence](PSD_TOOLS_LICENSE.txt), which is compatible with the GPL.
