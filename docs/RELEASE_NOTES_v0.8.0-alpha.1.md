This release makes the editable outputs follow Blender more closely: blend modes behave as they do in the viewport, layer names stay as authored, and animation arrives as one document instead of a folder of frames.

## New since v0.7.71

- **Blend modes follow Blender.** A Grease Pencil layer's blend reaches everything drawn before it in its View Layer, across objects, as Blender renders it. Folders keep each layer's own blend; a folder with one blended layer takes that blend. A View Layer name tag such as `Shine.overlay` sets the output blend. Add-mode light over transparency is captured with alpha from its brightness.
- **SVG Target App** (Inkscape, Illustrator / Affinity, Web Browser). Modes SVG lacks are drawn with the nearest one (Add as Screen; true Add for browsers) and the authored mode is kept as metadata. Illustrator-family targets use authored names as element IDs.
- **No "Converted Layer" wrappers.** A one-layer Grease Pencil object is written as the object itself in SVG, PSD and OCA. *Keep Single GP Layer Groups* restores the old structure.
- **Animated SVG in one file.** Each layer holds one group per drawing with only the first visible; repeated drawings are clones. Browsers play it. *One SVG Per Frame* keeps separate files.
- **PSD vector Smart Objects** embed their SVG by default. *Link Vector Files* links them instead, and saved or linked SVGs go in folders that follow your Collections.
- **BLEND Scene Contents** places the camera at the world centre with the artwork parented to it, ready for 2D rigging. *Keep Source Camera Position* keeps the old placement.
- **BLEND setups** render scene-linear EXR to `render/<Document>_#####`, trim each drawing to its own bounds (*Fixed Crop Across Frames* to opt out) and share sequencing decisions with PSD.
- Re-Export rebuilds outputs after settings change or a File Output node is renamed, and waits for memory instead of failing.

## Validation

621 offline tests and 15 native Blender fixtures on Linux with Blender 5.3, plus a Re-Export of a production Hatshepsut capture to every destination. Linked PSD Smart Objects use Photoshop's external link record but are untested in Photoshop: PhotoCraft shows the stored preview and does not open the linked file.

## Installation and compatibility

Install the attached `HandOff-v0.8.0.zip`, not GitHub's automatically generated source ZIP. Remove older HandOff installations and restart Blender. Tested with Blender 5.3 on Linux. This is alpha software: check exported artwork in your target application.

[User manual](https://github.com/SimonHeggie/HandOff/wiki) · [Development roadmap](https://github.com/SimonHeggie/HandOff/blob/main/docs/ROADMAP.md)
