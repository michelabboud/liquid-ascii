"""Command-line argument parsing, configuration merging, and mode dispatch."""

import argparse
import asyncio
import sys
from pathlib import Path

from .audio import EdgeTTSEngine
from .config import (
    AppConfig,
    CharacterConfig,
    ChatConfig,
    EffectsConfig,
    RenderConfig,
    find_config_file,
    list_presets,
    load_config,
    load_preset,
    save_preset,
)
from .modes import (
    EFFECT_PRESETS,
    calculate_optimal_resolution,
    run_chat_mode,
    run_demo_mode,
    run_speak_audio_mode,
    run_speak_mode,
    run_static_mode,
    run_stdin_mode,
    run_tutor_mode,
    setup_effects_from_args,
)
from .terminal import PRESET_SCHEMES, Display


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="Liquid ASCII - Terminal-based 3D animated talking head",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  liquid-ascii                          # Run demo mode
  liquid-ascii --speak "Hello world!"   # Speak text
  liquid-ascii --tutor README.md        # Tutor mode with a file
  liquid-ascii --character robot        # Use robot character
  liquid-ascii --rainbow horizontal     # Rainbow colors
  liquid-ascii --scheme neon            # Use neon color scheme

Characters: default, round, tall, wide, robot, cute, alien, cat, dog, baby, elder, skull, monster, cyclops, fish, square
Color schemes: default, pale, dark, robot, alien, ghost, sunset, ocean, neon, monochrome
Rainbow modes: horizontal, vertical, radial, diagonal, wave, time
        """,
    )

    parser.add_argument("--speak", "-s", type=str, help="Text to speak with lip sync")
    parser.add_argument(
        "--speak-audio",
        type=str,
        metavar="FILE",
        help="Play any WAV/MP3/OGG audio file with real-time waveform lip sync",
    )
    parser.add_argument(
        "--stdin",
        action="store_true",
        help="Read text (or JSON lines with text/expression/character) from stdin and speak live",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Start HTTP/WebSocket TTS & WebGL lip-sync server (serves webgl/ + /api/speak + /ws)",
    )
    parser.add_argument(
        "--host", type=str, default="127.0.0.1", help="Server bind host (default: 127.0.0.1)"
    )
    parser.add_argument("--port", type=int, default=8765, help="Server bind port (default: 8765)")
    parser.add_argument(
        "--play-locally",
        action="store_true",
        help="In --serve mode, also play synthesized audio on host speakers",
    )
    parser.add_argument(
        "--allow-tts-override",
        action="store_true",
        help="In --serve mode, allow HTTP callers on /api/speak to override TTS backend/url/model/api_key",
    )
    parser.add_argument(
        "--tts-backend",
        type=str,
        choices=["edge", "openai", "elevenlabs", "espeak", "piper"],
        default="edge",
        help="TTS engine: edge (default), openai (OpenAI/Kokoro/compatible), elevenlabs, espeak (local), piper (local)",
    )
    parser.add_argument(
        "--tts-url",
        type=str,
        default=None,
        help="Custom base URL for OpenAI-compatible TTS server (e.g., http://localhost:8880/v1)",
    )
    parser.add_argument(
        "--tts-model",
        type=str,
        default=None,
        help="TTS model name (e.g., tts-1, kokoro, eleven_multilingual_v2, or /path/to/piper.onnx)",
    )
    parser.add_argument(
        "--tts-api-key",
        type=str,
        default=None,
        help="API key override for OpenAI / ElevenLabs TTS",
    )
    parser.add_argument("--tutor", "-t", type=str, help="Path to text/markdown file to read aloud")
    parser.add_argument(
        "--character",
        "-c",
        type=str,
        default="default",
        help="Character preset (default, round, tall, wide, robot, cute, alien, cat, dog, baby, elder, skull, monster, cyclops, fish, square)",
    )
    parser.add_argument(
        "--expression",
        "-e",
        type=str,
        help="Facial expression (neutral, happy, sad, angry, surprised, confused, tired, wink, thinking, excited, skeptical)",
    )
    parser.add_argument("--scheme", type=str, default="default", help="Color scheme name")
    parser.add_argument(
        "--ramp",
        type=str,
        default="standard",
        help="ASCII ramp style (standard, unicode, stars, circles, faces, hearts, nature, etc.)",
    )
    parser.add_argument(
        "--emojis",
        action="store_true",
        help="Use emoji characters for eyes, pupils, and mouth (⚪⚫🔴)",
    )
    parser.add_argument(
        "--no-utf8",
        action="store_true",
        help="Disable UTF-8 enhanced characters (use basic ASCII only)",
    )
    parser.add_argument(
        "--edges",
        action="store_true",
        default=True,
        help="Enable edge detection for sharper feature boundaries (default: ON)",
    )
    parser.add_argument(
        "--no-edges",
        action="store_true",
        help="Disable edge detection",
    )
    parser.add_argument(
        "--edge-intensity",
        type=float,
        default=0.8,
        help="Edge contrast boost intensity 0-1 (default: 0.8)",
    )
    parser.add_argument(
        "--rainbow",
        "-r",
        type=str,
        help="Rainbow mode (horizontal, vertical, radial, diagonal, wave)",
    )
    parser.add_argument(
        "--voice",
        "-v",
        type=str,
        default=None,
        help="TTS voice name (default: auto-select based on character)",
    )
    parser.add_argument("--fps", type=float, default=30.0, help="Target FPS (default: 30)")
    parser.add_argument(
        "--duration",
        "-d",
        type=float,
        default=None,
        help="Duration in seconds for demo mode (default: run until interrupted)",
    )
    parser.add_argument(
        "--quality",
        "-q",
        type=str,
        choices=["low", "medium", "high", "ultra", "auto"],
        default="high",
        help="Rendering quality (low=16 steps, medium=32, high=50, ultra=80, auto=adaptive) (default: high)",
    )
    parser.add_argument(
        "--opencl",
        action="store_true",
        help="Use OpenCL GPU acceleration (10-30x faster, requires pyopencl)",
    )
    parser.add_argument(
        "--opencl-device",
        type=int,
        default=None,
        help="OpenCL device index (use --list-opencl to see devices)",
    )
    parser.add_argument(
        "--list-opencl",
        action="store_true",
        help="List available OpenCL devices and exit",
    )
    parser.add_argument(
        "--interactive",
        "-i",
        action="store_true",
        help="Enable interactive keyboard controls (arrow keys, expressions, etc.)",
    )
    parser.add_argument("--static", action="store_true", help="Render single static frame")
    parser.add_argument(
        "--animate",
        type=str,
        choices=["idle", "expressions", "talk", "morph"],
        default="idle",
        help="Animation mode for demo playback: idle (3D sway/blink), expressions (cycle emotions), talk (lip-sync showcase), morph (liquid-morph between characters)",
    )
    parser.add_argument(
        "--morph",
        action="store_true",
        help="Shortcut for --animate morph (liquid-morph between 3D characters)",
    )
    parser.add_argument("--list-voices", action="store_true", help="List available TTS voices")
    parser.add_argument("--list-schemes", action="store_true", help="List available color schemes")
    parser.add_argument(
        "--list-expressions", action="store_true", help="List available facial expressions"
    )
    parser.add_argument(
        "--list-character-voices", action="store_true", help="List character-to-voice mappings"
    )
    parser.add_argument("--chat", action="store_true", help="Enable interactive chat mode with LLM")
    parser.add_argument(
        "--llm-backend",
        type=str,
        choices=["ollama", "openai"],
        default="ollama",
        help="LLM backend to use (default: ollama)",
    )
    parser.add_argument(
        "--llm-model",
        type=str,
        default=None,
        help="LLM model name (default: llama3.2:latest for ollama, gpt-4o-mini for openai)",
    )
    parser.add_argument(
        "--chat-voice",
        action="store_true",
        help="Enable voice output in chat mode (AI speaks responses with lip sync)",
    )
    parser.add_argument(
        "--list-llm-backends", action="store_true", help="List available LLM backends"
    )

    # Visual Effects
    parser.add_argument("--particles", action="store_true", help="Enable particle system effect")
    parser.add_argument(
        "--max-particles", type=int, default=50, help="Maximum number of particles (default: 50)"
    )
    parser.add_argument("--trails", action="store_true", help="Enable motion trail effect")
    parser.add_argument(
        "--trail-length", type=int, default=5, help="Motion trail length in frames (default: 5)"
    )
    parser.add_argument("--glitch", action="store_true", help="Enable glitch/distortion effect")
    parser.add_argument(
        "--glitch-intensity",
        type=float,
        default=0.1,
        help="Glitch effect intensity 0-1 (default: 0.1)",
    )
    parser.add_argument("--scanlines", action="store_true", help="Enable CRT scanline effect")
    parser.add_argument(
        "--scanline-intensity",
        type=float,
        default=0.5,
        help="Scanline intensity 0-1 (default: 0.5)",
    )
    parser.add_argument(
        "--matrix-rain", action="store_true", help="Enable Matrix-style falling rain effect"
    )
    parser.add_argument(
        "--matrix-density", type=float, default=0.3, help="Matrix rain density 0-1 (default: 0.3)"
    )
    parser.add_argument(
        "--depth-of-field", action="store_true", help="Enable depth-of-field blur effect"
    )
    parser.add_argument(
        "--dof-focus", type=float, default=3.5, help="Depth-of-field focus distance (default: 3.5)"
    )
    parser.add_argument(
        "--dof-strength",
        type=float,
        default=0.5,
        help="Depth-of-field blur strength 0-1 (default: 0.5)",
    )
    parser.add_argument(
        "--effect-preset",
        type=str,
        choices=["cyberpunk", "matrix", "retro", "glitchy", "minimal", "showcase"],
        help="Apply preset effect combination",
    )
    parser.add_argument(
        "--list-effect-presets", action="store_true", help="List available effect presets"
    )

    # Rendering Modes
    parser.add_argument(
        "--wireframe",
        action="store_true",
        help="Enable wireframe/edge-only rendering mode for clearer character outlines",
    )
    parser.add_argument(
        "--edge-char",
        type=str,
        default="#",
        help="Character to use for wireframe edges (default: #)",
    )
    parser.add_argument(
        "--edge-threshold",
        type=float,
        default=0.5,
        help="Edge detection sensitivity 0-2, higher = more edges (default: 0.5)",
    )
    parser.add_argument(
        "--edge-thickness",
        type=int,
        default=1,
        help="Edge thickness in pixels (default: 1)",
    )
    parser.add_argument(
        "--lighting",
        type=str,
        choices=[
            "default",
            "dramatic",
            "soft",
            "metallic",
            "flat",
            "noir",
            "cartoon",
            "subsurface",
        ],
        default="default",
        help="Lighting preset for visual style (default: default)",
    )
    parser.add_argument(
        "--list-lighting",
        action="store_true",
        help="List available lighting presets",
    )
    parser.add_argument(
        "--cel-shading",
        action="store_true",
        help="Enable cel-shading/toon style (posterized lighting)",
    )
    parser.add_argument(
        "--cel-bands",
        type=int,
        default=3,
        help="Number of lighting bands for cel-shading (2-8, default: 3)",
    )

    # Configuration
    parser.add_argument(
        "--config", type=str, metavar="PATH", help="Load configuration from file (.yaml/.json)"
    )
    parser.add_argument(
        "--preset", type=str, metavar="NAME", help="Load configuration preset by name"
    )
    parser.add_argument(
        "--save-preset", type=str, metavar="NAME", help="Save current configuration as preset"
    )
    parser.add_argument(
        "--list-presets", action="store_true", help="List available configuration presets"
    )

    return parser


def _handle_info_commands(args: argparse.Namespace) -> bool:
    """Handle read-only `--list-*` CLI flags. Returns True if handled."""
    if args.list_schemes:
        print("Available color schemes:")
        for name in PRESET_SCHEMES:
            print(f"  - {name}")
        return True

    if args.list_lighting:
        from .renderer import LIGHTING_PRESETS

        print("Available lighting presets:")
        for name, preset in LIGHTING_PRESETS.items():
            print(f"  - {name:12} {preset['description']}")
        return True

    if args.list_voices:

        async def list_voices():
            tts = EdgeTTSEngine()
            voices = await tts.list_voices()
            print(f"Available voices ({len(voices)}):")
            for v in voices[:30]:
                print(f"  {v.short_name}: {v.name} ({v.gender}, {v.locale})")
            if len(voices) > 30:
                print(f"  ... and {len(voices) - 30} more")
            tts.cleanup()

        asyncio.run(list_voices())
        return True

    if args.list_expressions:
        from .model import EXPRESSIONS

        print("Available facial expressions:")
        for name, expr in EXPRESSIONS.items():
            print(f"  - {name:12} (duration: {expr.duration:.1f}s)")
        return True

    if args.list_character_voices:
        from .model import CharacterHead

        print("Character-to-Voice Mappings:")
        print("=" * 70)
        voices = CharacterHead.get_all_character_voices()
        for char, voice in voices.items():
            print(f"  {char:12} → {voice}")
        print()
        print("Note: Voices are auto-selected unless you specify --voice")
        print(
            "      To override: ./dev.sh run --speak 'text' --character cat --voice en-US-GuyNeural"
        )
        return True

    if args.list_opencl:
        from .renderer.opencl.cl_renderer import list_opencl_devices

        devices = list_opencl_devices()
        if not devices:
            print("No OpenCL devices found.")
            print()
            print("Install PyOpenCL: pip install pyopencl")
            return True

        print("Available OpenCL Devices:")
        print("=" * 70)
        for p_idx, d_idx, platform, device, dev_type in devices:
            print(f"  [{p_idx}:{d_idx}] {device}")
            print(f"         Platform: {platform}")
            print(f"         Type: {dev_type}")
            print()
        print("Use --opencl-device <index> to select a specific device")
        print("Example: ./dev.sh run --opencl --opencl-device 0")
        return True

    if args.list_llm_backends:
        from .chat import list_available_backends

        print("Checking available LLM backends...")
        print()
        available = list_available_backends()
        if available:
            print(f"Available backends: {', '.join(available)}")
            print()
            for backend in available:
                if backend == "ollama":
                    print("  [ollama]")
                    print("    - Local LLM inference")
                    print("    - Install: https://ollama.ai")
                    print("    - Default model: llama3.2:latest")
                elif backend == "openai":
                    print("  [openai]")
                    print("    - OpenAI API")
                    print("    - Requires: OPENAI_API_KEY environment variable")
                    print("    - Default model: gpt-4o-mini")
        else:
            print("No LLM backends available.")
            print()
            print("To use chat mode, you need either:")
            print("  1. Ollama: Install from https://ollama.ai")
            print("  2. OpenAI: Set OPENAI_API_KEY environment variable")
        return True

    if args.list_effect_presets:
        print("Available effect presets:")
        print("=" * 70)
        for name, preset in EFFECT_PRESETS.items():
            print(f"  {name:12} - {preset['description']}")
            print(f"               Effects: {', '.join(preset['effects'].keys())}")
        print()
        print("Usage: ./dev.sh run --effect-preset <preset-name>")
        print("       ./dev.sh run --effect-preset cyberpunk")
        return True

    if args.list_presets:
        print("Available configuration presets:")
        print("=" * 70)
        presets = list_presets()
        if presets:
            for preset_info in presets:
                print(f"  {preset_info['name']:12} - {preset_info['description']}")
            print()
            print("Usage: ./dev.sh run --preset <preset-name>")
            print("       ./dev.sh run --preset my-config")
        else:
            print("  No presets found.")
            print()
            print("Create a preset with: ./dev.sh run --save-preset <name>")
        return True

    return False


def _apply_config_defaults(
    args: argparse.Namespace,
    config: AppConfig,
    argv: list[str] | None = None,
) -> argparse.Namespace:
    """Apply loaded config/preset values whenever the corresponding CLI flag was not passed."""
    raw_argv = sys.argv[1:] if argv is None else argv
    argv_flags = set(raw_argv)

    def _flag_passed(*flags: str) -> bool:
        return any(f in argv_flags or any(a.startswith(f"{f}=") for a in argv_flags) for f in flags)

    if not _flag_passed("--character", "-c") and config.character.character:
        args.character = config.character.character
    if not _flag_passed("--expression", "-e") and config.character.expression:
        args.expression = config.character.expression
    if not _flag_passed("--voice", "-v") and config.character.voice:
        args.voice = config.character.voice
    if not _flag_passed("--quality", "-q") and config.render.quality:
        args.quality = config.render.quality
    if not _flag_passed("--fps") and config.render.fps:
        args.fps = config.render.fps
    if not _flag_passed("--scheme") and config.render.color_scheme:
        args.scheme = config.render.color_scheme
    if not _flag_passed("--rainbow", "-r") and config.render.rainbow_mode:
        args.rainbow = config.render.rainbow_mode
    if not _flag_passed("--llm-backend") and config.chat.llm_backend:
        args.llm_backend = config.chat.llm_backend
    if not _flag_passed("--llm-model") and config.chat.llm_model:
        args.llm_model = config.chat.llm_model
    if not _flag_passed("--chat-voice") and config.chat.enable_voice:
        args.chat_voice = config.chat.enable_voice
    if not _flag_passed("--particles") and config.effects.particles:
        args.particles = True
        args.max_particles = config.effects.max_particles
    if not _flag_passed("--trails") and config.effects.trails:
        args.trails = True
        args.trail_length = config.effects.trail_length
    if not _flag_passed("--glitch") and config.effects.glitch:
        args.glitch = True
        args.glitch_intensity = config.effects.glitch_intensity
    if not _flag_passed("--scanlines") and config.effects.scanlines:
        args.scanlines = True
        args.scanline_intensity = config.effects.scanline_intensity
    if not _flag_passed("--matrix-rain") and config.effects.matrix_rain:
        args.matrix_rain = True
        args.matrix_density = config.effects.matrix_density
    if not _flag_passed("--depth-of-field") and config.effects.depth_of_field:
        args.depth_of_field = True
        args.dof_focus = config.effects.dof_focus
        args.dof_strength = config.effects.dof_strength

    return args


def main(argv: list[str] | None = None):
    """Main CLI entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if _handle_info_commands(args):
        return

    # 1. Load configuration from explicit path or auto-discovery
    config = AppConfig()
    if args.config:
        config_path = Path(args.config)
        try:
            loaded_config = load_config(config_path)
            if loaded_config:
                config = config.merge(loaded_config)
                print(f"Loaded config from: {config_path}")
        except Exception as e:
            print(f"Error loading config: {e}", file=sys.stderr)
            return
    else:
        config_path = find_config_file()
        if config_path:
            try:
                loaded_config = load_config(config_path)
                if loaded_config:
                    config = config.merge(loaded_config)
                    print(f"Loaded config from: {config_path}")
            except Exception as e:
                print(f"Warning: Error loading config from {config_path}: {e}", file=sys.stderr)

    # 2. Load from preset if specified (overrides config file)
    if args.preset:
        try:
            preset_config = load_preset(args.preset)
            config = config.merge(preset_config)
            print(f"Loaded preset: {args.preset}")
        except FileNotFoundError:
            print(f"Error: Preset not found: {args.preset}", file=sys.stderr)
            return
        except Exception as e:
            print(f"Error loading preset: {e}", file=sys.stderr)
            return

    # 3. Apply loaded config/preset defaults where CLI flags were omitted
    _apply_config_defaults(args, config, argv=argv)

    # 4. Handle --save-preset and exit
    if args.save_preset:
        save_cfg = AppConfig(
            render=RenderConfig(
                quality=args.quality,
                fps=args.fps,
                color_scheme=args.scheme,
                rainbow_mode=args.rainbow,
            ),
            character=CharacterConfig(
                character=args.character,
                expression=args.expression,
                voice=args.voice,
            ),
            effects=EffectsConfig(
                particles=args.particles,
                max_particles=args.max_particles,
                trails=args.trails,
                trail_length=args.trail_length,
                glitch=args.glitch,
                glitch_intensity=args.glitch_intensity,
                scanlines=args.scanlines,
                scanline_intensity=args.scanline_intensity,
                matrix_rain=args.matrix_rain,
                matrix_density=args.matrix_density,
                depth_of_field=args.depth_of_field,
                dof_focus=args.dof_focus,
                dof_strength=args.dof_strength,
            ),
            chat=ChatConfig(
                llm_backend=args.llm_backend if hasattr(args, "llm_backend") else "ollama",
                llm_model=args.llm_model if hasattr(args, "llm_model") else None,
                enable_voice=args.chat_voice if hasattr(args, "chat_voice") else False,
            ),
        )
        try:
            save_preset(args.save_preset, save_cfg)
            print(f"Preset saved: {args.save_preset}")
            return
        except Exception as e:
            print(f"Error saving preset: {e}", file=sys.stderr)
            return

    # 5. Dispatch execution mode
    if args.static:
        ramp = args.ramp if args.no_utf8 else ("standard" if args.ramp == "standard" else args.ramp)
        use_edges = not args.no_edges

        run_static_mode(
            args.character,
            expression=args.expression,
            quality=args.quality,
            color_scheme_name=args.scheme,
            ramp=ramp,
            use_emojis=args.emojis,
            use_edges=use_edges,
            edge_boost=args.edge_intensity,
            lighting=args.lighting,
            cel_shading=args.cel_shading,
            cel_bands=args.cel_bands,
            wireframe=args.wireframe,
            edge_char=args.edge_char,
            edge_threshold=args.edge_threshold,
            edge_thickness=args.edge_thickness,
            use_opencl=args.opencl,
            opencl_device_index=args.opencl_device,
        )
    elif args.chat:
        asyncio.run(
            run_chat_mode(
                character=args.character,
                color_scheme=args.scheme,
                fps=args.fps,
                quality=args.quality,
                llm_backend=args.llm_backend,
                llm_model=args.llm_model,
                enable_voice=args.chat_voice,
                voice=args.voice,
                lighting=args.lighting,
                use_opencl=args.opencl,
                opencl_device_index=args.opencl_device,
                tts_backend=args.tts_backend,
                tts_url=args.tts_url,
                tts_model=args.tts_model,
                tts_api_key=args.tts_api_key,
            )
        )
    elif args.serve:
        from .server import run_avatar_server

        asyncio.run(
            run_avatar_server(
                host=args.host,
                port=args.port,
                character=args.character,
                expression=args.expression or "neutral",
                tts_backend=args.tts_backend,
                tts_voice=args.voice,
                tts_url=args.tts_url,
                tts_model=args.tts_model,
                tts_api_key=args.tts_api_key,
                play_locally=args.play_locally,
                allow_backend_override=args.allow_tts_override,
            )
        )
    elif args.speak_audio:
        asyncio.run(
            run_speak_audio_mode(
                args.speak_audio,
                character=args.character,
                color_scheme=args.scheme,
                expression=args.expression,
                quality=args.quality,
                wireframe=args.wireframe,
                edge_char=args.edge_char,
                edge_threshold=args.edge_threshold,
                edge_thickness=args.edge_thickness,
                lighting=args.lighting,
                ramp=args.ramp,
                cel_shading=args.cel_shading,
                cel_bands=args.cel_bands,
                use_opencl=args.opencl,
                opencl_device_index=args.opencl_device,
                use_emojis=args.emojis,
            )
        )
    elif args.stdin:
        asyncio.run(
            run_stdin_mode(
                character=args.character,
                color_scheme=args.scheme,
                voice=args.voice,
                expression=args.expression,
                quality=args.quality,
                lighting=args.lighting,
                ramp=args.ramp,
                cel_shading=args.cel_shading,
                cel_bands=args.cel_bands,
                tts_backend=args.tts_backend,
                tts_url=args.tts_url,
                tts_model=args.tts_model,
                tts_api_key=args.tts_api_key,
            )
        )
    elif args.speak:
        asyncio.run(
            run_speak_mode(
                args.speak,
                character=args.character,
                color_scheme=args.scheme,
                voice=args.voice,
                expression=args.expression,
                quality=args.quality,
                wireframe=args.wireframe,
                edge_char=args.edge_char,
                edge_threshold=args.edge_threshold,
                edge_thickness=args.edge_thickness,
                lighting=args.lighting,
                ramp=args.ramp,
                cel_shading=args.cel_shading,
                cel_bands=args.cel_bands,
                use_opencl=args.opencl,
                opencl_device_index=args.opencl_device,
                tts_backend=args.tts_backend,
                tts_url=args.tts_url,
                tts_model=args.tts_model,
                tts_api_key=args.tts_api_key,
                use_emojis=args.emojis,
            )
        )
    elif args.tutor:
        asyncio.run(
            run_tutor_mode(
                args.tutor,
                character=args.character,
                color_scheme=args.scheme,
                voice=args.voice,
                expression=args.expression,
                quality=args.quality,
                wireframe=args.wireframe,
                edge_char=args.edge_char,
                edge_threshold=args.edge_threshold,
                edge_thickness=args.edge_thickness,
                lighting=args.lighting,
                ramp=args.ramp,
                cel_shading=args.cel_shading,
                cel_bands=args.cel_bands,
                use_opencl=args.opencl,
                opencl_device_index=args.opencl_device,
                tts_backend=args.tts_backend,
                tts_url=args.tts_url,
                tts_model=args.tts_model,
                tts_api_key=args.tts_api_key,
            )
        )
    else:
        display_temp = Display()
        terminal_width, terminal_height = display_temp.get_size()
        width, height = calculate_optimal_resolution(terminal_width, terminal_height)
        compositor = setup_effects_from_args(args, width, height)

        animate_mode = "morph" if args.morph else args.animate
        run_demo_mode(
            character=args.character,
            color_scheme=args.scheme,
            rainbow_mode=args.rainbow,
            fps=args.fps,
            expression=args.expression,
            interactive=args.interactive,
            quality=args.quality,
            compositor=compositor,
            duration=args.duration,
            wireframe=args.wireframe,
            edge_char=args.edge_char,
            edge_threshold=args.edge_threshold,
            edge_thickness=args.edge_thickness,
            lighting=args.lighting,
            ramp=args.ramp,
            cel_shading=args.cel_shading,
            cel_bands=args.cel_bands,
            use_opencl=args.opencl,
            opencl_device_index=args.opencl_device,
            animate_mode=animate_mode,
            use_emojis=args.emojis,
        )
