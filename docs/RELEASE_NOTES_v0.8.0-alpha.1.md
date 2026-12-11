This release adds BLEND projects and PSD Video Timeline animation, and makes every editable output follow Blender more closely: blend modes behave as they do in the viewport, layer names stay as authored, and animated SVG arrives as one document.

## New since v0.7.71

### New outputs

- **BLEND projects** in four setups. *Scene Contents* rebuilds the artwork as editable planes and native Grease Pencil collections, rendered with EEVEE. *VSE Scene Strips* arranges editable layer scenes in the Video Sequencer. *VSE Baked* uses image strips from the captured pixels. *VSE Hybrid* mixes both. Media is PNG or scene-linear EXR, with optional folders and Meta Strips. Every setup renders scene-linear EXR to `render/<Document>_#####`.
- **Scene Contents camera** sits at the world centre with the artwork parented to it, ready for 2D rigging. *Keep Source Camera Position* keeps the old placement.
- **PSD and PSB animation** on the Video Timeline. Each layer is a Video Group with its drawings as clips on one track; holds, opacity keys and frame step are kept. *Still Frame* writes a layered still of one captured frame instead. Tested in Photopea; Photoshop is untested.

### Frames and drawings

- Each drawing is trimmed to its own bounds (*Fixed Crop Across Frames* to opt out).
- Repeated drawings are written once and reused. PSD, OCA and BLEND share the same decisions, and a layer that never changes is written without a frame number.

### Blends and vectors

- **Blend modes follow Blender.** A Grease Pencil layer's blend reaches everything drawn before it in its View Layer, across objects. Folders keep each layer's own blend; a folder with one blended layer takes that blend. A View Layer name tag such as `Shine.overlay` sets the output blend. Add-mode light over transparency is captured with alpha from its brightness.
- **SVG Target App** (Inkscape, Illustrator / Affinity, Web Browser). Modes SVG lacks are drawn with the nearest one (Add as Screen; true Add for browsers) and the authored mode is kept as metadata. Illustrator-family targets use authored names as element IDs.
- **No "Converted Layer" wrappers.** A one-layer Grease Pencil object is written as the object itself in SVG, PSD and OCA. *Keep Single GP Layer Groups* restores the old structure.
- **Animated SVG in one file.** Each layer holds one group per drawing with only the first visible; repeated drawings are clones. Browsers play it. *One SVG Per Frame* keeps separate files.
- **PSD vector Smart Objects** embed their SVG source, named after the authored layer. *Save SVG Files* also saves them, and *Link Vector Files* links them instead; saved or linked SVGs go in folders that follow your Collections.

### Workflow

- *Add Format Output* and *Sync Inputs* replace the old output buttons. *Re-Export* replaces *Retry Export*: it rebuilds outputs after settings change or a File Output node is renamed, and waits for memory instead of failing.

## Validation

621 offline tests and 15 native Blender fixtures on Linux with Blender 5.3, plus a Re-Export of a production capture to every destination. Linked PSD Smart Objects use Photoshop's external link record but are untested in Photoshop: PhotoCraft shows the stored preview and does not open the linked file.

## Installation and compatibility

Install the attached `HandOff-v0.8.0.zip`, not GitHub's automatically generated source ZIP. Remove older HandOff installations and restart Blender. Tested with Blender 5.3 on Linux. This is alpha software: check exported artwork in your target application.

[User manual](https://github.com/SimonHeggie/HandOff/wiki) · [Development roadmap](https://github.com/SimonHeggie/HandOff/blob/main/docs/ROADMAP.md)
