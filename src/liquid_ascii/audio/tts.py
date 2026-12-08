"""
Text-to-Speech engine wrapper.

Provides unified interface for TTS with support for multiple backends.
Primary support for edge-tts (Microsoft Edge online TTS).
"""

import asyncio
import contextlib
import os
import tempfile
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, Coroutine
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass
class TTSResult:
    """Result from TTS synthesis."""

    audio_path: Path
    duration: float  # Estimated duration in seconds
    text: str
    voice: str


@dataclass
class Voice:
    """Voice configuration."""

    name: str
    short_name: str
    gender: str
    locale: str


class TTSEngine(ABC):
    """Abstract base class for TTS engines."""

    @abstractmethod
    async def synthesize(self, text: str, output_path: Path | None = None) -> TTSResult:
        """Synthesize speech from text."""
        pass

    async def synthesize_with_timestamps(
        self, text: str, output_path: Path | None = None
    ) -> tuple[TTSResult, list[dict]]:
        """
        Synthesize speech and optionally return word timings.

        Backends without native timestamps return an empty timing list,
        and callers automatically use AudioLipSyncSampler on the audio waveform.
        """
        result = await self.synthesize(text, output_path)
        return result, []

    @abstractmethod
    async def list_voices(self) -> list[Voice]:
        """List available voices."""
        pass

    @abstractmethod
    def set_voice(self, voice_name: str):
        """Set the voice to use."""
        pass

    def cleanup(self):  # noqa: B027
        """Clean up temporary files created by this engine."""
        return None


class EdgeTTSEngine(TTSEngine):
    """
    Text-to-speech using Microsoft Edge TTS.

    Uses the edge-tts library for high-quality free TTS.
    Requires internet connection.
    """

    # Popular voices for different use cases
    RECOMMENDED_VOICES = {
        "en-US-male": "en-US-GuyNeural",
        "en-US-female": "en-US-AriaNeural",
        "en-US-news": "en-US-JennyNeural",
        "en-GB-male": "en-GB-RyanNeural",
        "en-GB-female": "en-GB-SoniaNeural",
        "en-AU-female": "en-AU-NatashaNeural",
        "es-ES-female": "es-ES-ElviraNeural",
        "fr-FR-female": "fr-FR-DeniseNeural",
        "de-DE-female": "de-DE-KatjaNeural",
        "ja-JP-female": "ja-JP-NanamiNeural",
        "zh-CN-female": "zh-CN-XiaoxiaoNeural",
    }

    def __init__(
        self,
        voice: str = "en-US-AriaNeural",
        rate: str = "+0%",
        pitch: str = "+0Hz",
        volume: str = "+0%",
    ):
        """
        Initialize Edge TTS engine.

        Args:
            voice: Voice name (e.g., "en-US-AriaNeural")
            rate: Speech rate adjustment (e.g., "+10%", "-20%")
            pitch: Pitch adjustment (e.g., "+5Hz", "-10Hz")
            volume: Volume adjustment (e.g., "+10%")
        """
        self.voice = voice
        self.rate = rate
        self.pitch = pitch
        self.volume = volume
        self._temp_dir = tempfile.mkdtemp(prefix="liquid_ascii_tts_")

    async def synthesize(self, text: str, output_path: Path | None = None) -> TTSResult:
        """Synthesize speech from text using Edge TTS."""
        import edge_tts

        if output_path is None:
            output_path = Path(self._temp_dir) / f"speech_{hash(text) & 0xFFFFFFFF}.mp3"

        communicate = edge_tts.Communicate(
            text,
            self.voice,
            rate=self.rate,
            pitch=self.pitch,
            volume=self.volume,
        )

        await communicate.save(str(output_path))

        # Estimate duration (rough: ~150 words per minute)
        word_count = len(text.split())
        duration = max(1.0, word_count / 2.5)  # ~150 WPM

        return TTSResult(
            audio_path=output_path,
            duration=duration,
            text=text,
            voice=self.voice,
        )

    async def synthesize_with_timestamps(
        self, text: str, output_path: Path | None = None
    ) -> tuple[TTSResult, list[dict]]:
        """
        Synthesize speech and get word timestamps.

        Returns:
            Tuple of (TTSResult, list of word timing dicts)
        """
        import edge_tts

        if output_path is None:
            output_path = Path(self._temp_dir) / f"speech_{hash(text) & 0xFFFFFFFF}.mp3"

        communicate = edge_tts.Communicate(
            text,
            self.voice,
            rate=self.rate,
            pitch=self.pitch,
            volume=self.volume,
        )

        word_timings: list[dict[str, Any]] = []

        with open(output_path, "wb") as f:
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    f.write(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    word_timings.append(
                        {
                            "text": chunk["text"],
                            "offset": chunk["offset"] / 10_000_000,  # Convert to seconds
                            "duration": chunk["duration"] / 10_000_000,
                        }
                    )

        # Calculate total duration from word timings
        if word_timings:
            last_word = word_timings[-1]
            duration = last_word["offset"] + last_word["duration"]
        else:
            duration = max(1.0, len(text.split()) / 2.5)

        result = TTSResult(
            audio_path=output_path,
            duration=duration,
            text=text,
            voice=self.voice,
        )

        return result, word_timings

    async def stream_audio(self, text: str) -> AsyncGenerator[bytes, None]:
        """
        Stream audio chunks as they're generated.

        Yields:
            Audio data chunks
        """
        import edge_tts

        communicate = edge_tts.Communicate(
            text,
            self.voice,
            rate=self.rate,
            pitch=self.pitch,
            volume=self.volume,
        )

        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                yield chunk["data"]

    async def list_voices(self) -> list[Voice]:
        """List all available Edge TTS voices."""
        import edge_tts

        voices_list = await edge_tts.list_voices()
        voices = []

        for v in voices_list:
            voices.append(
                Voice(
                    name=v["FriendlyName"],
                    short_name=v["ShortName"],
                    gender=v["Gender"],
                    locale=v["Locale"],
                )
            )

        return voices

    def set_voice(self, voice_name: str):
        """Set the voice to use."""
        self.voice = voice_name

    def set_rate(self, rate: str):
        """Set speech rate (e.g., '+10%', '-20%')."""
        self.rate = rate

    def set_pitch(self, pitch: str):
        """Set pitch (e.g., '+5Hz', '-10Hz')."""
        self.pitch = pitch

    def cleanup(self):
        """Clean up temporary files."""
        import shutil

        if os.path.exists(self._temp_dir):
            shutil.rmtree(self._temp_dir)

    def __del__(self):
        """Destructor to clean up temp files."""
        with contextlib.suppress(Exception):
            self.cleanup()


def run_async[T](coro: Coroutine[Any, Any, T]) -> T:
    """Helper to run async code synchronously."""
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    return loop.run_until_complete(coro)


class SyncEdgeTTSEngine:
    """
    Synchronous wrapper for EdgeTTSEngine.

    Convenience class for non-async code.
    """

    def __init__(self, **kwargs: Any) -> None:
        """Initialize with same args as EdgeTTSEngine."""
        self._engine = EdgeTTSEngine(**kwargs)

    def synthesize(self, text: str, output_path: Path | None = None) -> TTSResult:
        """Synthesize speech synchronously."""
        return run_async(self._engine.synthesize(text, output_path))

    def synthesize_with_timestamps(
        self, text: str, output_path: Path | None = None
    ) -> tuple[TTSResult, list[dict]]:
        """Synthesize speech with timestamps synchronously."""
        return run_async(self._engine.synthesize_with_timestamps(text, output_path))

    def list_voices(self) -> list[Voice]:
        """List voices synchronously."""
        return run_async(self._engine.list_voices())

    def set_voice(self, voice_name: str):
        """Set voice."""
        self._engine.set_voice(voice_name)

    def cleanup(self):
        """Clean up temp files."""
        self._engine.cleanup()


class OpenAICompatibleTTSEngine(TTSEngine):
    """
    OpenAI `/v1/audio/speech` TTS backend.

    Works out-of-the-box with:
    - OpenAI TTS (`https://api.openai.com/v1/audio/speech`, model `gpt-4o-mini-tts` / `tts-1`)
    - Kokoro-FastAPI (`http://localhost:8880/v1/audio/speech`, model `kokoro`)
    - OpenedAI-Speech, Speaches, Chatterbox, or any OpenAI-compatible TTS server
    """

    DEFAULT_VOICES = [
        "alloy",
        "ash",
        "ballad",
        "coral",
        "echo",
        "fable",
        "nova",
        "onyx",
        "sage",
        "shimmer",
    ]

    def __init__(
        self,
        voice: str = "alloy",
        model: str = "tts-1",
        base_url: str | None = None,
        api_key: str | None = None,
        response_format: str = "wav",
    ):
        self.voice = voice or "alloy"
        self.model = model or "tts-1"
        raw_url = (base_url or os.environ.get("TTS_API_URL") or "https://api.openai.com/v1").rstrip(
            "/"
        )
        self.endpoint = raw_url if raw_url.endswith("/audio/speech") else f"{raw_url}/audio/speech"
        self.api_key = (
            api_key or os.environ.get("OPENAI_API_KEY") or os.environ.get("TTS_API_KEY") or ""
        )
        self.response_format = response_format
        self._temp_dir = tempfile.mkdtemp(prefix="liquid_ascii_oai_tts_")

    async def synthesize(self, text: str, output_path: Path | None = None) -> TTSResult:
        import aiohttp

        ext = self.response_format.lstrip(".")
        if output_path is None:
            output_path = Path(self._temp_dir) / f"speech_{hash(text) & 0xFFFFFFFF}.{ext}"
        output_path = Path(output_path)

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload = {
            "model": self.model,
            "input": text,
            "voice": self.voice,
            "response_format": ext,
        }

        async with (
            aiohttp.ClientSession() as session,
            session.post(self.endpoint, json=payload, headers=headers) as resp,
        ):
            if resp.status >= 400:
                err_text = await resp.text()
                raise RuntimeError(f"TTS HTTP {resp.status} from {self.endpoint}: {err_text}")
            audio_bytes = await resp.read()

        output_path.write_bytes(audio_bytes)

        duration = max(0.5, len(text.split()) / 2.5)
        try:
            from .player import load_audio_pcm

            samples, sr = load_audio_pcm(output_path)
            duration = len(samples) / max(sr, 1)
        except Exception:
            pass

        return TTSResult(audio_path=output_path, duration=duration, text=text, voice=self.voice)

    async def list_voices(self) -> list[Voice]:
        return [
            Voice(name=v.title(), short_name=v, gender="Neutral", locale="en-US")
            for v in self.DEFAULT_VOICES
        ]

    def set_voice(self, voice_name: str):
        self.voice = voice_name

    def cleanup(self):
        import shutil

        if os.path.exists(self._temp_dir):
            shutil.rmtree(self._temp_dir, ignore_errors=True)

    def __del__(self):
        with contextlib.suppress(Exception):
            self.cleanup()


class ElevenLabsTTSEngine(TTSEngine):
    """
    ElevenLabs Text-to-Speech backend (`/v1/text-to-speech/{voice_id}`).
    """

    DEFAULT_VOICE_ID = "21m00Tcm4TlvDq8ikWAM"  # Rachel

    def __init__(
        self,
        voice: str | None = None,
        model: str = "eleven_multilingual_v2",
        api_key: str | None = None,
    ):
        self.voice = voice or os.environ.get("ELEVENLABS_VOICE_ID") or self.DEFAULT_VOICE_ID
        self.model = model or "eleven_multilingual_v2"
        self.api_key = api_key or os.environ.get("ELEVENLABS_API_KEY") or ""
        self._temp_dir = tempfile.mkdtemp(prefix="liquid_ascii_11labs_")

    async def synthesize(self, text: str, output_path: Path | None = None) -> TTSResult:
        import aiohttp

        if not self.api_key:
            raise RuntimeError(
                "ElevenLabs API key missing. Set ELEVENLABS_API_KEY or pass --tts-api-key."
            )

        if output_path is None:
            output_path = Path(self._temp_dir) / f"speech_{hash(text) & 0xFFFFFFFF}.mp3"
        output_path = Path(output_path)

        url = f"https://api.elevenlabs.io/v1/text-to-speech/{self.voice}"
        headers = {
            "xi-api-key": self.api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        }
        payload = {"text": text, "model_id": self.model}

        async with (
            aiohttp.ClientSession() as session,
            session.post(url, json=payload, headers=headers) as resp,
        ):
            if resp.status >= 400:
                err_text = await resp.text()
                raise RuntimeError(f"ElevenLabs HTTP {resp.status}: {err_text}")
            audio_bytes = await resp.read()

        output_path.write_bytes(audio_bytes)

        duration = max(0.5, len(text.split()) / 2.5)
        try:
            from .player import load_audio_pcm

            samples, sr = load_audio_pcm(output_path)
            duration = len(samples) / max(sr, 1)
        except Exception:
            pass

        return TTSResult(audio_path=output_path, duration=duration, text=text, voice=self.voice)

    async def list_voices(self) -> list[Voice]:
        if not self.api_key:
            return [
                Voice(
                    name="Rachel", short_name=self.DEFAULT_VOICE_ID, gender="Female", locale="en-US"
                )
            ]
        import aiohttp

        async with (
            aiohttp.ClientSession() as session,
            session.get(
                "https://api.elevenlabs.io/v1/voices", headers={"xi-api-key": self.api_key}
            ) as resp,
        ):
            if resp.status >= 400:
                return []
            data = await resp.json()
        return [
            Voice(
                name=v.get("name", v["voice_id"]),
                short_name=v["voice_id"],
                gender=v.get("labels", {}).get("gender", "Unknown"),
                locale=v.get("labels", {}).get("accent", "en"),
            )
            for v in data.get("voices", [])
        ]

    def set_voice(self, voice_name: str):
        self.voice = voice_name

    def cleanup(self):
        import shutil

        if os.path.exists(self._temp_dir):
            shutil.rmtree(self._temp_dir, ignore_errors=True)

    def __del__(self):
        with contextlib.suppress(Exception):
            self.cleanup()


class EspeakTTSEngine(TTSEngine):
    """
    100% local offline TTS backend using `espeak-ng` or `espeak`.

    Zero internet or API keys required; generates clean WAV files paired with
    AudioLipSyncSampler for instant frame-accurate lip sync.
    """

    def __init__(self, voice: str = "en", speed: int = 160, pitch: int = 50):
        import shutil

        binary = shutil.which("espeak-ng") or shutil.which("espeak")
        if not binary:
            raise RuntimeError("Neither 'espeak-ng' nor 'espeak' found in PATH.")
        self._bin: str = binary
        self.voice = voice or "en"
        self.speed = speed
        self.pitch = pitch
        self._temp_dir = tempfile.mkdtemp(prefix="liquid_ascii_espeak_")

    async def synthesize(self, text: str, output_path: Path | None = None) -> TTSResult:
        if output_path is None:
            output_path = Path(self._temp_dir) / f"speech_{hash(text) & 0xFFFFFFFF}.wav"
        output_path = Path(output_path)

        proc = await asyncio.create_subprocess_exec(
            self._bin,
            "-v",
            self.voice,
            "-s",
            str(self.speed),
            "-p",
            str(self.pitch),
            "-w",
            str(output_path),
            text,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"espeak synthesis failed: {stderr.decode(errors='ignore')}")

        from .player import load_audio_pcm

        samples, sr = load_audio_pcm(output_path)
        duration = len(samples) / max(sr, 1)
        return TTSResult(audio_path=output_path, duration=duration, text=text, voice=self.voice)

    async def list_voices(self) -> list[Voice]:
        return [
            Voice(name="English (Default)", short_name="en", gender="Neutral", locale="en"),
            Voice(name="English US", short_name="en-us", gender="Neutral", locale="en-US"),
            Voice(name="English UK", short_name="en-gb", gender="Neutral", locale="en-GB"),
        ]

    def set_voice(self, voice_name: str):
        self.voice = voice_name

    def cleanup(self):
        import shutil

        if os.path.exists(self._temp_dir):
            shutil.rmtree(self._temp_dir, ignore_errors=True)

    def __del__(self):
        with contextlib.suppress(Exception):
            self.cleanup()


class PiperTTSEngine(TTSEngine):
    """
    Local high-quality neural offline TTS backend using `piper` CLI.

    Pass a Piper ONNX voice model via `model="/path/to/en_US-lessac-medium.onnx"`
    (or set `PIPER_MODEL` environment variable).
    """

    def __init__(self, model: str | None = None):
        import shutil

        binary = shutil.which("piper")
        if not binary:
            raise RuntimeError("'piper' binary not found in PATH.")
        self._bin: str = binary
        self.model = model or os.environ.get("PIPER_MODEL") or ""
        if not self.model:
            raise RuntimeError(
                "Piper model path required (--tts-model /path/to/voice.onnx or PIPER_MODEL)."
            )
        self._temp_dir = tempfile.mkdtemp(prefix="liquid_ascii_piper_")

    async def synthesize(self, text: str, output_path: Path | None = None) -> TTSResult:
        if output_path is None:
            output_path = Path(self._temp_dir) / f"speech_{hash(text) & 0xFFFFFFFF}.wav"
        output_path = Path(output_path)

        proc = await asyncio.create_subprocess_exec(
            self._bin,
            "--model",
            self.model,
            "--output_file",
            str(output_path),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate(input=text.encode("utf-8"))
        if proc.returncode != 0:
            raise RuntimeError(f"piper synthesis failed: {stderr.decode(errors='ignore')}")

        from .player import load_audio_pcm

        samples, sr = load_audio_pcm(output_path)
        duration = len(samples) / max(sr, 1)
        return TTSResult(
            audio_path=output_path, duration=duration, text=text, voice=Path(self.model).stem
        )

    async def list_voices(self) -> list[Voice]:
        return [
            Voice(
                name=Path(self.model).stem, short_name=self.model, gender="Neural", locale="local"
            )
        ]

    def set_voice(self, voice_name: str):
        self.model = voice_name

    def cleanup(self):
        import shutil

        if os.path.exists(self._temp_dir):
            shutil.rmtree(self._temp_dir, ignore_errors=True)

    def __del__(self):
        with contextlib.suppress(Exception):
            self.cleanup()


def create_tts_engine(
    backend: str = "edge",
    voice: str | None = None,
    url: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
) -> TTSEngine:
    """
    Factory for creating any supported TTS engine.

    Supported backends:
        - "edge": Microsoft Edge neural TTS (free, online, word timestamps)
        - "openai": OpenAI `/v1/audio/speech` OR local Kokoro/OpenedAI/Chatterbox via `url`
        - "elevenlabs": ElevenLabs neural voices
        - "espeak": Local offline `espeak-ng` / `espeak`
        - "piper": Local offline neural `piper` ONNX voice
    """
    name = (backend or "edge").lower().strip()
    if name == "edge":
        return EdgeTTSEngine(voice=voice or "en-US-AriaNeural")
    if name == "openai":
        return OpenAICompatibleTTSEngine(
            voice=voice or "alloy",
            model=model or "tts-1",
            base_url=url,
            api_key=api_key,
        )
    if name == "elevenlabs":
        return ElevenLabsTTSEngine(
            voice=voice,
            model=model or "eleven_multilingual_v2",
            api_key=api_key,
        )
    if name == "espeak":
        # Ignore Edge-style voice IDs if auto-selected
        espeak_voice = voice if (voice and "Neural" not in voice) else "en"
        return EspeakTTSEngine(voice=espeak_voice)
    if name == "piper":
        return PiperTTSEngine(model=model or voice)
    raise ValueError(
        f"Unknown TTS backend '{backend}'. Available: edge, openai, elevenlabs, espeak, piper"
    )
