from __future__ import annotations

from backend.models import CaptionSettings, VideoInfo
from backend.services.captions import (
    escape_ass_text,
    format_ass_timestamp,
    generate_ass_subtitles,
    group_words_into_batches,
    hex_to_ass_color,
)
from backend.services.tts import (
    WordTiming,
    align_words_with_original_text,
    interpolate_sentence_words,
    split_text_for_tts,
)


def _sample_video(w: int = 1920, h: int = 1080) -> VideoInfo:
    orient = "portrait" if w < h else ("landscape" if w > h else "square")
    return VideoInfo(
        path="sample.mp4",
        filename="sample.mp4",
        width=w,
        height=h,
        aspect_ratio=w / h,
        aspect_label="16:9" if w > h else "9:16",
        orientation=orient,
        duration=10.0,
        fps=30.0,
        suggested_words_per_chunk=4 if orient == "portrait" else 6,
    )


def test_ass_color_bgr_conversion():
    # #F59E0B -> R=F5, G=9E, B=0B -> ASS &H000B9EF5&
    assert hex_to_ass_color("#F59E0B") == "&H000B9EF5&"
    assert hex_to_ass_color("#FFFFFF", alpha=0) == "&H00FFFFFF&"
    assert hex_to_ass_color("#101012", alpha=0x62) == "&H62121010&"


def test_ass_timestamp_and_escaping():
    assert format_ass_timestamp(0.0) == "0:00:00.00"
    assert format_ass_timestamp(65.43) == "0:01:05.43"
    assert escape_ass_text(r"Hello {world} \test") == r"Hello \{world\} \\test"


def test_sentence_fallback_and_chapter_splitting():
    words = interpolate_sentence_words("He stepped into the silent hall.", 1.0, 2.4)
    assert len(words) == 6
    assert abs(words[0].start - 1.0) < 1e-6
    assert abs(words[-1].end - 3.4) < 1e-6

    long_chapter = ("This is a vivid novel paragraph with suspense and atmosphere. " * 40 + "\n\n") * 3
    chunks = split_text_for_tts(long_chapter, max_chars=1200)
    assert len(chunks) >= 4
    assert all(len(c) <= 1200 for c in chunks)


def test_generate_ass_for_all_three_presets():
    words = interpolate_sentence_words(
        "He stepped into the silent hall, where pale moonlight pooled across the floor.",
        0.0,
        4.2,
    )
    video = _sample_video(1920, 1080)

    for preset in ("karaoke", "clean_batch", "reading_block"):
        settings = CaptionSettings(
            preset=preset,
            words_per_chunk=4 if preset == "karaoke" else (5 if preset == "clean_batch" else 12),
            highlight_color="#F59E0B",
            vertical_position=78,
            backdrop=(preset != "clean_batch"),
        )
        ass_text = generate_ass_subtitles(words, video, settings)
        assert "PlayResX: 1920" in ass_text
        assert "PlayResY: 1080" in ass_text
        assert "Montserrat ExtraBold" in ass_text
        assert "Dialogue: 0," in ass_text
        if preset == "karaoke":
            assert "&H000B9EF5&" in ass_text
        if preset == "clean_batch":
            assert r"\fad(60,60)" in ass_text


def test_custom_font_uppercase_and_outline():
    words = interpolate_sentence_words("Subaru grimaced at his own work.", 0.0, 2.0)
    video = _sample_video(640, 360)
    settings = CaptionSettings(
        preset="karaoke",
        font_family="Playfair Display",
        uppercase=True,
        backdrop=False,
        outline_width=5,
        text_color="#FEF3C7",
        highlight_color="#F59E0B",
    )
    ass_text = generate_ass_subtitles(words, video, settings, target_size=(1920, 1080))
    assert "PlayResX: 1920" in ass_text
    assert "PlayResY: 1080" in ass_text
    assert "Style: Default,Playfair Display," in ass_text
    assert "SUBARU" in ass_text
    assert "&H00C7F3FE&" in ass_text


def test_arabic_rtl_detection_and_cairo_font():
    from backend.services.language import detect_language

    arabic_text = "خطا بخطوات هادئة داخل القاعة الصامتة تحت ضوء القمر."
    lang = detect_language(arabic_text)
    assert lang.code == "ar"
    assert lang.rtl is True

    words = interpolate_sentence_words(arabic_text, 0.0, 3.0)
    video = _sample_video(1920, 1080)
    settings = CaptionSettings(
        preset="karaoke",
        font_family="Montserrat ExtraBold",
        uppercase=True,  # Must NOT affect Arabic
        highlight_color="#F59E0B",
        backdrop=True,
    )
    ass_text = generate_ass_subtitles(
        words, video, settings, target_size=(1080, 1920), chapter_text=arabic_text
    )
    assert "Style: Default,Cairo," in ass_text
    assert "\u202B" in ass_text
    assert "PlayResX: 1080" in ass_text
    assert "PlayResY: 1920" in ass_text


def test_punctuation_alignment_and_paragraph_pauses():
    orig = "Subaru: [——Uwah, it’s just as I was told.] cleaner — however, “Apprentice”"
    # Simulated punctuation-stripped Edge TTS WordBoundary stream
    raw = [
        WordTiming("Subaru", 0.1, 0.5, 0),
        WordTiming("Uwah", 0.6, 0.9, 0),
        WordTiming("it's", 0.95, 1.15, 0),
        WordTiming("just", 1.2, 1.4, 0),
        WordTiming("as", 1.45, 1.6, 0),
        WordTiming("I", 1.65, 1.75, 0),
        WordTiming("was", 1.8, 2.0, 0),
        WordTiming("told", 2.05, 2.4, 0),
        WordTiming("cleaner", 2.5, 2.9, 0),
        WordTiming("however", 3.0, 3.4, 0),
        WordTiming("Apprentice", 3.5, 4.0, 0),
    ]
    aligned = align_words_with_original_text(orig, raw, paragraph_id=0, total_duration=4.1)
    texts = [w.text for w in aligned]
    assert texts[0] == "Subaru:"
    assert texts[1] == "[——Uwah,"
    assert texts[7] == "told.]"
    assert texts[8] == "cleaner —"
    assert texts[9] == "however,"
    assert texts[10] == "“Apprentice”"

    # Verify batches NEVER merge across paragraph_id and preserve silence pause between paragraphs
    p_words = [
        WordTiming("First", 0.0, 0.3, paragraph_id=0),
        WordTiming("line.", 0.3, 0.6, paragraph_id=0),
        WordTiming("Second", 1.25, 1.5, paragraph_id=1),
        WordTiming("paragraph.", 1.5, 1.9, paragraph_id=1),
    ]
    batches = group_words_into_batches(p_words, words_per_chunk=6, preset="reading_block")
    assert len(batches) == 2
    assert batches[0].paragraph_id == 0
    assert batches[1].paragraph_id == 1
    assert batches[0].end == 0.6
    assert batches[1].start == 1.25


def test_reddit_title_card_renders_ltr_and_rtl(tmp_path):
    from backend.services.title_card import render_reddit_title_card

    en_png = tmp_path / "en_card.png"
    render_reddit_title_card("Re:Zero Arc 7 — Chapter 3: The Butler's Hubris", 1080, 1920, en_png)
    assert en_png.exists() and en_png.stat().st_size > 15_000

    ar_png = tmp_path / "ar_card.png"
    render_reddit_title_card("الفصل الثالث: القاعة الصامتة تحت ضوء القمر", 1920, 1080, ar_png)
    assert ar_png.exists() and ar_png.stat().st_size > 15_000


def test_decorative_scene_breaks_skipped_into_pauses():
    from backend.services.tts import SCENE_BREAK_PAUSE_SECONDS, _build_segments

    novel = (
        "Subaru blinked in surprise.\n\n"
        "△▼△▼△▼△\n\n"
        "※ ※ ※ ※ ※\n\n"
        "[………]\n\n"
        "***\n\n"
        "Minutes later, the hall fell silent."
    )
    segs = _build_segments(novel, title="Arc 7 Chapter 3")
    assert len(segs) == 3  # Title + 2 speakable paragraphs only!
    assert segs[0].is_title is True
    assert segs[1].text == "Subaru blinked in surprise."
    assert segs[1].pause_after == SCENE_BREAK_PAUSE_SECONDS
    assert segs[2].text == "Minutes later, the hall fell silent."
    assert segs[2].pause_after == 0.0


def test_batch_grouping_breaks_at_sentence_boundaries():
    words = [
        WordTiming("Hello", 0.0, 0.3),
        WordTiming("world.", 0.3, 0.6),
        WordTiming("Next", 0.7, 1.0),
        WordTiming("chapter", 1.0, 1.3),
        WordTiming("begins.", 1.3, 1.6),
    ]
    batches = group_words_into_batches(words, words_per_chunk=4, preset="karaoke")
    assert len(batches) == 2
    assert [w.text for w in batches[0].words] == ["Hello", "world."]
    assert [w.text for w in batches[1].words] == ["Next", "chapter", "begins."]
