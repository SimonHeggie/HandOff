This release reduces the time and memory required to publish artwork from Blender, while preserving the existing export formats and native rendering workflow.

## New in v0.7.71

- Faster lossless PNG16 decoding, compact raster caches and stable layer-based cache paths.
- Reduced Grease Pencil evaluation overhead; shared recovery for compatible 8-bit and 16-bit outputs.
- Improved OCA sequence filtering, frame reuse and retained-cache retry.
- Updated cutout controls, documentation, and Linux sleep inhibition during supported render/publication workflows.
- Experimental authoritative EXR capture and compositor-group support are included but disabled by default. Deferred OCA encoding and render scheduling remain experimental.

## Production validation

440 local regression tests, native raster and Grease Pencil package fixtures, and a successful three-frame 2160 × 3840 production animation with PSD, PNG, SVG, fonts and OCA publication. Historical publication times fell from approximately 348 to 175 seconds; peak conversion memory fell from approximately 17.6 to 7.6 GiB. These are workload-specific historical measurements, not a controlled render-speed benchmark.

The public installer corrects the offline manual version labels; all runtime entries match the production-tested installer.

## Installation and compatibility

Install the attached `HandOff-v0.7.71.zip`, not GitHub's automatically generated source ZIP. Disable/remove duplicate older installations and restart Blender if needed. Tested with Blender 5.3 on Linux; other platforms and versions require independent validation. This is alpha software. Check the exported artwork in your target application.

[Performance and limitations](https://github.com/SimonHeggie/HandOff/blob/main/docs/PERFORMANCE.md) · [Development roadmap](https://github.com/SimonHeggie/HandOff/blob/main/docs/ROADMAP.md)
