# CLAUDE.md

Dev mode: mvp

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Liquid ASCII Art Animation is a terminal- and browser-based 3D rendering system that creates animated talking heads using vectorized raymarching, signed distance functions (SDFs), liquid character morphing, and pluggable text-to-speech with waveform lip sync. The "liquid" effect comes from smooth SDF boolean operations and SDF interpolation that blend geometry organically.

### Development Tooling

This project uses **uv** (https://github.com/astral-sh/uv) and `pyproject.toml` as the canonical dependency definition. The `dev.sh` (Linux/macOS) and `scripts/dev.ps1` (Windows) scripts provide a complete development workflow handling environment setup, editable package installation (`uv pip install -e ".[dev]"`), testing, and running the application.

## Development Commands

### Quick Setup (First Time)

```bash
# Automated setup with uv (recommended)
./dev.sh setup              # Installs uv, creates .venv, installs editable package + dev extras

# Windows
.\scripts\dev.ps1 setup
```

See [INSTALL.md](INSTALL.md) for details.

### Running the Application

```bash
# Using dev script (recommended)
./dev.sh run                                      # Demo mode (animated idle head)
./dev.sh run --morph                              # Real-time liquid SDF character morphing
./dev.sh run --speak "Hello world"                # Speak text with waveform lip sync
./dev.sh run --speak "Hi" --tts-backend espeak    # Offline local TTS
./dev.sh run --tutor README.md                    # Tutor mode (read files aloud)
./dev.sh run --serve --character robot            # Start HTTP/WebSocket server + WebGL2 viewer
./dev.sh run --rainbow horizontal --scheme neon   # With visual effects

# Direct Python / CLI invocation (requires venv activation)
liquid-ascii
python -m liquid_ascii --speak "Hello world"
```

### Background Execution

```bash
./dev.sh start --speak "Background"    # Run in background
./dev.sh logs -f                       # Follow logs live
./dev.sh stop                          # Stop background process
./dev.sh restart                       # Restart
```

### Testing, Linting & Type Checking

```bash
# Using dev script
./dev.sh test                          # Run all tests
./dev.sh test tests/test_sdf.py -v     # Specific test file

# Direct commands (with .venv activated)
pytest
pytest --cov=liquid_ascii --cov-report=term
ruff check .
ruff format --check .
mypy src/liquid_ascii/
```

### Dependency Management & Environment

```bash
./dev.sh install            # Reinstall editable package + dev dependencies from pyproject.toml
./dev.sh update             # Upgrade dependencies
./dev.sh status             # Check environment status (uv, venv, deps, process)
./dev.sh clean              # Remove venv and cache files
./dev.sh help               # Show all available commands
```

Replace `./dev.sh` with `.\scripts\dev.ps1` on Windows.

## Architecture Overview

### Core Rendering Pipeline

The system uses **vectorized NumPy raymarching** (not rasterization) to render 3D SDF geometry to ANSI truecolor ASCII (plus a standalone WebGL2 GPU shader in `webgl/`):

1. **SDF Scene Definition** (`src/liquid_ascii/model/head.py`) — 16 sculpted character silhouettes (`CharacterHead`) and real-time SDF blending (`MorphingHead`) composed with smooth boolean operations
2. **Ray Generation** (`src/liquid_ascii/renderer/camera.py`) — Generates a batch of camera rays for the terminal grid with terminal character aspect compensation
3. **Raymarching Loop** (`src/liquid_ascii/renderer/raymarcher.py`) — Analytical bounding-sphere culling + active-ray masked sphere tracing
4. **Surface Normals & AO** — 4-tap tetrahedral SDF gradient normals + 3-tap SDF ambient occlusion
5. **Lighting & Shading** (`src/liquid_ascii/renderer/shading.py`) — Blinn-Phong lighting presets, optional cel-shading posterization, and ASCII character ramps
6. **Terminal / WebGL2 Output** (`src/liquid_ascii/terminal/`, `webgl/`) — ANSI truecolor terminal rendering with optional visual effects compositor, or 60 FPS WebGL2 browser viewer via `--serve`

### Package Layout (`src/liquid_ascii/`)

- **`cli.py`** — Argument parser (`build_parser`), info commands, config merging (`_apply_config_defaults`), and top-level dispatch (`main(argv)`).
- **`main.py`** / **`__main__.py`** — Thin compatibility facade and `python -m liquid_ascii` entry point.
- **`modes/`** — Mode implementations split into `common.py` (resolution, renderer/effects setup), `demo.py` (animated/morph/interactive/static modes), `speak.py` (`--speak`, `--speak-audio`, `--stdin`, `--tutor`), and `chat.py` (`--chat` LLM + voice mode).
- **`server.py`** — `AvatarServer` (`aiohttp` HTTP + WebSocket daemon for `--serve`): serves `webgl/`, exposes `/api/health`, `/api/speak`, `/api/speak-audio`, `/api/state`, `/ws`. Per-request TTS backend/url/model/api_key overrides are disabled by default (opt-in via `--allow-tts-override`).
- **`renderer/`** — `sdf.py`, `raymarcher.py`, `shading.py`, `camera.py`, `quality.py`, and optional `opencl/`.
- **`model/`** — `head.py` (`Head`, `CharacterHead`, `MorphingHead`), `expressions.py`, `visemes.py`, `animation.py`, `gestures.py`.
- **`audio/`** — `tts.py` (pluggable `create_tts_engine`: `edge`, `openai`, `elevenlabs`, `espeak`, `piper`), `lipsync.py` (`AudioLipSyncSampler` waveform RMS+FFT+ZCR analyzer + `LipSyncGenerator`), `player.py` (`AudioPlayer` with sounddevice + CLI fallbacks `ffplay`/`paplay`/`pw-play`/`afplay`).
- **`terminal/`** — `display.py`, `colors.py`, `effects.py`, `input.py`.
- **`chat/`** — `bot.py`, `llm.py`, `memory.py`, `personality.py`, `voice_chat.py`.
- **`config/`** — `schema.py`, `loader.py`, `presets.py` (`PresetManager` with strict path-traversal validation).
- **`tutor.py`** — `MarkdownParser` and `TextTutor` for reading documents aloud.

## Development Patterns

### Adding New SDF Primitives

1. Add scalar and vectorized functions to `src/liquid_ascii/renderer/sdf.py`.
2. Export in `src/liquid_ascii/renderer/__init__.py`.

### Adding Character Presets

1. Add the preset to `CharacterHead` in `src/liquid_ascii/model/head.py` (geometry, style sculpting, and default voice).
2. Mirror the geometry entry in `webgl/js/characters.js` — `tests/test_characters.py` verifies parity across all 16 presets.

### Adding Color Schemes or Visemes

- Color schemes: add a `ColorScheme` entry to `PRESET_SCHEMES` in `src/liquid_ascii/terminal/colors.py`.
- Visemes: edit `VISEME_SHAPES` / `PHONEME_TO_VISEME` in `src/liquid_ascii/model/visemes.py`.

## Important Constraints

- **Python 3.12+ required** (tested on 3.12 and 3.13; see `pyproject.toml`).
- **Terminal requirements** — ANSI truecolor support and at least 80x40 characters recommended.
- **TTS & Audio** — Edge/OpenAI/ElevenLabs backends need network access (and API keys where applicable; see `.env.example`), while `espeak` and `piper` run fully offline. `AudioPlayer` uses `sounddevice` (PortAudio) with automatic CLI fallback (`ffplay`, `paplay`, `pw-play`, `afplay`).
- **Security defaults (`--serve`)** — Do not enable `--allow-tts-override` when binding `--serve` to a non-loopback interface without external auth.
- **Release tagging** — `.github/workflows/release.yml` publishes to PyPI and GHCR on `v*.*.*` tags. Use `checkpoint/<VERSION>` tags for task checkpoints.

## Code Style Notes

- Type hints used throughout; `mypy src/liquid_ascii/` and `ruff check .` are blocking CI gates.
- Docstrings follow Google style (Args/Returns sections).
- SDF functions are pure mathematical operations (no side effects).
- Keep `src/liquid_ascii/model/head.py` and `webgl/js/characters.js` in sync (verified by `tests/test_characters.py`).
