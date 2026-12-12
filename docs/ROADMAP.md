# Development roadmap

These are priorities, not release promises. Each one ships only after it has been tested against real exports and shown to help.

## Recently delivered

- **Blender projects (v0.8.0).** BLEND output rebuilds the artwork as an editable Blender project in four setups: *Scene Contents* (planes and native Grease Pencil under a centred camera, ready for 2D rigging) and three Video Sequencer setups.
- **PSD animation (v0.8.0).** Animation on Photoshop's Video Timeline, one Video Group per layer, with holds, opacity keys and frame step kept.
- **Shared frame decisions (v0.8.0).** PSD, OCA and BLEND reuse the same drawing and hold decisions, so outputs after the first skip that analysis.
- **Rewritten manual and fixes (v0.8.1).** A single five-part manual, consistent image file names, and Smart Objects for every PSD animation clip.

## 1. Render passes (next milestone)

HandOff currently delivers each layer from Blender's Combined image. The next step is to carry Blender's other render passes through with each layer: depth, mist, normals, object and material masks (Cryptomatte), shader AOVs, and light passes such as diffuse, glossy, emission and ambient occlusion.

- EXR keeps each pass as named channels on its layer, using the channel names already listed in the manual.
- PSD, OCA and image outputs can add chosen passes as extra layers or files beside the artwork.
- Passes are kept in the job folder, so Re-Export can add or remove them without rendering again.

Passes are also the groundwork for later milestones: depth and mask passes supply the depth and weight information that bone and depth capture needs.

## 2. Transform capture

At the moment an animation is delivered as a series of drawings. When a layer only moves, rotates or scales, HandOff still treats each frame as a new picture. Transform capture records how each object actually moves: its position, rotation, scale, parent and pivot, including constraints, armatures and camera moves. Then:

- a layer that only moves is delivered as one drawing plus its motion, not a new image every frame
- real changes in a drawing are still kept as new drawings
- BLEND, OCA, PSD and SVG can carry that motion as editable animation where the format allows it

Small differences between frames are never taken as proof that nothing changed.

## 3. Smarter rendering

Render only what changed. The experimental *HandOff Scheduler* already renders only the frames and layers that changed, for supported OCA scenes. Once transform capture gives reliable motion data, the scheduler can be trusted with more of the work, and each layer can render just the region it covers. Shadows, reflections, compositor effects and camera moves have to be checked first, and anything uncertain falls back to a full render.

## 4. Faster, lighter publishing

Measured improvements to how outputs are written, kept switched off until they prove themselves on production work:

- Use less memory while publishing, with memory limits based on what each output actually needs.
- Share more work between outputs, such as cropped images and `.merge` results, once it is proven that the shared result is identical.
- Combine native captures into fewer EXR files. It works on small tests but needs a full production benchmark.
- Skip Grease Pencil recovery work when the captured artwork is already usable.
- Extend drawing reuse across longer sequences.
- PNG8 combining only if colours match exactly. EXR data windows and multipart files only if measurements justify them.
- Deferred image encoding stays optional. Automatic image splitting and file name tuning are low priority.

## 5. Smaller, more portable animation

- Smaller animated SVG files, with fewer repeated elements and lighter markup.
- Lottie export, for players and apps that do not play SVG animation.

## 6. Rigs and game engines

- Bone, weight and depth capture, using the render passes and transform data from milestones 1 and 2, and separating deforming parts from independently animated ones.
- Native Krita KRA files.
- Spine, DragonBones and OCO interchange, building on transform capture and the Blender-first workflow.
- Texture atlases and game engine delivery.

## 7. Blender Extensions Platform

HandOff is now licensed GPL-3.0-or-later, as the Blender Extensions Platform requires. Listing it there means moving to the extension package format and keeping existing projects and settings working after the move.

## How changes are accepted

- Test on small, repeatable scenes or kept renders before any full production render.
- Check exact pixels where they are promised, as well as colour, layer structure, timing, placement, recovery and peak memory.
- Keep unproven speed and storage improvements opt-in. Never trade output quality for a speed-up that has not been measured.
