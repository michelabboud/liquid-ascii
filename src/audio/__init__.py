"""Audio package - pluggable TTS backends, waveform lip sync, and playback."""

from .lipsync import AudioLipSyncSampler, LipSyncGenerator, estimate_speech_duration
from .player import AudioPlayer, load_audio_pcm
from .tts import (
    EdgeTTSEngine,
    ElevenLabsTTSEngine,
    EspeakTTSEngine,
    OpenAICompatibleTTSEngine,
    PiperTTSEngine,
    TTSEngine,
    TTSResult,
    create_tts_engine,
)

__all__ = [
    "TTSEngine",
    "TTSResult",
    "EdgeTTSEngine",
    "OpenAICompatibleTTSEngine",
    "ElevenLabsTTSEngine",
    "EspeakTTSEngine",
    "PiperTTSEngine",
    "create_tts_engine",
    "AudioPlayer",
    "load_audio_pcm",
    "AudioLipSyncSampler",
    "LipSyncGenerator",
    "estimate_speech_duration",
]
