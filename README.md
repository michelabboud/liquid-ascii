<div align="center">

![Liquid ASCII Hero Banner](docs/images/hero-banner.png)

# Liquid ASCII

**3D SDF Raymarching • Liquid Character Morphing • Pluggable TTS & Waveform Lip-Sync**

[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-2ea44f)](LICENSE)
[![WebGL2](https://img.shields.io/badge/WebGL2-ASCII%20%2B%203D-00d17a?logo=webgl&logoColor=white)](webgl/README.md)
[![Tests](https://img.shields.io/badge/tests-445%20passing-2ea44f)](tests/)

*A real-time 3D talking-head ASCII art engine powered by vectorized Signed Distance Function (SDF) raymarching, smooth liquid-metal boolean morphing, pluggable text-to-speech, frame-accurate audio lip-sync, and a 60 FPS WebGL2 browser viewer.*

</div>

---

## Live Liquid Morphing

Real-time SDF interpolation (`(1 - α)·sdf_A(p) + α·sdf_B(p)`) melts any 3D character smoothly into the next right inside your terminal:

<div align="center">
  <img src="docs/images/liquid-morph.gif" alt="Liquid ASCII real-time character morphing animation" width="660" />
</div>

---

## 16 Sculpted 3D Characters

Every character has its own procedural 3D SDF silhouette (rounded-box craniums, pointed ears, floppy ears, horns, visors, antennas, fins, hollowed skull sockets, fangs, and puckered torus lips) rendered with vectorized NumPy raymarching, tetrahedral normals, and 3-tap SDF ambient occlusion:

<div align="center">
  <img src="docs/images/character-gallery.png" alt="Liquid ASCII 3D SDF Character Gallery" width="100%" />
</div>

| Character | 3D Silhouette & Features | Default Neural Voice |
|---|---|---|
| `default` | Sculpted organic head, nose bridge, brows, recessed pupil dimples | `en-US-AriaNeural` |
| `robot` | Rounded-box cranium, recessed visor, twin optic lenses, ear bolts, bobbing antenna | `en-US-GuyNeural` |
| `cat` | Pointed triangular ears with inner hollows & ear twitch, 6 wiggling whiskers, slit pupils | `en-US-SaraNeural` |
| `dog` | Protruding canine muzzle, dark glossy nose tip, bouncing floppy side ears | `en-US-ChristopherNeural` |
| `alien` | Wide teardrop cranium tapering to pointed chin, huge tilted almond eyes, nostrils | `en-US-TonyNeural` |
| `skull` | Cranium + bony jawbone, hollowed cheekbones, deep empty sockets, carved nasal cavity, teeth | `en-US-EricNeural` |
| `monster` | Wide fierce brow, curved two-segment horns, roaring maw with fangs | `en-US-SteffanNeural` |
| `cyclops` | Giant single centered eye, deep iris/pupil dimple, bold arched monobrow | `en-US-RogerNeural` |
| `fish` | Swimming dorsal crest & pectoral fins, bulging side eyes, 3D torus lips | `en-US-MichelleNeural` |
| `baby` | Plump sphere head, chubby cheeks, huge eyes, button nose, bouncy top hair curl | `en-US-AnaNeural` |
| `elder` | Weathered narrow face, bushy brows, prominent nose, mustache & sculpted beard | `en-GB-LibbyNeural` |
| `square` | Crisp chamfered cube head, boxy ears, angular sockets & blocky nose | `en-US-AndrewNeural` |
| `cute` | Kawaii chibi proportions, wide soft cheeks, oversized eyes | `en-US-JennyNeural` |
| `round` / `tall` / `wide` | Expressive human facial proportion variants | `Natasha` / `Ryan` / `Davis` |

---

## Live 3D Facial Expressions

Expressions deform the 3D geometry directly—curving mouth corners for smiles/frowns, raising or furrowing brow capsules, squinting, and winking asymmetrically:

<div align="center">
  <img src="docs/images/expressions-showcase.png" alt="Liquid ASCII 3D Facial Expressions" width="100%" />
</div>

Available expressions: `neutral`, `happy`, `sad`, `angry`, `surprised`, `confused`, `tired`, `wink`, `thinking`, `excited`, `skeptical`.

---

## WebGL2 Browser Viewer & Live TTS Server

Launch the built-in HTTP + WebSocket server to run the 60+ FPS WebGL2 renderer right in your browser—with live **ASCII Art Mode**, **Smooth 3D Mode**, **Type-to-Speak**, **Audio File Upload**, and **Live Microphone Lip-Sync**:

<div align="center">
  <img src="docs/images/webgl-viewer.png" alt="Liquid ASCII WebGL2 Browser Viewer" width="100%" />
</div>

```bash
# Start the HTTP + WebSocket server and open http://127.0.0.1:8765/
liquid-ascii --serve --character robot --tts-backend espeak

# Drive the live browser avatar from any script, terminal, or AI agent:
curl -X POST http://127.0.0.1:8765/api/speak \
  -H 'Content-Type: application/json' \
  -d '{"text": "Systems online! Hello from the API!", "character": "cat", "expression": "happy"}'
```

---

## Quick Start

### Requirements
- **Python 3.12+**
- Truecolor ANSI terminal (Linux, macOS, Windows Terminal)
- Optional: `ffmpeg` (for MP3 decoding/playback fallback) and `espeak-ng` (for instant offline TTS)

### Install (Recommended — `uv`)

```bash
git clone https://github.com/michelabboud/liquid-ascii.git
cd liquid-ascii
./dev.sh setup        # Creates .venv and installs latest dependencies
```

Or install manually with `pip`:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

### Docker

```bash
docker build -t liquid-ascii .
docker run -it --rm liquid-ascii --static --character cat --scheme sunset
```

---

## Usage & Modes

### 1. Animated Terminal Modes

```bash
# Lively 3D idle animation (3D sway, eye glances, blinks, ear twitch / fin swim / antenna bob)
liquid-ascii --character cat --scheme sunset
liquid-ascii --character fish --scheme ocean

# True liquid SDF morphing across characters
liquid-ascii --morph
liquid-ascii --animate morph --character cat --scheme neon

# Auto-cycle through all 3D facial expressions
liquid-ascii --animate expressions --character default

# Offline animated talking demo (no audio/internet needed)
liquid-ascii --animate talk --character monster --scheme neon

# Interactive keyboard controls (Arrows = turn/nod, 1-9 = expressions, C/R = colors, H = help)
liquid-ascii --character skull --scheme ghost --interactive

# Static render, cel-shading, or wireframe outline
liquid-ascii --static --character robot --scheme robot
liquid-ascii --static --character alien --scheme alien --cel-shading --cel-bands 4
liquid-ascii --static --character monster --wireframe
```

### 2. Pluggable TTS & Universal Waveform Lip-Sync

`liquid-ascii` analyzes the actual PCM waveform (RMS loudness + FFT spectral centroid + zero-crossing rate) to drive smooth, frame-accurate mouth openness, width, and lip pucker for **any** TTS backend or audio file—and automatically falls back to `ffplay`/`paplay`/`pw-play`/`afplay` if PortAudio isn't installed.

```bash
# Free neural voices via Microsoft Edge TTS (default)
liquid-ascii --character robot --scheme robot --speak "Hello! I am your liquid ASCII avatar."

# 100% local offline TTS via espeak-ng
liquid-ascii --character cat --tts-backend espeak --speak "Meow! Zero cloud dependencies!"

# Local OpenAI-compatible TTS server (Kokoro-FastAPI, OpenedAI-Speech, Chatterbox) or OpenAI TTS
liquid-ascii --character default --tts-backend openai \
  --tts-url http://localhost:8880/v1 --tts-model kokoro --voice af_heart \
  --speak "Speaking through a local Kokoro neural voice!"

# ElevenLabs neural voices (uses ELEVENLABS_API_KEY)
liquid-ascii --character elder --tts-backend elevenlabs --speak "Welcome, traveler."

# Local Piper ONNX neural voice
liquid-ascii --character dog --tts-backend piper --tts-model /path/to/en_US-lessac-medium.onnx \
  --speak "Woof! Running locally on Piper!"

# Lip-sync any existing WAV / MP3 / OGG audio file
liquid-ascii --character skull --speak-audio /path/to/voice.wav

# Pipe text or JSON lines from any script or LLM agent
printf '{"text":"Hey there!","expression":"happy"}\n{"text":"Whoa!","expression":"surprised"}\n' \
  | liquid-ascii --stdin --character default --tts-backend espeak
```

### 3. Live HTTP & WebSocket API (`--serve`)

| Endpoint | Method | Description |
|---|---|---|
| `/` | `GET` | Serves the live WebGL2 ASCII/3D viewer (`webgl/index.html`) |
| `/api/health` | `GET` | Server status, active character/expression, connected client count |
| `/api/speak` | `POST` | JSON `{"text", "character?", "expression?", "voice?"}` — synthesizes speech, computes lip-sync envelope, broadcasts to WebGL clients (per-request `backend`/`url`/`model`/`api_key` overrides require `--allow-tts-override`) |
| `/api/speak-audio` | `POST` | Raw `audio/wav` or `audio/mpeg` bytes (or JSON `audio_base64`) — computes waveform lip-sync and broadcasts |
| `/api/state` | `POST` | JSON `{"character?", "expression?", "smile?", "eyebrow_raise?"}` — live-updates avatar state |
| `/ws` | `GET` | WebSocket channel pushing live audio, lip-sync, and state updates to browser clients |

### 4. LLM Chat & Markdown Tutor Modes

```bash
# Interactive LLM chat with character personality & live sentiment expressions (Ollama or OpenAI)
liquid-ascii --chat --character robot
liquid-ascii --chat --chat-voice --character alien --llm-backend openai

# Read and narrate any Markdown or text file aloud with lip-sync
liquid-ascii --tutor README.md --character elder --tts-backend edge
```

---

## Visual Effects & Styling

```bash
# Color schemes: default, pale, dark, robot, alien, ghost, sunset, ocean, neon, monochrome
# Rainbow modes: horizontal, vertical, radial, diagonal, wave, time
# Lighting presets: default, dramatic, soft, metallic, flat, noir, cartoon, subsurface
# Effect presets: cyberpunk, matrix, retro, glitchy, minimal, showcase

liquid-ascii --character robot --rainbow wave --lighting metallic
liquid-ascii --character alien --effect-preset matrix
liquid-ascii --character skull --lighting noir --cel-shading
```

---

## How It Works

```
liquid-ascii/
├── src/liquid_ascii/
│   ├── cli.py             # CLI parser, config merging, mode dispatch
│   ├── main.py            # Compatibility facade (`liquid-ascii` / `python -m liquid_ascii`)
│   ├── modes/             # Execution modes (common, demo, speak/stdin/tutor, chat)
│   ├── renderer/          # Vectorized NumPy SDF primitives, camera, Blinn-Phong shader,
│   │   ├── sdf.py         #   bounding-sphere raymarcher, 3-tap AO, OpenCL kernel
│   │   ├── raymarcher.py
│   │   ├── camera.py
│   │   ├── shading.py
│   │   ├── quality.py
│   │   └── opencl/
│   ├── model/             # 16 sculpted SDF characters, MorphingHead, live 3D expressions,
│   │   ├── head.py        #   visemes, gestures, organic idle & secondary motion
│   │   ├── expressions.py
│   │   ├── visemes.py
│   │   ├── animation.py
│   │   └── gestures.py
│   ├── audio/             # Pluggable TTS (Edge/OpenAI/ElevenLabs/espeak/Piper),
│   │   ├── tts.py         #   RMS+FFT waveform lip-sync, PortAudio + CLI audio player
│   │   ├── lipsync.py
│   │   └── player.py
│   ├── terminal/          # Truecolor display, color schemes, interactive input, FX compositor
│   ├── chat/              # Ollama/OpenAI streaming chat + character personalities + memory
│   ├── config/            # YAML/JSON config loader & path-safe PresetManager
│   ├── server.py          # aiohttp HTTP/WebSocket TTS & WebGL lip-sync server (--serve)
│   └── tutor.py           # Markdown-to-speech tutor
├── webgl/                 # Standalone WebGL2 GPU raymarching app (ASCII + 3D + Web Audio)
├── docs/                  # Guides, ADRs, plans, and architecture notes
├── examples/              # Python API examples
└── tests/                 # 445 automated unit & integration tests (77% coverage)
```

1. **Vectorized SDF Raymarching**: Every frame casts rays for the terminal grid in a single NumPy batch, analytically culls background rays via a bounding sphere, evaluates smooth boolean SDFs (`sdf_smooth_union_vec`, `sdf_smooth_subtraction_vec`, `sdf_round_cone_vec`, `sdf_rounded_box_vec`, `sdf_torus_vec`), computes 4-tap tetrahedral normals, and applies 3-tap SDF ambient occlusion for crisp facial depth.
2. **Surface-Anchored Sculpting**: Eyes, brows, noses, and mouths anchor dynamically to each character's surface geometry and transform in lockstep with head rotation, breathing, and expressions.
3. **Universal Lip-Sync**: `AudioLipSyncSampler` extracts RMS loudness, FFT spectral centroid, and zero-crossing rate every 25 ms with asymmetric attack/release smoothing—producing fluid mouth motion for any speech audio.

---

## Development & Testing

```bash
# Run full test suite (445 tests, 77% coverage)
pytest

# Lint, format check, and type check
ruff check .
ruff format --check .
mypy src/liquid_ascii/

# Explore CLI options
liquid-ascii --help
liquid-ascii --list-character-voices
liquid-ascii --list-expressions
liquid-ascii --list-lighting
liquid-ascii --list-schemes
```

More docs: [QUICKSTART.md](QUICKSTART.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [INSTALL.md](INSTALL.md) · [docs/guides/ANIMATION_GUIDE.md](docs/guides/ANIMATION_GUIDE.md) · [docs/guides/BUILD.md](docs/guides/BUILD.md) · [webgl/README.md](webgl/README.md) · [CHANGELOG.md](CHANGELOG.md)

---

## Credits & License

Created by **Michel Abboud** — MIT License ([LICENSE](LICENSE)).

Inspired by Andy Sloane's [Donut Math](https://www.a1k0n.net/2011/07/20/donut-math.html), [Inigo Quilez's SDF Library](https://iquilezles.org/articles/distfunctions/), and [Jamie Wong's Ray Marching Guide](https://jamie-wong.com/2016/07/15/ray-marching-signed-distance-functions/).
