# Handoff — Repo Hardening, Repackaging & Test Coverage Complete

- **Date:** 2026-12-08
- **Branch:** `main`
- **Version:** `0.5.5` (tags `checkpoint/0.5.1` through `checkpoint/0.5.5` pushed)
- **Plan:** [docs/plans/2026-12-08-repo-improvements.md](../plans/2026-12-08-repo-improvements.md) — **all 5 tasks completed**

## Verified Done

1. **Task 1 (`checkpoint/0.5.1`):** Fixed Ruff, MyPy (`mypy.ini` + 53 errors), CI (`mypy` blocking, `uv pip install -e ".[dev]"`), `Dockerfile` (`src/` before install + `webgl/` copied), `pytest.ini`, `AvatarServer` SSRF/override default-deny + `ALLOWED_AUDIO_FORMATS` + `--play-locally` temp-file lifecycle, and `PresetManager` path-traversal guard.
2. **Task 2 (`checkpoint/0.5.2`):** Repackaged `src/` → `src/liquid_ascii/` with `__main__.py` and [ADR 0001](../adr/0001-src-liquid-ascii-package-layout.md); consolidated installs onto `pyproject.toml`.
3. **Task 3 (`checkpoint/0.5.3`):** Split `main.py` into `cli.py` + `modes/{common,demo,speak,chat}.py`, unified voice chat onto `create_tts_engine` + `AudioLipSyncSampler`, synced `webgl/js/characters.js` (`tall`) with 16-character parity tests.
4. **Task 4 (`checkpoint/0.5.4`):** Expanded test suite from 365 tests (41% coverage) to 445 passing tests (77% coverage) and fixed `SentenceChunker.add_token` stalling after abbreviations.
5. **Task 5 (`checkpoint/0.5.5`):** Moved root guides/notes into `docs/guides/`, added `*.stats` to `.gitignore`, synced `CLAUDE.md`, `ARCHITECTURE.md`, `README.md`, `CHANGELOG.md`, `PLAN.md`, `PROGRESS.md`, `BACKLOG.md`.

## Open Items / Decisions for Owner

- **Release tag (`v0.6.0`):** `.github/workflows/release.yml` publishes to PyPI and GHCR on `v*.*.*` tags. Held pending owner approval (and a release-gate review if publishing).
- **Tracked cleanup candidates (`BACKLOG.md`):** `profile.stats` (205 KB binary cProfile dump) and `src/liquid_ascii/audio/tts_offline.py` (unused legacy `pyttsx3` prototype) were preserved pending owner OK to delete.
- **Running processes:** None left running.
