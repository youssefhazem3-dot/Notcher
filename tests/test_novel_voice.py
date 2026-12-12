from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from backend.main import app
from backend.models import CaptionSettings, MediaTimelineItem, RenderRequest, VideoInfo, VoiceSettings
from backend.services.captions import generate_ass_subtitles
from backend.services.local_tts import local_tts_provider
from backend.services.novel_parser import (
    analyze_chapter_characters,
    normalize_novel_text_for_tts,
    parse_novel_paragraph,
)
from backend.services.renderer import render_manager
from backend.services.tts import WordTiming, _build_segments, tts_provider
from backend.services.video_probe import probe_video_info


MEILI_LINE = "Meili: […Ah, my apo~logies.]"
ANASTASIA_LINE = (
    "Anastasia: [Beatrice-chan, are ya alright? Ah wait, no, it ain’t propa’ of me "
    "to use a word like “Alright”. But still, ya haven’ gotten ya’self into a panic, no?]"
)


def test_novel_speaker_parsing_and_dialect_normalization():
    settings = VoiceSettings(
        voice="local:kokoro:am_michael",
        skip_speaker_tags=True,
        normalize_novel_text=True,
        expressive_prosody=True,
    )

    p_meili = parse_novel_paragraph(MEILI_LINE, settings)
    assert p_meili.speaker == "Meili"
    assert p_meili.display_prefix == "Meili:"
    assert p_meili.display_body == "[…Ah, my apo~logies.]"
    assert "Meili" not in p_meili.tts_text
    assert "apologies" in p_meili.tts_text
    assert "~" not in p_meili.tts_text
    assert p_meili.emotion == "teasing"
    assert p_meili.speed_delta < 0  # lingers playfully slower
    assert p_meili.pitch_delta > 0

    p_ana = parse_novel_paragraph(ANASTASIA_LINE, settings)
    assert p_ana.speaker == "Anastasia"
    assert p_ana.display_prefix == "Anastasia:"
    assert "Anastasia" not in p_ana.tts_text
    assert "Beatrice chan" in p_ana.tts_text
    # Dialect is PRESERVED (proppa / ya self / havin / ya / ain't), NOT overwritten to formal English!
    assert "proppa" in p_ana.tts_text
    assert "proper" not in p_ana.tts_text
    assert "ya self" in p_ana.tts_text
    assert "yourself" not in p_ana.tts_text
    assert "havin" in p_ana.tts_text
    assert "ain't" in p_ana.tts_text
    # Original verbatim body still keeps exact novel spelling!
    assert "propa’" in p_ana.display_body
    assert "Beatrice-chan" in p_ana.display_body

    # Stutter, trailing tilde interjection elongation, and dialect -in' preservation
    assert normalize_novel_text_for_tts("W-wait! Ah~ don't be goin' away!") == "Wait! Aaah, don't be goin away!"
    # Non-speaker headings must NOT be stripped as speakers
    p_heading = parse_novel_paragraph("Chapter 4: The Silent Hall", settings)
    assert p_heading.speaker is None
    assert p_heading.display_prefix == ""


def test_tilde_word_is_audibly_stretched_longer_with_synced_timings(tmp_path: Path):
    """Verify 'apo~logies' produces a genuinely longer stretched audio clip than plain 'apologies'."""
    settings = VoiceSettings(
        voice="local:kokoro:af_heart",
        speed=1.0,
        pitch=0,
        skip_speaker_tags=True,
        normalize_novel_text=True,
        expressive_prosody=False,
        auto_cast_voices=False,
    )
    plain_mp3 = tmp_path / "plain.mp3"
    stretch_mp3 = tmp_path / "stretch.mp3"

    async def run_pair():
        w_plain, d_plain = await local_tts_provider.synthesize_segment_mp3(
            display_text="[…Ah, my apologies.]",
            tts_text="Ah, my apologies.",
            display_prefix="Meili:",
            settings=settings,
            out_mp3=plain_mp3,
            paragraph_id=0,
        )
        w_stretch, d_stretch = await local_tts_provider.synthesize_segment_mp3(
            display_text="[…Ah, my apo~logies.]",
            tts_text="Ah, my apologies.",
            display_prefix="Meili:",
            settings=settings,
            out_mp3=stretch_mp3,
            paragraph_id=0,
        )
        return (w_plain, d_plain), (w_stretch, d_stretch)

    (w_plain, d_plain), (w_stretch, d_stretch) = asyncio.run(run_pair())
    # Stretched 'apo~logies' must be noticeably longer than unstretched 'apologies'
    assert d_stretch > d_plain + 0.15, f"Expected stretched ({d_stretch:.3f}s) > plain ({d_plain:.3f}s) + 0.15s"
    # Silent label 'Meili:' preserved at index 0, and 'apo~logies.]' has extended end timestamp
    assert w_stretch[0].text == "Meili:" and w_stretch[0].silent_label is True
    assert w_stretch[-1].text == "apo~logies.]"
    assert w_stretch[-1].end > w_plain[-1].end + 0.15


def test_character_cast_gender_and_auto_voice_assignment():
    chapter = f"{MEILI_LINE}\n\n{ANASTASIA_LINE}\n\nSubaru: [Wait a second!]\n\nThe hallway grew quiet."
    local_voices = local_tts_provider.list_voices()
    assert len(local_voices) >= 5

    chars, dialogue_lines, total_paras = analyze_chapter_characters(
        text=chapter,
        narrator_voice="local:kokoro:am_michael",
        available_voices=local_voices,
    )
    assert dialogue_lines == 3
    assert total_paras == 4
    by_name = {c.name: c for c in chars}
    assert by_name["Meili"].gender == "female"
    assert by_name["Anastasia"].gender == "female"
    assert by_name["Subaru"].gender == "male"

    # Female characters must receive female local voices, distinct from male narrator!
    assert by_name["Meili"].suggested_voice.startswith("local:kokoro:af_") or by_name["Meili"].suggested_voice.startswith("local:kokoro:bf_")
    assert by_name["Anastasia"].suggested_voice.startswith("local:kokoro:af_") or by_name["Anastasia"].suggested_voice.startswith("local:kokoro:bf_")
    assert by_name["Meili"].suggested_voice != by_name["Anastasia"].suggested_voice
    assert by_name["Subaru"].suggested_voice != "local:kokoro:am_michael"

    # API endpoint works cleanly
    client = TestClient(app)
    resp = client.post(
        "/api/voices/analyze-cast",
        json={
            "text": chapter,
            "narrator_voice": "local:kokoro:am_michael",
            "source_preference": "local",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["characters"]) == 3


def test_silent_speaker_label_stays_verbatim_in_ass_without_glowing():
    video = VideoInfo(
        path="bg.mp4", filename="bg.mp4", width=1280, height=720,
        aspect_ratio=16 / 9, aspect_label="16:9", orientation="landscape",
        duration=10.0, fps=30.0, suggested_words_per_chunk=6,
    )
    words = [
        WordTiming(text="Meili:", start=0.0, end=0.0, paragraph_id=0, silent_label=True),
        WordTiming(text="[…Ah,", start=0.0, end=0.35, paragraph_id=0),
        WordTiming(text="my", start=0.35, end=0.55, paragraph_id=0),
        WordTiming(text="apo~logies.]", start=0.55, end=1.10, paragraph_id=0),
    ]
    ass = generate_ass_subtitles(words, video, CaptionSettings(preset="karaoke", words_per_chunk=4))
    dialogue_lines = [ln for ln in ass.splitlines() if ln.startswith("Dialogue:")]
    # Exactly 3 karaoke highlight events (for […Ah, / my / apo~logies.]), NOT 4!
    assert len(dialogue_lines) == 3
    # Every single event still displays "Meili:" verbatim in the subtitle text
    for ln in dialogue_lines:
        assert "Meili:" in ln
        assert "apo~logies.]" in ln
    # First event highlights […Ah, (NOT Meili:)
    assert r"{\c&H000B9EF5&}[…Ah," in dialogue_lines[0]


def test_e2e_multi_voice_offline_novel_render(tmp_path: Path):
    """Full offline multi-voice render: Male narrator + Female Meili + Female Anastasia over a still image."""
    img = tmp_path / "hall.png"
    Image.new("RGB", (1280, 720), (18, 22, 34)).save(img)
    out_mp4 = tmp_path / "novel_multivoice.mp4"

    chapter = f"The corridor fell silent.\n\n{MEILI_LINE}\n\n{ANASTASIA_LINE}"
    local_voices = local_tts_provider.list_voices()
    settings = VoiceSettings(
        voice="local:kokoro:am_michael",
        speed=1.0,
        pitch=0,
        skip_speaker_tags=True,
        normalize_novel_text=True,
        expressive_prosody=True,
        auto_cast_voices=True,
    )

    segs = _build_segments(chapter, settings=settings, available_voices=local_voices)
    assert len(segs) == 3
    assert segs[0].voice_id == "local:kokoro:am_michael"
    assert segs[1].speaker == "Meili" and segs[1].voice_id != "local:kokoro:am_michael"
    assert segs[1].display_prefix == "Meili:" and "Meili" not in segs[1].tts_text
    assert segs[2].speaker == "Anastasia" and segs[2].voice_id != segs[1].voice_id

    # Run real synthesis + full MP4 render
    req = RenderRequest(
        text=chapter,
        media_items=[MediaTimelineItem(id="s1", path=str(img), media_type="image", duration=6.0, ken_burns=True)],
        media_fit_mode="stretch",
        output_path=str(out_mp4),
        output_quality="720p",
        aspect_ratio="16:9",
        voice=settings,
        captions=CaptionSettings(preset="karaoke", words_per_chunk=5, backdrop=True),
    )

    async def run_job():
        st = render_manager.start_job(req)
        await render_manager.jobs[st.job_id].task
        return render_manager.get_status(st.job_id)

    final_st = asyncio.run(run_job())
    assert final_st is not None and final_st.state == "done", f"Render failed: {final_st.error if final_st else ''}"
    assert out_mp4.exists() and out_mp4.stat().st_size > 25_000
    info = probe_video_info(str(out_mp4))
    assert info.width == 1280 and info.height == 720 and info.duration > 5.0
