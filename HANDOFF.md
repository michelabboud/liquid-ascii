# Handoff

Current handoff: [docs/handoffs/2026-12-08-repo-improvements-complete.md](docs/handoffs/2026-12-08-repo-improvements-complete.md) (2026-12-08)

- All 5 tasks of the Repo Hardening, Repackaging & Test Coverage plan are complete and pushed through `checkpoint/0.5.5`.
- Verification green: `ruff check .`, `ruff format --check .`, `mypy src/liquid_ascii/` (0 issues across 45 files), `pytest --cov=liquid_ascii` (445 passed, 9 skipped, 77% coverage).
- Next: Decide whether to cut release `v0.6.0` (triggers PyPI/GHCR publish) or remove tracked cleanup candidates (`profile.stats`, `tts_offline.py`).
