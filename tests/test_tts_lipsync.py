"""
Tests for pluggable TTS backends, universal waveform lip-sync,
AudioPlayer fallback, and the HTTP/WebSocket AvatarServer.
"""

import shutil
from pathlib import Path

import numpy as np
import pytest
from aiohttp.test_utils import TestClient, TestServer
from scipy.io import wavfile

from liquid_ascii.audio import (
    AudioLipSyncSampler,
    AudioPlayer,
    EdgeTTSEngine,
    ElevenLabsTTSEngine,
    EspeakTTSEngine,
    OpenAICompatibleTTSEngine,
    create_tts_engine,
    load_audio_pcm,
)
from liquid_ascii.model.visemes import Viseme
from liquid_ascii.server import AvatarServer


def _make_test_wav(path: Path, sr: int = 16000) -> Path:
    """Create a 1.2s WAV with silence -> 300Hz vowel -> 1800Hz bright -> silence."""
    t_seg = np.linspace(0.0, 0.3, int(sr * 0.3), endpoint=False)
    silence = np.zeros_like(t_seg)
    low_vowel = 0.8 * np.sin(2.0 * np.pi * 300.0 * t_seg)
    bright_vowel = 0.8 * np.sin(2.0 * np.pi * 2200.0 * t_seg)
    signal = np.concatenate([silence, low_vowel, bright_vowel, silence])
    pcm16 = (signal * 32767.0).astype(np.int16)
    wavfile.write(str(path), sr, pcm16)
    return path


class TestWaveformLipSync:
    """Tests for AudioLipSyncSampler universal waveform lip-sync."""

    def test_silence_vs_speech_openness_and_spectral_shape(self, tmp_path):
        wav_path = _make_test_wav(tmp_path / "speech.wav")
        sampler = AudioLipSyncSampler.from_file(wav_path)

        assert sampler.duration == pytest.approx(1.2, abs=0.05)

        silent_shape = sampler.sample(0.10)
        low_shape = sampler.sample(0.45)
        bright_shape = sampler.sample(0.75)
        end_silent = sampler.sample(1.12)

        # Speech opens mouth significantly more than silence
        assert low_shape.mouth_openness > silent_shape.mouth_openness + 0.4
        assert bright_shape.mouth_openness > silent_shape.mouth_openness + 0.4
        assert end_silent.mouth_openness < 0.25

        # Low-frequency vowel ("oo") puckers more; bright vowel ("ee") widens mouth
        assert low_shape.lip_pucker > bright_shape.lip_pucker
        assert bright_shape.mouth_width > low_shape.mouth_width

    def test_to_viseme_cues_and_json_frames(self, tmp_path):
        wav_path = _make_test_wav(tmp_path / "speech.wav")
        sampler = AudioLipSyncSampler.from_file(wav_path)

        cues = sampler.to_viseme_cues()
        assert len(cues) >= 3
        viseme_set = {c.viseme for c in cues}
        assert Viseme.X in viseme_set
        assert any(v != Viseme.X for v in viseme_set)

        frames = sampler.to_json_frames()
        assert len(frames) > 20
        assert {"t", "o", "w", "p"} <= set(frames[0].keys())


class TestTTSFactory:
    """Tests for pluggable TTS backend factory."""

    def test_create_edge_backend(self):
        engine = create_tts_engine("edge", voice="en-US-GuyNeural")
        assert isinstance(engine, EdgeTTSEngine)
        assert engine.voice == "en-US-GuyNeural"
        engine.cleanup()

    def test_create_openai_compatible_backend(self):
        engine = create_tts_engine(
            "openai",
            voice="af_heart",
            url="http://localhost:8880/v1",
            model="kokoro",
        )
        assert isinstance(engine, OpenAICompatibleTTSEngine)
        assert engine.endpoint == "http://localhost:8880/v1/audio/speech"
        assert engine.model == "kokoro"
        assert engine.voice == "af_heart"
        engine.cleanup()

    def test_create_elevenlabs_backend(self):
        engine = create_tts_engine("elevenlabs", voice="test_voice", api_key="secret")
        assert isinstance(engine, ElevenLabsTTSEngine)
        assert engine.voice == "test_voice"
        engine.cleanup()

    def test_unknown_backend_raises(self):
        with pytest.raises(ValueError, match="Unknown TTS backend"):
            create_tts_engine("unknown_engine")


class TestAudioPlayerAndEspeak:
    """End-to-end offline synthesis + audio decoding + silent player test."""

    def test_audio_player_decodes_and_tracks_position(self, tmp_path):
        wav_path = _make_test_wav(tmp_path / "clip.wav")
        samples, sr = load_audio_pcm(wav_path)
        assert sr == 16000
        assert samples.ndim == 2

        player = AudioPlayer(silent=True)
        dur = player.load_file(wav_path)
        assert dur == pytest.approx(1.2, abs=0.05)

        mono, out_sr = player.get_audio_samples()
        assert out_sr == 16000
        assert mono.ndim == 1

        player.play()
        assert player.is_playing()
        player.stop()
        assert not player.is_playing()

    @pytest.mark.skipif(
        not (shutil.which("espeak-ng") or shutil.which("espeak")),
        reason="espeak-ng not installed",
    )
    async def test_espeak_synthesizes_wav_with_lipsync(self):
        engine = create_tts_engine("espeak", voice="en")
        assert isinstance(engine, EspeakTTSEngine)
        try:
            result = await engine.synthesize("Hello liquid ASCII world!")
            assert result.audio_path.exists()
            assert result.duration > 0.3

            sampler = AudioLipSyncSampler.from_file(result.audio_path)
            frames = sampler.to_json_frames()
            assert len(frames) > 10
            assert max(f["o"] for f in frames) > 0.4
        finally:
            engine.cleanup()


class TestAvatarServer:
    """Tests for HTTP/WebSocket AvatarServer endpoints."""

    async def test_health_state_and_speak_audio(self, tmp_path):
        wav_path = _make_test_wav(tmp_path / "api.wav")
        server = AvatarServer(character="cat", tts_backend="espeak", play_locally=False)
        app = server.create_app()

        async with TestClient(TestServer(app)) as client:
            resp = await client.get("/api/health")
            assert resp.status == 200
            body = await resp.json()
            assert body["character"] == "cat"

            resp = await client.post(
                "/api/state",
                json={"character": "robot", "expression": "happy", "smile": 0.9},
            )
            assert resp.status == 200
            state_body = await resp.json()
            assert state_body["character"] == "robot"
            assert state_body["expression"] == "happy"

            resp = await client.post(
                "/api/speak-audio",
                data=wav_path.read_bytes(),
                headers={"Content-Type": "audio/wav"},
            )
            assert resp.status == 200
            audio_body = await resp.json()
            assert audio_body["status"] == "ok"
            assert audio_body["frames"] > 20
            assert audio_body["duration"] > 1.0

    @pytest.mark.skipif(
        not (shutil.which("espeak-ng") or shutil.which("espeak")),
        reason="espeak-ng not installed",
    )
    async def test_api_speak_with_espeak(self):
        server = AvatarServer(character="default", tts_backend="espeak", play_locally=False)
        app = server.create_app()

        async with TestClient(TestServer(app)) as client:
            resp = await client.post(
                "/api/speak",
                json={
                    "text": "Testing live TTS lip sync!",
                    "character": "skull",
                    "expression": "excited",
                },
            )
            assert resp.status == 200
            body = await resp.json()
            assert body["status"] == "ok"
            assert body["character"] == "skull"
            assert body["duration"] > 0.3
            assert len(body["audio_base64"]) > 100
            assert body["frames"] > 10

    async def test_api_speak_rejects_backend_overrides_by_default(self):
        server = AvatarServer(character="default", tts_backend="espeak", play_locally=False)
        app = server.create_app()

        async with TestClient(TestServer(app)) as client:
            for payload in (
                {"text": "hi", "url": "http://169.254.169.254/latest/meta-data"},
                {"text": "hi", "backend": "openai"},
                {"text": "hi", "model": "/etc/passwd"},
                {"text": "hi", "api_key": "sk-override"},
            ):
                resp = await client.post("/api/speak", json=payload)
                assert resp.status == 403
                body = await resp.json()
                assert "disabled" in body["error"].lower()

    async def test_api_speak_audio_rejects_invalid_format(self, tmp_path):
        import base64

        wav_path = _make_test_wav(tmp_path / "fmt.wav")
        b64 = base64.b64encode(wav_path.read_bytes()).decode("ascii")
        server = AvatarServer(play_locally=False)
        app = server.create_app()

        async with TestClient(TestServer(app)) as client:
            for bad_fmt in ("exe", "../../evil", "wav;rm"):
                resp = await client.post(
                    "/api/speak-audio",
                    json={"audio_base64": b64, "format": bad_fmt},
                )
                assert resp.status == 400
                body = await resp.json()
                assert "Unsupported audio format" in body["error"]

    async def test_play_locally_manages_and_cleans_temp_file(self, tmp_path, monkeypatch):
        from unittest.mock import MagicMock

        wav_path = _make_test_wav(tmp_path / "local.wav")
        server = AvatarServer(play_locally=True)
        mock_player = MagicMock()
        server._player = mock_player
        app = server.create_app()

        async with TestClient(TestServer(app)) as client:
            resp1 = await client.post(
                "/api/speak-audio",
                data=wav_path.read_bytes(),
                headers={"Content-Type": "audio/wav"},
            )
            assert resp1.status == 200
            first_temp = server._playback_temp_file
            assert first_temp is not None and first_temp.exists()

            resp2 = await client.post(
                "/api/speak-audio",
                data=wav_path.read_bytes(),
                headers={"Content-Type": "audio/wav"},
            )
            assert resp2.status == 200
            second_temp = server._playback_temp_file
            assert second_temp is not None and second_temp.exists()
            assert not first_temp.exists()

        # After TestServer closes and triggers app.on_cleanup, temp file is removed
        assert server._playback_temp_file is None
        assert not second_temp.exists()


class TestPresetManagerPathTraversal:
    """Regression tests for PresetManager path traversal protection."""

    def test_rejects_traversal_in_all_methods(self, tmp_path):
        from liquid_ascii.config.presets import PresetManager
        from liquid_ascii.config.schema import AppConfig

        manager = PresetManager(presets_dir=tmp_path)
        bad_names = ["../escape", "../../etc/passwd", "sub/dir", "", "foo.bar"]

        for bad in bad_names:
            with pytest.raises(ValueError):
                manager.save(bad, AppConfig())
            with pytest.raises(ValueError):
                manager.load(bad)
            with pytest.raises(ValueError):
                manager.delete(bad)
            with pytest.raises(ValueError):
                manager.exists(bad)
