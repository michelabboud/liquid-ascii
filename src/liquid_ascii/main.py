"""
Liquid ASCII Art Animation - Compatibility Entry Point

Re-exports the CLI entry point (`main`, `build_parser`) and execution mode
runners from `liquid_ascii.cli` and `liquid_ascii.modes`.
"""

from .cli import _apply_config_defaults, build_parser, main
from .modes import (
    EFFECT_PRESETS,
    _play_audio_with_lipsync,
    calculate_optimal_resolution,
    create_head_renderer,
    run_chat_mode,
    run_demo_mode,
    run_speak_audio_mode,
    run_speak_mode,
    run_static_mode,
    run_stdin_mode,
    run_tutor_mode,
    setup_effects_from_args,
)

__all__ = [
    "EFFECT_PRESETS",
    "_apply_config_defaults",
    "_play_audio_with_lipsync",
    "build_parser",
    "calculate_optimal_resolution",
    "create_head_renderer",
    "main",
    "run_chat_mode",
    "run_demo_mode",
    "run_speak_audio_mode",
    "run_speak_mode",
    "run_static_mode",
    "run_stdin_mode",
    "run_tutor_mode",
    "setup_effects_from_args",
]


if __name__ == "__main__":
    main()
