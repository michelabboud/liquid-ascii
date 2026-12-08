"""Tests for MarkdownParser and TextTutor."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from liquid_ascii.audio.tts import TTSResult
from liquid_ascii.tutor import MarkdownParser, TextTutor, create_introduction_text


class TestMarkdownParser:
    def test_parses_headings_lists_blockquotes_paragraphs_and_code(self):
        md = """
# Main Title

### Subheading with [a link](https://example.com)

This is a **bold** and *italic* paragraph
spanning two lines with `inline_code` and ![alt](img.png).

- First item
* Second item
1. Numbered item

> A wise __quote__ here

```python
def greet(name):
    return f"hi {name}"
```

```python
class Widget:
    pass
```

```python
import math
```

```
```
"""
        segments = MarkdownParser().parse(md)
        types = [s.segment_type for s in segments]

        assert types[0] == "heading"
        assert segments[0].text == "Main Title"
        assert segments[0].pause_after == 1.0

        assert types[1] == "heading"
        assert segments[1].text == "Subheading with a link"
        assert segments[1].pause_after == 0.7

        assert types[2] == "paragraph"
        assert "bold" in segments[2].text
        assert "italic" in segments[2].text
        assert "inline_code" in segments[2].text
        assert "img.png" not in segments[2].text
        assert "spanning two lines" in segments[2].text

        list_items = [s for s in segments if s.segment_type == "list_item"]
        assert [s.text for s in list_items] == ["First item", "Second item", "Numbered item"]

        quotes = [s for s in segments if s.segment_type == "emphasis"]
        assert len(quotes) == 1
        assert quotes[0].text == "Quote: A wise quote here"

        codes = [s for s in segments if s.segment_type == "code"]
        assert len(codes) == 3
        assert "defines functions: greet" in codes[0].text
        assert "defines classes: Widget" in codes[1].text
        assert "includes some imports" in codes[2].text

    def test_empty_markdown_produces_no_segments(self):
        assert MarkdownParser().parse("   \n\n  ") == []


class TestTextTutor:
    def test_load_file_markdown_and_plain_text(self, tmp_path: Path):
        md_file = tmp_path / "lesson.md"
        md_file.write_text("# Hello\n\nParagraph one.", encoding="utf-8")

        tutor = TextTutor()
        segs = tutor.load_file(md_file)
        assert len(segs) == 2
        assert tutor.get_segments() == segs
        assert tutor.get_full_text() == "Hello Paragraph one."
        assert tutor.get_estimated_duration() > 0

        txt_file = tmp_path / "notes.txt"
        txt_file.write_text("First block.\n\nSecond block.", encoding="utf-8")
        plain_segs = tutor.load_file(txt_file)
        assert [s.text for s in plain_segs] == ["First block.", "Second block."]

    def test_navigation_and_generator(self):
        tutor = TextTutor()
        tutor.load_text("# Intro\n\nBody text.", is_markdown=True)

        assert tutor.has_more()
        assert tutor.get_progress() == (0, 2)
        assert tutor.get_next_segment().text == "Intro"
        assert tutor.get_progress() == (1, 2)
        assert tutor.get_next_segment().text == "Body text."
        assert not tutor.has_more()
        assert tutor.get_next_segment() is None

        tutor.reset()
        assert tutor.has_more()
        assert len(list(tutor.segment_generator())) == 2

    def test_load_text_plain(self):
        tutor = TextTutor()
        segs = tutor.load_text("Alpha\n\n\n\nBeta", is_markdown=False)
        assert [s.text for s in segs] == ["Alpha", "Beta"]

    @pytest.mark.asyncio
    async def test_speak_all_invokes_tts_player_and_callbacks(self, tmp_path: Path):
        tutor = TextTutor()
        tutor.load_text("One\n\nTwo", is_markdown=False)
        for seg in tutor.get_segments():
            seg.pause_after = 0.0

        fake_audio = tmp_path / "seg.wav"
        fake_audio.write_bytes(b"RIFF")

        tts = MagicMock()
        tts.synthesize = AsyncMock(
            return_value=TTSResult(audio_path=fake_audio, duration=0.5, text="", voice="test")
        )
        player = MagicMock()
        started: list[str] = []
        ended: list[str] = []

        await tutor.speak_all(
            tts,
            player,
            on_segment_start=lambda s: started.append(s.text),
            on_segment_end=lambda s: ended.append(s.text),
        )

        assert started == ["One", "Two"]
        assert ended == ["One", "Two"]
        assert tts.synthesize.await_count == 2
        assert player.load_file.call_count == 2
        assert player.play.call_count == 2
        assert player.wait_until_done.call_count == 2

    def test_create_introduction_text(self):
        intro = create_introduction_text("Raymarching")
        assert "Raymarching" in intro
        assert "# Welcome to the Tutorial" in intro
