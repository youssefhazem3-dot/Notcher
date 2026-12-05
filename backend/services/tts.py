from __future__ import annotations

import asyncio
import difflib
import re
import subprocess
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import edge_tts

from backend.models import VoiceInfo, VoiceSettings
from backend.services.ffmpeg_locator import find_ffmpeg
from backend.services.video_probe import probe_audio_duration


TITLE_PAUSE_SECONDS = 0.75
PARAGRAPH_PAUSE_SECONDS = 0.65
SCENE_BREAK_PAUSE_SECONDS = 1.15


@dataclass
class WordTiming:
    text: str
    start: float
    end: float
    paragraph_id: int = 0


@dataclass
class SynthesisResult:
    audio_path: Path
    duration: float
    words: list[WordTiming]
    title_duration: float = 0.0
    title_pause: float = 0.0


@dataclass
class _TTSSegment:
    text: str
    paragraph_id: int
    pause_after: float
    is_title: bool = False


# Curated top famous / highest-quality voices per language (keeps voice picker crisp & uncluttered)
FAMOUS_VOICES: list[tuple[str, str, str, str]] = [
    # English
    ("en-US-BrianNeural", "Brian — US Male (Warm Narrator)", "en", "English"),
    ("en-US-AndrewNeural", "Andrew — US Male (Natural Storyteller)", "en", "English"),
    ("en-US-AvaNeural", "Ava — US Female (Expressive)", "en", "English"),
    ("en-US-EmmaNeural", "Emma — US Female (Clear & Smooth)", "en", "English"),
    ("en-US-ChristopherNeural", "Christopher — US Male (Deep & Calm)", "en", "English"),
    ("en-GB-RyanNeural", "Ryan — UK Male (Dramatic Fiction)", "en", "English"),
    ("en-GB-SoniaNeural", "Sonia — UK Female (Literary)", "en", "English"),
    ("en-AU-WilliamNeural", "William — AU Male (Crisp)", "en", "English"),
    # Arabic
    ("ar-SA-HamedNeural", "Hamed — Saudi Male (Deep & Clear)", "ar", "Arabic"),
    ("ar-SA-ZariyahNeural", "Zariyah — Saudi Female (Warm)", "ar", "Arabic"),
    ("ar-EG-ShakirNeural", "Shakir — Egyptian Male (Expressive)", "ar", "Arabic"),
    ("ar-EG-SalmaNeural", "Salma — Egyptian Female (Natural)", "ar", "Arabic"),
    ("ar-AE-HamdanNeural", "Hamdan — UAE Male (Smooth)", "ar", "Arabic"),
    # Spanish
    ("es-ES-AlvaroNeural", "Alvaro — Spain Male", "es", "Spanish"),
    ("es-ES-ElviraNeural", "Elvira — Spain Female", "es", "Spanish"),
    ("es-MX-JorgeNeural", "Jorge — Mexico Male", "es", "Spanish"),
    ("es-MX-DaliaNeural", "Dalia — Mexico Female", "es", "Spanish"),
    # French
    ("fr-FR-HenriNeural", "Henri — France Male", "fr", "French"),
    ("fr-FR-DeniseNeural", "Denise — France Female", "fr", "French"),
    ("fr-FR-RemyMultilingualNeural", "Remy — France Male (Storytelling)", "fr", "French"),
    ("fr-FR-VivienneMultilingualNeural", "Vivienne — France Female (Expressive)", "fr", "French"),
    # German
    ("de-DE-ConradNeural", "Conrad — Germany Male", "de", "German"),
    ("de-DE-KatjaNeural", "Katja — Germany Female", "de", "German"),
    ("de-DE-FlorianMultilingualNeural", "Florian — Germany Male (Warm)", "de", "German"),
    # Japanese
    ("ja-JP-KeitaNeural", "Keita — Japan Male", "ja", "Japanese"),
    ("ja-JP-NanamiNeural", "Nanami — Japan Female", "ja", "Japanese"),
    # Korean
    ("ko-KR-InJoonNeural", "InJoon — Korea Male", "ko", "Korean"),
    ("ko-KR-SunHiNeural", "SunHi — Korea Female", "ko", "Korean"),
    # Chinese
    ("zh-CN-YunxiNeural", "Yunxi — Mandarin Male (Storytelling)", "zh", "Chinese"),
    ("zh-CN-XiaoxiaoNeural", "Xiaoxiao — Mandarin Female (Expressive)", "zh", "Chinese"),
    ("zh-CN-YunjianNeural", "Yunjian — Mandarin Male (Dramatic)", "zh", "Chinese"),
    # Portuguese
    ("pt-BR-AntonioNeural", "Antonio — Brazil Male", "pt", "Portuguese"),
    ("pt-BR-FranciscaNeural", "Francisca — Brazil Female", "pt", "Portuguese"),
    # Italian
    ("it-IT-DiegoNeural", "Diego — Italy Male", "it", "Italian"),
    ("it-IT-ElsaNeural", "Elsa — Italy Female", "it", "Italian"),
    # Russian
    ("ru-RU-DmitryNeural", "Dmitry — Russia Male", "ru", "Russian"),
    ("ru-RU-SvetlanaNeural", "Svetlana — Russia Female", "ru", "Russian"),
    # Turkish
    ("tr-TR-AhmetNeural", "Ahmet — Turkey Male", "tr", "Turkish"),
    ("tr-TR-EmelNeural", "Emel — Turkey Female", "tr", "Turkish"),
    # Hindi
    ("hi-IN-MadhurNeural", "Madhur — India Male", "hi", "Hindi"),
    ("hi-IN-SwaraNeural", "Swara — India Female", "hi", "Hindi"),
    # Hebrew
    ("he-IL-AvriNeural", "Avri — Israel Male", "he", "Hebrew"),
    ("he-IL-HilaNeural", "Hila — Israel Female", "he", "Hebrew"),
    # Persian
    ("fa-IR-FaridNeural", "Farid — Iran Male", "fa", "Persian"),
    ("fa-IR-DilaraNeural", "Dilara — Iran Female", "fa", "Persian"),
    # Urdu
    ("ur-PK-AsadNeural", "Asad — Pakistan Male", "ur", "Urdu"),
    ("ur-PK-UzmaNeural", "Uzma — Pakistan Female", "ur", "Urdu"),
    # Indonesian
    ("id-ID-ArdiNeural", "Ardi — Indonesia Male", "id", "Indonesian"),
    ("id-ID-GadisNeural", "Gadis — Indonesia Female", "id", "Indonesian"),
    # Dutch
    ("nl-NL-MaartenNeural", "Maarten — Netherlands Male", "nl", "Dutch"),
    ("nl-NL-ColetteNeural", "Colette — Netherlands Female", "nl", "Dutch"),
    # Polish
    ("pl-PL-MarekNeural", "Marek — Poland Male", "pl", "Polish"),
    ("pl-PL-ZofiaNeural", "Zofia — Poland Female", "pl", "Polish"),
]

DEFAULT_PREVIEW_LINE = (
    "He stepped into the silent hall, where pale moonlight filtered through shattered stained glass."
)

_WORD_CORE_RE = re.compile(r"[^\w\u0600-\u06FF\u0590-\u05FF\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]+", re.UNICODE)


def normalize_chapter_text(text: str) -> str:
    """Preserve exact novel punctuation/quotes/dashes; only normalize line endings and stray spaces."""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n[ \t]*\n+", "\n\n", cleaned)
    return cleaned.strip()


def split_into_paragraphs(text: str) -> list[str]:
    """Split novel text on blank-line paragraph gaps (joining soft wraps inside each paragraph)."""
    normalized = normalize_chapter_text(text)
    if not normalized:
        return []
    raw_paras = re.split(r"\n[ \t]*\n+", normalized)
    paragraphs: list[str] = []
    for p in raw_paras:
        joined = re.sub(r"\s*\n\s*", " ", p).strip()
        if joined:
            paragraphs.append(joined)
    return paragraphs


def _split_long_paragraph(para: str, max_chars: int = 1800) -> list[str]:
    if len(para) <= max_chars:
        return [para]
    sentences = re.split(r"(?<=[.!?…\"'\]؟。！？])\s+", para)
    parts: list[str] = []
    buf = ""
    for sent in sentences:
        sent = sent.strip()
        if not sent:
            continue
        if len(sent) > max_chars:
            if buf:
                parts.append(buf)
                buf = ""
            words = sent.split()
            sub = ""
            for w in words:
                cand = f"{sub} {w}".strip() if sub else w
                if len(cand) <= max_chars:
                    sub = cand
                else:
                    if sub:
                        parts.append(sub)
                    sub = w
            if sub:
                parts.append(sub)
        else:
            cand = f"{buf} {sent}".strip() if buf else sent
            if len(cand) <= max_chars:
                buf = cand
            else:
                if buf:
                    parts.append(buf)
                buf = sent
    if buf:
        parts.append(buf)
    return parts


def split_text_for_tts(text: str, max_chars: int = 1800) -> list[str]:
    """Return paragraph-aware TTS chunks (each <= max_chars)."""
    chunks: list[str] = []
    for para in split_into_paragraphs(text):
        chunks.extend(_split_long_paragraph(para, max_chars=max_chars))
    return chunks


_ORNAMENT_RE = re.compile(r"[△▲▽▼※★☆◆◇■□●○•·▪▫═─━┃┄┅┆┇┈┉┊┋~^*_=+|<>]+")


def _has_speakable_text(text: str) -> bool:
    """True only if text contains at least one letter or digit a TTS engine can speak."""
    return any(ch.isalnum() for ch in text)


def _prepare_tts_input(text: str) -> str:
    """Clean ornamental symbols only for TTS speech while captions still align to original text."""
    cleaned = _ORNAMENT_RE.sub(" ", text)
    cleaned = re.sub(r"[—–\-]{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _build_segments(text: str, title: str = "", max_chars: int = 1800) -> list[_TTSSegment]:
    segments: list[_TTSSegment] = []
    clean_title = " ".join((title or "").strip().split())
    if clean_title and _has_speakable_text(clean_title):
        segments.append(
            _TTSSegment(
                text=clean_title,
                paragraph_id=-1,
                pause_after=TITLE_PAUSE_SECONDS,
                is_title=True,
            )
        )

    raw_paragraphs = split_into_paragraphs(text)
    # Filter out pure decorative scene-break dividers (e.g. "△▼△▼△▼△", "***", "---", "※ ※ ※", "[……]")
    # and convert them into a longer scene-break pause on the preceding paragraph!
    speakable_paras: list[tuple[str, float]] = []
    for para in raw_paragraphs:
        if not _has_speakable_text(_prepare_tts_input(para)):
            if speakable_paras:
                prev_text, _ = speakable_paras[-1]
                speakable_paras[-1] = (prev_text, SCENE_BREAK_PAUSE_SECONDS)
            continue
        speakable_paras.append((para, PARAGRAPH_PAUSE_SECONDS))

    for p_idx, (para, para_pause) in enumerate(speakable_paras):
        sub_parts = _split_long_paragraph(para, max_chars=max_chars)
        is_last_para = p_idx == len(speakable_paras) - 1
        for s_idx, sub in enumerate(sub_parts):
            if not _has_speakable_text(_prepare_tts_input(sub)):
                continue
            is_last_sub = s_idx == len(sub_parts) - 1
            pause = 0.0 if (not is_last_sub or is_last_para) else para_pause
            segments.append(
                _TTSSegment(
                    text=sub,
                    paragraph_id=p_idx,
                    pause_after=pause,
                    is_title=False,
                )
            )
    return segments


def _token_match_key(token: str) -> str:
    # Normalize curly apostrophes so it’s matches it's cleanly
    norm = token.replace("\u2019", "'").replace("\u2018", "'").lower()
    core = _WORD_CORE_RE.sub("", norm)
    return core


def tokenize_preserving_punctuation(text: str) -> list[str]:
    """
    Tokenize novel text keeping every exact punctuation mark, quote, bracket, and dash.
    Standalone punctuation tokens (like '—' between words) attach cleanly to their neighbor
    so captions display the exact novel text without orphan punctuation chunks.
    """
    raw = [t for t in text.strip().split() if t]
    if not raw:
        return []

    merged: list[str] = []
    pending_prefix = ""
    for tok in raw:
        key = _token_match_key(tok)
        if not key:
            # Pure punctuation token (e.g. '—' in 'cleaner — however,')
            if merged:
                merged[-1] = f"{merged[-1]} {tok}"
            else:
                pending_prefix = f"{pending_prefix} {tok}".strip() if pending_prefix else tok
        else:
            if pending_prefix:
                merged.append(f"{pending_prefix} {tok}")
                pending_prefix = ""
            else:
                merged.append(tok)

    if pending_prefix:
        if merged:
            merged[-1] = f"{merged[-1]} {pending_prefix}"
        else:
            merged.append(pending_prefix)
    return merged


def align_words_with_original_text(
    original_text: str,
    boundary_words: list[WordTiming],
    paragraph_id: int = 0,
    total_duration: float = 0.0,
) -> list[WordTiming]:
    """
    Map Edge TTS WordBoundary timings back onto the exact original novel tokens
    so all punctuation, quotes, colons, brackets, and dashes appear verbatim in captions.
    """
    orig_tokens = tokenize_preserving_punctuation(original_text)
    if not orig_tokens:
        return [
            WordTiming(text=w.text, start=w.start, end=w.end, paragraph_id=paragraph_id)
            for w in boundary_words
        ]

    # CJK text without spaces: keep boundary tokens directly if original didn't split
    if len(orig_tokens) == 1 and len(boundary_words) > 2:
        return [
            WordTiming(text=w.text, start=w.start, end=w.end, paragraph_id=paragraph_id)
            for w in boundary_words
        ]

    if not boundary_words:
        interp = interpolate_sentence_words(original_text, 0.0, total_duration)
        return [
            WordTiming(text=w.text, start=w.start, end=w.end, paragraph_id=paragraph_id)
            for w in interp
        ]

    orig_keys = [_token_match_key(t) for t in orig_tokens]
    bnd_keys = [_token_match_key(w.text) for w in boundary_words]

    matcher = difflib.SequenceMatcher(None, orig_keys, bnd_keys, autojunk=False)
    aligned: list[Optional[WordTiming]] = [None] * len(orig_tokens)

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                bw = boundary_words[j1 + k]
                aligned[i1 + k] = WordTiming(
                    text=orig_tokens[i1 + k],
                    start=bw.start,
                    end=bw.end,
                    paragraph_id=paragraph_id,
                )
        elif tag == "replace":
            span_start = boundary_words[j1].start
            span_end = max(boundary_words[j2 - 1].end, span_start + 0.05)
            sub_orig = orig_tokens[i1:i2]
            weights = [max(len(_token_match_key(t)), 1) for t in sub_orig]
            wsum = sum(weights) or 1
            cursor = span_start
            for k, (tok, wt) in enumerate(zip(sub_orig, weights)):
                dur = (span_end - span_start) * (wt / wsum)
                aligned[i1 + k] = WordTiming(
                    text=tok,
                    start=cursor,
                    end=cursor + max(dur, 0.04),
                    paragraph_id=paragraph_id,
                )
                cursor += dur
        # 'delete' (unmatched orig tokens) filled cleanly from neighboring anchors below

    # Fill any unmatched original tokens smoothly between surrounding anchors
    n = len(aligned)
    idx = 0
    while idx < n:
        if aligned[idx] is not None:
            idx += 1
            continue
        run_start = idx
        while idx < n and aligned[idx] is None:
            idx += 1
        run_end = idx

        prev_end = aligned[run_start - 1].end if run_start > 0 and aligned[run_start - 1] else 0.0
        next_start = (
            aligned[run_end].start
            if run_end < n and aligned[run_end]
            else max(total_duration, prev_end + 0.12 * (run_end - run_start))
        )
        if next_start <= prev_end:
            next_start = prev_end + 0.06 * (run_end - run_start)

        step = (next_start - prev_end) / (run_end - run_start)
        for k in range(run_start, run_end):
            st = prev_end + (k - run_start) * step
            en = st + max(step, 0.04)
            aligned[k] = WordTiming(
                text=orig_tokens[k],
                start=st,
                end=en,
                paragraph_id=paragraph_id,
            )

    result = [w for w in aligned if w is not None]
    # Keep timestamps strictly monotonic
    for k in range(len(result) - 1):
        if result[k].end > result[k + 1].start:
            result[k].end = max(result[k].start + 0.02, result[k + 1].start)
    return result


def extract_preview_sentence(text: str) -> str:
    normalized = normalize_chapter_text(text)
    if not normalized:
        return DEFAULT_PREVIEW_LINE
    first_para = normalized.split("\n\n")[0].strip()
    sentences = re.split(r"(?<=[.!?؟])\s+", first_para)
    sample = sentences[0].strip() if sentences else first_para
    if len(sample) > 220:
        sample = sample[:220].rsplit(" ", 1)[0].rstrip(",;:") + "."
    return sample or DEFAULT_PREVIEW_LINE


def format_rate(speed: float) -> str:
    pct = int(round((speed - 1.0) * 100))
    return f"{pct:+d}%"


def format_pitch(pitch: int) -> str:
    return f"{pitch:+d}Hz"


def interpolate_sentence_words(sentence_text: str, start: float, duration: float) -> list[WordTiming]:
    """Fallback word timing distributor when a voice only emits SentenceBoundary events."""
    cleaned = sentence_text.strip()
    if not cleaned:
        return []
    raw_words = tokenize_preserving_punctuation(cleaned)
    # Handle CJK sentences without whitespace by grouping 2 characters per token
    if len(raw_words) == 1 and len(cleaned) > 6 and re.search(r"[\u3040-\u30FF\u4E00-\u9FFF]", cleaned):
        raw_words = [cleaned[i : i + 2] for i in range(0, len(cleaned), 2)]

    safe_dur = max(duration, 0.08 * len(raw_words))
    weights = []
    for w in raw_words:
        base = max(len(re.sub(r"[\s.,!?;:\u060C\u061B\u061F。！？、]", "", w)), 1)
        if w.endswith((".", "!", "?", "؟", "。", "！", "？")):
            base += 2.5
        elif w.endswith((",", ";", ":", "،", "؛", "、")):
            base += 1.2
        weights.append(base)
    total_w = sum(weights) or 1.0
    cursor = start
    result: list[WordTiming] = []
    for w, wt in zip(raw_words, weights):
        wdur = safe_dur * (wt / total_w)
        result.append(WordTiming(text=w, start=cursor, end=cursor + wdur))
        cursor += wdur
    return result


async def _generate_silence_mp3(ffmpeg: str, duration: float, dest: Path) -> float:
    """Create a homogeneous 24kHz mono MP3 silence clip matching Edge TTS's native audio stream."""
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=24000:cl=mono",
        "-t",
        f"{duration:.3f}",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "48k",
        str(dest),
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        creationflags=creationflags,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"Failed to generate silence pause: {stderr.decode(errors='replace')}")
    probed = probe_audio_duration(str(dest))
    return probed if probed > 0 else duration


class TTSProvider(ABC):
    @abstractmethod
    async def list_voices(self) -> list[VoiceInfo]:
        ...

    @abstractmethod
    async def synthesize_preview(self, text: str, settings: VoiceSettings) -> bytes:
        ...

    @abstractmethod
    async def synthesize_chapter(
        self,
        text: str,
        settings: VoiceSettings,
        work_dir: Path,
        title: str = "",
        on_progress: Optional[Callable[[int, int], None]] = None,
        cancel_event: Optional[asyncio.Event] = None,
    ) -> SynthesisResult:
        ...


class EdgeTTSProvider(TTSProvider):
    def __init__(self) -> None:
        self._voices_cache: Optional[list[VoiceInfo]] = None

    async def list_voices(self) -> list[VoiceInfo]:
        if self._voices_cache is not None:
            return self._voices_cache

        raw_voices = await edge_tts.list_voices()
        available_by_short = {
            item.get("ShortName", ""): item for item in raw_voices if item.get("ShortName")
        }

        voices: list[VoiceInfo] = []
        for short, label, lang_code, lang_name in FAMOUS_VOICES:
            item = available_by_short.get(short)
            if not item:
                continue
            voices.append(
                VoiceInfo(
                    short_name=short,
                    display_name=label,
                    locale=item.get("Locale", ""),
                    language_code=lang_code,
                    language_name=lang_name,
                    gender=item.get("Gender", ""),
                    curated=True,
                )
            )

        self._voices_cache = voices
        return voices

    async def synthesize_preview(self, text: str, settings: VoiceSettings) -> bytes:
        sample = extract_preview_sentence(text)
        comm = edge_tts.Communicate(
            sample,
            voice=settings.voice,
            rate=format_rate(settings.speed),
            pitch=format_pitch(settings.pitch),
        )
        audio_buf = bytearray()
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                audio_buf.extend(chunk["data"])
        return bytes(audio_buf)

    async def _synthesize_single_chunk(
        self,
        chunk_text: str,
        settings: VoiceSettings,
        out_mp3: Path,
        paragraph_id: int = 0,
        cancel_event: Optional[asyncio.Event] = None,
    ) -> tuple[list[WordTiming], float]:
        tts_text = _prepare_tts_input(chunk_text)
        if not _has_speakable_text(tts_text):
            return [], 0.0

        last_err: Optional[Exception] = None
        for attempt in range(4):
            if cancel_event and cancel_event.is_set():
                raise asyncio.CancelledError("Render cancelled during TTS.")
            try:
                # On retry after empty audio, fall back to alphanumeric+basic punctuation only
                send_text = tts_text
                if attempt >= 2:
                    send_text = re.sub(r"[^\w\s.,!?'\u0600-\u06FF\u0590-\u05FF\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]+", " ", tts_text)
                    send_text = re.sub(r"\s+", " ", send_text).strip()
                    if not _has_speakable_text(send_text):
                        return [], 0.0

                comm = edge_tts.Communicate(
                    send_text,
                    voice=settings.voice,
                    rate=format_rate(settings.speed),
                    pitch=format_pitch(settings.pitch),
                    boundary="WordBoundary",
                )
                word_events: list[WordTiming] = []
                sentence_events: list[WordTiming] = []
                audio_bytes_written = 0
                with out_mp3.open("wb") as f:
                    async for msg in comm.stream():
                        if cancel_event and cancel_event.is_set():
                            raise asyncio.CancelledError("Render cancelled during TTS.")
                        mtype = msg.get("type")
                        if mtype == "audio":
                            f.write(msg["data"])
                            audio_bytes_written += len(msg["data"])
                        elif mtype == "WordBoundary":
                            start_s = msg["offset"] / 10_000_000.0
                            dur_s = msg["duration"] / 10_000_000.0
                            txt = str(msg.get("text", "")).strip()
                            if txt:
                                word_events.append(
                                    WordTiming(
                                        text=txt,
                                        start=start_s,
                                        end=start_s + max(dur_s, 0.04),
                                        paragraph_id=paragraph_id,
                                    )
                                )
                        elif mtype == "SentenceBoundary":
                            start_s = msg["offset"] / 10_000_000.0
                            dur_s = msg["duration"] / 10_000_000.0
                            txt = str(msg.get("text", "")).strip()
                            if txt:
                                sentence_events.extend(interpolate_sentence_words(txt, start_s, dur_s))

                if audio_bytes_written == 0:
                    raise RuntimeError("No audio bytes received from Edge TTS")

                chunk_dur = probe_audio_duration(str(out_mp3))
                raw_timings = word_events if word_events else sentence_events
                if chunk_dur <= 0 and raw_timings:
                    chunk_dur = raw_timings[-1].end

                aligned = align_words_with_original_text(
                    original_text=chunk_text,
                    boundary_words=raw_timings,
                    paragraph_id=paragraph_id,
                    total_duration=chunk_dur,
                )
                return aligned, chunk_dur
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last_err = exc
                if attempt < 3:
                    await asyncio.sleep(1.2 * (attempt + 1))

        # If a short soundless/weird fragment still yields no audio, skip cleanly rather than failing the whole chapter
        if len(tts_text) <= 24 and "without sending any audio" in str(last_err).lower():
            return [], 0.0
        raise RuntimeError(f"Edge TTS failed after 4 attempts: {last_err}")

    async def synthesize_chapter(
        self,
        text: str,
        settings: VoiceSettings,
        work_dir: Path,
        title: str = "",
        on_progress: Optional[Callable[[int, int], None]] = None,
        cancel_event: Optional[asyncio.Event] = None,
    ) -> SynthesisResult:
        segments = _build_segments(text, title=title, max_chars=1800)
        if not segments:
            raise ValueError("Chapter text has no speakable words.")

        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("FFmpeg not found.")

        # Gentle concurrency (2 at a time) avoids Edge TTS rate-limit drops on 100+ paragraph chapters
        sem = asyncio.Semaphore(2)
        completed_count = 0
        total_segments = len(segments)
        results: list[Optional[tuple[Path, list[WordTiming], float]]] = [None] * total_segments

        async def run_one(idx: int, seg: _TTSSegment) -> None:
            nonlocal completed_count
            async with sem:
                if cancel_event and cancel_event.is_set():
                    raise asyncio.CancelledError("Render cancelled.")
                out_mp3 = work_dir / f"seg_{idx:04d}.mp3"
                words, dur = await self._synthesize_single_chunk(
                    chunk_text=seg.text,
                    settings=settings,
                    out_mp3=out_mp3,
                    paragraph_id=seg.paragraph_id,
                    cancel_event=cancel_event,
                )
                results[idx] = (out_mp3, words, dur)
                completed_count += 1
                if on_progress:
                    on_progress(completed_count, total_segments)

        await asyncio.gather(*(run_one(i, seg) for i, seg in enumerate(segments)))

        # Prepare reusable silence MP3 clips as needed
        silence_cache: dict[float, tuple[Path, float]] = {}
        needed_pauses = sorted({seg.pause_after for seg in segments if seg.pause_after > 0})
        for pause_sec in needed_pauses:
            s_path = work_dir / f"silence_{int(round(pause_sec * 1000))}ms.mp3"
            actual_dur = await _generate_silence_mp3(ffmpeg, pause_sec, s_path)
            silence_cache[pause_sec] = (s_path, actual_dur)

        # Assemble exact timeline with zero drift
        concat_files: list[Path] = []
        all_words: list[WordTiming] = []
        cumulative_offset = 0.0
        title_duration = 0.0
        title_pause = 0.0

        for idx, seg in enumerate(segments):
            entry = results[idx]
            assert entry is not None
            mp3_path, seg_words, seg_dur = entry
            if seg_dur <= 0 or not mp3_path.exists() or mp3_path.stat().st_size == 0:
                continue

            concat_files.append(mp3_path)

            if seg.is_title:
                title_duration = round(seg_dur, 3)
            else:
                for w in seg_words:
                    all_words.append(
                        WordTiming(
                            text=w.text,
                            start=w.start + cumulative_offset,
                            end=w.end + cumulative_offset,
                            paragraph_id=seg.paragraph_id,
                        )
                    )

            cumulative_offset += seg_dur

            if seg.pause_after > 0:
                s_path, s_dur = silence_cache[seg.pause_after]
                concat_files.append(s_path)
                if seg.is_title:
                    title_pause = round(s_dur, 3)
                cumulative_offset += s_dur

        if not concat_files:
            raise RuntimeError("No audio segments were produced by Edge TTS.")

        if len(concat_files) == 1:
            final_audio = concat_files[0]
            total_duration = probe_audio_duration(str(final_audio)) or cumulative_offset
        else:
            final_audio = work_dir / "narration.m4a"
            concat_list = work_dir / "concat.txt"
            concat_list.write_text(
                "\n".join(f"file '{p.as_posix()}'" for p in concat_files),
                encoding="utf-8",
            )
            cmd = [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-ar",
                "48000",
                str(final_audio),
            ]
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                creationflags=creationflags,
            )
            _, stderr = await proc.communicate()
            if proc.returncode != 0:
                raise RuntimeError(f"Failed to concatenate narration segments: {stderr.decode(errors='replace')}")
            total_duration = probe_audio_duration(str(final_audio)) or cumulative_offset

        return SynthesisResult(
            audio_path=final_audio,
            duration=round(total_duration, 3),
            words=all_words,
            title_duration=title_duration,
            title_pause=title_pause,
        )


class HybridTTSProvider(TTSProvider):
    """Routes seamlessly between Online (Edge TTS) and Local (Kokoro-82M + Piper) voices."""

    def __init__(self, online: EdgeTTSProvider) -> None:
        self.online = online

    async def list_voices(self) -> list[VoiceInfo]:
        from backend.services.local_tts import local_tts_provider

        local_voices = local_tts_provider.list_voices()
        online_voices: list[VoiceInfo] = []
        try:
            online_voices = await asyncio.wait_for(self.online.list_voices(), timeout=6.0)
        except Exception:
            # Stay fully functional with local voices even when completely offline!
            online_voices = []

        if not online_voices and not local_voices:
            raise RuntimeError("No voices available (offline and local voice models are not installed).")
        return [*online_voices, *local_voices]

    async def synthesize_preview(self, text: str, settings: VoiceSettings) -> bytes:
        from backend.services.local_tts import is_local_voice, local_tts_provider

        if is_local_voice(settings.voice):
            return await local_tts_provider.synthesize_preview(text, settings)
        return await self.online.synthesize_preview(text, settings)

    async def synthesize_chapter(
        self,
        text: str,
        settings: VoiceSettings,
        work_dir: Path,
        title: str = "",
        on_progress: Optional[Callable[[int, int], None]] = None,
        cancel_event: Optional[asyncio.Event] = None,
    ) -> SynthesisResult:
        from backend.services.local_tts import is_local_voice, local_tts_provider

        if is_local_voice(settings.voice):
            return await local_tts_provider.synthesize_chapter(
                text=text,
                settings=settings,
                work_dir=work_dir,
                title=title,
                on_progress=on_progress,
                cancel_event=cancel_event,
            )
        return await self.online.synthesize_chapter(
            text=text,
            settings=settings,
            work_dir=work_dir,
            title=title,
            on_progress=on_progress,
            cancel_event=cancel_event,
        )


edge_tts_provider = EdgeTTSProvider()
tts_provider = HybridTTSProvider(edge_tts_provider)
