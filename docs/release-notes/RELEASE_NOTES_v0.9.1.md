The 2D Rig output learns to animate: named animations, IK, and a skeleton cut down to the bones that move.

## 2D Rig (experimental)

- **Animations.** One render can hold several moves. Each NLA strip or timeline marker becomes a named animation in the rig. **Lay Out Actions** puts every Action of the selected armature on the timeline as strips in one press, ready to render.
- **Events.** With **Markers as Events** ticked, timeline markers and pose markers become events in the animation they fall in, for sound cues and game logic.
- **IK Constraints.** An arm or leg that the 3D rig poses by IK arrives with an IK constraint and a target bone you can grab. With **Follow IK/FK Switch**, the constraint's mix is keyed from the 3D rig's own switch. Spine, Rigby2D and DragonBones files carry it; Creature plays the baked motion.
- **Simplify Bones.** A bone that never moves against its parent hands its weights to that parent and leaves the rig. Bones the 3D rig never moves are folded whatever the **Movement Threshold**, and the few pixels they slid on the picture are kept as mesh keys. The manual's example character went from 184 bones to 12, with no mesh point more than 0.7 px from where it was.
- **Key Tolerance.** Keys that a straight line between their neighbours already gives are left out, for bones and mesh keys alike. A fully meshed test character's Spine file went from 4.8 MB to 2.8 MB.
- **Cleaner meshes.** Mesh triangles that sit wholly on empty picture are dropped, and a mesh outline bridges separate pieces at their closest edges.

## Manual

- The [2D Rig chapter](https://simonheggie.github.io/HandOff/0.9.1/rig.html) has new sections for IK, animations and events, and Simplify Bones.
- Its live example now plays the simplified rig. Turn on **Show bones** and drag an orange IK target to pose an arm in the page.
- The roadmap lists what comes next for 2D rigs.

## Known limits

- The live example's meshes come from a second meshing step (an outline mesh per part with a grid inside it) that is not in AutoMesh yet. It is first on the 2D rig roadmap.
- IK, animations and events were checked in the Spine 3.8, 4.2 and 4.3 runtimes and in Rigby2D. They have not been opened in the Spine editor or in a DragonBones runtime. If you can test in either, please report what you find in [Issues](https://github.com/SimonHeggie/HandOff/issues).
- IK covers two-bone limbs. A limb that keeps a twist bone that really turns is left without IK, and the export notices name it.
- Draw order does not change during an animation.

## Installation and compatibility

Install the attached `HandOff-v0.9.1.zip` (or the offline-manual edition), not GitHub's automatically generated source ZIP. Remove older HandOff installations and restart Blender. Tested with Blender 5.3 on Linux.

[Manual](https://simonheggie.github.io/HandOff/0.9.1/) · [Development roadmap](https://simonheggie.github.io/HandOff/latest/roadmap.html)
