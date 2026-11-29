from __future__ import annotations

from backend.models import CaptionSettings, VideoInfo
from backend.services.captions import (
    escape_ass_text,
    format_ass_timestamp,
    generate_ass_subtitles,
    group_words_into_batches,
    hex_to_ass_color,
)
from backend.services.tts import WordTiming, interpolate_sentence_words, split_text_for_tts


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
