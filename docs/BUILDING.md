# Building and validating HandOff

The add-on source is under `handoff/`. Runtime modules are separated from developer tools and regression fixtures. The released ZIP contains the required runtime resources, including pinned Pillow wheels; GitHub's automatic source archives are not installable substitutes.

Use Python 3.13 for the public CI suite. Install numpy, Pillow 12.0.0, attrs, scipy and fonttools. Download pinned wheels with `python scripts/fetch_wheels.py .release-wheels`. Build and verify with:

```sh
python scripts/build_install_zip.py --wheels-from .release-wheels --output dist/HandOff.zip
python scripts/verify_install_zip.py dist/HandOff.zip
python scripts/run_public_tests.py --wheels-from .release-wheels
```

The public test runner explicitly skips five tests that require unpublished production artwork fixtures. Their source is retained where applicable; private artwork, native render caches, user logs and project files are not published. This public subset does not replace the full development acceptance or native Blender testing (`handoff/tests/run_blender.py`). Each public release asset is rebuilt from this repository and its entries are compared against the production-tested package.

The HTML manual lives under `handoff/manual/` and is built from `handoff/tools/manual_src/` by `handoff/tools/build_manual.py`; edit the source pages, not the built ones. `handoff/tools/build_wiki.py` generates the online manual from the built pages. Performance and roadmap documentation are maintained under `docs/` and linked from the repository and wiki. Older release workflows remain historical; use the current build scripts for future releases.
