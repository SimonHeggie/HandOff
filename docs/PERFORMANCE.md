# Performance and cache behaviour

HandOff retains native artwork for recovery and prepares compact raster resources for document publication. Compact resources retain placement and colour metadata. Explicit colour artwork can use visible-alpha trimming; exact-data captures preserve samples conservatively. The source cache is not automatically discarded. Cache pixel-area reduction is not equivalent to total disk-space reduction.

## Validated production case

A three-frame, 2160 × 3840 animation with 21 artwork streams was exported with Blender 5.3 on Linux, using the default capture architecture. All five destinations (PSD, PNG, SVG, fonts and OCA) published successfully. The 440-test development suite and native raster/Grease Pencil package fixtures passed separately.

| Metric | v0.7.71 |
| --- | ---: |
| Complete render and publication | 969 s |
| Native rendering and capture | approximately 791 s |
| Publication stages | 175.3 s |
| Peak conversion process RSS | approximately 7.6 GiB |
| Compact resource pixel area | 87,754,231 of 680,140,800 pixels |
| Compact resource bytes | 271,059,192 |
| OCA exposures / retained resources | 63 / 37 |

Earlier full-resolution publications took approximately 348 s (v0.7.66) and 258 s (v0.7.69). Peak earlier conversion memory was approximately 17.6 GiB. These historical measurements differ in Blender builds, rendered artwork and cache conditions; they are indicative, not a matched A/B benchmark or universal speed claim. OCA holds are tolerance-based, not necessarily exact pixel matches. Resource reuse does not imply that rendering was skipped.

## Since v0.8.0

- PSD, OCA and BLEND share one set of drawing and hold decisions. On the production capture above, that analysis took 37.8 s for the first output and 0.55 s for each later one, about 110 s saved across a full publish. The decisions are identical to analysing each output separately.
- Memory left over from rendering is released once the export starts, and Re-Export waits for free memory instead of failing.

## Experimental paths and limitations

- EXR32 capture consolidation, including artist-authored EXR reuse and nested compositor dependencies, passed small native fixtures. A production plan approved 18 of 21 sources, but the paired full-resolution benchmark stopped at a supervisor memory reserve. End-to-end benefit remains unverified. Disabled by default.
- Deferred OCA encoding preserved output and avoided 12 encodes in a retained-cache replay but did not improve elapsed time. Disabled by default.
- SVG-derived rasterisation differed from native GP artwork; Inkscape's tested PNG16 path did not provide genuine 16-bit sample precision. Native fallback remains.
- PNG8 derivation showed minor RGB quantisation discrepancies; native PNG8 is retained.
- Lossless island partitioning produced no storage savings in the tested production cache; automatic analysis is disabled by default.
- The HandOff Scheduler and AutoCrop RenderRegion were taken out of the add-on in v0.9.0 because neither showed a reliable speed-up. Their code is kept in [experimental/render-scheduler](../experimental/render-scheduler/README.md). Selective rendering and per-layer render regions wait on transform capture and further fidelity checks (see the [roadmap](ROADMAP.md)). Native Blender memory use is a distinct problem from publication memory.

For normal use, render via F12 or Ctrl+F12, check publication status and retain the job until outputs have been checked. Re-Export uses retained artwork where supported; it does not repair missing native captures. See [Re-Export and the cache](https://simonheggie.github.io/HandOff/latest/re-export.html) and [roadmap](ROADMAP.md).
