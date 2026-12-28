A bug fixing and manual clarifying release: a rewritten user manual, and fixes found while checking it against real exports.

## New user manual

- One guide in five parts, read from start to finish: *Getting started* (install and a first export), *Setting up your scene* (layers and folders, naming tags, blend modes, vectors, text and fonts), *Rendering and animation* (frame reuse and Re-Export), *Output formats* (a chapter per format) and *Quick lookup* (troubleshooting, all controls, glossary).
- Related topics are kept together: names for Spine, Generator and Krita sit with the naming tags, blend mode names with blend modes, and fonts with text. Links to old page names still work.
- Diagrams for the ideas that matter most, and screenshots of every panel taken from this version.
- Every result shown in the manual, from layer trees to file names, is the real output of the example scene.
- The *Open HandOff User Manual* button opens it in your browser. The [wiki](https://github.com/SimonHeggie/HandOff/wiki) is built from the same pages.
- The project README now covers every current feature, illustrated with diagrams from the manual and examples from a production scene.

## Licence

HandOff is now free software under the GNU General Public License v3.0 or later, the licence Blender requires for add-ons. The licence text is included in the add-on.

## Fixes

- **Image file names.** PNG, TIFF, JPEG and EXR layers are now named `Character_Body.png`, and in animations `Character_Body_0001.png`, with the frame number at the end where image-sequence importers expect it. All tags are removed from file names. Previously the frame number sat between the file and layer names (`Character_0001Body.png`) and blend tags stayed in the name.
- **PSD animation.** Every clip in a Video Group is now a Smart Object, so all drawings of a layer are edited the same way. Previously only drawings that came back later were Smart Objects and the rest were pixel layers.
- **Panel labels.** No label is cut off at Blender's default sidebar width. Long names sit above their fields, output headers put their details on a second line, and the Frame Selection and OCA Authoring panels were fixed the same way.
- *Use Principled Colour for Editable Text* is now *Use Principled Colour for Text*. Its behaviour is unchanged.

## Validation

621 offline tests and the native Blender fixtures on Linux with Blender 5.3, a Re-Export of a production capture to every destination with the installed package, and the manual's example scene exported to PSD, SVG, OCA, BLEND and PNG.

## Installation and compatibility

Install the attached `HandOff-v0.8.1.zip`, not GitHub's automatically generated source ZIP. Remove older HandOff installations and restart Blender. Tested with Blender 5.3 on Linux. This is alpha software: check exported artwork in your target application.

[User manual](https://github.com/SimonHeggie/HandOff/wiki) · [Development roadmap](https://github.com/SimonHeggie/HandOff/blob/main/docs/ROADMAP.md)
