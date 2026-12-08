"""
Lip sync generation from text and audio.

Generates viseme timing data for mouth animation synchronized
with speech audio.
"""

import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from ..model.visemes import (
    RHUBARB_TO_VISEME,
    Viseme,
    VisemeController,
    VisemeCue,
    VisemeShape,
    simple_text_to_visemes,
)
from .player import load_audio_pcm


class AudioLipSyncSampler:
    """
    Universal waveform-driven lip-sync engine using RMS energy, spectral
    centroid, and zero-crossing rate (ZCR).

    Works with ANY TTS engine or audio file (WAV/MP3/OGG) with zero extra
    dependencies beyond NumPy, producing smooth, frame-accurate mouth shapes.
    """

    def __init__(
        self,
        samples: np.ndarray,
        sample_rate: int,
        frame_duration: float = 0.025,
        noise_gate: float = 0.08,
    ):
        self.sample_rate = int(sample_rate)
        self.frame_duration = float(frame_duration)

        mono = samples[:, 0] if samples.ndim > 1 else samples
        mono = np.asarray(mono, dtype=np.float32)
        self.duration = len(mono) / max(self.sample_rate, 1)

        hop = max(1, int(self.sample_rate * self.frame_duration))
        win = max(hop * 2, 256)
        n_frames = max(1, int(np.ceil(len(mono) / hop)))

        rms_arr = np.zeros(n_frames, dtype=np.float32)
        centroid_arr = np.zeros(n_frames, dtype=np.float32)
        zcr_arr = np.zeros(n_frames, dtype=np.float32)

        freqs = np.fft.rfftfreq(win, d=1.0 / max(self.sample_rate, 1))
        hann = np.hanning(win).astype(np.float32)

        for i in range(n_frames):
            start = i * hop
            seg = mono[start : start + win]
            if len(seg) < win:
                seg = np.pad(seg, (0, win - len(seg)))

            rms = float(np.sqrt(np.mean(seg * seg)))
            rms_arr[i] = rms

            if rms > 1e-6:
                spec = np.abs(np.fft.rfft(seg * hann))
                spec_sum = float(np.sum(spec))
                if spec_sum > 1e-8:
                    centroid_arr[i] = float(np.sum(freqs * spec) / spec_sum)
                # Zero-crossing rate (fraction of sign changes)
                zcr_arr[i] = float(np.mean(seg[:-1] * seg[1:] < 0.0))

        # Adaptive normalization against 95th percentile loudness
        peak = float(np.percentile(rms_arr, 95)) if np.any(rms_arr > 0) else 1.0
        peak = max(peak, 1e-4)
        norm_rms = np.clip(rms_arr / peak, 0.0, 1.0)

        # Apply noise gate & power curve for crisp silence closure and expressive peaks
        gated = np.where(norm_rms < noise_gate, 0.0, (norm_rms - noise_gate) / (1.0 - noise_gate))
        raw_open = np.power(gated, 0.72)

        # Derive width & pucker from spectral centroid + ZCR
        # Low centroid (~300-800 Hz) -> rounded O/U (higher pucker, narrower width)
        # High centroid (~1600-3500 Hz) -> wide E/I/S (wider mouth, lower pucker)
        bright = np.clip((centroid_arr - 650.0) / 1800.0, 0.0, 1.0)
        sibilant = np.clip((zcr_arr - 0.12) / 0.25, 0.0, 1.0)

        raw_open = np.where(sibilant > 0.6, raw_open * 0.45, raw_open)
        raw_width = np.where(
            gated > 0.0,
            np.clip(0.32 + 0.58 * bright + 0.12 * sibilant, 0.20, 0.98),
            0.50,
        )
        raw_pucker = np.where(
            gated > 0.0,
            np.clip((1.0 - bright) * 0.75 * gated * (1.0 - sibilant), 0.0, 0.85),
            0.0,
        )

        # Asymmetric attack/release smoothing (snappy open, liquid close)
        self._open = self._smooth_envelope(raw_open, attack=0.65, release=0.35)
        self._width = self._smooth_envelope(raw_width, attack=0.45, release=0.25)
        self._pucker = self._smooth_envelope(raw_pucker, attack=0.45, release=0.25)
        self._visemes = self._classify_visemes(gated, bright, sibilant)

    @staticmethod
    def _smooth_envelope(values: np.ndarray, attack: float, release: float) -> np.ndarray:
        out = np.zeros_like(values, dtype=np.float32)
        cur = float(values[0]) if len(values) > 0 else 0.0
        for i, v in enumerate(values):
            alpha = attack if v > cur else release
            cur = cur + alpha * (float(v) - cur)
            out[i] = cur
        return out

    @staticmethod
    def _classify_visemes(
        gated: np.ndarray, bright: np.ndarray, sibilant: np.ndarray
    ) -> list[Viseme]:
        visemes: list[Viseme] = []
        for g, b, s in zip(gated, bright, sibilant):
            if g <= 0.05:
                visemes.append(Viseme.X)
            elif s > 0.65:
                visemes.append(Viseme.F if b < 0.6 else Viseme.C)
            elif b < 0.30:
                visemes.append(Viseme.O)
            elif b > 0.68:
                visemes.append(Viseme.E)
            elif g > 0.55:
                visemes.append(Viseme.A)
            else:
                visemes.append(Viseme.U)
        return visemes

    @classmethod
    def from_file(
        cls, audio_path: Path | str, frame_duration: float = 0.025
    ) -> "AudioLipSyncSampler":
        """Build a waveform lip-sync sampler directly from any WAV/MP3/OGG file."""
        samples, sr = load_audio_pcm(audio_path)
        return cls(samples, sr, frame_duration=frame_duration)

    def sample(self, t: float) -> VisemeShape:
        """Sample smoothly interpolated mouth shape at timestamp `t` (seconds)."""
        if t < 0.0 or t > self.duration or len(self._open) == 0:
            return VisemeShape(0.05, 0.5, 0.0, 0.0, 0.0, 0.0)

        pos = t / self.frame_duration
        i0 = min(int(pos), len(self._open) - 1)
        i1 = min(i0 + 1, len(self._open) - 1)
        frac = pos - i0

        openness = float(self._open[i0] + (self._open[i1] - self._open[i0]) * frac)
        width = float(self._width[i0] + (self._width[i1] - self._width[i0]) * frac)
        pucker = float(self._pucker[i0] + (self._pucker[i1] - self._pucker[i0]) * frac)
        return VisemeShape(
            mouth_openness=max(0.03, min(1.0, openness)),
            mouth_width=max(0.15, min(1.0, width)),
            lip_pucker=max(0.0, min(1.0, pucker)),
            jaw_offset=-0.12 * openness,
            tongue_visible=0.0,
            teeth_visible=0.0,
        )

    def to_viseme_cues(self) -> list[VisemeCue]:
        """Collapse frame classifications into merged VisemeCue intervals."""
        if not self._visemes:
            return []
        cues: list[VisemeCue] = []
        cur_v = self._visemes[0]
        start_i = 0
        for i in range(1, len(self._visemes)):
            if self._visemes[i] != cur_v:
                cues.append(
                    VisemeCue(
                        start_time=start_i * self.frame_duration,
                        end_time=i * self.frame_duration,
                        viseme=cur_v,
                    )
                )
                cur_v = self._visemes[i]
                start_i = i
        cues.append(
            VisemeCue(
                start_time=start_i * self.frame_duration,
                end_time=len(self._visemes) * self.frame_duration,
                viseme=cur_v,
            )
        )
        return cues

    def to_json_frames(self) -> list[dict[str, float]]:
        """Serialize lip-sync envelope for streaming to WebGL / external clients."""
        return [
            {
                "t": round(i * self.frame_duration, 3),
                "o": round(float(self._open[i]), 3),
                "w": round(float(self._width[i]), 3),
                "p": round(float(self._pucker[i]), 3),
            }
            for i in range(len(self._open))
        ]


def estimate_speech_duration(text: str, words_per_minute: float = 150.0) -> float:
    """
    Estimate speech duration from text.

    Args:
        text: Text to estimate
        words_per_minute: Speaking rate

    Returns:
        Estimated duration in seconds
    """
    word_count = len(text.split())
    return max(0.5, (word_count / words_per_minute) * 60)


class LipSyncGenerator:
    """
    Generates lip sync viseme data from text and/or audio.
    """

    def __init__(self, use_rhubarb: bool = True):
        """
        Initialize the lip sync generator.

        Args:
            use_rhubarb: If True, try to use Rhubarb Lip Sync for
                        accurate phoneme detection
        """
        self.use_rhubarb = use_rhubarb
        self._rhubarb_available: bool | None = None

    def _check_rhubarb(self) -> bool:
        """Check if Rhubarb Lip Sync is available."""
        if self._rhubarb_available is not None:
            return self._rhubarb_available

        try:
            result = subprocess.run(
                ["rhubarb", "--version"],
                capture_output=True,
                timeout=5,
            )
            self._rhubarb_available = result.returncode == 0
        except (subprocess.TimeoutExpired, FileNotFoundError):
            self._rhubarb_available = False

        return self._rhubarb_available

    def generate_from_audio(
        self,
        audio_path: Path,
        dialog_text: str | None = None,
    ) -> list[VisemeCue]:
        """
        Generate viseme cues from an audio file.

        Args:
            audio_path: Path to audio file (WAV preferred)
            dialog_text: Optional text hint for better recognition

        Returns:
            List of viseme timing cues
        """
        audio_path = Path(audio_path)

        if self.use_rhubarb and self._check_rhubarb():
            return self._generate_with_rhubarb(audio_path, dialog_text)

        # Universal waveform RMS + spectral lip-sync (works for any TTS audio!)
        try:
            sampler = AudioLipSyncSampler.from_file(audio_path)
            return sampler.to_viseme_cues()
        except Exception:
            if dialog_text:
                duration = self._get_audio_duration(audio_path)
                return simple_text_to_visemes(dialog_text, duration)
            duration = self._get_audio_duration(audio_path)
            return self._generate_simple_pattern(duration)

    def generate_from_waveform(
        self, samples: np.ndarray, sample_rate: int, frame_duration: float = 0.025
    ) -> list[VisemeCue]:
        """Generate viseme cues directly from decoded PCM samples."""
        return AudioLipSyncSampler(
            samples, sample_rate, frame_duration=frame_duration
        ).to_viseme_cues()

    def _generate_with_rhubarb(
        self,
        audio_path: Path,
        dialog_text: str | None = None,
    ) -> list[VisemeCue]:
        """Generate visemes using Rhubarb Lip Sync."""
        # Convert to WAV if needed (Rhubarb prefers WAV)
        wav_path = audio_path
        cleanup_wav = False

        if audio_path.suffix.lower() != ".wav":
            wav_path = Path(tempfile.mktemp(suffix=".wav"))
            cleanup_wav = True
            subprocess.run(
                ["ffmpeg", "-y", "-i", str(audio_path), "-ar", "16000", str(wav_path)],
                capture_output=True,
            )

        try:
            # Build Rhubarb command
            cmd = ["rhubarb", str(wav_path), "-f", "json"]

            # Add dialog file if provided
            dialog_file = None
            if dialog_text:
                dialog_file = Path(tempfile.mktemp(suffix=".txt"))
                dialog_file.write_text(dialog_text)
                cmd.extend(["-d", str(dialog_file)])

            # Run Rhubarb
            result = subprocess.run(
                cmd,
                capture_output=True,
                timeout=60,
            )

            if dialog_file and dialog_file.exists():
                dialog_file.unlink()

            if result.returncode != 0:
                raise RuntimeError(f"Rhubarb failed: {result.stderr.decode()}")

            # Parse JSON output
            data = json.loads(result.stdout.decode())
            return self._parse_rhubarb_output(data)

        finally:
            if cleanup_wav and wav_path.exists():
                wav_path.unlink()

    def _parse_rhubarb_output(self, data: dict) -> list[VisemeCue]:
        """Parse Rhubarb JSON output to viseme cues."""
        cues = []

        for cue in data.get("mouthCues", []):
            viseme_str = cue.get("value", "X")
            viseme = RHUBARB_TO_VISEME.get(viseme_str, Viseme.X)

            cues.append(
                VisemeCue(
                    start_time=float(cue["start"]),
                    end_time=float(cue["end"]),
                    viseme=viseme,
                )
            )

        return cues

    def _get_audio_duration(self, audio_path: Path) -> float:
        """Get duration of an audio file."""
        try:
            import soundfile as sf

            info = sf.info(str(audio_path))
            return float(info.duration)
        except Exception:
            pass

        # Fallback: use ffprobe
        try:
            result = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "format=duration",
                    "-of",
                    "default=noprint_wrappers=1:nokey=1",
                    str(audio_path),
                ],
                capture_output=True,
                timeout=10,
            )
            return float(result.stdout.decode().strip())
        except Exception:
            return 5.0  # Default fallback

    def _generate_simple_pattern(self, duration: float) -> list[VisemeCue]:
        """Generate a simple alternating mouth pattern."""
        cues = []
        time = 0.0
        syllable_duration = 0.15

        viseme_cycle = [Viseme.A, Viseme.X, Viseme.E, Viseme.X, Viseme.O, Viseme.X]
        idx = 0

        while time < duration:
            cues.append(
                VisemeCue(
                    start_time=time,
                    end_time=min(time + syllable_duration, duration),
                    viseme=viseme_cycle[idx % len(viseme_cycle)],
                )
            )
            time += syllable_duration
            idx += 1

        return cues

    def generate_from_text(
        self,
        text: str,
        duration: float | None = None,
        words_per_minute: float = 150.0,
    ) -> list[VisemeCue]:
        """
        Generate viseme cues from text without audio.

        Args:
            text: Text to generate cues for
            duration: Fixed duration (auto-estimated if None)
            words_per_minute: Speaking rate for duration estimation

        Returns:
            List of viseme cues
        """
        if duration is None:
            duration = estimate_speech_duration(text, words_per_minute)

        return simple_text_to_visemes(text, duration, words_per_minute)

    def generate_from_word_timings(
        self,
        word_timings: list[dict],
    ) -> list[VisemeCue]:
        """
        Generate viseme cues from word timing data.

        Useful with TTS engines that provide word timestamps.

        Args:
            word_timings: List of {"text", "offset", "duration"} dicts

        Returns:
            List of viseme cues
        """
        cues = []

        for word_data in word_timings:
            word = word_data["text"]
            start = word_data["offset"]
            duration = word_data["duration"]

            # Simple per-word viseme generation
            word_cues = self._word_to_visemes(word, start, duration)
            cues.extend(word_cues)

        return cues

    def _word_to_visemes(
        self,
        word: str,
        start_time: float,
        duration: float,
    ) -> list[VisemeCue]:
        """Convert a single word to viseme cues."""
        cues = []

        # Count vowels for syllable estimation
        vowels = set("aeiouAEIOU")
        syllables = sum(1 for c in word if c in vowels)
        syllables = max(1, syllables)

        time_per_syllable = duration / syllables
        current_time = start_time

        # Map first character to viseme for variety
        char_to_viseme = {
            "a": Viseme.A,
            "e": Viseme.E,
            "i": Viseme.E,
            "o": Viseme.O,
            "u": Viseme.O,
            "m": Viseme.B,
            "b": Viseme.B,
            "p": Viseme.B,
            "f": Viseme.F,
            "v": Viseme.F,
            "t": Viseme.C,
            "d": Viseme.C,
            "n": Viseme.C,
            "s": Viseme.C,
            "z": Viseme.C,
            "l": Viseme.H,
            "r": Viseme.H,
            "w": Viseme.O,
        }

        for i in range(syllables):
            # Pick viseme based on word characters
            char_idx = min(i, len(word) - 1)
            char = word[char_idx].lower()
            viseme = char_to_viseme.get(char, Viseme.A)

            cues.append(
                VisemeCue(
                    start_time=current_time,
                    end_time=current_time + time_per_syllable * 0.8,
                    viseme=viseme,
                )
            )

            # Brief closure between syllables
            cues.append(
                VisemeCue(
                    start_time=current_time + time_per_syllable * 0.8,
                    end_time=current_time + time_per_syllable,
                    viseme=Viseme.X,
                )
            )

            current_time += time_per_syllable

        return cues


def create_lip_sync_controller(
    text: str,
    audio_path: Path | None = None,
    word_timings: list[dict] | None = None,
    duration: float | None = None,
) -> VisemeController:
    """
    Convenience function to create a configured VisemeController.

    Args:
        text: Text being spoken
        audio_path: Optional path to audio file
        word_timings: Optional word timing data from TTS
        duration: Optional fixed duration

    Returns:
        Configured VisemeController ready for animation
    """
    generator = LipSyncGenerator()
    controller = VisemeController()

    if word_timings:
        cues = generator.generate_from_word_timings(word_timings)
    elif audio_path:
        cues = generator.generate_from_audio(audio_path, text)
    else:
        cues = generator.generate_from_text(text, duration)

    controller.load_cues(cues)
    return controller
