"""Tests for chat memory, personalities, LLM backends, bot/session, and voice chat."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from liquid_ascii.audio.tts import TTSResult
from liquid_ascii.chat import (
    ChatBot,
    ChatSession,
    ConversationMemory,
    MemoryManager,
    OllamaBackend,
    OpenAIBackend,
    SentenceChunker,
    VoiceChatController,
    chunk_text_for_tts,
    create_llm_backend,
    get_all_personalities,
    get_personality,
    get_system_prompt,
    list_available_backends,
    stream_with_voice,
)
from liquid_ascii.chat.llm import LLMBackend


class _FakeLLMBackend(LLMBackend):
    def __init__(self, reply: str = "Hello! That is wonderful!", tokens: list[str] | None = None):
        self.reply = reply
        self.tokens = tokens or ["Hello! ", "That ", "is ", "wonderful!"]
        self.last_messages: list[dict[str, str]] = []

    async def generate(
        self, messages: list[dict[str, str]], temperature: float = 0.7, max_tokens: int = 500
    ) -> str:
        self.last_messages = messages
        return self.reply

    async def stream_generate(
        self, messages: list[dict[str, str]], temperature: float = 0.7, max_tokens: int = 500
    ):
        self.last_messages = messages
        for tok in self.tokens:
            yield tok

    def is_available(self) -> bool:
        return True


class TestConversationMemory:
    def test_memory_trimming_context_and_serialization(self, tmp_path: Path):
        mem = ConversationMemory(max_messages=3, context_window=2)
        mem.set_system_message("System prompt")
        mem.add_user_message("msg 1")
        mem.add_assistant_message("msg 2")
        mem.add_user_message("msg 3")
        mem.add_assistant_message("msg 4")

        assert mem.count_messages() == 3
        assert mem.get_last_message().content == "msg 4"
        assert len(mem.get_all_messages()) == 3

        ctx = mem.get_context(include_system=True)
        assert [m.role for m in ctx] == ["system", "user", "assistant"]
        assert [m.content for m in ctx] == ["System prompt", "msg 3", "msg 4"]

        formatted = mem.format_for_llm(include_system=False)
        assert formatted == [
            {"role": "user", "content": "msg 3"},
            {"role": "assistant", "content": "msg 4"},
        ]

        summary = mem.get_summary()
        assert summary["total_messages"] == 3
        assert summary["has_system_message"] is True

        path = tmp_path / "memory.json"
        mem.save_to_file(str(path))
        restored = ConversationMemory.load_from_file(str(path))
        assert restored.count_messages() == 3
        assert restored.system_message.content == "System prompt"

        restored.clear()
        assert restored.count_messages() == 0
        assert restored.system_message is not None

    def test_memory_manager_lifecycle(self):
        mgr = MemoryManager()
        assert mgr.get_current_memory() is None
        m1 = mgr.create_memory("chat1")
        m2 = mgr.create_memory("chat2")
        assert mgr.get_current_memory() is m1
        assert mgr.switch_memory("chat2") is m2
        assert mgr.switch_memory("missing") is None
        assert set(mgr.list_memories()) == {"chat1", "chat2"}

        mgr.delete_memory("chat2")
        assert mgr.get_current_memory() is m1
        mgr.delete_memory("chat1")
        assert mgr.get_current_memory() is None


class TestPersonalities:
    def test_personality_lookup_and_prompt(self):
        robot = get_personality("robot")
        assert robot.name == "Robot"
        assert get_personality("unknown_char").name == "Default"

        prompt = get_system_prompt("robot", custom_instructions="Speak briefly.")
        assert "Speak briefly." in prompt
        assert len(get_all_personalities()) >= 12


class TestLLMFactory:
    def test_create_backends_and_errors(self, monkeypatch):
        ollama = create_llm_backend("ollama", model="mistral")
        assert isinstance(ollama, OllamaBackend)
        assert ollama.model == "mistral"

        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        with pytest.raises(ValueError, match="OpenAI API key not found"):
            create_llm_backend("openai")

        openai_backend = create_llm_backend("openai", api_key="test-key-placeholder")
        assert isinstance(openai_backend, OpenAIBackend)
        assert openai_backend.is_available()

        with pytest.raises(ValueError, match="Unknown backend type"):
            create_llm_backend("nonexistent")

    def test_list_available_backends(self, monkeypatch):
        monkeypatch.setattr(OllamaBackend, "is_available", lambda self: False)
        monkeypatch.setenv("OPENAI_API_KEY", "dummy-env-key")
        assert list_available_backends() == ["openai"]


class TestChatBotAndSession:
    @pytest.mark.asyncio
    async def test_chatbot_sync_stream_and_sentiment(self):
        backend = _FakeLLMBackend()
        bot = ChatBot(character_name="robot", llm_backend=backend)

        reply = await bot.chat("Hi there!")
        assert reply == "Hello! That is wonderful!"
        assert bot.memory.count_messages() == 2

        streamed_full = await bot.chat("Stream me", stream=True)
        assert streamed_full == "Hello! That is wonderful!"

        assert bot.analyze_sentiment("I am so happy and excited") == "happy"
        assert bot.analyze_sentiment("I am sorry, unfortunately") == "sad"
        assert bot.analyze_sentiment("I am angry and frustrated") == "angry"
        assert bot.analyze_sentiment("Wow, incredible!!") == "surprised"
        assert bot.analyze_sentiment("Hmm, let me think") == "thinking"
        assert bot.analyze_sentiment("Plain statement.") == "neutral"

        bot.set_temperature(5.0)
        assert bot.temperature == 1.0
        bot.set_max_tokens(10)
        assert bot.max_tokens == 50

        summary = bot.get_conversation_summary()
        assert summary["character"] == "robot"
        bot.clear_conversation()
        assert bot.memory.count_messages() == 0

    @pytest.mark.asyncio
    async def test_chat_session_send_and_stream(self, monkeypatch):
        backend = _FakeLLMBackend(
            reply="I am sorry to hear that.",
            tokens=[
                "Hmm, ",
                "let ",
                "me ",
                "think ",
                "about ",
                "this ",
                "for ",
                "a ",
                "sec ",
                "now. ",
                "Wow!!",
            ],
        )
        monkeypatch.setattr("liquid_ascii.chat.bot.create_llm_backend", lambda *a, **kw: backend)

        session = ChatSession(character_name="cat", backend_type="ollama")
        resp, expr = await session.send_message("Bad news")
        assert resp == "I am sorry to hear that."
        assert expr == "sad"

        collected = []
        async for tok, _cur_expr in session.send_message_stream("Tell me more"):
            collected.append(tok)
        assert "".join(collected).endswith("Wow!!")
        assert session.get_current_expression() == "surprised"

        session.clear()
        assert session.get_current_expression() == "neutral"


class TestVoiceChat:
    def test_sentence_chunker_handles_abbreviations_and_flush(self):
        chunker = SentenceChunker()
        assert chunker.add_token("Hello Dr. ") is None
        assert chunker.add_token("Smith! ") == "Hello Dr. Smith!"
        assert chunker.add_token("How are you") is None
        assert chunker.flush() == "How are you"
        assert chunker.flush() is None

    def test_chunk_text_for_tts_respects_max_length(self):
        text = "First sentence here. Second sentence here. Third sentence here."
        chunks = chunk_text_for_tts(text, max_length=45)
        assert len(chunks) == 2
        assert all(len(c) <= 45 for c in chunks)

    @pytest.mark.asyncio
    async def test_voice_controller_with_timestamps_and_without(self, tmp_path: Path):
        audio1 = tmp_path / "one.mp3"
        audio1.write_bytes(b"MP3")

        tts_with_ts = MagicMock()
        tts_with_ts.synthesize_with_timestamps = AsyncMock(
            return_value=(
                TTSResult(audio_path=audio1, duration=1.0, text="Hi!", voice="v"),
                [{"text": "Hi", "offset": 0.0, "duration": 0.5}],
            )
        )
        tts_with_ts.cleanup = MagicMock()

        vc = VoiceChatController(tts_with_ts)

        async def _toks():
            yield "Hi! "
            yield "Done"

        chunks = []
        async for _tok, chunk in vc.process_streaming_response(_toks()):
            if chunk:
                chunks.append(chunk)

        assert len(chunks) == 2
        assert chunks[0].word_timings is not None
        vc.cleanup()
        assert not audio1.exists()
        tts_with_ts.cleanup.assert_called_once()

        # Now verify fallback for TTS engine without synthesize_with_timestamps
        audio2 = tmp_path / "two.wav"
        audio2.write_bytes(b"RIFF")

        class _SimpleTTS:
            async def synthesize(self, text: str) -> TTSResult:
                return TTSResult(audio_path=audio2, duration=0.8, text=text, voice="local")

        vc2 = VoiceChatController(_SimpleTTS())
        chunk2 = await vc2._synthesize_sentence("Hello offline.")
        assert chunk2.audio_file == str(audio2)
        assert chunk2.word_timings is None
        vc2.cleanup()
        assert not audio2.exists()

    @pytest.mark.asyncio
    async def test_stream_with_voice(self, tmp_path: Path, monkeypatch):
        audio = tmp_path / "out.wav"
        audio.write_bytes(b"RIFF")

        backend = _FakeLLMBackend(tokens=["Hello ", "world! ", "Bye"])
        monkeypatch.setattr("liquid_ascii.chat.bot.create_llm_backend", lambda *a, **kw: backend)
        session = ChatSession(character_name="default", backend_type="ollama")

        tts = MagicMock()
        tts.synthesize_with_timestamps = AsyncMock(
            return_value=(TTSResult(audio_path=audio, duration=0.5, text="", voice="v"), [])
        )
        vc = VoiceChatController(tts)

        tokens = []
        speech_chunks = []
        async for tok, _expr, chunk in stream_with_voice(session, "Hi", vc):
            if tok:
                tokens.append(tok)
            if chunk:
                speech_chunks.append(chunk)

        assert "".join(tokens) == "Hello world! Bye"
        assert len(speech_chunks) == 2
        assert speech_chunks[0].word_timings is None
        vc.cleanup()
