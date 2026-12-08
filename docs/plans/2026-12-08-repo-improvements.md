# Repo Hardening, Repackaging, Modularization & Test Coverage Plan

Dev mode: mvp
Execution mode: Sequential tasks back-to-back on `main` (solo repo), each closing with tests/lint/type checks, `VERSION` bump, commit, `checkpoint/<VERSION>` tag, and push.

## Threat Sketch

- **Mode:** `mvp` (open-source CLI + optional local HTTP/WebSocket `--serve` daemon).
- **Assets at risk:** Host network/filesystem if `--serve` is bound to `0.0.0.0`, user `~/.config/liquid-ascii/presets/` files, and API keys (`OPENAI_API_KEY`, `ELEVENLABS_API_KEY`, `TTS_API_KEY`).
- **Entry points:** `POST /api/speak`, `POST /api/speak-audio`, `POST /api/state`, `/ws`, CLI flags, config/preset YAML/JSON files.
- **Trust boundaries:** HTTP clients → `AvatarServer`; preset names → filesystem under `~/.config/liquid-ascii/presets/`; audio/TTS subprocesses (`espeak-ng`, `piper`, `ffmpeg`, `ffplay`).
- **Attackers:** Local or LAN/remote HTTP caller hitting `--serve`; malicious preset name / malformed config file.
- **Floor mitigations:** Disallow arbitrary caller overrides of `url`/`model`/`api_key` on `/api/speak` by default (preventing SSRF & arbitrary path reads); allowlist audio `format` suffixes on `/api/speak-audio`; validate preset names on all `PresetManager` operations; never log/commit secrets (`.env.example` only); keep temp-file lifecycle deterministic and leak-free.

## Tasks

1. **Task 1 (`0.5.1`):** Fix CI/Ruff/MyPy gates, `src/server.py` bugs & security hardening, `PresetManager` validation, `Dockerfile`, and `pytest.ini`.
2. **Task 2 (`0.5.2`):** Repackage `src/` → `src/liquid_ascii/` layout + ADR 0001 + consolidate dependency installs in CI and `dev.sh`.
3. **Task 3 (`0.5.3`):** Split `main.py` into `cli.py` + `modes/` modules, unify voice chat onto pluggable TTS + `AudioLipSyncSampler`, add character preset parity check.
4. **Task 4 (`0.5.4`):** Close test coverage gap across CLI, server, config, chat, tutor, and display/effects.
5. **Task 5 (`0.5.5`):** Organize root guides into `docs/guides/`, clean scratch artifacts (`profile.stats`, stale root summary notes), and sync `CLAUDE.md`, `ARCHITECTURE.md`, `README.md`, `CHANGELOG.md`.
