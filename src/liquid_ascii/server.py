"""
Live HTTP & WebSocket TTS / Lip-Sync Server (`--serve`).

Serves the WebGL2 browser viewer at `/` and exposes a simple JSON/WebSocket API
so external scripts, LLM agents, or local TTS pipelines can make the 3D avatar
speak with frame-accurate waveform lip sync in real time.

Endpoints:
    GET  /                -> WebGL2 ASCII/3D viewer (webgl/index.html)
    GET  /api/health      -> Server & avatar status
    POST /api/speak       -> Synthesize text with configured TTS & broadcast audio + lip sync
    POST /api/speak-audio -> Accept WAV/MP3 bytes or base64, compute lip sync & broadcast
    POST /api/state       -> Live-update character, expression, smile, eyebrows
    GET  /ws              -> WebSocket stream pushing live speech/lip-sync/state to clients
"""

import asyncio
import base64
import tempfile
from pathlib import Path
from typing import Any

from aiohttp import WSMsgType, web

from .audio import AudioLipSyncSampler, AudioPlayer, create_tts_engine

ALLOWED_AUDIO_FORMATS = frozenset({"wav", "mp3", "ogg", "flac"})
DEFAULT_CLIENT_MAX_SIZE_BYTES = 25 * 1024 * 1024


class AvatarServer:
    """Async HTTP + WebSocket controller for driving Liquid ASCII externally."""

    def __init__(
        self,
        character: str = "default",
        expression: str = "neutral",
        tts_backend: str = "edge",
        tts_voice: str | None = None,
        tts_url: str | None = None,
        tts_model: str | None = None,
        tts_api_key: str | None = None,
        play_locally: bool = False,
        webgl_dir: Path | None = None,
        allow_backend_override: bool = False,
    ):
        self.character = character
        self.expression = expression
        self.tts_backend = tts_backend
        self.tts_voice = tts_voice
        self.tts_url = tts_url
        self.tts_model = tts_model
        self.tts_api_key = tts_api_key
        self.play_locally = play_locally
        self.allow_backend_override = allow_backend_override
        if webgl_dir is not None:
            self.webgl_dir = webgl_dir
        else:
            repo_webgl = Path(__file__).resolve().parent.parent.parent / "webgl"
            self.webgl_dir = repo_webgl if repo_webgl.exists() else (Path.cwd() / "webgl")

        self.clients: set[web.WebSocketResponse] = set()
        self._player = AudioPlayer() if play_locally else None
        self._playback_temp_file: Path | None = None

    def _cleanup_playback_temp(self) -> None:
        """Stop local audio playback and remove any server-owned playback temp file."""
        if self._player is not None:
            self._player.stop()
        if self._playback_temp_file is not None:
            self._playback_temp_file.unlink(missing_ok=True)
            self._playback_temp_file = None

    def _play_audio_bytes(self, audio_bytes: bytes, suffix: str) -> None:
        """Persist audio bytes to a server-managed temp file and start local playback."""
        if self._player is None:
            return
        self._cleanup_playback_temp()
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(audio_bytes)
            playback_path = Path(tmp.name)
        self._playback_temp_file = playback_path
        self._player.load_file(playback_path)
        self._player.play()

    async def broadcast(self, message: dict[str, Any]):
        """Broadcast a JSON payload to all connected WebSocket clients."""
        if not self.clients:
            return
        dead: list[web.WebSocketResponse] = []
        for ws in list(self.clients):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    def _mime_for_suffix(self, suffix: str) -> str:
        s = suffix.lower().lstrip(".")
        return {
            "wav": "audio/wav",
            "mp3": "audio/mpeg",
            "ogg": "audio/ogg",
            "flac": "audio/flac",
        }.get(s, "audio/wav")

    async def handle_health(self, _request: web.Request) -> web.Response:
        return web.json_response(
            {
                "status": "ok",
                "character": self.character,
                "expression": self.expression,
                "tts_backend": self.tts_backend,
                "connected_clients": len(self.clients),
            }
        )

    async def handle_state(self, request: web.Request) -> web.Response:
        try:
            data = await request.json()
        except Exception:
            return web.json_response({"error": "Invalid JSON body"}, status=400)

        if "character" in data and data["character"]:
            self.character = str(data["character"])
        if "expression" in data and data["expression"]:
            self.expression = str(data["expression"])

        payload = {
            "type": "state",
            "character": self.character,
            "expression": self.expression,
            "smile": data.get("smile"),
            "eyebrow_raise": data.get("eyebrow_raise"),
        }
        await self.broadcast(payload)
        return web.json_response({"status": "ok", **payload})

    async def handle_speak(self, request: web.Request) -> web.Response:
        try:
            data = await request.json()
        except Exception:
            return web.json_response({"error": "Invalid JSON body"}, status=400)

        text = str(data.get("text", "")).strip()
        if not text:
            return web.json_response({"error": "Missing non-empty 'text' field"}, status=400)

        req_backend = data.get("backend")
        req_url = data.get("url")
        req_model = data.get("model")
        req_api_key = data.get("api_key")

        if not self.allow_backend_override:
            disallowed_override = (
                (req_backend is not None and str(req_backend) != self.tts_backend)
                or req_url is not None
                or req_model is not None
                or req_api_key is not None
            )
            if disallowed_override:
                return web.json_response(
                    {
                        "error": "TTS backend/url/model/api_key overrides are disabled on this server"
                    },
                    status=403,
                )

        backend = str(req_backend or self.tts_backend)
        voice = data.get("voice") or self.tts_voice
        url = req_url or self.tts_url
        model = req_model or self.tts_model
        api_key = req_api_key or self.tts_api_key

        if data.get("character"):
            self.character = str(data["character"])
        if data.get("expression"):
            self.expression = str(data["expression"])

        engine = create_tts_engine(
            backend=backend, voice=voice, url=url, model=model, api_key=api_key
        )
        try:
            result = await engine.synthesize(text)
            audio_path = Path(result.audio_path)
            audio_bytes = audio_path.read_bytes()
            sampler = AudioLipSyncSampler.from_file(audio_path)
            suffix = audio_path.suffix or ".wav"
            mime = self._mime_for_suffix(suffix)

            if self._player is not None:
                self._play_audio_bytes(audio_bytes, suffix)

            frames = sampler.to_json_frames()
            audio_b64 = base64.b64encode(audio_bytes).decode("ascii")
            await self.broadcast(
                {
                    "type": "speak",
                    "text": text,
                    "character": self.character,
                    "expression": self.expression,
                    "duration": sampler.duration,
                    "mime": mime,
                    "audio_base64": audio_b64,
                    "frames": frames,
                }
            )
            return web.json_response(
                {
                    "status": "ok",
                    "backend": backend,
                    "character": self.character,
                    "expression": self.expression,
                    "duration": round(sampler.duration, 3),
                    "frames": len(frames),
                    "mime": mime,
                    "audio_base64": audio_b64,
                    "lipsync": frames,
                }
            )
        except Exception as e:
            return web.json_response({"error": str(e)}, status=500)
        finally:
            engine.cleanup()

    async def handle_speak_audio(self, request: web.Request) -> web.Response:
        content_type = request.headers.get("Content-Type", "").lower()
        suffix = ".wav"
        expression = self.expression

        if "application/json" in content_type:
            try:
                data = await request.json()
                raw_b64 = data.get("audio_base64", "")
                audio_bytes = base64.b64decode(raw_b64)
                fmt = str(data.get("format", "wav")).strip().lower().lstrip(".")
                if fmt not in ALLOWED_AUDIO_FORMATS:
                    return web.json_response(
                        {
                            "error": f"Unsupported audio format '{fmt}'. "
                            f"Allowed: {', '.join(sorted(ALLOWED_AUDIO_FORMATS))}"
                        },
                        status=400,
                    )
                suffix = f".{fmt}"
                if data.get("character"):
                    self.character = str(data["character"])
                if data.get("expression"):
                    expression = str(data["expression"])
                    self.expression = expression
            except Exception as e:
                return web.json_response({"error": f"Invalid audio JSON payload: {e}"}, status=400)
        else:
            audio_bytes = await request.read()
            if "mpeg" in content_type or "mp3" in content_type:
                suffix = ".mp3"
            elif "ogg" in content_type:
                suffix = ".ogg"
            elif "flac" in content_type:
                suffix = ".flac"

        if not audio_bytes:
            return web.json_response({"error": "Empty audio payload"}, status=400)

        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
            tmp.write(audio_bytes)
            tmp_path = Path(tmp.name)

        try:
            sampler = AudioLipSyncSampler.from_file(tmp_path)
            mime = self._mime_for_suffix(suffix)
            if self._player is not None:
                self._play_audio_bytes(audio_bytes, suffix)

            frames = sampler.to_json_frames()
            await self.broadcast(
                {
                    "type": "speak",
                    "text": "",
                    "character": self.character,
                    "expression": expression,
                    "duration": sampler.duration,
                    "mime": mime,
                    "audio_base64": base64.b64encode(audio_bytes).decode("ascii"),
                    "frames": frames,
                }
            )
            return web.json_response(
                {
                    "status": "ok",
                    "duration": round(sampler.duration, 3),
                    "frames": len(frames),
                    "lipsync": frames,
                }
            )
        except Exception as e:
            return web.json_response({"error": str(e)}, status=500)
        finally:
            tmp_path.unlink(missing_ok=True)

    async def handle_ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.clients.add(ws)
        try:
            await ws.send_json(
                {
                    "type": "state",
                    "character": self.character,
                    "expression": self.expression,
                    "tts_backend": self.tts_backend,
                }
            )
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    try:
                        data = msg.json()
                        if data.get("type") == "state":
                            if data.get("character"):
                                self.character = str(data["character"])
                            if data.get("expression"):
                                self.expression = str(data["expression"])
                            await self.broadcast(
                                {
                                    "type": "state",
                                    "character": self.character,
                                    "expression": self.expression,
                                }
                            )
                    except Exception:
                        pass
        finally:
            self.clients.discard(ws)
        return ws

    async def handle_index(self, _request: web.Request) -> web.StreamResponse:
        index_path = self.webgl_dir / "index.html"
        if index_path.exists():
            return web.FileResponse(index_path)
        return web.Response(
            text='Liquid ASCII server running. POST /api/speak with {"text": "Hello!"}.'
        )

    async def _on_cleanup(self, _app: web.Application) -> None:
        """Clean up local playback resources on server shutdown."""
        self._cleanup_playback_temp()

    def create_app(self) -> web.Application:
        app = web.Application(client_max_size=DEFAULT_CLIENT_MAX_SIZE_BYTES)
        app.on_cleanup.append(self._on_cleanup)
        app.router.add_get("/", self.handle_index)
        app.router.add_get("/api/health", self.handle_health)
        app.router.add_post("/api/speak", self.handle_speak)
        app.router.add_post("/api/speak-audio", self.handle_speak_audio)
        app.router.add_post("/api/state", self.handle_state)
        app.router.add_get("/ws", self.handle_ws)
        if self.webgl_dir.exists():
            app.router.add_static("/", self.webgl_dir, show_index=False)
        return app


async def run_avatar_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    **kwargs,
):
    """Run the HTTP/WebSocket avatar server until interrupted."""
    server = AvatarServer(**kwargs)
    app = server.create_app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host, port)
    await site.start()

    print(f"Liquid ASCII TTS/Lip-Sync Server listening on http://{host}:{port}")
    print(f"  WebGL Viewer : http://{host}:{port}/")
    print(f'  Speak API    : POST http://{host}:{port}/api/speak  {{"text": "Hello!"}}')
    print(f"  Audio API    : POST http://{host}:{port}/api/speak-audio")
    print(f"  WebSocket    : ws://{host}:{port}/ws")
    print("Press Ctrl+C to stop.")

    try:
        while True:
            await asyncio.sleep(3600)
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        await runner.cleanup()
