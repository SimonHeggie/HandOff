# Development roadmap

The following priorities are subject to compatibility testing and measured benefit. They are not release promises.

## 1. Evaluated animation capture (transform capture, next major milestone)

Record reusable, stable object and source identities, evaluated world and parent transforms, constraints, armature influence, camera projection, geometry changes and artwork pivots. Separate spatial motion from genuine appearance changes without treating tolerance-based image holds as proof of static dependencies.

## 2. Intelligent rendering and capture

Prioritise selective View Layer scheduling and per-layer render regions after evaluated motion/dependency evidence is reliable. Validate shadows, reflections, compositor dependencies and camera changes, with full-frame fallbacks. Reduce redundant render evaluation and native capture encoding before further compression tuning.

Retain the following optimisation backlog: production acceptance of EXR32 consolidation; shared destination preparation; GP recovery avoidance; dependency and memory scoping; exact resource reuse across longer sequences; PNG8 consolidation only with validated colour parity; EXR data windows and multipart storage only if measurements justify them. Deferred encoding remains optional. Automatic island storage and further filename tuning are low priority.

## 3. Blender-to-Blender reconstruction

Create editable layered scenes, raster and vector artwork, animation curves and VSE/scene-strip documents. Preserve authored hierarchy and artwork placement; do not assume a flat image sequence is equivalent to editable animation.

## 4. Advanced interchange

Bone, weight and depth capture; deformation and independently animated artwork separation; native Krita KRA support; Spine, DragonBones and OCO compatibility after the Blender-first workflow; texture atlases and game deployment integration. Animated SVG size optimisation and Lottie export for players that do not read SVG animation.

## Acceptance policy

Preserve verified outputs and use small reproducible fixtures or retained artwork before undertaking full production renders. Check exact sample fidelity where promised, colour metadata, hierarchy, timing, resource placement, retry behaviour and peak memory. Keep unverified optimisations opt-in; avoid sacrificing output fidelity for speculative speed or storage improvements.
