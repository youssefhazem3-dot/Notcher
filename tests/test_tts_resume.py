from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import pytest

from backend.models import VoiceSettings
from backend.services import tts
from backend.services.ffmpeg_locator import find_ffmpeg
from backend.services.tts import WordTiming, tts_provider


def _write_dummy_mp3(path: Path, duration: float = 0.6) -> None:
    ffmpeg = find_ffmpeg()
    assert ffmpeg
    subprocess.run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
            "-t", f"{duration:.2f}",
            "-c:a", "libmp3lame", "-b:a", "48k",
            str(path),
        ],
        check=True,
    )


def test_tts_resumes_from_cache_after_connection_drop(monkeypatch, tmp_path: Path):
    """
    Simulate connection dropping mid-chapter on paragraph 3 of 4:
      - Run 1 saves paragraphs 1 & 2 into persistent cache before failing on paragraph 3.
      - Run 2 (in a fresh work_dir) skips paragraphs 1 & 2 completely and only synthesizes 3 & 4!
    """
    cache_dir = tmp_path / "tts_cache"
    monkeypatch.setattr(tts, "TTS_CACHE_DIR", cache_dir)
    monkeypatch.setattr(tts, "TTS_RECONNECT_MAX_WAIT_SECONDS", 0.0)
    monkeypatch.setattr(tts, "TTS_RECONNECT_POLL_SECONDS", 0.05)

    chapter = (
        "Paragraph one begins cleanly.\n\n"
        "Paragraph two continues smoothly.\n\n"
        "Paragraph three drops the network.\n\n"
        "Paragraph four finishes the chapter."
    )

    called_texts: list[str] = []
    fail_on_p3 = True

    async def fake_synth_chunk(
        chunk_text: str,
        settings: VoiceSettings,
        out_mp3: Path,
        paragraph_id: int = 0,
        cancel_event=None,
        tts_text_override=None,
        display_prefix="",
        on_reconnect_wait=None,
    ):
        called_texts.append(chunk_text)
        if fail_on_p3 and "Paragraph three" in chunk_text:
            raise ConnectionError("Simulated Wi-Fi disconnect")
        _write_dummy_mp3(out_mp3, duration=0.55)
        words = [
            WordTiming(text=tok, start=i * 0.12, end=(i + 1) * 0.12, paragraph_id=paragraph_id)
            for i, tok in enumerate(chunk_text.split())
        ]
        return words, 0.55

    monkeypatch.setattr(tts_provider.online, "_synthesize_single_chunk", fake_synth_chunk)

    settings = VoiceSettings(voice="en-US-BrianNeural", auto_cast_voices=False)

    # Run 1: fails midway after caching earlier segments
    work1 = tmp_path / "job1"
    work1.mkdir()
    with pytest.raises(RuntimeError) as exc_info:
        asyncio.run(tts_provider.synthesize_chapter(chapter, settings, work1))
    assert "saved" in str(exc_info.value).lower()

    cached_mp3s = list(cache_dir.glob("*.mp3"))
    assert len(cached_mp3s) >= 2, "Finished paragraphs before disconnect must be persisted in cache"

    # Run 2: connection restored -> must NOT re-call TTS for already-cached paragraphs!
    fail_on_p3 = False
    called_texts.clear()
    status_msgs: list[str] = []
    work2 = tmp_path / "job2"
    work2.mkdir()
    res = asyncio.run(
        tts_provider.synthesize_chapter(
            chapter,
            settings,
            work2,
            on_status=status_msgs.append,
        )
    )

    # Only uncached segments were synthesized in Run 2!
    assert "Paragraph one begins cleanly." not in called_texts
    assert "Paragraph two continues smoothly." not in called_texts
    assert "Paragraph three drops the network." in called_texts
    assert any("Resumed" in m for m in status_msgs)

    # Full chapter audio & all 4 paragraphs' word timings are intact and monotonic
    assert res.audio_path.exists() and res.duration > 2.0
    para_ids = {w.paragraph_id for w in res.words}
    assert para_ids == {0, 1, 2, 3}
    for i in range(len(res.words) - 1):
        assert res.words[i].start <= res.words[i + 1].start


def test_tts_auto_waits_and_recovers_from_brief_disconnect(monkeypatch, tmp_path: Path):
    """If connection drops briefly and recovers, _synthesize_single_chunk auto-resumes without failing."""
    monkeypatch.setattr(tts, "TTS_RECONNECT_MAX_WAIT_SECONDS", 5.0)
    monkeypatch.setattr(tts, "TTS_RECONNECT_POLL_SECONDS", 0.05)

    attempts = 0
    reconnect_notices = 0
    sample_mp3 = tmp_path / "seed.mp3"
    _write_dummy_mp3(sample_mp3, duration=0.45)
    seed_bytes = sample_mp3.read_bytes()

    class FakeCommunicate:
        def __init__(self, *args, **kwargs):
            pass

        async def stream(self):
            nonlocal attempts
            attempts += 1
            if attempts <= 2:
                raise ConnectionResetError("Temporary Wi-Fi hiccup")
            yield {"type": "audio", "data": seed_bytes}
            yield {"type": "WordBoundary", "offset": 0, "duration": 2_000_000, "text": "Hello"}
            yield {"type": "WordBoundary", "offset": 2_000_000, "duration": 2_000_000, "text": "world"}

    monkeypatch.setattr(tts.edge_tts, "Communicate", FakeCommunicate)

    out_mp3 = tmp_path / "recovered.mp3"

    def on_wait():
        nonlocal reconnect_notices
        reconnect_notices += 1

    words, dur = asyncio.run(
        tts_provider.online._synthesize_single_chunk(
            chunk_text="Hello world.",
            settings=VoiceSettings(voice="en-US-BrianNeural"),
            out_mp3=out_mp3,
            paragraph_id=0,
            on_reconnect_wait=on_wait,
        )
    )
    assert attempts == 3
    assert reconnect_notices == 2
    assert dur > 0.2
    assert [w.text for w in words] == ["Hello", "world."]
