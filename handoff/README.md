# HandOff for Blender

**Hit render, go home.**

By **Simon Heggie**. This folder is the Python add-on package installed as `handoff`. HandOff extends Blender's compositor **File Output** node with configurable, independent **Additional Outputs**. The existing native File Output still operates normally.

The installable ZIP bundles the runtime dependencies for offline use. The source
layout separates format writers, shared layer logic, Blender integration and
development tools; see [Architecture](ARCHITECTURE.md).

## Quick start

1. Install the release ZIP in **Edit > Preferences > Add-ons > Install from Disk**; enable HandOff. The add-on declares Blender **5.0+**, with CPython **3.13** Pillow wheels in this release.
2. In the Compositor, connect image sources to a **File Output** node. Its connected input order controls document layer order.
3. Select the node. In the **Node** sidebar, expand **HandOff - Additional Exports**, press **+**, choose destinations, and configure their paths.
4. Use **Check Export Status** to inspect source Collection grouping, export hierarchy and tag warnings.
5. Press **F12** for still output. For layered **OCA** frame-sequence output, use **Ctrl+F12 / Render Animation**. Other document types are published using the final rendered frame.
6. Expand **Backend / Recovery** to use **Retry Export (No Render)** with a compatible retained cache, or to **Clear Cache**.

## Available export destinations

| Format | Purpose |
| --- | --- |
| `.PSD`, `.PSB` | Layered editable artwork; supported native vector/text conversion with rendered fallback and SVG sources where applicable |
| `.OCA` | Layered still or rendered frame-sequence animation, with relative image assets |
| `.SVG` | Editable document for supported Grease Pencil, 2D Curves and Text; PNG fallback where needed |
| `.PNG`, `.TIFF`, `.JPEG` | Individual images per input or one flattened output |
| `.EXR` | Additional OpenEXR output, including layered options |
| `FONTS` | Referenced/recoverable font files plus a `.fonts.json` manifest |

These destinations have different supported bit depths and conversion constraints. In particular, PSD/PSB 32-bit float handling is experimental; Grease Pencil/Curve/Text extraction to editable SVG requires an orthographic camera and Film Transparent. Unsupported artwork, masks, lighting, shaders and blends may need pixel fallback or may be approximated with a warning.

Font delivery includes Blender's recoverable built-in Bfont and its verified
OpenType/CFF companion, retaining its recorded source and conversion metadata.

## Animation filtering and experimental rendering

Output Properties > Frame Range > HandOff - Frame Selection controls post-render OCA artwork reuse. Sensitivity 50% is the same calibrated 3% mean visible-artwork tolerance as 25% in v0.7.59. Existing projects retain the same effective thresholds. Rendering still occurs for each frame with native Ctrl+F12. The experimental HandOff Scheduler requires Developer Extras and remains disabled by default. AutoCrop RenderRegion is an experimental render-border optimisation, not a guaranteed speed or cache-size improvement. See [animation controls](manual/cutouts.html#frame-selection) and [render optimisation](manual/cutouts.html#render-optimisation).

## Document organisation and names

Blender **Collections** supply export hierarchy and group colour tags; File Output input order determines stack order. Directives such as `.merge`, `.ungroup`, `.ignore`, `.ref`, `.multiply` and `.add` control supported export operations.

**Tag Compatibility** offers **No Conversion**, **Spine**, **Photoshop Generator** and **OCA / Krita**. These convert recognised document naming/metadata conventions. They do **not** export `.spine` rigs or animated Blender skeletons.

## Reference manual and technical details

- [Manual index](manual/MANUAL.md) and [offline HTML manual](manual/MANUAL.html) (also opened from Blender's add-on Preferences)
- [Layer tags](manual/LAYER_TAGS.md) and [blend-mode compatibility](manual/BLEND_MODES.md)
- [SVG and vector guide](manual/vectors.html), [PSD colour handling](manual/psd.html), and [OCA / getting started](manual/MANUAL.html)
- [Conversion feature matrix](compatibility/vector_features.csv)
- [Source architecture and development commands](ARCHITECTURE.md)

## Upgrade warning

Do not enable the old `blend_psd_tools` and new `handoff` packages together: they can register duplicate render handlers. Some existing `blend_psd.*` Blender property and operator IDs intentionally remain unchanged to preserve saved projects and scripts. Restart Blender after replacing an installed package so cached modules are refreshed.

## Current development status

This is **alpha software**, not a completed Blender-to-Blender source-document handoff. Native Blender document creation, advanced animation isolation/capture and OCO/Rive/Spine rig conversion remain future work. Verify output appearance and structure in the receiving application before relying on it.

HandOff was designed and is maintained by **Simon Heggie**. Vendored `psd_tools` has its own [MIT licence notice](PSD_TOOLS_LICENSE.txt); the whole repository currently has **no declared project-wide licence**.
