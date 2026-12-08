"""Interactive LLM chat execution mode with pluggable TTS and lip sync."""

import asyncio
from pathlib import Path

from ..audio import AudioLipSyncSampler, AudioPlayer, LipSyncGenerator, create_tts_engine
from ..chat import ChatSession, VoiceChatController, stream_with_voice
from ..model.visemes import VisemeController
from ..terminal import Display
from .common import calculate_optimal_resolution, create_head_renderer


async def run_chat_mode(
    character: str = "default",
    color_scheme: str = "default",
    fps: float = 15.0,
    quality: str = "high",
    llm_backend: str = "ollama",
    llm_model: str | None = None,
    enable_voice: bool = False,
    voice: str | None = None,
    lighting: str = "default",
    use_opencl: bool = False,
    opencl_device_index: int | None = None,
    tts_backend: str = "edge",
    tts_url: str | None = None,
    tts_model: str | None = None,
    tts_api_key: str | None = None,
):
    """
    Run interactive chat mode with LLM.

    Args:
        character: Character preset name
        color_scheme: Color scheme name
        fps: Target frames per second
        quality: Quality level
        llm_backend: LLM backend type
        llm_model: LLM model name (optional)
        enable_voice: Enable voice output with TTS and lip sync
        voice: TTS voice name (optional, defaults to character voice for edge)
        lighting: Lighting preset name
        use_opencl: Enable OpenCL GPU rendering
        opencl_device_index: OpenCL device index
        tts_backend: TTS engine backend name
        tts_url: Optional custom base URL for OpenAI-compatible TTS
        tts_model: Optional TTS model name/path
        tts_api_key: Optional API key for cloud TTS backends
    """
    print(f"Initializing chat mode with {character} character...")
    print(f"LLM Backend: {llm_backend}")

    backend_kwargs = {}
    if llm_model:
        backend_kwargs["model"] = llm_model

    try:
        chat_session = ChatSession(
            character_name=character,
            backend_type=llm_backend,
            backend_kwargs=backend_kwargs,
        )
    except Exception as e:
        print(f"Error initializing chat session: {e}")
        print()
        print("Troubleshooting:")
        if llm_backend == "ollama":
            print("  - Is Ollama installed and running?")
            print("  - Try: ollama serve")
            print("  - Download a model: ollama pull llama3.2")
        elif llm_backend == "openai":
            print("  - Is OPENAI_API_KEY environment variable set?")
            print("  - export OPENAI_API_KEY='your-key-here'")
        return

    display = Display(target_fps=fps)
    terminal_width, terminal_height = display.get_size()

    chat_ui_lines = 5
    available_height = terminal_height - chat_ui_lines
    width, height = calculate_optimal_resolution(terminal_width, available_height, margin=2)

    head, raymarcher = create_head_renderer(
        width,
        height,
        character,
        quality,
        lighting=lighting,
        use_opencl=use_opencl,
        opencl_device_index=opencl_device_index,
    )
    head.set_expression("neutral")
    display.set_color_scheme(color_scheme)

    voice_controller = None
    audio_player = None
    viseme_controller = None

    if enable_voice:
        if voice is None and tts_backend == "edge":
            voice = head.default_voice

        print(f"Voice Mode: Enabled (backend={tts_backend}, voice={voice or 'default'})")

        tts_engine = create_tts_engine(
            backend=tts_backend,
            voice=voice,
            url=tts_url,
            model=tts_model,
            api_key=tts_api_key,
        )
        voice_controller = VoiceChatController(tts_engine, voice=voice)
        audio_player = AudioPlayer()
        viseme_controller = VisemeController()

    print()
    print("=" * 70)
    print("CHAT MODE - Interactive Conversation")
    if enable_voice:
        print("(with Voice and Lip Sync)")
    print("=" * 70)
    print(f"Character: {character}")
    print(f"Personality: {chat_session.bot.personality.description}")
    if enable_voice:
        print(f"TTS Backend: {tts_backend} (Voice: {voice or 'default'})")
    print()
    print("Controls:")
    print("  - Type your message and press Enter")
    print("  - Type 'quit' or 'exit' to end")
    print("  - Type 'clear' to clear conversation history")
    print("=" * 70)
    print()

    conversation_log: list[str] = []

    def render_frame_with_chat():
        """Render head with chat UI overlay."""
        head.update(1.0 / fps)

        frame = raymarcher.render_head(head)
        lines = frame.split("\n")

        lines.append("-" * width)

        recent_messages = conversation_log[-3:]
        for msg in recent_messages:
            if len(msg) > width:
                msg = msg[: width - 3] + "..."
            lines.append(msg)

        while len(lines) < height + chat_ui_lines:
            lines.append("")

        return "\n".join(lines)

    running = True
    while running:
        try:
            frame = render_frame_with_chat()
            display.clear()
            print(frame)

            print("\nYou: ", end="", flush=True)
            user_input = input().strip()

            if not user_input:
                continue

            if user_input.lower() in ["quit", "exit"]:
                print("Goodbye!")
                break

            if user_input.lower() == "clear":
                chat_session.clear()
                conversation_log.clear()
                print("Conversation cleared.")
                continue

            conversation_log.append(f"You: {user_input}")

            head.set_expression("thinking")
            frame = render_frame_with_chat()
            display.clear()
            print(frame)
            print("\nYou:", user_input)
            print(f"{character.capitalize()}: ", end="", flush=True)

            response_text = []
            audio_queue = []

            try:
                if enable_voice and voice_controller:
                    async for token, expression, speech_chunk in stream_with_voice(
                        chat_session, user_input, voice_controller
                    ):
                        if token:
                            response_text.append(token)
                            print(token, end="", flush=True)

                        if expression != head.get_current_expression():
                            head.set_expression(expression)

                        if speech_chunk and speech_chunk.audio_file:
                            audio_queue.append(speech_chunk)

                    print()

                    if audio_queue and audio_player and viseme_controller:
                        frame_dt = 1.0 / fps
                        for chunk in audio_queue:
                            audio_player.load_file(Path(chunk.audio_file))

                            waveform_sampler: AudioLipSyncSampler | None = None
                            if chunk.word_timings:
                                lipsync_gen = LipSyncGenerator()
                                viseme_cues = lipsync_gen.generate_from_word_timings(
                                    chunk.word_timings
                                )
                                viseme_controller.load_cues(viseme_cues)
                                viseme_controller.reset()
                            else:
                                samples, sr = audio_player.get_audio_samples()
                                waveform_sampler = AudioLipSyncSampler(samples, sr)

                            audio_player.play()
                            try:
                                while audio_player.is_playing():
                                    position = audio_player.get_position()
                                    if waveform_sampler is not None:
                                        shape = waveform_sampler.sample(position)
                                    else:
                                        shape = viseme_controller.update(position, frame_dt)
                                    head.set_mouth(
                                        shape.mouth_openness,
                                        shape.mouth_width,
                                        shape.lip_pucker,
                                    )

                                    head.update(frame_dt)
                                    frame = raymarcher.render_head(head)
                                    display.clear()
                                    print(frame)

                                    await asyncio.sleep(frame_dt)
                            finally:
                                audio_player.stop()

                else:
                    async for token, expression in chat_session.send_message_stream(user_input):
                        response_text.append(token)
                        print(token, end="", flush=True)

                        if expression != head.get_current_expression():
                            head.set_expression(expression)

                    print()

                full_response = "".join(response_text)
                conversation_log.append(f"{character.capitalize()}: {full_response}")

            except Exception as e:
                print(f"\nError getting response: {e}")
                conversation_log.append(f"{character.capitalize()}: [Error: {e}]")

            await asyncio.sleep(0.5)

        except KeyboardInterrupt:
            print("\n\nChat interrupted.")
            running = False
        except EOFError:
            print("\n\nChat ended.")
            running = False

    display.cleanup()
    if voice_controller:
        voice_controller.cleanup()
    if audio_player:
        audio_player.cleanup()
