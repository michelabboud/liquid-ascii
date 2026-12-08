# Changelog

All notable changes to Liquid ASCII Art Animation will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.5.5] - 2026-12-08

### Changed
- **Root Documentation Organization**: Moved standalone guides and historical summary notes (`ANIMATION_GUIDE.md`, `BUILD.md`, `GPU_ACCELERATION_PLAN.md`, `WSL_README.md`, `WINDOWS_SETUP_INSTRUCTIONS.txt`, `.dev-summary.md`, `.wsl-audio-summary.md`) into `docs/guides/` and updated cross-references across `README.md`, `TODO.md`, `docs/STAGES-9-11.md`, and `scripts/test_wsl_audio.sh`.
- **Documentation Sync**: Updated `CLAUDE.md` (added `Dev mode: mvp`, Python 3.12+, `src/liquid_ascii/` layout, `cli.py`/`modes/`, `--serve`, pluggable TTS & waveform lip-sync), `ARCHITECTURE.md`, and `README.md` (package layout, `--allow-tts-override`, updated test counts and commands).
- **Hygiene**: Added `*.stats` to `.gitignore` and logged tracked removal candidates (`profile.stats`, `src/liquid_ascii/audio/tts_offline.py`) in `BACKLOG.md` for explicit approval.

## [0.5.4] - 2026-12-08

### Added
- **Test Coverage Expansion (41% → 77%)**: Added unit and integration test suites for configuration/presets (`tests/test_config.py`), tutor parser and playback (`tests/test_tutor.py`), visual effects and terminal display (`tests/test_effects_display.py`), CLI parsing/config merging/execution modes (`tests/test_cli.py`), chat memory/personalities/LLM factory/voice chat (`tests/test_chat.py`), HTTP/WebSocket server endpoints (`tests/test_server.py`), and `MorphingHead`/all 16 character styles/gestures/camera/adaptive quality (`tests/test_models_extra.py`). Total test suite grew to 445 passing tests.

### Fixed
- **Voice Chat Sentence Chunking**: Fixed `SentenceChunker.add_token` (`src/liquid_ascii/chat/voice_chat.py`) so skipping an abbreviation (e.g., `Dr.`) continues scanning subsequent sentence boundaries via `finditer` instead of stalling permanently on the first match.

## [0.5.3] - 2026-12-08

### Changed
- **CLI & Mode Modularization**: Split the 2,115-line `main.py` monolith into `src/liquid_ascii/cli.py` (`build_parser`, `_handle_info_commands`, `_apply_config_defaults`, `main`) and `src/liquid_ascii/modes/` (`common.py`, `demo.py`, `speak.py`, `chat.py`), keeping `src/liquid_ascii/main.py` as a thin compatibility facade. Added `--allow-tts-override` opt-in flag for `--serve`.
- **Voice Chat TTS & Lip-Sync Unification**: Updated `run_chat_mode` and `VoiceChatController` to use `create_tts_engine(...)` (supporting `edge`, `openai`, `elevenlabs`, `espeak`, and `piper`) and automatically fall back to `AudioLipSyncSampler` waveform lip sync whenever a TTS backend does not emit word timings.

### Fixed
- **WebGL Character Preset Sync**: Synced `tall` geometry fields (`eyeball_radius`, `mouth_width`) and source path comment in `webgl/js/characters.js` with `src/liquid_ascii/model/head.py`, backed by a new 16-character parity test suite (`tests/test_characters.py`).

## [0.5.2] - 2026-12-08

### Changed
- **Packaging (`src/liquid_ascii/` layout, ADR 0001)**: Moved package modules from top-level `src` into standard `src/liquid_ascii/` layout, added `src/liquid_ascii/__main__.py`, updated `liquid-ascii` console script to `liquid_ascii.main:main`, and updated all tests, examples, benchmarks, demo scripts, Dockerfile, dev scripts, and CI workflows to import `liquid_ascii` / invoke `python -m liquid_ascii`.
- **Dependency Consolidation**: Standardized `dev.sh`, `scripts/dev.ps1`, and CI workflows on `pyproject.toml` (`uv pip install -e ".[dev]"`), added missing `pytest-mock` and `pytest-benchmark` dev extras to `pyproject.toml`, and documented `pyproject.toml` as the canonical source in `requirements.txt`.
- **WebGL Path Resolution**: Updated `AvatarServer` to resolve `webgl/` relative to the repository root in the new `src/liquid_ascii/` layout with a `Path.cwd() / "webgl"` fallback.

## [0.5.1] - 2026-12-08

### Fixed
- **Security (`--serve` / `AvatarServer`)**: Disabled caller-supplied `backend`/`url`/`model`/`api_key` overrides on `POST /api/speak` by default (`allow_backend_override=False`, returns HTTP 403), preventing SSRF and arbitrary local model path reads when bound beyond localhost.
- **Security (`--serve` / `POST /api/speak-audio`)**: Enforced an audio format allowlist (`wav`, `mp3`, `ogg`, `flac`) on JSON uploads, returning HTTP 400 for invalid extensions.
- **Security (`PresetManager`)**: Validated preset names and resolved paths strictly inside `presets_dir` across `save`, `load`, `delete`, and `exists` to prevent path traversal.
- **Bug (`--serve --play-locally`)**: Eliminated temp-file deletion race in `handle_speak` and temp-file leak in `handle_speak_audio` by managing local playback audio through a single server-owned temp file cleaned on next playback and `app.on_cleanup`. Removed duplicate `base64.b64encode` work in `handle_speak`.
- **Docker**: Copied `src/` before `uv pip install .` in the builder stage and copied `webgl/` into the runtime stage so `--serve` serves the WebGL2 viewer inside containers.
- **CI, Lint & Types**: Fixed `mypy.ini` regex syntax and resolved all 35+ MyPy errors across `src/`; fixed all Ruff lint/format issues across the repository; removed contradictory `-Werror` + `--disable-warnings` flags in `pytest.ini`; made MyPy blocking in `.github/workflows/lint.yml`, switched CI installs to `uv pip install -e ".[dev]"`, and moved `pylint.yml` to manual `workflow_dispatch`.

## [0.5.0] - 2026-12-06

### Added
- **16 Sculpted 3D SDF Characters**: Complete redesign with distinct 3D silhouettes (`robot` rounded box + visor + bobbing antenna, `cat` pointed ears + twitch + whiskers + slit pupils, `dog` floppy ears + muzzle, `alien` teardrop cranium + tilted almond eyes, `skull` hollow sockets + carved nasal cavity + teeth, `monster` curved horns + fangs, `fish` swimming fins + torus lips, `cyclops`, `baby`, `elder`, `square`, `cute`, `default`, `round`, `tall`, `wide`).
- **Liquid SDF Character Morphing (`MorphingHead`)**: Real-time SDF interpolation (`--morph` / `--animate morph`) plus `--animate {idle,expressions,talk,morph}` modes and character-specific secondary motion.
- **Vectorized NumPy Raymarching + AO**: Active-ray masked batch marching, analytical bounding-sphere culling, 4-tap tetrahedral normals, and 3-tap SDF ambient occlusion.
- **Pluggable TTS & Universal Waveform Lip-Sync**:
  - Backends via `--tts-backend`: `edge`, `openai` (OpenAI / Kokoro / OpenedAI-Speech / Chatterbox via `--tts-url` & `--tts-model`), `elevenlabs`, `espeak` (`espeak-ng` offline), and `piper` (local ONNX).
  - `AudioLipSyncSampler` (RMS energy + FFT spectral centroid + ZCR) for frame-accurate lip-sync with any TTS or audio file.
  - `--speak-audio <file>`, `--stdin` text/JSON pipe mode, and `--serve` (`aiohttp` HTTP/WebSocket daemon serving `webgl/`, `/api/speak`, `/api/speak-audio`, `/api/state`, `/ws`).
- **WebGL2 Browser Upgrades**: Live **ASCII Art Mode** toggle, all 16 SDF character silhouettes, Web Audio `AnalyserNode` lip-sync (file upload, live mic, `--serve` WebSocket, and Web Speech API fallback).
- **Rebuilt README**: New hero banner, terminal character gallery, expressions showcase, animated liquid-morph GIF, and WebGL2 screenshot.

### Fixed
- Fixed backwards default camera (`z = -3.5` → `z = +3.8`) and light direction (`+Z` front) across CLI, renderer, tests, and all `examples/`.
- Fixed terminal horizontal aspect-ratio squashing (`(width / height) * 0.5`).
- Fixed cel-shading scalar posterization clamping (`intensity = 1.0` no longer exceeds `1.0`), restoring 100% passing tests (365/365).
- Fixed lip-sync mouth override during `head.update()`, gesture `head_tilt_x/y/z` updates, feature-coloring rotation sync, interactive keyboard double-polling, `run_chat_mode` / `voice_chat.py` API mismatches, `--config`/`--cel-shading` CLI wiring, WebGL double-radian FOV bug, OpenCL degrees-as-radians FOV bug, and `AudioPlayer` PortAudio-free CLI fallback (`ffplay`/`paplay`/`pw-play`/`afplay`).

### Changed
- Raised minimum Python version to **3.12+** (3.12 / 3.13), lifted `numpy` (`>=2.5.5`) and `scipy` (`>=1.18.1`) floors, and upgraded all runtime, dev, pre-commit, Docker, and GitHub Actions dependencies to latest stable.

## [0.4.0] - 2026-09-04

### Changed
- **Dependency consolidation — every declared dependency raised to its latest
  stable floor**, replacing five stale Dependabot PRs (#3, #4, #5, #6, #7) with a
  single deliberate update across `pyproject.toml`, `requirements.txt`,
  `requirements-dev.txt` and `demo/requirements.txt`.
  - Runtime: `blessed` 1.25→1.49, `numpy` 2.0→2.4.6, `edge-tts` 7.2.0→7.2.8,
    `sounddevice` 0.5.3→0.5.6, `scipy` 1.11→1.17.1, `aiohttp` 3.9→3.14.3,
    `requests` 2.31→2.34.2
  - Dev: `pytest` 7→9.1.1, `pytest-asyncio` 0.21→1.4.0 (major),
    `pytest-cov` 4→7.1.0 (major), `mypy` 1.x→2.3.1 (major), `ruff` 0.8→0.16.6,
    `pre-commit` 3→4.6.2, `pytest-mock` 3.11→3.15.1
  - Both majors (`pytest-asyncio`, `mypy`) were migration-checked against this
    project's actual usage: no code or configuration change was required, and
    test/lint/type output is byte-identical before and after.

### Held
- **`numpy` pinned to `>=2.4.6` and `scipy` to `>=1.17.1` rather than absolute
  latest.** numpy 2.5.2 and scipy 1.18.1 both declare `requires-python >=3.12`,
  but this project supports and CI-tests Python 3.11. Verified empirically:
  `numpy>=2.5.2` makes the environment unsatisfiable under 3.11. Because the
  manifests carry no upper bound, Python 3.12/3.13 still resolve to 2.5.2 and
  1.18.1 naturally — the floor constrains nothing on newer interpreters.
  **Expiry/trigger:** revisit if and when Python 3.11 support is dropped.

### Maintenance
- `dependabot.yml` moved to **grouped, monthly** updates and extended to cover
  `demo/`, which had never been watched. The previous ungrouped weekly
  configuration is what allowed five PRs to accumulate unreviewed.

### Known issues (pre-existing, not introduced by this release)
- Five tests fail on `main` and continue to fail here, all in rendering maths and
  unrelated to any dependency: three in `tests/test_cel_shading.py` (posterize
  returns values above 1.0) and two in `tests/test_lighting.py` (lighting
  intensity does not vary with light direction).
- `ruff check .` reports 48 errors and `ruff format --check .` flags 19 files, so
  `lint.yml` fails on every push. Style-only, never previously enforced.

## [0.3.1] - 2026-01-11

### Fixed
- **AttributeError crash** when `--duration` timer expires
  - Fixed `'NoneType' object has no attribute 'split'` error
  - `display.run_loop()` now checks for `None` before rendering
  - Demo mode exits cleanly after duration expires
- **Pip detection** in `check_prereqs.sh`
  - Now correctly detects `uv pip` in uv-created venvs
  - Shows "Available (uv pip)" when using uv
  - Falls back to `python3 -m pip` if uv not found

### Added
- **`--duration` / `-d` flag** for timed demo runs
  - Specify duration in seconds (e.g., `--duration 10`)
  - Demo mode stops automatically when time expires
  - Used by demo scripts internally

### Technical Details
- Fixed render loop to handle `None` return from update function
- Smart pip detection checks `uv pip` first, then standard pip
- Duration tracking with elapsed time counter in demo mode

## [0.3.0] - 2026-01-11

### Added - Demo System
- **Demo folder with ready-made shell scripts**
  - `check_prereqs.sh` - System requirements validation with color-coded output
  - `install.sh` - Automated dependency installation with uv/pip support
  - `demo_basic.sh` - Static frame demo
  - `demo_animated.sh` - 15-second animation demo at 30 FPS
  - `demo_characters.sh` - Gallery of all 6 character types
  - `demo_expressions.sh` - Gallery of all 6 facial expressions
  - `demo_all_features.sh` - Comprehensive feature showcase
  - `demo/requirements.txt` - Self-contained dependency list
  - `demo/README.md` - Complete documentation with troubleshooting
- **Smart venv handling** in install.sh
  - Reuses existing virtual environment instead of recreating
  - Safe to run multiple times (idempotent)
  - Verifies activation before installing requirements
  - Clear error messages and user feedback

### Added - Dynamic Resolution
- **Automatic resolution calculation** based on terminal size
  - Detects terminal width and height dynamically
  - Maintains proper 2:1 width:height aspect ratio for ASCII art
  - Applies configurable margins (default: 2 characters)
  - Respects min/max constraints (40-200 width, 20-100 height)
  - Chooses limiting dimension automatically
- **Applied to all rendering modes**:
  - Demo mode, speak mode, tutor mode, chat mode, static mode
  - Effects compositor uses dynamic resolution
  - Chat mode reserves space for UI (5 lines)

### Changed
- Resolution now adapts to terminal size instead of fixed 100×60
- Project status updated to "Alpha" (In Development)
- Demo folder is self-contained with own requirements.txt

### Technical Details
- Terminal 198×50 → Render 92×46 (2.00:1 ratio)
- Terminal 80×24 → Render 40×20 (2.00:1 ratio)
- Terminal 100×60 → Render 96×48 (2.00:1 ratio)
- ASCII characters are ~2× taller than wide, hence 2:1 ratio for proper proportions

## [0.2.0] - 2026-01-11

### Added - Major Features
- **Chat Mode** - Interactive conversation with LLM-powered characters
  - Ollama backend for local LLM inference
  - OpenAI backend for cloud LLM access
  - Streaming responses with live expression updates
  - Conversation memory and context management
  - Character-specific personalities
- **Voice-Enabled Chat** - AI speaks responses with perfect lip sync
  - `--chat-voice` flag for voice output in chat mode
  - Real-time viseme generation during speech
  - Synchronized animation with TTS
- **Edge Detection** - Crisp feature boundaries for human visibility
  - Normal discontinuity detection
  - Depth discontinuity detection
  - Geometry boundary detection
  - Adjustable intensity via `--edge-intensity` (default: 0.8)
  - Enabled by default with `--edges` / `--no-edges` toggle

### Added - Character System
- 12 character presets total (6 new):
  - `alien` - Large almond eyes, otherworldly appearance
  - `cat` - Feline features with pointed ears
  - `dog` - Canine features with floppy ears
  - `baby` - Round face, large eyes
  - `elder` - Mature features
  - `skull` - Skeletal appearance
- Character-to-voice mappings for TTS personality matching
- `--list-character-voices` command to view mappings

### Added - Expression System
- 6 facial expressions:
  - `neutral` - Calm, relaxed
  - `happy` - Wide smile, bright eyes
  - `sad` - Downturned mouth, droopy eyes
  - `angry` - Furrowed brow, tight lips
  - `surprised` - Wide eyes, open mouth
  - `thinking` - Eyes up, slight smile
- Dynamic expression updates based on sentiment analysis
- `--list-expressions` command

### Added - Visual Effects
- Particle system with customizable behavior
- Motion trail effects
- Glitch effects with configurable intensity
- Scanline overlay effects
- Matrix-style rain effect
- Individual effect CLI flags:
  - `--particles` / `--particles-intensity`
  - `--trails` / `--trails-intensity`
  - `--glitch` / `--glitch-intensity`
  - `--scanlines` / `--scanlines-intensity`
  - `--matrix` / `--matrix-intensity`

### Added - Configuration System
- YAML/JSON config file support
- Auto-discovery from multiple locations:
  - `~/.config/liquid-ascii/config.yaml`
  - `./liquid-ascii.yaml`
  - Custom path via `--config`
- Preset management system
- Effect presets (minimal, subtle, moderate, dramatic, extreme)
- `--list-presets` command

### Added - Performance & Quality
- Quality presets: `low`, `medium`, `high`, `ultra`, `auto`
- Adaptive raymarching with over-relaxation
- Configurable FPS targeting (default: 15, demos use 30)
- Resolution optimization (default 100x60, was 160x80)
- WSL-specific performance optimizations

### Added - Rendering Enhancements
- UTF-8 unicode character support (enabled by default)
  - Richer character sets: `○◌◍◎●◉⦿`
  - `--no-utf8` flag to disable
- Extended ASCII ramps:
  - `unicode`, `stars`, `diamonds`, `circles`, `squares`, `geometric`, `box`, `smooth`
  - Emoji ramps: `faces`, `hearts`, `food`, `nature`, `weather`
- Emoji facial features with `--emojis` flag
  - ⚫ (pupil), ⚪ (eye), 🔴 (mouth)

### Added - Development Tools
- Comprehensive test suite (31% coverage, 183 tests)
- Development workflow script (`dev.sh`)
- GitHub Actions CI/CD pipeline
- Pylint code analysis workflow
- Dependabot integration

### Changed
- Default resolution changed from 160x80 to 100x60 for better performance
- Edge detection enabled by default
- UTF-8 unicode characters enabled by default
- Enhanced color schemes (10 total schemes)

### Fixed
- WSL audio playback issues with PulseAudio
- Terminal size detection and validation
- Color rendering in various terminal emulators
- Memory efficiency in raymarching loops

### Technical Details
- Python 3.11+ support with modern type hints
- Modular package architecture
- Cross-platform compatibility (Linux, macOS, Windows)
- 15-30 FPS animation (configurable)
- 100x60 default resolution (configurable)

## [0.1.0] - 2026-01-10

### Added
- First public release
- Core rendering pipeline
- Head model with eyes and mouth
- Basic lip sync
- TTS integration
- Terminal display
- Color schemes

---

## Version History Notes

### v0.1.0 Goals
- [x] Core SDF rendering
- [x] Animated head model
- [x] Lip sync with TTS
- [x] Color support
- [x] Documentation

### Future Roadmap (v0.2.0+)
- [ ] Additional character models
- [ ] Expression presets (happy, sad, surprised)
- [ ] Multiple language support
- [ ] Rhubarb Lip Sync integration
- [ ] Interactive mode with user input
- [ ] Recording/export functionality
- [ ] Performance optimizations (NumPy vectorization)
- [ ] WebSocket streaming for remote display
