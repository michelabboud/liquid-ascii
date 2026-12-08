"""Speech, audio playback, stdin streaming, and tutor execution modes."""

import asyncio
import json
import sys
from pathlib import Path

from ..audio import AudioLipSyncSampler, AudioPlayer, create_tts_engine
from ..model import CharacterHead
from ..terminal import PRESET_SCHEMES, Display
from ..tutor import TextTutor
from .common import calculate_optimal_resolution, create_head_renderer


async def _play_audio_with_lipsync(
    audio_path: Path,
    head: CharacterHead,
    raymarcher,
    display: Display,
    color_scheme: str = "default",
    wireframe: bool = False,
    edge_char: str = "#",
    edge_threshold: float = 0.5,
    edge_thickness: int = 1,
    status_prefix: str = "Speaking",
    use_emojis: bool = False,
):
    """Play an audio file while animating the head with frame-accurate waveform lip sync."""
    player = AudioPlayer()
    duration = player.load_file(audio_path)
    samples, sr = player.get_audio_samples()
    sampler = AudioLipSyncSampler(samples, sr)
    scheme_obj = PRESET_SCHEMES.get(color_scheme, PRESET_SCHEMES["default"])

    try:
        player.play()
        while player.is_playing():
            dt = display.wait_for_frame()
            t = player.get_position()

            shape = sampler.sample(t)
            head.set_mouth(shape.mouth_openness, shape.mouth_width, shape.lip_pucker)
            head.update(dt)

            frame = raymarcher.render_head(
                head,
                color_scheme=None if wireframe else scheme_obj,
                use_emojis=use_emojis,
                use_edges=False,
                wireframe=wireframe,
                edge_char=edge_char,
                edge_threshold=edge_threshold,
                edge_thickness=edge_thickness,
            )
            status = f"{status_prefix}... {t:.1f}s / {duration:.1f}s"
            display.render_frame(frame, status_text=status)
    finally:
        player.stop()


async def run_speak_mode(
    text: str,
    character: str = "default",
    color_scheme: str = "default",
    voice: str | None = None,
    expression: str | None = None,
    quality: str = "medium",
    wireframe: bool = False,
    edge_char: str = "#",
    edge_threshold: float = 0.5,
    edge_thickness: int = 1,
    lighting: str = "default",
    ramp: str = "standard",
    cel_shading: bool = False,
    cel_bands: int = 3,
    use_opencl: bool = False,
    opencl_device_index: int | None = None,
    tts_backend: str = "edge",
    tts_url: str | None = None,
    tts_model: str | None = None,
    tts_api_key: str | None = None,
    use_emojis: bool = False,
):
    """
    Run speaking mode - head speaks given text using any configured TTS backend
    and frame-accurate waveform lip sync.
    """
    display = Display(target_fps=24.0)
    terminal_width, terminal_height = display.get_size()
    width, height = calculate_optimal_resolution(
        terminal_width, terminal_height, max_width=96, max_height=48
    )

    head, raymarcher = create_head_renderer(
        width,
        height,
        character,
        quality,
        ramp=ramp,
        lighting=lighting,
        cel_shading=cel_shading,
        cel_bands=cel_bands,
        use_opencl=use_opencl,
        opencl_device_index=opencl_device_index,
    )

    if expression:
        head.set_expression(expression)

    display.set_color_scheme(color_scheme)

    if voice is None and tts_backend == "edge":
        voice = head.default_voice
        print(f"Using default voice for {character}: {voice}")

    tts = create_tts_engine(
        backend=tts_backend,
        voice=voice,
        url=tts_url,
        model=tts_model,
        api_key=tts_api_key,
    )

    print(f"Synthesizing speech with '{tts_backend}'...")
    result = await tts.synthesize(text)
    print(f"Audio duration: {result.duration:.1f}s")

    display.clear()
    display.hide_cursor()
    try:
        await _play_audio_with_lipsync(
            result.audio_path,
            head,
            raymarcher,
            display,
            color_scheme=color_scheme,
            wireframe=wireframe,
            edge_char=edge_char,
            edge_threshold=edge_threshold,
            edge_thickness=edge_thickness,
            status_prefix=f"Speaking ({tts_backend})",
            use_emojis=use_emojis,
        )
    finally:
        display.show_cursor()
        tts.cleanup()


async def run_speak_audio_mode(
    audio_file: str,
    character: str = "default",
    color_scheme: str = "default",
    expression: str | None = None,
    quality: str = "medium",
    wireframe: bool = False,
    edge_char: str = "#",
    edge_threshold: float = 0.5,
    edge_thickness: int = 1,
    lighting: str = "default",
    ramp: str = "standard",
    cel_shading: bool = False,
    cel_bands: int = 3,
    use_opencl: bool = False,
    opencl_device_index: int | None = None,
    use_emojis: bool = False,
):
    """Play any WAV/MP3/OGG audio file with real-time waveform lip sync."""
    path = Path(audio_file)
    if not path.exists():
        print(f"Error: audio file not found: {path}", file=sys.stderr)
        return

    display = Display(target_fps=24.0)
    terminal_width, terminal_height = display.get_size()
    width, height = calculate_optimal_resolution(
        terminal_width, terminal_height, max_width=96, max_height=48
    )

    head, raymarcher = create_head_renderer(
        width,
        height,
        character,
        quality,
        ramp=ramp,
        lighting=lighting,
        cel_shading=cel_shading,
        cel_bands=cel_bands,
        use_opencl=use_opencl,
        opencl_device_index=opencl_device_index,
    )
    if expression:
        head.set_expression(expression)
    display.set_color_scheme(color_scheme)

    display.clear()
    display.hide_cursor()
    try:
        await _play_audio_with_lipsync(
            path,
            head,
            raymarcher,
            display,
            color_scheme=color_scheme,
            wireframe=wireframe,
            edge_char=edge_char,
            edge_threshold=edge_threshold,
            edge_thickness=edge_thickness,
            status_prefix=f"Playing {path.name}",
            use_emojis=use_emojis,
        )
    finally:
        display.show_cursor()


async def run_stdin_mode(
    character: str = "default",
    color_scheme: str = "default",
    voice: str | None = None,
    expression: str | None = None,
    quality: str = "medium",
    lighting: str = "default",
    ramp: str = "standard",
    cel_shading: bool = False,
    cel_bands: int = 3,
    tts_backend: str = "edge",
    tts_url: str | None = None,
    tts_model: str | None = None,
    tts_api_key: str | None = None,
):
    """
    Read lines from stdin (plain text or JSON `{"text": "...", "expression": "..."}`)
    and speak each line live with lip sync.
    """
    display = Display(target_fps=24.0)
    terminal_width, terminal_height = display.get_size()
    width, height = calculate_optimal_resolution(
        terminal_width, terminal_height, max_width=96, max_height=48
    )

    head, raymarcher = create_head_renderer(
        width,
        height,
        character,
        quality,
        ramp=ramp,
        lighting=lighting,
        cel_shading=cel_shading,
        cel_bands=cel_bands,
    )
    if expression:
        head.set_expression(expression)
    display.set_color_scheme(color_scheme)

    if voice is None and tts_backend == "edge":
        voice = head.default_voice

    tts = create_tts_engine(
        backend=tts_backend,
        voice=voice,
        url=tts_url,
        model=tts_model,
        api_key=tts_api_key,
    )

    display.clear()
    display.hide_cursor()
    try:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            text = line
            if line.startswith("{"):
                try:
                    obj = json.loads(line)
                    text = str(obj.get("text", "")).strip()
                    if obj.get("expression"):
                        head.set_expression(str(obj["expression"]))
                    if obj.get("character"):
                        head = CharacterHead(character_name=str(obj["character"]))
                except Exception:
                    pass
            if not text:
                continue

            result = await tts.synthesize(text)
            await _play_audio_with_lipsync(
                result.audio_path,
                head,
                raymarcher,
                display,
                color_scheme=color_scheme,
                status_prefix=text[:36],
            )
    finally:
        display.show_cursor()
        tts.cleanup()


async def run_tutor_mode(
    file_path: str,
    character: str = "default",
    color_scheme: str = "default",
    voice: str | None = None,
    expression: str | None = None,
    quality: str = "medium",
    wireframe: bool = False,
    edge_char: str = "#",
    edge_threshold: float = 0.5,
    edge_thickness: int = 1,
    lighting: str = "default",
    ramp: str = "standard",
    cel_shading: bool = False,
    cel_bands: int = 3,
    use_opencl: bool = False,
    opencl_device_index: int | None = None,
    tts_backend: str = "edge",
    tts_url: str | None = None,
    tts_model: str | None = None,
    tts_api_key: str | None = None,
):
    """Run tutor mode - read and explain a text/markdown file with waveform lip sync."""
    display = Display(target_fps=24.0)
    terminal_width, terminal_height = display.get_size()
    width, height = calculate_optimal_resolution(
        terminal_width, terminal_height, max_width=96, max_height=48
    )

    head, raymarcher = create_head_renderer(
        width,
        height,
        character,
        quality,
        ramp=ramp,
        lighting=lighting,
        cel_shading=cel_shading,
        cel_bands=cel_bands,
        use_opencl=use_opencl,
        opencl_device_index=opencl_device_index,
    )

    if expression:
        head.set_expression(expression)

    display.set_color_scheme(color_scheme)

    if voice is None and tts_backend == "edge":
        voice = head.default_voice
        print(f"Using default voice for {character}: {voice}")

    tutor = TextTutor()
    segments = tutor.load_file(Path(file_path))

    print(f"Loaded {len(segments)} segments from {file_path}")
    print(f"Estimated duration: {tutor.get_estimated_duration():.0f}s")
    print("Starting in 2 seconds...")
    await asyncio.sleep(2)

    tts = create_tts_engine(
        backend=tts_backend,
        voice=voice,
        url=tts_url,
        model=tts_model,
        api_key=tts_api_key,
    )

    display.clear()
    display.hide_cursor()

    try:
        for idx, segment in enumerate(segments):
            progress_current, progress_total = idx + 1, len(segments)
            result = await tts.synthesize(segment.text)
            text_preview = segment.text[:40] + "..." if len(segment.text) > 40 else segment.text
            await _play_audio_with_lipsync(
                result.audio_path,
                head,
                raymarcher,
                display,
                color_scheme=color_scheme,
                wireframe=wireframe,
                edge_char=edge_char,
                edge_threshold=edge_threshold,
                edge_thickness=edge_thickness,
                status_prefix=f"[{progress_current}/{progress_total}] {text_preview}",
            )

            if segment.pause_after > 0:
                await asyncio.sleep(segment.pause_after)

        print("\nTutoring complete!")

    finally:
        display.show_cursor()
        tts.cleanup()
