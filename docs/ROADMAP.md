# Development roadmap

These are priorities, not release promises. Each one ships only after it has been tested against real exports and shown to help.

## <img src="images/roadmap/delivered.png" width="64" align="center" alt=""> Recently delivered

- **Render passes (v0.9.0).** Each View Layer's ticked passes arrive beside their layer in still PSD and SVG documents, and as
  extra files in image outputs and sequences. *Passes Only* sends them to their own output, and *Deconstruct Combined* splits a
  layer into its lights.
- **2D Rig, experimental (v0.9.0).** Rig files for Spine, Rigby2D, DragonBones and Creature. *AutoMesh* brings across bones and
  weights from the 3D scene, and texture sheets are packed by shape.
- **Online manual (v0.9.0).** One folder per version, with a rig playing live in the page.
- **Blender projects (v0.8.0).** BLEND output rebuilds the artwork as an editable Blender project in four setups: *Scene Contents* (planes and native Grease Pencil under a centred camera, ready for 2D rigging) and three Video Sequencer setups.
- **PSD animation (v0.8.0).** Animation on Photoshop's Video Timeline, one Video Group per layer, with holds, opacity keys and frame step kept.
- **Shared frame decisions (v0.8.0).** PSD, OCA and BLEND reuse the same drawing and hold decisions, so outputs after the first skip that analysis.
- **Rewritten manual and fixes (v0.8.1).** A single five-part manual, consistent image file names, and Smart Objects for every PSD animation clip.

## <img src="images/roadmap/transform-capture.png" width="64" align="center" alt=""> 1. Transform capture (next milestone)

At the moment an animation is delivered as a series of drawings. When a layer only moves, rotates or scales, HandOff still treats each frame as a new picture. Transform capture records how each object actually moves: its position, rotation, scale, parent and pivot, including constraints, armatures and camera moves. Then:

- a layer that only moves is delivered as one drawing plus its motion, not a new image every frame
- real changes in a drawing are still kept as new drawings
- BLEND, OCA, PSD and SVG can carry that motion as editable animation where the format allows it

Small differences between frames are never taken as proof that nothing changed.

## <img src="images/roadmap/smarter-rendering.png" width="64" align="center" alt=""> 2. Smarter rendering

Render only what changed. An early *HandOff Scheduler* rendered only the frames and layers that changed, for supported OCA scenes. It never showed a reliable speed-up, so v0.9.0 parks it in [experimental/render-scheduler](../experimental/render-scheduler/README.md). Once transform capture gives reliable motion data, a scheduler can be trusted with that work, and each layer can render just the region it covers. Shadows, reflections, compositor effects and camera moves have to be checked first, and anything uncertain falls back to a full render.

## <img src="images/roadmap/publishing.png" width="64" align="center" alt=""> 3. Faster, lighter publishing

Measured improvements to how outputs are written, kept switched off until they prove themselves on production work:

- Use less memory while publishing, with memory limits based on what each output actually needs.
- Share more work between outputs, such as cropped images and `.merge` results, once it is proven that the shared result is identical.
- Combine native captures into fewer EXR files. It works on small tests but needs a full production benchmark.
- Skip Grease Pencil recovery work when the captured artwork is already usable.
- Extend drawing reuse across longer sequences.
- PNG8 combining only if colours match exactly. EXR data windows and multipart files only if measurements justify them.
- Deferred image encoding stays optional. Automatic image splitting and file name tuning are low priority.

## <img src="images/roadmap/portable-animation.png" width="64" align="center" alt=""> 4. Smaller, more portable animation

- Smaller animated SVG files, with fewer repeated elements and lighter markup.
- Lottie export, for players and apps that do not play SVG animation.

## <img src="images/roadmap/2d-rigs.png" width="64" align="center" alt=""> 5. 2D rigs and game engines

The 2D Rig output arrived in v0.9.0. Next is making its rigs match the render more closely, then making them easier to animate.

### <img src="images/roadmap/rig-file.png" width="40" align="center" alt=""> More in the exported file

In priority order:

1. **Shape keys.** Export mesh deformation as keyed mesh points (deform keys in Spine, FFD in DragonBones). This includes
   per-frame point corrections: the builder can key each mesh point onto the true 3D surface, but its tracking loses the surface
   on parts that turn far from the camera, so AutoMesh ships with bones and weights only. Fix the tracking, then offer it.
2. **Draw order.** Key layer order when parts pass in front of each other. The builder can already work this out from 3D depth;
   it is switched off until it is tested on production scenes.
3. **Several named animations.** Write one animation per Blender action or marked frame range, instead of one for the whole render.
4. **IK for arms and legs.** Export one-bone and two-bone IK with its target. Bones stay keyed and the IK influence starts at 0,
   so the rig still plays back as rendered until an animator turns IK on. Longer chains stay as bone keys. Spine and DragonBones
   first; check what Rigby2D and Creature support.
5. **Events.** Turn Blender timeline markers into animation events for sounds and game triggers, where the format has them.
6. **Swappable slots.** Put alternatives such as hands and mouths in one slot, so an animator can choose between them.

### <img src="images/roadmap/automesh.png" width="40" align="center" alt=""> AutoMesh

- **Convex-point bridging re-mesh (Simon's idea).** Find every convex point of a layer's geometry as the camera sees it, bridge
  connections between those points, and use that as the mesh. It should give a simpler re-mesh that gets around hidden and
  disconnected geometry. Offer it as a mesh option beside the grid.
- **Pose pictures.** Chosen automatically from action starts and ends and from where the motion starts, stops or turns back.
  To check on production scenes with NLA strips and several armatures.
- **Separating parts.** Use transform capture (milestone 1) to tell deforming parts from independently animated ones.
- **Options explored in the rig R&D that could become controls:** outline that follows the real silhouette on every frame;
  fixed texture layout per layer from the model's own UVs (the build 149 method); shadow handling on still layers (cast shadows
  split off or relit); influences per point; most pictures per layer; cross-fade length between pictures; keeping parts that
  another layer covers in some poses.
- **To investigate.** Texture sheets without AutoMesh: pictures on Rigify-style bone bindings pack as rectangles today; test
  what a sheet looks like there and whether shapes could fit together. Deconstruct Combined on a Rigby2D output: test whether
  the light layers make sense as slots.

### <img src="images/roadmap/game-engines.png" width="40" align="center" alt=""> Game engines

- Direct delivery to game engines.
- **Custom exporters:** a small script hook so a studio can package characters for its own engine.

## <img src="images/roadmap/formats.png" width="64" align="center" alt=""> 6. Additional format compatibility

- **Krita:** native KRA files.
- **OCO:** cut-out rig interchange, building on transform capture and the Blender-first workflow.

Candidates for later, none scheduled:

- **Edit and timing:** OpenTimelineIO, Final Cut XML, XDTS timesheets.
- **Sprites:** sprite sheets with Sparrow XML or JSON, WebP sequences, a standalone HTML player for an export.
- **Documents:** layered PDF, Toon Boom Harmony scenes.
- **Import into Blender:** layered PSD, Clip Studio, Krita, TVPaint, OpenToonz and similar files, with held frames and
  repeated drawings detected as HandOff does on export.

## <img src="images/roadmap/extensions.png" width="64" align="center" alt=""> 7. Blender Extensions Platform

HandOff is now licensed GPL-3.0-or-later, as the Blender Extensions Platform requires. Listing it there means moving to the extension package format and keeping existing projects and settings working after the move.

## <img src="images/roadmap/render-passes.png" width="64" align="center" alt=""> Render passes: what is left

Not in v0.9.0 yet. None is scheduled.

- Cryptomatte object and material masks.
- Passes in animated PSD, one-file animated SVG, OCA and BLEND outputs, which get their layers only today.
- One multilayer EXR per layer, with each pass as named channels. Today each pass is its own EXR file.

## <img src="images/roadmap/checks.png" width="64" align="center" alt=""> How changes are accepted

- Test on small, repeatable scenes or kept renders before any full production render.
- Check exact pixels where they are promised, as well as colour, layer structure, timing, placement, recovery and peak memory.
- Keep unproven speed and storage improvements opt-in. Never trade output quality for a speed-up that has not been measured.
