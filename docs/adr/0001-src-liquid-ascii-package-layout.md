# ADR 0001: Adopt `src/liquid_ascii/` Package Layout

- **Status:** Accepted
- **Date:** 2026-12-08

## Context

`pyproject.toml` previously packaged the top-level `src/` directory directly (`include = ["src*"]`, `where = ["."]`, `liquid-ascii = "src.main:main"`). When installed into a Python environment (`pip install liquid-ascii` or `uv pip install .`), this exposed a generic top-level `src` package in `site-packages`, which collides with any other poorly packaged project and forces users and tests to import `from src...` instead of `from liquid_ascii...`.

## Decision

Move all package modules under `src/liquid_ascii/` (standard Python `src`-layout), add `src/liquid_ascii/__main__.py`, and configure `pyproject.toml` with:

- `[project.scripts]` `liquid-ascii = "liquid_ascii.main:main"`
- `[tool.setuptools.packages.find]` `where = ["src"]`, `include = ["liquid_ascii*"]`

All tests, examples, benchmarks, scripts, Dockerfile, and CI workflows now import `liquid_ascii` and invoke `python -m liquid_ascii` or `liquid-ascii`.

## Alternatives Rejected

1. **Keep top-level `src` package**: Rejected because publishing a top-level `src` module to PyPI pollutes consumers' `site-packages` and breaks coexistence with other packages.
2. **Flat `liquid_ascii/` directory at repo root**: Rejected because `src/`-layout prevents accidental imports from an uninstalled working tree during testing and matches modern Python packaging guidance.
3. **Maintain a permanent `src` shim package alongside `src/liquid_ascii/`**: Rejected because shipping a `src` shim in the wheel reproduces the exact `site-packages` namespace collision this change fixes.

## Consequences

- `liquid-ascii` and `python -m liquid_ascii` work consistently in editable installs, wheel installs, and Docker images.
- `AvatarServer` resolves `webgl/` relative to the repository root (`Path(__file__).resolve().parent.parent.parent / "webgl"`) with a `Path.cwd() / "webgl"` fallback for non-editable installs.
- External scripts importing `from src.*` must update to `from liquid_ascii.*` (noted in `CHANGELOG.md`).
