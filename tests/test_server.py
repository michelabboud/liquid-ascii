"""Comprehensive HTTP and WebSocket tests for AvatarServer."""

import base64
import io
import math
import struct
import wave
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp.test_utils import TestClient, TestServer

from liquid_ascii.audio.tts import TTSResult
from liquid_ascii.server import AvatarServer


def _make_wav_bytes(duration_s: float = 0.2, sample_rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    n = int(duration_s * sample_rate)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        samples = [int(14000 * math.sin(2 * math.pi * 440 * i / sample_rate)) for i in range(n)]
        wf.writeframes(struct.pack(f"<{n}h", *samples))
    return buf.getvalue()


class TestAvatarServerEndpoints:
    @pytest.mark.asyncio
    async def test_index_and_missing_webgl_dir(self, tmp_path: Path):
        # Missing webgl dir serves fallback text response
        srv_missing = AvatarServer(webgl_dir=tmp_path / "nope")
        async with TestClient(TestServer(srv_missing.create_app())) as client:
            resp = await client.get("/")
            assert resp.status == 200
            assert "Liquid ASCII server running" in await resp.text()

        # Existing webgl index.html returns 200
        (tmp_path / "index.html").write_text("<html>ok</html>", encoding="utf-8")
        srv_ok = AvatarServer(webgl_dir=tmp_path)
        async with TestClient(TestServer(srv_ok.create_app())) as client:
            resp = await client.get("/")
            assert resp.status == 200
            assert "ok" in await resp.text()

    @pytest.mark.asyncio
    async def test_state_and_websocket_broadcast(self):
        srv = AvatarServer(character="default", expression="neutral")
        async with TestClient(TestServer(srv.create_app())) as client:
            # Invalid JSON on /api/state
            bad = await client.post(
                "/api/state", data="{bad", headers={"Content-Type": "application/json"}
            )
            assert bad.status == 400

            async with client.ws_connect("/ws") as ws:
                # Initial state sent immediately on connect
                init_msg = await ws.receive_json()
                assert init_msg["type"] == "state"
                assert init_msg["character"] == "default"

                # Client-driven state message updates server & echoes to client
                await ws.send_json({"type": "state", "character": "cat", "expression": "happy"})
                echoed = await ws.receive_json()
                assert echoed["character"] == "cat"
                assert echoed["expression"] == "happy"

                # HTTP /api/state broadcasts to connected WebSocket clients
                resp = await client.post(
                    "/api/state", json={"character": "robot", "expression": "angry"}
                )
                assert resp.status == 200
                pushed = await ws.receive_json()
                assert pushed["character"] == "robot"
                assert pushed["expression"] == "angry"

            # After WS closes, client set is cleaned up
            assert len(srv.clients) == 0

    @pytest.mark.asyncio
    async def test_speak_validation_and_override_opt_in(self, tmp_path: Path, monkeypatch):
        wav_path = tmp_path / "spoken.wav"
        wav_path.write_bytes(_make_wav_bytes())

        fake_engine = MagicMock()
        fake_engine.synthesize = AsyncMock(
            return_value=TTSResult(audio_path=wav_path, duration=0.2, text="Hello", voice="v")
        )
        fake_engine.cleanup = MagicMock()
        monkeypatch.setattr("liquid_ascii.server.create_tts_engine", lambda **kw: fake_engine)

        # Default server: validation errors
        srv = AvatarServer(tts_backend="espeak")
        async with TestClient(TestServer(srv.create_app())) as client:
            assert (await client.post("/api/speak", data="{invalid")).status == 400
            assert (await client.post("/api/speak", json={"text": "   "})).status == 400

            # Valid request broadcasts to WS & returns audio_base64 + frames
            async with client.ws_connect("/ws") as ws:
                await ws.receive_json()  # initial state
                resp = await client.post("/api/speak", json={"text": "Hello", "character": "alien"})
                assert resp.status == 200
                body = await resp.json()
                assert body["status"] == "ok"
                assert body["frames"] > 0

                ws_event = await ws.receive_json()
                assert ws_event["type"] == "speak"
                assert ws_event["character"] == "alien"
                assert ws_event["mime"] == "audio/wav"

        # Opt-in override enabled
        srv_override = AvatarServer(tts_backend="espeak", allow_backend_override=True)
        async with TestClient(TestServer(srv_override.create_app())) as client:
            resp = await client.post(
                "/api/speak",
                json={"text": "Override ok", "backend": "openai", "model": "tts-1"},
            )
            assert resp.status == 200

        # Engine failure yields HTTP 500 and still calls cleanup
        failing_engine = MagicMock()
        failing_engine.synthesize = AsyncMock(side_effect=RuntimeError("boom"))
        failing_engine.cleanup = MagicMock()
        monkeypatch.setattr("liquid_ascii.server.create_tts_engine", lambda **kw: failing_engine)

        async with TestClient(TestServer(srv.create_app())) as client:
            resp = await client.post("/api/speak", json={"text": "fail"})
            assert resp.status == 500
            failing_engine.cleanup.assert_called_once()

    @pytest.mark.asyncio
    async def test_speak_audio_json_and_raw_edge_cases(self):
        wav_bytes = _make_wav_bytes()
        srv = AvatarServer(tts_backend="espeak")

        async with TestClient(TestServer(srv.create_app())) as client:
            # Invalid JSON
            r1 = await client.post(
                "/api/speak-audio", data="{bad", headers={"Content-Type": "application/json"}
            )
            assert r1.status == 400

            # Missing audio_base64
            r2 = await client.post("/api/speak-audio", json={"format": "wav"})
            assert r2.status == 400

            # Invalid base64
            r3 = await client.post(
                "/api/speak-audio", json={"audio_base64": "!!!not-base64!!!", "format": "wav"}
            )
            assert r3.status == 400

            # Valid JSON base64 upload
            r4 = await client.post(
                "/api/speak-audio",
                json={
                    "audio_base64": base64.b64encode(wav_bytes).decode("ascii"),
                    "format": "wav",
                    "text": "hello",
                    "character": "dog",
                },
            )
            assert r4.status == 200
            assert (await r4.json())["status"] == "ok"

            # Empty raw body
            r5 = await client.post(
                "/api/speak-audio", data=b"", headers={"Content-Type": "audio/wav"}
            )
            assert r5.status == 400
