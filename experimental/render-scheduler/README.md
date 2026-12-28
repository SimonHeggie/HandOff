# Render scheduler and AutoCrop RenderRegion

Removed from the add-on in v0.9.0. Up to v0.8.1 these were the two switches in Render Properties, Performance, "HandOff (Experimental)".

- **HandOff Scheduler** (`performance/pre_render.py`, `dependency_planner.py`, `layer_jobs.py`): renders stills per View Layer for supported OCA scenes and reuses artwork it can prove is static.
- **AutoCrop RenderRegion** (`performance/render_region.py`): sets a render border around the camera-space bounds of the enabled View Layers.
- **Lab modules** (`performance/lab_*.py`): evaluation and planning experiments that were never connected to the panel.

Neither option showed a reliable speed-up, so they are parked until selective frame rendering is designed properly (see `docs/ROADMAP.md`).

## Putting it back

`addon-wiring.patch` is the exact code that was taken out of `handoff/__init__.py`: the settings, the operator, the three panels, the Ctrl F12 keymap and the render handlers' calls. The modules expect to live in `handoff/performance/` and import `handoff.runtime.memory` (was `handoff.performance.memory`) and `handoff.runtime.internal_render` (was part of `layer_jobs.py`). The `--scene` mode of `handoff/runtime/sequential.py`, which drove the scheduler from the command line, was removed with it.

`tests/` holds the Blender test scripts that exercised these modules. They are not run by `handoff/tests/run_blender.py`.
