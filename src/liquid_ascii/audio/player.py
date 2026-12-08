"""
Audio playback with precise timing for lip sync.

Uses sounddevice (PortAudio) when available, and seamlessly falls back to
system audio players (ffplay, paplay, pw-play, afplay) when PortAudio is not
installed, while exposing decoded PCM samples for waveform-driven lip sync.
"""

import contextlib
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np


@dataclass
class PlaybackState:
    """Current state of audio playback."""

    is_playing: bool = False
    is_paused: bool = False
    position: float = 0.0  # Current position in seconds
    duration: float = 0.0  # Total duration in seconds


def load_audio_pcm(file_path: Path | str) -> tuple[np.ndarray, int]:
    """
    Decode any common audio file (WAV, MP3, OGG, FLAC) to float32 PCM (samples, channels)
    plus sample_rate.

    Tries soundfile -> scipy (for WAV) -> ffmpeg conversion fallback.
    """
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"Audio file not found: {path}")

    data: np.ndarray | None = None
    sr: int = 44100

    # 1. Try soundfile if installed (handles WAV/FLAC/OGG/MP3)
    try:
        import soundfile as sf

        data, sr = sf.read(str(path), dtype="float32")
    except Exception:
        data = None

    # 2. Try scipy for WAV files
    if data is None and path.suffix.lower() == ".wav":
        try:
            from scipy.io import wavfile

            sr, raw = wavfile.read(str(path))
            data = _normalize_pcm(raw)
        except Exception:
            data = None

    # 3. Fallback: convert to temporary WAV via ffmpeg
    if data is None:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError(f"Could not decode {path.name}. Install 'soundfile' or 'ffmpeg'.")
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            subprocess.run(
                [ffmpeg, "-y", "-i", str(path), "-ar", "44100", "-ac", "1", str(tmp_path)],
                capture_output=True,
                check=True,
            )
            from scipy.io import wavfile

            sr, raw = wavfile.read(str(tmp_path))
            data = _normalize_pcm(raw)
        except Exception as e:
            raise RuntimeError(f"Could not decode audio file '{path}': {e}") from e
        finally:
            tmp_path.unlink(missing_ok=True)

    data = _normalize_pcm(data)
    if data.ndim == 1:
        data = data.reshape(-1, 1)
    return data, int(sr)


def _normalize_pcm(data: np.ndarray) -> np.ndarray:
    """Convert integer or float PCM array to float32 in [-1.0, 1.0]."""
    if data.dtype == np.float32:
        return data
    if np.issubdtype(data.dtype, np.integer):
        info = np.iinfo(data.dtype)
        scale = float(max(abs(info.min), info.max))
        return (data.astype(np.float32) / scale).astype(np.float32)
    return data.astype(np.float32)


def _detect_subprocess_player() -> str | None:
    """Return path/name of an available CLI audio player for PortAudio-free playback."""
    for cmd in ("ffplay", "paplay", "pw-play", "afplay", "aplay"):
        if shutil.which(cmd):
            return cmd
    return None


class AudioPlayer:
    """
    Cross-platform audio player with accurate position tracking for lip sync.

    Prefers sounddevice (PortAudio) for low-latency streaming and falls back
    automatically to ffplay/paplay/pw-play/afplay when PortAudio is unavailable.
    """

    def __init__(self, silent: bool = False):
        self._audio_data: np.ndarray | None = None
        self._sample_rate: int = 44100
        self._loaded_path: Path | None = None
        self._temp_wav_path: Path | None = None
        self._state = PlaybackState()
        self._position_lock = threading.Lock()
        self._stream: Any = None
        self._proc: subprocess.Popen | None = None
        self._play_start_mono: float | None = None
        self._frame_index = 0
        self._on_complete: Callable | None = None
        self._silent = silent

    def load_file(self, file_path: Path | str) -> float:
        """Load an audio file (WAV, MP3, OGG, etc.) and return its duration in seconds."""
        path = Path(file_path)
        self._loaded_path = path
        self._audio_data, self._sample_rate = load_audio_pcm(path)

        self._state.duration = len(self._audio_data) / self._sample_rate
        self._frame_index = 0
        self._state.position = 0.0
        return self._state.duration

    def load(self, file_path: Path | str) -> float:
        """Alias for load_file()."""
        return self.load_file(file_path)

    def get_audio_samples(self) -> tuple[np.ndarray, int]:
        """Return (mono_float32_samples, sample_rate) for waveform lip-sync analysis."""
        if self._audio_data is None:
            raise RuntimeError("No audio loaded. Call load_file() first.")
        mono = (
            self._audio_data[:, 0]
            if self._audio_data.shape[1] == 1
            else self._audio_data.mean(axis=1)
        )
        return mono, self._sample_rate

    def _audio_callback(self, outdata, frames, time_info, status):
        """Callback for sounddevice stream."""
        if self._audio_data is None:
            outdata.fill(0)
            return

        with self._position_lock:
            if self._state.is_paused:
                outdata.fill(0)
                return

            start = self._frame_index
            end = start + frames

            if start >= len(self._audio_data):
                outdata.fill(0)
                self._state.is_playing = False
                if self._on_complete:
                    threading.Thread(target=self._on_complete, daemon=True).start()
                return

            chunk = self._audio_data[start:end]
            if len(chunk) < frames:
                padding = np.zeros((frames - len(chunk), chunk.shape[1]), dtype=np.float32)
                chunk = np.vstack([chunk, padding])
                self._state.is_playing = False
                if self._on_complete:
                    threading.Thread(target=self._on_complete, daemon=True).start()

            if chunk.shape[1] != outdata.shape[1]:
                if chunk.shape[1] == 1 and outdata.shape[1] == 2:
                    chunk = np.column_stack([chunk, chunk])
                elif chunk.shape[1] == 2 and outdata.shape[1] == 1:
                    chunk = chunk.mean(axis=1, keepdims=True)

            outdata[:] = chunk
            self._frame_index = end
            self._state.position = self._frame_index / self._sample_rate

    def play(self, on_complete: Callable | None = None):
        """Start audio playback (using sounddevice, or CLI player / clock fallback)."""
        if self._audio_data is None:
            raise RuntimeError("No audio loaded. Call load_file() first.")

        self._on_complete = on_complete
        self._state.is_playing = True
        self._state.is_paused = False
        self._frame_index = 0
        self._state.position = 0.0

        if self._silent:
            self._play_start_mono = time.monotonic()
            return

        # 1. Try sounddevice (PortAudio) first
        try:
            import sounddevice as sd

            channels = self._audio_data.shape[1] if self._audio_data.ndim > 1 else 1
            self._stream = sd.OutputStream(
                samplerate=self._sample_rate,
                channels=channels,
                callback=self._audio_callback,
                dtype=np.float32,
            )
            self._stream.start()
            return
        except Exception:
            self._stream = None

        # 2. Fallback to system CLI player (ffplay / paplay / pw-play / afplay / aplay)
        player_cmd = _detect_subprocess_player()
        play_target = self._loaded_path

        # paplay / aplay need WAV if original was MP3
        if (
            player_cmd in ("paplay", "aplay")
            and play_target
            and play_target.suffix.lower() != ".wav"
        ):
            play_target = self._write_temp_wav()

        self._play_start_mono = time.monotonic()
        if player_cmd and play_target and play_target.exists():
            cmd = self._build_player_cmd(player_cmd, play_target)
            try:
                self._proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except Exception:
                self._proc = None

    def _write_temp_wav(self) -> Path:
        """Write decoded float32 audio to a temp 16-bit WAV for paplay/aplay."""
        from scipy.io import wavfile

        if self._temp_wav_path and self._temp_wav_path.exists():
            self._temp_wav_path.unlink(missing_ok=True)
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            self._temp_wav_path = Path(tmp.name)
        if self._audio_data is None:
            raise RuntimeError("No audio loaded. Call load_file() first.")
        pcm16 = np.clip(self._audio_data * 32767.0, -32768, 32767).astype(np.int16)
        wavfile.write(str(self._temp_wav_path), self._sample_rate, pcm16)
        return self._temp_wav_path

    @staticmethod
    def _build_player_cmd(player: str, file_path: Path) -> list[str]:
        if player == "ffplay":
            return ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(file_path)]
        return [player, str(file_path)]

    def pause(self):
        """Pause playback."""
        self._state.is_paused = True

    def resume(self):
        """Resume paused playback."""
        self._state.is_paused = False

    def stop(self):
        """Stop playback and reset position."""
        if self._stream is not None:
            with contextlib.suppress(Exception):
                self._stream.stop()
                self._stream.close()
            self._stream = None

        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=1.0)
            except Exception:
                with contextlib.suppress(Exception):
                    self._proc.kill()
            self._proc = None

        if self._temp_wav_path is not None:
            self._temp_wav_path.unlink(missing_ok=True)
            self._temp_wav_path = None

        self._play_start_mono = None

        with self._position_lock:
            self._state.is_playing = False
            self._state.is_paused = False
            self._frame_index = 0
            self._state.position = 0.0

    def seek(self, position: float):
        """Seek to a position in the audio."""
        if self._audio_data is None:
            return
        with self._position_lock:
            self._frame_index = int(position * self._sample_rate)
            self._frame_index = max(0, min(self._frame_index, len(self._audio_data) - 1))
            self._state.position = self._frame_index / self._sample_rate
            if self._play_start_mono is not None:
                self._play_start_mono = time.monotonic() - self._state.position

    def get_position(self) -> float:
        """Get current playback position in seconds."""
        if self._play_start_mono is not None:
            pos = time.monotonic() - self._play_start_mono
            if pos >= self._state.duration:
                self._state.is_playing = False
                return self._state.duration
            return max(0.0, pos)

        with self._position_lock:
            return self._state.position

    def get_duration(self) -> float:
        """Get total audio duration in seconds."""
        return self._state.duration

    def is_playing(self) -> bool:
        """Check if audio is currently playing."""
        if self._state.is_paused or not self._state.is_playing:
            return False
        if self._play_start_mono is not None:
            elapsed = time.monotonic() - self._play_start_mono
            if elapsed >= self._state.duration:
                self._state.is_playing = False
                if self._on_complete:
                    cb = self._on_complete
                    self._on_complete = None
                    threading.Thread(target=cb, daemon=True).start()
                return False
            return True
        return self._state.is_playing

    def get_state(self) -> PlaybackState:
        """Get full playback state."""
        return PlaybackState(
            is_playing=self.is_playing(),
            is_paused=self._state.is_paused,
            position=self.get_position(),
            duration=self._state.duration,
        )

    def wait_until_done(self):
        """Block until playback is complete."""
        while self.is_playing():
            time.sleep(0.03)

    def cleanup(self):
        """Release audio resources."""
        self.stop()

    def __del__(self):
        """Cleanup on deletion."""
        with contextlib.suppress(Exception):
            self.stop()


class SyncAudioPlayer:
    """
    Simple synchronous audio player for basic use cases.
    """

    def __init__(self) -> None:
        self._start_time: float | None = None
        self._duration: float = 0.0
        self._is_playing: bool = False
        self._player = AudioPlayer()

    def play_file(self, file_path: Path | str, blocking: bool = False):
        """Play an audio file."""
        self._duration = self._player.load_file(file_path)
        self._start_time = time.monotonic()
        self._is_playing = True
        self._player.play()

        if blocking:
            self._player.wait_until_done()
            self._is_playing = False

    def get_position(self) -> float:
        """Get estimated playback position."""
        if self._start_time is None:
            return 0.0
        return self._player.get_position()

    def stop(self):
        """Stop playback."""
        self._player.stop()
        self._is_playing = False

    def is_playing(self) -> bool:
        """Check if playing."""
        if not self._is_playing:
            return False
        return self._player.is_playing()
