# Building and validating HandOff

The add-on source is under `handoff/`. Runtime modules are separated from developer tools and regression fixtures. The released ZIP contains the required runtime resources, including pinned Pillow wheels; GitHub's automatic source archives are not installable substitutes.

Use Python 3.13 for the public CI suite. Install numpy, Pillow 12.0.0, attrs, scipy and fonttools. Download pinned wheels with `python scripts/fetch_wheels.py .release-wheels`. Build and verify with:

```sh
python scripts/build_install_zip.py --wheels-from .release-wheels --output dist/HandOff.zip
python scripts/verify_install_zip.py dist/HandOff.zip
python scripts/run_public_tests.py --wheels-from .release-wheels
```

The public test runner explicitly skips five tests that require unpublished production artwork fixtures. Their source is retained where applicable; private artwork, native render caches, user logs and project files are not published. This public subset does not replace the full development acceptance or native Blender testing (`handoff/tests/run_blender.py`). Each public release asset is rebuilt from this repository and its entries are compared against the production-tested package.

The HTML manual lives under `handoff/manual/` and is built from `handoff/tools/manual_src/` by `handoff/tools/build_manual.py`; edit the source pages, not the built ones. `handoff/tools/build_pages.py SITE_FOLDER` builds the online manual (the `gh-pages` branch, served at https://simonheggie.github.io/HandOff/): one folder per version, plus `latest/`. Release ZIPs leave the manual out; `handoff/tools/build_package.py DIST --offline-manual` builds the edition that bundles it. Performance and roadmap documentation are maintained under `docs/`. Code that was tried and parked is under `experimental/` and is not part of the add-on.

## README

The repository README is built from the manual, so the two cannot drift apart. Edit the manual sources in `handoff/tools/manual_src/`, then run:

```
python3 handoff/tools/build_manual.py
python3 handoff/tools/build_readme.py README.md
```
