# HandOff module conventions

- Use lasting names describing the module's responsibility. Do not prefix or
  suffix owned module filenames with `TEST_`, `test_`, `_test`, or provisional
  release labels. Preserve third-party filenames and licences in `vendor/`.
- Put regression cases under `tests/unit/`, `tests/blender/` or
  `tests/documentation/`, using descriptive filenames. Standard unittest
  `test_` method names remain appropriate. Run `tests/run.py` for coverage;
  it does not depend on filename prefixes. Wiki checks are optional via `--wiki`.
- Shared fixtures belong in `tests/fixtures/`. Do not import fixtures from an
  individual case module or depend on tests from runtime code.
- Shared animation analysis belongs in `animation/`; format-specific publication
  stays in `formats/`. Follow the responsibilities listed in `ARCHITECTURE.md`.
- Before moving modules, check regular imports, dynamic loading, standalone worker
  entry points, packaging and native Blender scripts. Preserve functional code,
  dependencies and persisted Blender identifiers. Keep `worker.py` and the legacy
  `psd_worker.py` entry point compatible with retained jobs.
- Verify reorganisations with the Python suite, affected native Blender tests and
  actual ZIP packaging/imports. Keep backups, generated outputs and caches outside
  the installed package. Do not change neighbouring add-ons or publish a release
  merely to reorganise source.
