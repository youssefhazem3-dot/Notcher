from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from backend.models import CaptionSettings, VideoInfo
from backend.services.language import detect_language
from backend.services.tts import WordTiming
from backend.services.video_probe import classify_orientation


FONT_FAMILY_NAME = "Montserrat ExtraBold"
ARABIC_FONT_NAME = "Cairo"

SUPPORTED_FONTS: dict[str, dict[str, float | int | str]] = {
    "Montserrat ExtraBold": {"ass_name": "Montserrat ExtraBold", "bold": -1, "scale": 1.0},
    "Poppins": {"ass_name": "Poppins", "bold": -1, "scale": 1.0},
    "Bebas Neue": {"ass_name": "Bebas Neue", "bold": 0, "scale": 1.22},
    "Playfair Display": {"ass_name": "Playfair Display", "bold": -1, "scale": 1.04},
    "Cinzel": {"ass_name": "Cinzel", "bold": -1, "scale": 0.96},
    "Inter": {"ass_name": "Inter", "bold": -1, "scale": 0.98},
    "Cairo": {"ass_name": "Cairo", "bold": -1, "scale": 1.04},
}


@dataclass
class CaptionBatch:
    words: list[WordTiming]
    start: float
    end: float
    paragraph_id: int = 0


def hex_to_ass_color(hex_color: str, alpha: int = 0) -> str:
    """Convert #RRGGBB (+ alpha 0=opaque..255=transparent) into ASS &HAABBGGRR&."""
    clean = hex_color.strip().lstrip("#")
    if len(clean) != 6:
        clean = "F59E0B"
    r = int(clean[0:2], 16)
    g = int(clean[2:4], 16)
    b = int(clean[4:6], 16)
    a = max(0, min(255, alpha))
    return f"&H{a:02X}{b:02X}{g:02X}{r:02X}&"


def format_ass_timestamp(seconds: float) -> str:
    s = max(0.0, seconds)
    hours = int(s // 3600)
    minutes = int((s % 3600) // 60)
    secs = int(s % 60)
    centis = int(round((s - int(s)) * 100))
    if centis >= 100:
        centis = 0
        secs += 1
        if secs >= 60:
            secs = 0
            minutes += 1
            if minutes >= 60:
                minutes = 0
                hours += 1
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def escape_ass_text(text: str) -> str:
    return (
        text.replace("\\", r"\\")
        .replace("{", r"\{")
        .replace("}", r"\}")
        .replace("\n", " ")
        .strip()
    )


def group_words_into_batches(
    words: list[WordTiming],
    words_per_chunk: int,
    preset: str,
    split_voices: bool = False,
) -> list[CaptionBatch]:
    """Group words into on-screen chunks. `split_voices` keeps each speaker and emotion apart."""
    if not words:
        return []

    target = max(1, words_per_chunk)
    batches: list[CaptionBatch] = []
    buf: list[WordTiming] = []

    sentence_endings = (
        ".", "!", "?", "…",
        '."', '!"', '?"',
        ".”", "!”", "?”",
        ".]", "!]", "?]",
        ".)", "!)", "?)",
        "؟", "。", "！", "？",
    )
    clause_endings = (",", ";", ":", "—", "–", "،", "؛", "、")

    def flush_batch() -> None:
        nonlocal buf
        if buf:
            batches.append(
                CaptionBatch(
                    words=buf,
                    start=buf[0].start,
                    end=buf[-1].end,
                    paragraph_id=buf[0].paragraph_id,
                )
            )
            buf = []

    for idx, w in enumerate(words):
        # Never mix two different paragraphs in the same caption batch
        if buf and w.paragraph_id != buf[-1].paragraph_id:
            flush_batch()
        elif buf and split_voices and (w.speaker, w.emotion) != (buf[-1].speaker, buf[-1].emotion):
            flush_batch()

        buf.append(w)
        if w.silent_label:
            # Never split a batch immediately after a silent speaker prefix (e.g. "Meili:")
            continue

        spoken_count = sum(1 for item in buf if not item.silent_label)
        text = w.text.strip()
        is_sentence_end = text.endswith(sentence_endings)
        is_clause_pause = text.endswith(clause_endings)

        next_is_new_para = False
        narrator_pause = False
        if idx + 1 < len(words):
            nxt = words[idx + 1]
            if nxt.paragraph_id != w.paragraph_id:
                next_is_new_para = True
            elif (nxt.start - w.end) > 0.35:
                narrator_pause = True

        should_break = False
        if next_is_new_para or narrator_pause:
            should_break = True
        elif spoken_count >= target:
            should_break = True
        elif preset == "reading_block":
            if is_sentence_end and spoken_count >= max(4, target // 2):
                should_break = True
        else:
            if is_sentence_end and spoken_count >= max(2, target // 2):
                should_break = True
            elif is_clause_pause and spoken_count >= max(3, int(target * 0.75)):
                should_break = True

        if should_break:
            flush_batch()

    flush_batch()

    # Smooth ONLY tiny flicker gaps (<0.16s) inside the SAME paragraph.
    # Never bridge paragraph pauses or narrator breaths so the screen clears cleanly while paused!
    for i in range(len(batches) - 1):
        same_para = batches[i].paragraph_id == batches[i + 1].paragraph_id
        gap = batches[i + 1].start - batches[i].end
        if same_para and 0 < gap <= 0.16:
            batches[i].end = batches[i + 1].start
        elif batches[i].end > batches[i + 1].start:
            batches[i].end = batches[i + 1].start
        if batches[i].end <= batches[i].start:
            batches[i].end = batches[i].start + 0.05

    return batches


def compute_font_px(
    width: int,
    height: int,
    orientation: str,
    settings: CaptionSettings,
) -> int:
    ref = min(width, height)
    base_ratio = 0.056 if orientation != "square" else 0.052
    font_meta = SUPPORTED_FONTS.get(settings.font_family, SUPPORTED_FONTS[FONT_FAMILY_NAME])
    font_scale = float(font_meta["scale"])
    px = ref * base_ratio * (settings.font_size / 100.0) * font_scale
    if settings.preset == "reading_block":
        px *= 0.80
    return max(20, int(round(px)))


def _wrap_tokens(tokens: list[str], max_chars_per_line: int) -> list[list[int]]:
    """Return lists of token indices per visual line so active-word styling preserves line breaks."""
    lines: list[list[int]] = []
    cur: list[int] = []
    cur_len = 0
    for idx, tok in enumerate(tokens):
        add_len = len(tok) + (1 if cur else 0)
        if cur and cur_len + add_len > max_chars_per_line:
            lines.append(cur)
            cur = [idx]
            cur_len = len(tok)
        else:
            cur.append(idx)
            cur_len += add_len
    if cur:
        lines.append(cur)
    return lines


# Louder feelings get bigger letters, quieter ones get smaller, slanted letters
_EMOTION_LOOK: dict[str, tuple[int, bool]] = {
    "shouting": (122, False), "angry": (112, False), "excited": (108, False), "fearful": (104, True),
    "whispering": (84, True), "sad": (94, True), "somber": (94, True), "tender": (96, True),
}


def speaker_color(speaker: str | None, settings: CaptionSettings) -> str | None:
    if not settings.speaker_colors or not speaker:
        return None
    wanted = speaker.strip().lower()
    for name, color in settings.speaker_color_map.items():
        if name.strip().lower() == wanted and re.fullmatch(r"#[0-9A-Fa-f]{6}", color or ""):
            return color
    # The app sends a color for everyone it knows; this covers names it has not met
    palette = ("#7DD3FC", "#FDA4AF", "#86EFAC", "#D8B4FE", "#FDBA74", "#5EEAD4", "#F0ABFC", "#BEF264")
    return palette[sum(ord(c) for c in wanted) % len(palette)]


def _entrance_tags(animation: str, cx: int, cy: int, font_px: int, scale: int) -> tuple[str, str]:
    """(position tag, extra tags) for the first moment a caption chunk is on screen."""
    still = f"\\an5\\pos({cx},{cy})"
    if animation == "fade":
        return still, "\\fad(140,0)"
    if animation == "slide_up":
        return f"\\an5\\move({cx},{cy + int(font_px * 0.7)},{cx},{cy},0,150)", "\\fad(110,0)"
    small, big = int(scale * 0.7), int(scale * 1.14)
    if animation == "pop":
        return still, f"\\fscx{small}\\fscy{small}\\t(0,120,\\fscx{scale}\\fscy{scale})"
    if animation == "bounce":
        return still, (
            f"\\fscx{small}\\fscy{small}\\t(0,110,\\fscx{big}\\fscy{big})\\t(110,220,\\fscx{scale}\\fscy{scale})"
        )
    return still, ""


def generate_ass_subtitles(
    words: list[WordTiming],
    video: VideoInfo,
    settings: CaptionSettings,
    font_name: str | None = None,
    target_size: tuple[int, int] | None = None,
    chapter_text: str | None = None,
) -> str:
    play_res_x, play_res_y = target_size if target_size else (video.width, video.height)
    out_orientation = classify_orientation(play_res_x, play_res_y)

    # Auto-detect language & RTL script direction from text / words
    sample_text = chapter_text if chapter_text else " ".join(w.text for w in words[:80])
    lang = detect_language(sample_text)

    effective_font_key = settings.font_family
    if lang.script == "arabic" and effective_font_key != ARABIC_FONT_NAME:
        effective_font_key = ARABIC_FONT_NAME

    font_meta = SUPPORTED_FONTS.get(effective_font_key, SUPPORTED_FONTS[FONT_FAMILY_NAME])
    resolved_font = font_name or str(font_meta["ass_name"])
    bold_flag = int(font_meta["bold"])

    effective_settings = (
        settings.model_copy(update={"font_family": effective_font_key})
        if effective_font_key != settings.font_family
        else settings
    )
    font_px = compute_font_px(play_res_x, play_res_y, out_orientation, effective_settings)

    margin_pct = 0.08 if out_orientation == "portrait" else (0.11 if out_orientation == "landscape" else 0.09)
    margin_h = max(24, int(round(play_res_x * margin_pct)))
    safe_width = max(120, play_res_x - 2 * margin_h)
    char_width_factor = 0.44 if resolved_font == "Bebas Neue" else 0.54
    max_chars_per_line = max(12, int(safe_width / max(font_px * char_width_factor, 1)))

    cx = play_res_x // 2
    cy = int(round(play_res_y * (settings.vertical_position / 100.0)))

    primary_ass = hex_to_ass_color(settings.text_color, alpha=0)
    highlight_ass = hex_to_ass_color(settings.highlight_color, alpha=0)

    if settings.backdrop:
        border_style = 3
        outline_color = "&H62101012&"
        back_color = "&H62101012&"
        outline_width = max(10, int(round(font_px * 0.24)))
        shadow_depth = 0
    else:
        border_style = 1
        outline_color = "&H0009090B&"
        back_color = "&H80000000&"
        if settings.outline_width <= 0:
            outline_width = 0
            shadow_depth = max(2, int(round(font_px * 0.05)))
        else:
            outline_width = max(1, int(round(font_px * 0.025 * settings.outline_width)))
            shadow_depth = max(2, int(round(font_px * 0.045)))

    header = f"""[Script Info]
Title: Notcher Captions
ScriptType: v4.00+
WrapStyle: 2
ScaledBorderAndShadow: yes
PlayResX: {play_res_x}
PlayResY: {play_res_y}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{resolved_font},{font_px},{primary_ass},{highlight_ass},{outline_color},{back_color},{bold_flag},0,0,0,100,100,0,0,{border_style},{outline_width},{shadow_depth},5,{margin_h},{margin_h},20,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    batches = group_words_into_batches(
        words, settings.words_per_chunk, settings.preset,
        split_voices=settings.speaker_colors or settings.emotion_styles,
    )
    events: list[str] = []
    clean_fade = "\\fad(60,60)"
    # RLE + PDF enforce strict Right-to-Left paragraph direction in libass/FriBidi
    rle = "\u202B" if lang.rtl else ""
    pdf = "\u202C" if lang.rtl else ""
    apply_upper = settings.uppercase and not lang.rtl and lang.script == "latin"

    base_ass = primary_ass
    for batch in batches:
        lead = next((w for w in batch.words if not w.silent_label), batch.words[0])
        scale, italic = _EMOTION_LOOK.get(lead.emotion, (100, False)) if settings.emotion_styles else (100, False)
        color = speaker_color(lead.speaker, settings)
        primary_ass = hex_to_ass_color(color) if color else base_ass
        look = (
            (f"\\c{primary_ass}" if color else "")
            + (f"\\fscx{scale}\\fscy{scale}" if scale != 100 else "")
            + ("\\i1" if italic else "")
        )
        settled = f"\\an5\\pos({cx},{cy}){look}"
        pos_enter, enter = _entrance_tags(settings.animation, cx, cy, font_px, scale)
        entering = f"{pos_enter}{look}{enter}"
        batch_upper = apply_upper or (
            settings.emotion_styles and lead.emotion == "shouting" and not lang.rtl and lang.script == "latin"
        )
        raw_tokens = [
            (w.text.strip().upper() if batch_upper else w.text.strip())
            for w in batch.words
        ]
        escaped_tokens = [escape_ass_text(t) for t in raw_tokens]
        line_groups = _wrap_tokens(raw_tokens, max(8, int(max_chars_per_line * 100 / max(scale, 100))))

        reveal = settings.animation == "reveal"
        if settings.preset == "clean_batch" and not reveal:
            rendered_lines = [f"{rle}{' '.join(escaped_tokens[i] for i in line)}{pdf}" for line in line_groups]
            body = r"\N".join(rendered_lines)
            start_ts = format_ass_timestamp(batch.start)
            end_ts = format_ass_timestamp(max(batch.end, batch.start + 0.06))
            events.append(f"Dialogue: 0,{start_ts},{end_ts},Default,,0,0,0,,{{{entering if enter else settled + clean_fade}}}{body}")
        else:
            use_pop = settings.preset == "karaoke" and not settings.backdrop and not lang.rtl
            active_ass = primary_ass if settings.preset == "clean_batch" else highlight_ass
            grown = int(round(scale * 1.06))
            spoken_indices = [i for i, w in enumerate(batch.words) if not w.silent_label]
            if not spoken_indices:
                spoken_indices = list(range(len(batch.words)))

            for pos_idx, active_idx in enumerate(spoken_indices):
                # The entrance animates the whole chunk, so the per-word pop waits its turn
                arriving = pos_idx == 0 and bool(enter)
                word = batch.words[active_idx]
                ev_start = word.start if pos_idx > 0 else batch.start
                if pos_idx + 1 < len(spoken_indices):
                    ev_end = batch.words[spoken_indices[pos_idx + 1]].start
                else:
                    ev_end = batch.end
                ev_end = max(ev_end, ev_start + 0.04)

                rendered_lines: list[str] = []
                for line in line_groups:
                    if lang.rtl:
                        # libass splits inline {\c...} overrides into separate LTR-ordered BiDi runs.
                        # Placing runs in visual LTR order ([after] [active] [before]) with RLE/PDF
                        # inside each run produces exact Right-to-Left word order & glow progression.
                        if active_idx in line:
                            pos_in_line = line.index(active_idx)
                            before_ids = line[:pos_in_line]
                            after_ids = line[pos_in_line + 1 :]
                            runs: list[str] = []
                            if after_ids:
                                after_txt = " ".join(escaped_tokens[i] for i in after_ids)
                                hidden = ("{\\alpha&HFF&}", "{\\alpha&H00&}") if reveal else ("", "")
                                runs.append(f"{hidden[0]}{rle}{after_txt}{pdf}{hidden[1]}")
                            runs.append(f"{{\\c{active_ass}}}{rle}{escaped_tokens[active_idx]}{pdf}{{\\c{primary_ass}}}")
                            if before_ids:
                                before_txt = " ".join(escaped_tokens[i] for i in before_ids)
                                runs.append(f"{rle}{before_txt}{pdf}")
                            rendered_lines.append(" ".join(runs))
                        else:
                            plain = f"{rle}{' '.join(escaped_tokens[i] for i in line)}{pdf}"
                            waiting = reveal and line[0] > active_idx
                            rendered_lines.append(f"{{\\alpha&HFF&}}{plain}{{\\alpha&H00&}}" if waiting else plain)
                    else:
                        parts: list[str] = []
                        for i in line:
                            tok = escaped_tokens[i]
                            if i == active_idx:
                                if use_pop and not arriving:
                                    parts.append(
                                        f"{{\\c{active_ass}\\fscx{grown}\\fscy{grown}}}{tok}"
                                        f"{{\\c{primary_ass}\\fscx{scale}\\fscy{scale}}}"
                                    )
                                else:
                                    parts.append(f"{{\\c{active_ass}}}{tok}{{\\c{primary_ass}}}")
                            elif reveal and i > active_idx:
                                parts.append(f"{{\\alpha&HFF&}}{tok}{{\\alpha&H00&}}")
                            else:
                                parts.append(tok)
                        rendered_lines.append(" ".join(parts))

                body = r"\N".join(rendered_lines)
                start_ts = format_ass_timestamp(ev_start)
                end_ts = format_ass_timestamp(ev_end)
                events.append(f"Dialogue: 0,{start_ts},{end_ts},Default,,0,0,0,,{{{entering if arriving else settled}}}{body}")

    return header + "\n".join(events) + "\n"


def write_ass_file(
    words: list[WordTiming],
    video: VideoInfo,
    settings: CaptionSettings,
    dest_path: Path,
    font_name: str | None = None,
    target_size: tuple[int, int] | None = None,
    chapter_text: str | None = None,
) -> Path:
    content = generate_ass_subtitles(
        words,
        video,
        settings,
        font_name=font_name,
        target_size=target_size,
        chapter_text=chapter_text,
    )
    dest_path.write_text(content, encoding="utf-8-sig")
    return dest_path


def _clock(seconds: float, separator: str) -> str:
    ms = max(0, int(round(seconds * 1000)))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d}{separator}{ms % 1000:03d}"


def write_subtitle_files(words: list[WordTiming], settings: CaptionSettings, video_path: Path) -> list[Path]:
    """Save .srt and .vtt files beside the video, in comfortable reading-length lines."""
    batches = group_words_into_batches(words, max(8, settings.words_per_chunk), "reading_block")
    texts = [" ".join(w.text.strip() for w in b.words) for b in batches]
    srt = "\n".join(
        f"{i}\n{_clock(b.start, ',')} --> {_clock(b.end, ',')}\n{text}\n"
        for i, (b, text) in enumerate(zip(batches, texts), 1)
    )
    escaped = [t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;") for t in texts]
    vtt = "WEBVTT\n\n" + "\n".join(
        f"{_clock(b.start, '.')} --> {_clock(b.end, '.')}\n{text}\n" for b, text in zip(batches, escaped)
    )
    paths = [video_path.with_suffix(".srt"), video_path.with_suffix(".vtt")]
    for path, content in zip(paths, (srt, vtt)):
        path.write_text(content, encoding="utf-8")
    return paths
