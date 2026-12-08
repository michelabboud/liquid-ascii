# Backlog

| Date | Source | Item | Status |
|---|---|---|---|
| 2026-12-08 | Repo audit | Bring OpenCL kernel (`raymarching.cl`) to full parity with the 16 sculpted 3D SDF silhouettes (currently renders generic ellipsoid head) | open |
| 2026-12-08 | Repo audit | Generate `webgl/js/characters.js` from a shared JSON definition instead of maintaining mirrored dicts with parity tests | open |
| 2026-12-08 | Repo audit | Add optional browser/WebGL visual regression harness for `webgl/` | open |
| 2026-12-08 | Task 5 hygiene | Remove tracked profiler dump `profile.stats` (205 KB binary cProfile artifact from Jan 2026) once owner approves deletion | open |
| 2026-12-08 | Task 5 hygiene | Decide whether to remove or integrate unused legacy `src/liquid_ascii/audio/tts_offline.py` (`pyttsx3` prototype superseded by `espeak`/`piper` in `audio/tts.py`) | open |
| 2026-12-08 | Task 4 coverage | Add unit tests for `audio/tts.py` HTTP backends (`OpenAICompatibleTTSEngine`, `ElevenLabsTTSEngine`, `PiperTTSEngine`) with mocked network/subprocess responses to push total coverage past 85% | open |
