# Architecture

This document describes the technical architecture of Liquid ASCII Art Animation.

## Overview

```
┌─────────────────────────────────────────────────────────────────────────┐
│                    User Interfaces & Entry Points                        │
│        CLI (`liquid-ascii` / `python -m liquid_ascii`)  │  WebGL2 UI    │
└───────────────────────────────┬─────────────────────────┴───────┬───────┘
                                │                                 │ HTTP/WS
┌───────────────────────────────▼─────────┐   ┌───────────────────▼───────┐
│        CLI & Execution Modes            │   │       AvatarServer        │
│ `liquid_ascii/cli.py` + `modes/*.py`    │   │ `liquid_ascii/server.py`  │
└────┬─────────┬─────────┬─────────┬──────┘   └──────────┬────────────────┘
     │         │         │         │                     │
     ▼         ▼         ▼         ▼                     ▼
┌─────────┐┌────────┐┌────────┐┌──────────┐   ┌───────────────────────────┐
│Renderer ││ Model  ││ Audio  ││ Terminal │   │ Chat & Config / Tutor     │
│Package  ││Package ││Package ││ Package  │   │ `chat/`, `config/`,       │
└─────────┘└────────┘└────────┘└──────────┘   │ `tutor.py`                │
                                              └───────────────────────────┘
```

## Package Structure (`src/liquid_ascii/`)

See [ADR 0001](docs/adr/0001-src-liquid-ascii-package-layout.md) for the rationale behind the `src/liquid_ascii/` layout.

### CLI & Modes (`cli.py`, `main.py`, `__main__.py`, `modes/`)

```
liquid_ascii/
├── __init__.py     # Package version (__version__)
├── __main__.py     # `python -m liquid_ascii` entry point
├── main.py         # Backwards-compatible facade re-exporting cli & mode runners
├── cli.py          # Argument parser, info commands, config merging, dispatch
└── modes/
    ├── common.py   # Resolution calculation, renderer factory, effects setup
    ├── demo.py     # Animated idle/expressions/talk/morph, interactive, static modes
    ├── speak.py    # --speak, --speak-audio, --stdin, --tutor modes
    └── chat.py     # Interactive LLM chat + voice + sentiment-driven expressions
```

### Renderer Package (`renderer/`)

Handles 3D-to-ASCII conversion using vectorized NumPy SDF raymarching.

```
renderer/
├── sdf.py          # Scalar + vectorized SDF primitives & smooth boolean ops
├── raymarcher.py   # Bounding-sphere culled batch raymarcher, 4-tap normals, 3-tap AO
├── shading.py      # Blinn-Phong lighting presets, cel shading, ASCII ramps
├── camera.py       # Perspective camera, ray grid generation, aspect compensation
├── quality.py      # Quality presets & AdaptiveQualityController
└── opencl/         # Optional PyOpenCL GPU acceleration backend
```

### Model Package (`model/`)

Defines the 3D head models, 16 sculpted character silhouettes, expressions, gestures, and morphing.

```
model/
├── head.py         # Head, CharacterHead (16 presets), MorphingHead (SDF interpolation)
├── expressions.py  # 11 3D facial expression presets & smooth transitions
├── visemes.py      # Phoneme-to-viseme mapping & VisemeController interpolation
├── animation.py    # Easing functions, organic idle noise, blinking, breathing
└── gestures.py     # Nod, head-shake, tilt, and look-at gestures
```

### Audio Package (`audio/`)

Pluggable TTS synthesis, universal waveform lip sync, and cross-platform playback.

```
audio/
├── tts.py          # create_tts_engine(): edge, openai, elevenlabs, espeak, piper
├── lipsync.py      # AudioLipSyncSampler (RMS + FFT centroid + ZCR) & LipSyncGenerator
└── player.py       # AudioPlayer (sounddevice + ffplay/paplay/pw-play/afplay fallback)
```

### Terminal, Chat, Config, Tutor & Server

```
terminal/           # Display (blessed), ColorScheme/Rainbow/Gradient, EffectsCompositor, Input
chat/               # ChatBot, ChatSession, LLM backends (Ollama/OpenAI), Memory, VoiceChatController
config/             # AppConfig schema, YAML/JSON ConfigLoader, path-safe PresetManager
tutor.py            # MarkdownParser & TextTutor narration engine
server.py           # aiohttp HTTP/WebSocket daemon (--serve) bridging API & webgl/
```

### WebGL2 Browser Viewer (`webgl/`)

Standalone browser GPU raymarching viewer served at `/` by `liquid-ascii --serve`. Character geometry in `webgl/js/characters.js` mirrors `src/liquid_ascii/model/head.py` and is verified by `tests/test_characters.py`.

## Data Flow

### Vectorized Rendering Pipeline

```
1. Scene State (CharacterHead / MorphingHead + HeadState)
       │
       ▼
2. Batch Ray Generation (Camera: W × H rays with terminal aspect ratio)
       │
       ▼
3. Analytical Bounding-Sphere Culling (skip background rays)
       │
       ▼
4. Masked Sphere Tracing (evaluate vectorized SDF on active rays only)
       │
       ▼
5. 4-Tap Tetrahedral Normals + 3-Tap SDF Ambient Occlusion
       │
       ▼
6. Blinn-Phong Lighting / Cel-Shading Posterization → ASCII + Feature Colors
       │
       ▼
7. Optional EffectsCompositor (particles, trails, glitch, scanlines, matrix, DoF)
       │
       ▼
8. Terminal Frame Buffer Output (Display)
```

### Universal Speech & Lip-Sync Pipeline

```
Text / Audio Input
       │
       ├──▶ Pluggable TTS Engine (edge / openai / elevenlabs / espeak / piper)
       │         └─▶ Audio file (+ optional word timings)
       │
       ▼
AudioLipSyncSampler (25 ms windows: RMS loudness + FFT centroid + ZCR)
       │
       ├──▶ Terminal playback (AudioPlayer thread + animation loop)
       └──▶ WebSocket broadcast (`AvatarServer` → `webgl/` browser viewer)
```

## Security & Trust Boundaries (`--serve` & Config)

- **`POST /api/speak`**: Caller-supplied `backend`, `url`, `model`, and `api_key` overrides are rejected with HTTP `403` by default (`allow_backend_override=False`) to prevent SSRF and arbitrary local model reads. Operators can explicitly opt in with `--allow-tts-override`.
- **`POST /api/speak-audio`**: JSON `format` values are restricted to `ALLOWED_AUDIO_FORMATS` (`wav`, `mp3`, `ogg`, `flac`), returning HTTP `400` otherwise.
- **`--play-locally`**: Server-owned temporary playback files are tracked and cleaned up deterministically on next playback and `app.on_cleanup`.
- **`PresetManager`**: Preset names are validated against path separators/traversal and resolved strictly inside `presets_dir`.

## Extension Points

1. **New Characters**: Add geometry + sculpting in `src/liquid_ascii/model/head.py` and mirror geometry in `webgl/js/characters.js` (checked by `tests/test_characters.py`).
2. **New TTS Backends**: Subclass `BaseTTSEngine` in `src/liquid_ascii/audio/tts.py` and register in `create_tts_engine()`.
3. **New Color Schemes / Lighting / Effects**: Extend `PRESET_SCHEMES` (`terminal/colors.py`), `LIGHTING_PRESETS` (`renderer/shading.py`), or `EffectsCompositor` (`terminal/effects.py`).
