Render passes, a 2D rig output, and a manual that now lives online.

## Render passes

- Tick **Render Passes** on an output and each View Layer's ticked passes (depth, normals, light and so on) arrive beside their layer: hidden in a Passes folder in PSD, or as extra image files.
- **Passes Only** sends the passes alone to that output.
- **Deconstruct Combined** splits a rendered layer into its lights as Add layers that rebuild the same picture.

## 2D Rig (experimental)

- A new **2D RIG** output for Spine (3.8, 4.2, 4.3), Rigby2D, DragonBones and Creature. Every layer sits on its own bone, placed where it was rendered, ready to rig.
- **AutoMesh** reads the 3D scene's bones and weights, gives each layer a weighted mesh and keys the bones from the rendered frames, so a few kept pictures play the whole move. The manual's 2D Rig chapter has an example playing live in the page.
- Texture sheets are packed by shape, so small pictures sit in the gaps of larger ones. Spine gets a runtime atlas.
- HandOff tells you when a part leaves the camera frame, because AutoMesh can tear there.

## Manual

- The manual is online at https://simonheggie.github.io/HandOff/ with one folder per version, so the manual for an older release stays available.
- **Open HandOff User Manual** opens the manual for the installed version.
- `HandOff-v0.9.0.zip` leaves the manual out. `HandOff-v0.9.0-offline-manual.zip` is the same add-on with the manual inside, for working without an internet connection.
- New chapters for render passes and 2D Rig, new panel screenshots, and four new troubleshooting entries. The wiki is retired: the online manual replaces it.

## Changes

- **Still Frame** outputs wait for their own frame. Rendering another single frame leaves them alone, so stills and animation can share one node.
- **`.merge` always merges**, with or without Use Groups, in every format. Grease Pencil on its own stays Grease Pencil; Grease Pencil mixed with rendered layers is baked into one layer.
- Collection colours become layer colour labels.
- OCA is now labelled experimental: importers differ in what they read.
- The panel warns about PSD RLE and ZIP compression at 16 and 32-bit, and explains that 32-bit PSD holds scene-linear values (Photopea shows them dark).
- **Ctrl F12 is Blender's own shortcut again.** The experimental HandOff Scheduler and AutoCrop RenderRegion never showed a reliable speed-up and have been taken out of the add-on. Their code is kept in the repository under `experimental/render-scheduler`.

## Known limits

- AutoMesh has no per-frame mesh corrections yet, and draw order does not change during an animation.
- A deconstructed rig can show a dark edge on a transparent canvas in Rigby2D, which adds alpha for Additive layers. Over a background it matches.
- Photoshop, Spine, DragonBones and Creature were not available for testing. 2D Rig files were opened in Rigby2D; PSD files in Photopea and PhotoCraft.

## Installation and compatibility

Install the attached `HandOff-v0.9.0.zip` (or the offline-manual edition), not GitHub's automatically generated source ZIP. Remove older HandOff installations and restart Blender. Tested with Blender 5.3 on Linux.

[Manual](https://simonheggie.github.io/HandOff/0.9.0/) · [Development roadmap](https://github.com/SimonHeggie/HandOff/blob/main/docs/ROADMAP.md)
