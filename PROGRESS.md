# Progress

Current version: `0.5.5`
Last completed plan: [docs/plans/2026-12-08-repo-improvements.md](docs/plans/2026-12-08-repo-improvements.md) (done 2026-12-08)

## Status

- [x] Repo structure baseline (`VERSION`, `PLAN.md`, `PROGRESS.md`, `HANDOFF.md`, `BACKLOG.md`, `.env.example`)
- [x] Task 1 (`0.5.1`): Fix CI/Ruff/MyPy gates, `--serve` bugs & security hardening, `PresetManager` validation, `Dockerfile`, `pytest.ini`
- [x] Task 2 (`0.5.2`): Repackage `src` → `src/liquid_ascii/` layout + ADR 0001 + consolidate dependency installs
- [x] Task 3 (`0.5.3`): Split `main.py` into `cli.py` + `modes/`, unify voice chat TTS/lip-sync, add character preset parity check
- [x] Task 4 (`0.5.4`): Close test coverage gap across CLI, server, config, chat, tutor, display/effects (41% → 77%, 445 passed) + fix `SentenceChunker` abbreviation bug
- [x] Task 5 (`0.5.5`): Organize root guides into `docs/guides/`, add `*.stats` ignore rule, sync `CLAUDE.md` / `ARCHITECTURE.md` / `README.md` / `PLAN.md` / `HANDOFF.md`
