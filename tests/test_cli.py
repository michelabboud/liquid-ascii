"""Tests for CLI parsing, config merging, resolution helpers, effects setup, and mode dispatch."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import numpy as np
import pytest

import liquid_ascii.config.presets as presets_mod
from liquid_ascii.audio.tts import TTSResult
from liquid_ascii.cli import _apply_config_defaults, build_parser, main
from liquid_ascii.config import (
    AppConfig,
    CharacterConfig,
    ChatConfig,
    EffectsConfig,
    PresetManager,
    RenderConfig,
)
from liquid_ascii.modes import (
    EFFECT_PRESETS,
    calculate_optimal_resolution,
    create_head_renderer,
    run_chat_mode,
    run_speak_audio_mode,
    setup_effects_from_args,
)


class TestResolutionAndEffectsHelpers:
    def test_calculate_optimal_resolution_bounds_and_aspect(self):
        # Height-limited wide terminal
        w, h = calculate_optimal_resolution(200, 40, margin=2)
        assert h == 36
        assert w == 72

        # Width-limited narrow terminal
        w2, h2 = calculate_optimal_resolution(60, 80, margin=2)
        assert w2 == 56
        assert h2 == 28

        # Clamped to minimums
        w3, h3 = calculate_optimal_resolution(10, 10)
        assert (w3, h3) == (40, 20)

        # Clamped to maximums
        w4, h4 = calculate_optimal_resolution(500, 500, max_width=120, max_height=50)
        assert w4 <= 120 and h4 <= 50

    def test_setup_effects_from_args_none_preset_and_overrides(self):
        parser = build_parser()

        # No effects -> None
        args_none = parser.parse_args([])
        assert setup_effects_from_args(args_none, 40, 20) is None

        # Preset enables expected effects
        args_preset = parser.parse_args(["--effect-preset", "cyberpunk"])
        comp = setup_effects_from_args(args_preset, 40, 20)
        assert comp is not None
        assert comp.glitch is not None
        assert comp.scanlines is not None
        assert comp.particles is not None
        assert comp.matrix_rain is None

        # Individual flags override/add on top of preset
        args_all = parser.parse_args(
            [
                "--effect-preset",
                "minimal",
                "--trails",
                "--trail-length",
                "7",
                "--glitch",
                "--glitch-intensity",
                "0.2",
                "--scanlines",
                "--matrix-rain",
                "--depth-of-field",
            ]
        )
        comp_all = setup_effects_from_args(args_all, 40, 20)
        assert comp_all is not None
        assert comp_all.trail is not None and comp_all.trail.trail_length == 7
        assert comp_all.glitch is not None and comp_all.glitch.intensity == 0.2
        assert comp_all.scanlines is not None
        assert comp_all.matrix_rain is not None
        assert comp_all.dof is not None

    def test_create_head_renderer_cpu(self):
        head, raymarcher = create_head_renderer(
            width=30, height=15, character="robot", quality="low", lighting="dramatic"
        )
        assert head.character_name == "robot"
        assert raymarcher.width == 30 and raymarcher.height == 15


class TestCLIConfigAndCommands:
    def test_apply_config_defaults_respects_explicit_cli_flags(self):
        parser = build_parser()
        argv = ["--character", "skull", "--fps=45"]
        args = parser.parse_args(argv)
        cfg = AppConfig(
            render=RenderConfig(quality="low", fps=15.0, color_scheme="neon", rainbow_mode="wave"),
            character=CharacterConfig(
                character="robot", expression="happy", voice="en-US-GuyNeural"
            ),
            effects=EffectsConfig(
                particles=True,
                trails=True,
                glitch=True,
                scanlines=True,
                matrix_rain=True,
                depth_of_field=True,
            ),
            chat=ChatConfig(llm_backend="openai", llm_model="gpt-4o", enable_voice=True),
        )
        _apply_config_defaults(args, cfg, argv=argv)

        # Explicit flags win
        assert args.character == "skull"
        assert args.fps == 45.0
        # Unspecified flags inherit config
        assert args.quality == "low"
        assert args.scheme == "neon"
        assert args.rainbow == "wave"
        assert args.expression == "happy"
        assert args.voice == "en-US-GuyNeural"
        assert args.particles and args.trails and args.glitch
        assert args.scanlines and args.matrix_rain and args.depth_of_field
        assert args.llm_backend == "openai" and args.llm_model == "gpt-4o" and args.chat_voice

    @pytest.mark.parametrize(
        ("flag", "expected_text"),
        [
            ("--list-schemes", "Available color schemes:"),
            ("--list-lighting", "Available lighting presets:"),
            ("--list-expressions", "Available facial expressions:"),
            ("--list-character-voices", "Character-to-Voice Mappings:"),
            ("--list-effect-presets", "Available effect presets:"),
        ],
    )
    def test_info_commands(self, flag: str, expected_text: str, capsys):
        main([flag])
        out = capsys.readouterr().out
        assert expected_text in out

    def test_save_and_list_presets_via_cli(self, tmp_path: Path, monkeypatch, capsys):
        monkeypatch.setattr(presets_mod, "_default_manager", PresetManager(presets_dir=tmp_path))
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(Path, "home", lambda: tmp_path)

        main(["--list-presets"])
        assert "No presets found." in capsys.readouterr().out

        main(["--character", "alien", "--scheme", "neon", "--save-preset", "my_alien"])
        assert "Preset saved: my_alien" in capsys.readouterr().out

        main(["--list-presets"])
        assert "my_alien" in capsys.readouterr().out

    def test_missing_config_and_preset_print_errors(self, tmp_path: Path, monkeypatch, capsys):
        monkeypatch.setattr(presets_mod, "_default_manager", PresetManager(presets_dir=tmp_path))
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(Path, "home", lambda: tmp_path)

        main(["--config", str(tmp_path / "missing.yaml")])
        assert "Error loading config" in capsys.readouterr().err

        main(["--preset", "no_such_preset"])
        assert "Error: Preset not found" in capsys.readouterr().err

    def test_static_dispatch_and_serve_flag_forwarding(self, tmp_path: Path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(Path, "home", lambda: tmp_path)

        called = {}
        monkeypatch.setattr(
            "liquid_ascii.cli.run_static_mode",
            lambda char, **kw: called.update({"char": char, **kw}),
        )
        main(["--static", "--character", "cat", "--no-edges"])
        assert called["char"] == "cat"
        assert called["use_edges"] is False

        serve_called = {}

        async def _fake_serve(**kw):
            serve_called.update(kw)

        monkeypatch.setattr("liquid_ascii.server.run_avatar_server", _fake_serve)
        main(["--serve", "--port", "9001", "--allow-tts-override", "--tts-backend", "espeak"])
        assert serve_called["port"] == 9001
        assert serve_called["allow_backend_override"] is True
        assert serve_called["tts_backend"] == "espeak"

    @pytest.mark.asyncio
    async def test_speak_audio_missing_file_reports_error(self, tmp_path: Path, capsys):
        await run_speak_audio_mode(str(tmp_path / "nope.wav"))
        assert "audio file not found" in capsys.readouterr().err

    @pytest.mark.asyncio
    async def test_chat_mode_uses_waveform_lipsync_when_no_word_timings(
        self, tmp_path: Path, monkeypatch
    ):
        """Regression test for Task 3: chat mode with non-timestamp TTS animates via AudioLipSyncSampler."""
        audio_path = tmp_path / "reply.wav"
        audio_path.write_bytes(b"RIFF")

        fake_session = MagicMock()
        fake_session.bot.personality.description = "Test bot"
        fake_session.get_current_expression.return_value = "happy"

        async def _fake_stream(_msg):
            yield "Hello world! ", "happy"

        fake_session.send_message_stream = _fake_stream

        fake_tts = MagicMock()
        fake_tts.synthesize_with_timestamps = AsyncMock(
            return_value=(
                TTSResult(audio_path=audio_path, duration=0.2, text="Hello world!", voice="v"),
                [],
            )
        )
        fake_tts.cleanup = MagicMock()

        fake_player = MagicMock()
        fake_player.load_file.return_value = 0.2
        fake_player.get_audio_samples.return_value = (np.ones(3200, dtype=np.float32) * 0.5, 16000)
        # Play for two frames then stop
        fake_player.is_playing.side_effect = [True, True, False]
        fake_player.get_position.side_effect = [0.05, 0.1]

        fake_display = MagicMock()
        fake_display.get_size.return_value = (40, 20)

        fake_head = MagicMock()
        fake_head.default_voice = "en-US-AriaNeural"
        fake_head.get_current_expression.return_value = "neutral"
        fake_raymarcher = MagicMock()
        fake_raymarcher.render_head.return_value = "frame"

        inputs = iter(["Hi there", "quit"])
        monkeypatch.setattr("builtins.input", lambda: next(inputs))
        monkeypatch.setattr("liquid_ascii.modes.chat.ChatSession", lambda **kw: fake_session)
        monkeypatch.setattr("liquid_ascii.modes.chat.create_tts_engine", lambda **kw: fake_tts)
        monkeypatch.setattr("liquid_ascii.modes.chat.AudioPlayer", lambda: fake_player)
        monkeypatch.setattr("liquid_ascii.modes.chat.Display", lambda **kw: fake_display)
        monkeypatch.setattr(
            "liquid_ascii.modes.chat.create_head_renderer",
            lambda *a, **kw: (fake_head, fake_raymarcher),
        )

        await run_chat_mode(
            character="robot",
            fps=100.0,
            enable_voice=True,
            tts_backend="espeak",
        )

        # Waveform sampler drove mouth animation even with empty word_timings
        assert fake_head.set_mouth.call_count == 2
        fake_player.stop.assert_called()
        fake_tts.cleanup.assert_called_once()
        assert len(EFFECT_PRESETS) == 6


class TestDemoAndSpeakModes:
    @pytest.mark.parametrize("animate_mode", ["idle", "expressions", "talk", "morph"])
    def test_run_demo_mode_all_animate_modes(self, animate_mode: str, monkeypatch):
        from liquid_ascii.modes.demo import run_demo_mode

        rendered_frames = []

        class _FakeDisplay:
            def __init__(self, target_fps: float = 20.0):
                self.target_fps = target_fps
                self._frame_time = 1.0 / target_fps
                self.term = MagicMock()

            def get_size(self):
                return (40, 20)

            def set_color_scheme(self, _name: str):
                pass

            def set_rainbow(self, mode: str = "horizontal"):
                pass

            def run_loop(self, update_fn, **_kw):
                for _ in range(4):
                    res = update_fn(0.04)
                    if res is None:
                        break
                    rendered_frames.append(res)

        monkeypatch.setattr("liquid_ascii.modes.demo.Display", _FakeDisplay)
        run_demo_mode(
            character="robot",
            quality="low",
            animate_mode=animate_mode,
            duration=0.1,
        )
        assert len(rendered_frames) >= 2

    def test_run_static_mode_renders_to_stdout(self, monkeypatch, capsys):
        from liquid_ascii.modes.demo import run_static_mode

        fake_head = MagicMock()
        fake_rm = MagicMock()
        fake_rm.render_head.return_value = "@@@FRAME@@@"
        monkeypatch.setattr(
            "liquid_ascii.modes.demo.create_head_renderer",
            lambda *a, **kw: (fake_head, fake_rm),
        )
        run_static_mode(character="cat", expression="happy", quality="low")
        assert "@@@FRAME@@@" in capsys.readouterr().out
        fake_head.set_expression.assert_called_once_with("happy", duration=0.0)

    @pytest.mark.asyncio
    async def test_run_speak_stdin_and_tutor_modes(self, tmp_path: Path, monkeypatch):
        import io

        from liquid_ascii.modes.speak import run_speak_mode, run_stdin_mode, run_tutor_mode

        audio_path = tmp_path / "line.wav"
        audio_path.write_bytes(b"RIFF")

        fake_tts = MagicMock()
        fake_tts.synthesize = AsyncMock(
            return_value=TTSResult(audio_path=audio_path, duration=0.2, text="hi", voice="v")
        )
        fake_tts.cleanup = MagicMock()

        def _make_player():
            p = MagicMock()
            p.load_file.return_value = 0.2
            p.get_audio_samples.return_value = (np.ones(3200, dtype=np.float32) * 0.4, 16000)
            p.is_playing.side_effect = [True, False]
            p.get_position.return_value = 0.05
            return p

        fake_display = MagicMock()
        fake_display.get_size.return_value = (40, 20)
        fake_display.wait_for_frame.return_value = 0.05

        fake_head = MagicMock()
        fake_head.default_voice = "en-US-AriaNeural"
        fake_rm = MagicMock()
        fake_rm.render_head.return_value = "frame"

        monkeypatch.setattr("liquid_ascii.modes.speak.create_tts_engine", lambda **kw: fake_tts)
        monkeypatch.setattr("liquid_ascii.modes.speak.AudioPlayer", _make_player)
        monkeypatch.setattr("liquid_ascii.modes.speak.Display", lambda **kw: fake_display)
        monkeypatch.setattr(
            "liquid_ascii.modes.speak.create_head_renderer",
            lambda *a, **kw: (fake_head, fake_rm),
        )
        monkeypatch.setattr("liquid_ascii.modes.speak.asyncio.sleep", AsyncMock())

        # 1. Speak mode
        await run_speak_mode(
            "Hello there", character="default", expression="happy", tts_backend="espeak"
        )
        assert fake_display.render_frame.call_count == 1
        fake_tts.cleanup.assert_called_once()

        # 2. Stdin mode (plain text + JSON line)
        monkeypatch.setattr(
            "liquid_ascii.modes.speak.sys.stdin",
            io.StringIO('Plain line\n{"text": "JSON line", "expression": "surprised"}\n\n'),
        )
        await run_stdin_mode(character="default", tts_backend="espeak")
        assert fake_display.render_frame.call_count == 3

        # 3. Tutor mode
        lesson = tmp_path / "lesson.md"
        lesson.write_text("# Title\n\nFirst paragraph to read.\n", encoding="utf-8")
        await run_tutor_mode(str(lesson), character="default", tts_backend="espeak")
        assert fake_display.render_frame.call_count >= 4
