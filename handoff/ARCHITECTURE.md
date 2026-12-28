# HandOff source layout

| Directory | Responsibility |
| --- | --- |
| `animation/` | Evaluated scene/dependency analysis and visible-image comparison shared by exporters |
| `blender/` | Native compositor cache nodes, render recovery and View Layer synchronisation |
| `sources/` | Source attribution, Collection provenance, colours and artwork inspection |
| `core/` | Shared layer tree, directives, group blends, merging and conversion policy |
| `images/` | Pixel bounds, precision-preserving PNG handling and Pillow loading |
| `fonts/` | Built-in font recovery and font delivery |
| `vectors/` | Evaluated vector artwork and gradient analysis |
| `formats/psd/` | PSD/PSB vectors, gradients, profiles and SVG links |
| `formats/svg/` | SVG extraction, mixed vector/raster output, instances and metadata |
| `formats/oca/` | OCA frame-sequence publication and unique document names |
| `exports/` | Conversion orchestration and document assembly shared by workers |
| `runtime/` | Paths, job ownership, cache maintenance, disabled layers and timings |
| `compatibility/` | Runtime XML/CSV registries shared with the manual |
| `vendor/` | Third-party PSD writer, offline Pillow wheels and verified font resources |
| `assets/`, `profiles/`, `manual/` | Runtime resources and artist documentation |
| `tests/unit/` | Python regression tests |
| `tests/blender/` | Tests exercising actual Blender APIs, renders and exports |
| `tests/documentation/` | Registry/manual consistency tests |
| `tests/fixtures/` | Shared raster, vector and package fixtures; independent of individual test cases |
| `tools/` | Manual generation and installer packaging; excluded from installation ZIPs |

The root `__init__.py` owns Blender registration, properties, operators, panels
and render callbacks. It stays at its established entry point so saved projects
and Blender's registration lifecycle retain their existing identifiers.
`branding.py` is the canonical product identity and version.

`worker.py` is the executable background conversion entry. `psd_worker.py` is a
small compatibility entry for retained jobs and scripts. Both call
`exports/pipeline.py`; the old filename does not identify a separate exporter.
Keep entry points working when Blender launches them from another directory.

Use package-relative imports inside runtime modules. Resolve bundled resources
from `runtime.paths.PACKAGE_ROOT`, not a helper module's own directory. Optional
Blender-only imports remain lazy where ordinary Python conversion needs them.
Do not rename persisted RNA properties, operators or cache markers just to match
module filenames.

## Development commands

Use Blender's bundled Python 3.13 for native Pillow support:

```sh
python3.13 tests/run.py
python3.13 tools/build_manual_diagrams.py   # after changing a diagram
python3.13 tools/build_manual.py
python3.13 tools/build_package.py /path/outside/the/addon/dist
```

Blender fixtures use factory settings and environment-controlled output paths;
see each script's instructions. Never use the production scene as a save target.
Generated outputs belong outside this package.

Installer ZIPs contain runtime modules, resources and licences. The manual is
published online, one folder per version (`tools/build_pages.py`), and bundled
only in the offline edition (`tools/build_package.py --offline-manual`).
Tests and development tools remain available in source, without being shipped
as add-on runtime modules. Module filenames describe their lasting responsibility:
do not add `TEST_`, `test_`, `_test`, or provisional labels to owned module names.
The `tests/` directories identify regression coverage. Keep standard `test_`
method names for unittest discovery; `tests/run.py` loads descriptively named
modules explicitly.
