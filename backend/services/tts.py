from __future__ import annotations

import asyncio
import difflib
import hashlib
import json
import re
import shutil
import tempfile
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Optional

import edge_tts

from backend.models import ScriptLine, VoiceInfo, VoiceSettings
from backend.services.ffmpeg_locator import SUBPROCESS_NO_WINDOW, find_ffmpeg
from backend.services.novel_parser import normalize_chapter_text, split_into_paragraphs
from backend.services.script import PARAGRAPH_PAUSE_SECONDS, SCENE_BREAK_PAUSE_SECONDS  # noqa: F401
from backend.services.video_probe import probe_audio_duration


TITLE_PAUSE_SECONDS = 0.75
INLINE_PAUSE_SECONDS = 0.12  # between a quote and its "she said"

TTS_CACHE_DIR = Path(tempfile.gettempdir()) / "notcher_tts_cache"
TTS_CACHE_MAX_AGE_SECONDS = 7 * 24 * 3600  # auto-prune segments older than 7 days
TTS_RECONNECT_MAX_WAIT_SECONDS = 180.0
TTS_RECONNECT_POLL_SECONDS = 4.0


def _segment_cache_key(
    display_text: str,
    tts_text: str,
    display_prefix: str,
    voice_id: str,
    speed: float,
    pitch: int,
    is_title: bool,
    normalize_novel_text: bool,
    volume: int = 0,
    style: str = "",
    intensity: float = 0.0,
    take: int = 0,
) -> str:
    payload = json.dumps(
        {
            "v": 3,
            "display_text": display_text,
            "tts_text": tts_text,
            "display_prefix": display_prefix,
            "voice_id": voice_id,
            "speed": round(float(speed), 3),
            "pitch": int(pitch),
            "is_title": bool(is_title),
            "norm": bool(normalize_novel_text),
            "volume": int(volume),
            "style": style,
            "intensity": round(float(intensity), 2),
            "take": int(take),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:28]


def _load_cached_segment(
    cache_key: str,
    dest_mp3: Path,
    paragraph_id: int,
    cache_dir: Optional[Path] = None,
) -> Optional[tuple[list[WordTiming], float]]:
    base = cache_dir or TTS_CACHE_DIR
    cached_mp3 = base / f"{cache_key}.mp3"
    cached_meta = base / f"{cache_key}.json"
    if not cached_mp3.exists() or not cached_meta.exists():
        return None
    try:
        if cached_mp3.stat().st_size <= 0:
            return None
        meta = json.loads(cached_meta.read_text(encoding="utf-8"))
        dur = float(meta.get("duration") or 0.0)
        if dur <= 0:
            return None
        words = [
            WordTiming(
                text=str(w["text"]),
                start=float(w["start"]),
                end=float(w["end"]),
                paragraph_id=paragraph_id,
                silent_label=bool(w.get("silent_label", False)),
            )
            for w in (meta.get("words") or [])
        ]
        shutil.copy2(cached_mp3, dest_mp3)
        # Touch mtime so active chapters stay fresh in LRU pruning
        try:
            cached_mp3.touch()
            cached_meta.touch()
        except Exception:
            pass
        return words, dur
    except Exception:
        return None


def _save_cached_segment(
    cache_key: str,
    src_mp3: Path,
    words: list[WordTiming],
    duration: float,
    cache_dir: Optional[Path] = None,
) -> None:
    if duration <= 0 or not src_mp3.exists() or src_mp3.stat().st_size <= 0:
        return
    base = cache_dir or TTS_CACHE_DIR
    try:
        base.mkdir(parents=True, exist_ok=True)
        tmp_mp3 = base / f"{cache_key}.tmp.mp3"
        tmp_meta = base / f"{cache_key}.tmp.json"
        final_mp3 = base / f"{cache_key}.mp3"
        final_meta = base / f"{cache_key}.json"

        shutil.copy2(src_mp3, tmp_mp3)
        tmp_mp3.replace(final_mp3)

        payload = {
            "duration": float(duration),
            "words": [
                {
                    "text": w.text,
                    "start": w.start,
                    "end": w.end,
                    "silent_label": bool(w.silent_label),
                }
                for w in words
            ],
        }
        tmp_meta.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp_meta.replace(final_meta)
    except Exception:
        pass


def _prune_old_tts_cache(cache_dir: Optional[Path] = None) -> None:
    base = cache_dir or TTS_CACHE_DIR
    if not base.exists():
        return
    cutoff = time.time() - TTS_CACHE_MAX_AGE_SECONDS
    try:
        for f in base.iterdir():
            if f.is_file():
                try:
                    if f.stat().st_mtime < cutoff:
                        f.unlink(missing_ok=True)
                except Exception:
                    pass
    except Exception:
        pass


def _is_network_disconnect_error(exc: Exception) -> bool:
    """Detect internet drop / socket / DNS / WebSocket disconnect errors worth waiting to reconnect."""
    if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
        return True
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    net_tokens = (
        "clienterror",
        "clientconnector",
        "serverdisconnected",
        "wsserverhandshake",
        "connect",
        "getaddrinfo",
        "name or service not known",
        "temporary failure in name resolution",
        "timed out",
        "timeout",
        "network",
        "socket",
        "reset by peer",
        "broken pipe",
        "ssl",
        "502",
        "503",
        "504",
    )
    return any(tok in name or tok in msg for tok in net_tokens)


async def _sleep_cancelable(seconds: float, cancel_event: Optional[asyncio.Event]) -> None:
    end_ts = time.monotonic() + max(0.0, seconds)
    while time.monotonic() < end_ts:
        if cancel_event and cancel_event.is_set():
            raise asyncio.CancelledError("Render cancelled during TTS.")
        await asyncio.sleep(min(0.4, max(0.05, end_ts - time.monotonic())))


@dataclass
class WordTiming:
    text: str
    start: float
    end: float
    paragraph_id: int = 0
    silent_label: bool = False
    speaker: Optional[str] = None
    emotion: str = "neutral"


@dataclass
class SegmentTiming:
    line_id: str
    paragraph_id: int
    start: float
    end: float
    emotion: str = "neutral"
    sfx: str = ""


@dataclass
class SynthesisResult:
    audio_path: Path
    duration: float
    words: list[WordTiming]
    title_duration: float = 0.0
    title_pause: float = 0.0
    segments: list[SegmentTiming] = field(default_factory=list)

    def paragraph_starts(self) -> dict[int, float]:
        starts: dict[int, float] = {}
        for seg in self.segments:
            starts.setdefault(seg.paragraph_id, seg.start)
        return starts


@dataclass
class _TTSSegment:
    text: str
    paragraph_id: int
    pause_after: float
    is_title: bool = False
    display_prefix: str = ""
    tts_text: str = ""
    speaker: Optional[str] = None
    voice_id: str = ""
    speed: float = 1.0
    pitch: int = 0
    volume: int = 0
    line_id: str = ""
    emotion: str = "neutral"
    intensity: float = 0.0
    style: str = ""
    take: int = 0
    sfx: str = ""


def prepend_silent_prefix(
    words: list[WordTiming],
    display_prefix: str,
    paragraph_id: int,
) -> list[WordTiming]:
    """Prepend a silent speaker tag (e.g. 'Meili:') to caption words without speaking it aloud."""
    prefix = (display_prefix or "").strip()
    if not prefix or not words:
        return words
    first_start = words[0].start
    prefix_tokens = [tok for tok in prefix.split() if tok]
    prefix_words = [
        WordTiming(
            text=tok,
            start=first_start,
            end=first_start,
            paragraph_id=paragraph_id,
            silent_label=True,
        )
        for tok in prefix_tokens
    ]
    return [*prefix_words, *words]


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


def resolve_voice(
    line: ScriptLine, settings: VoiceSettings, auto_cast: dict[str, str]
) -> str:
    """A hand-picked voice wins, then auto-cast, then the narrator."""
    if not line.speaker:
        return settings.voice
    key = line.speaker.strip().lower()
    picked = {k.strip().lower(): v for k, v in settings.character_voices.items() if k.strip() and v}
    return picked.get(key) or auto_cast.get(key) or settings.voice


def segment_for_line(line: ScriptLine, voice_id: str, settings: VoiceSettings) -> _TTSSegment:
    """Turn one script line into a synthesis request, performed the way its engine allows."""
    from backend.services.expressive_tts import is_expressive_voice
    from backend.services.novel_parser import parse_speaker_prefix, prepare_speech_text
    from backend.services.script import acting_direction, line_prosody

    prefix, body = "", line.text
    if settings.skip_speaker_tags:
        _, prefix, body = parse_speaker_prefix(line.text)

    strength = settings.emotion_strength if settings.expressive_prosody else 0.0
    segment = _TTSSegment(
        text=body,
        paragraph_id=line.paragraph,
        pause_after=0.0,
        display_prefix=prefix,
        tts_text=prepare_speech_text(body, settings),
        speaker=line.speaker,
        voice_id=voice_id,
        speed=settings.speed,
        pitch=settings.pitch,
        line_id=line.id,
        emotion=line.emotion if strength > 0.05 else "neutral",
        take=line.take,
        sfx=line.sfx,
    )
    if is_expressive_voice(voice_id):
        segment.style = acting_direction(line, strength)
        segment.intensity = 0.0 if line.emotion == "neutral" else round(min(1.0, line.intensity * strength), 2)
    else:
        speed, pitch, volume = line_prosody(line.emotion, line.intensity, strength)
        segment.speed = round(max(0.6, min(1.7, settings.speed + speed)), 2)
        segment.pitch = max(-40, min(40, settings.pitch + pitch))
        segment.volume = volume
    return segment


def _build_segments(
    text: str,
    title: str = "",
    max_chars: int = 1800,
    settings: Optional[VoiceSettings] = None,
    available_voices: Optional[list[VoiceInfo]] = None,
    script: Optional[list[ScriptLine]] = None,
) -> list[_TTSSegment]:
    from backend.services.novel_parser import detect_cast, prepare_speech_text
    from backend.services.script import resolve_script, speakable_paragraphs

    eff_settings = settings or VoiceSettings()
    segments: list[_TTSSegment] = []
    clean_title = " ".join((title or "").strip().split())
    if clean_title and _has_speakable_text(clean_title):
        segments.append(
            _TTSSegment(
                text=clean_title,
                paragraph_id=-1,
                pause_after=TITLE_PAUSE_SECONDS,
                is_title=True,
                tts_text=prepare_speech_text(clean_title, eff_settings) or clean_title,
                voice_id=eff_settings.voice,
                speed=eff_settings.speed,
                pitch=eff_settings.pitch,
            )
        )

    lines = resolve_script(text, script)
    auto_cast: dict[str, str] = {}
    if eff_settings.auto_cast_voices and available_voices:
        auto_cast = {
            ch.name.lower(): ch.suggested_voice
            for ch in detect_cast(lines, text, eff_settings.voice, available_voices)
            if ch.suggested_voice
        }

    paragraph_pauses = [pause for _, pause in speakable_paragraphs(text)]
    for idx, line in enumerate(lines):
        base = segment_for_line(line, resolve_voice(line, eff_settings, auto_cast), eff_settings)
        if not _has_speakable_text(base.tts_text):
            continue
        if idx == len(lines) - 1:
            pause = 0.0
        elif lines[idx + 1].paragraph != line.paragraph:
            pause = paragraph_pauses[line.paragraph]
        else:
            pause = INLINE_PAUSE_SECONDS
        if line.pause_after is not None:
            pause = line.pause_after
        parts = _split_long_paragraph(base.text, max_chars=max_chars)
        for part_idx, part in enumerate(parts):
            spoken = prepare_speech_text(part, eff_settings)
            if not _has_speakable_text(spoken):
                continue
            segments.append(
                replace(
                    base,
                    text=part,
                    tts_text=spoken,
                    display_prefix=base.display_prefix if part_idx == 0 else "",
                    sfx=base.sfx if part_idx == 0 else "",
                    pause_after=round(pause, 2) if part_idx == len(parts) - 1 else 0.0,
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


async def _stretch_tilde_words_in_mp3(
    mp3_path: Path,
    words: list[WordTiming],
    total_duration: float,
    enabled: bool = True,
) -> tuple[list[WordTiming], float]:
    """
    Audibly draw out any word containing '~' (e.g. 'apo~logies') using pitch-preserved
    FFmpeg WSOLA atempo ONLY on that word's exact time span, keeping all captions synced.
    """
    if not enabled or not words or total_duration <= 0.1 or not mp3_path.exists():
        return words, total_duration

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return words, total_duration

    # Collect non-silent words containing '~' with valid duration
    stretched_targets: list[tuple[int, float, float, float]] = []
    for idx, w in enumerate(words):
        if w.silent_label or "~" not in w.text:
            continue
        s = max(0.0, min(w.start, total_duration - 0.05))
        e = max(s, min(w.end, total_duration))
        # Extend final stretched word cleanly to audio tail so trailing syllable stretches smoothly
        is_last_spoken = all(nw.silent_label for nw in words[idx + 1 :])
        if is_last_spoken and (total_duration - e) < 0.35:
            e = total_duration
        if (e - s) < 0.08:
            continue
        tildes = min(3, w.text.count("~"))
        tempo = 0.68 if tildes == 1 else (0.60 if tildes == 2 else 0.54)
        # Ensure no overlap with previous target
        if stretched_targets and s < stretched_targets[-1][2]:
            s = stretched_targets[-1][2]
        if (e - s) >= 0.08:
            stretched_targets.append((idx, s, e, tempo))

    if not stretched_targets:
        return words, total_duration

    # Partition [0, total_duration] into contiguous intervals with per-interval tempo
    intervals: list[tuple[float, float, float, bool]] = []  # (start, end, tempo, is_final)
    cursor = 0.0
    for _, s, e, tempo in stretched_targets:
        if s > cursor + 0.015:
            intervals.append((cursor, s, 1.0, False))
        intervals.append((max(cursor, s), e, tempo, False))
        cursor = max(cursor, e)
    if cursor < total_duration - 0.02:
        intervals.append((cursor, total_duration, 1.0, True))
    elif intervals:
        s0, e0, t0, _ = intervals[-1]
        intervals[-1] = (s0, e0, t0, True)

    filter_parts: list[str] = []
    labels: list[str] = []
    for k, (s, e, tempo, is_final) in enumerate(intervals):
        trim_expr = f"atrim=start={s:.4f}" if is_final else f"atrim=start={s:.4f}:end={e:.4f}"
        tempo_expr = f",atempo={tempo:.3f}" if tempo < 0.999 else ""
        filter_parts.append(f"[0:a]{trim_expr},asetpts=PTS-STARTPTS{tempo_expr}[a{k}]")
        labels.append(f"[a{k}]")

    if len(labels) == 1:
        filter_complex = filter_parts[0]
        out_label = labels[0]
    else:
        filter_parts.append(f"{''.join(labels)}concat=n={len(labels)}:v=0:a=1[aout]")
        filter_complex = ";".join(filter_parts)
        out_label = "[aout]"

    stretched_tmp = mp3_path.with_name(f"{mp3_path.stem}_stretched.mp3")
    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(mp3_path),
        "-filter_complex",
        filter_complex,
        "-map",
        out_label,
        "-c:a",
        "libmp3lame",
        "-b:a",
        "128k",
        "-ar",
        "24000",
        "-ac",
        "1",
        str(stretched_tmp),
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        creationflags=SUBPROCESS_NO_WINDOW,
    )
    await proc.communicate()
    if proc.returncode != 0 or not stretched_tmp.exists() or stretched_tmp.stat().st_size == 0:
        stretched_tmp.unlink(missing_ok=True)
        return words, total_duration

    stretched_tmp.replace(mp3_path)
    new_duration = probe_audio_duration(str(mp3_path)) or total_duration

    # Shift word timings accurately to stay locked to the stretched audio
    target_by_idx = {idx: (s, e, tempo) for idx, s, e, tempo in stretched_targets}
    updated: list[WordTiming] = []
    shift = 0.0
    for idx, w in enumerate(words):
        if idx in target_by_idx:
            s, e, tempo = target_by_idx[idx]
            added = (e - s) * (1.0 / tempo - 1.0)
            updated.append(
                WordTiming(
                    text=w.text,
                    start=w.start + shift,
                    end=w.end + shift + added,
                    paragraph_id=w.paragraph_id,
                    silent_label=w.silent_label,
                )
            )
            shift += added
        else:
            updated.append(
                WordTiming(
                    text=w.text,
                    start=w.start + shift,
                    end=w.end + shift,
                    paragraph_id=w.paragraph_id,
                    silent_label=w.silent_label,
                )
            )
    return updated, new_duration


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
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        creationflags=SUBPROCESS_NO_WINDOW,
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
        from backend.services.novel_parser import parse_novel_paragraph

        raw_sample = extract_preview_sentence(text)
        parsed = parse_novel_paragraph(raw_sample, settings)
        sample = parsed.tts_text or DEFAULT_PREVIEW_LINE
        eff_speed = max(0.75, min(1.5, settings.speed + parsed.speed_delta))
        eff_pitch = max(-15, min(15, settings.pitch + parsed.pitch_delta))
        comm = edge_tts.Communicate(
            sample,
            voice=settings.voice,
            rate=format_rate(eff_speed),
            pitch=format_pitch(eff_pitch),
            boundary="WordBoundary",
        )
        audio_buf = bytearray()
        word_events: list[WordTiming] = []
        async for chunk in comm.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                audio_buf.extend(chunk["data"])
            elif ctype == "WordBoundary":
                st = chunk["offset"] / 10_000_000.0
                dur = chunk["duration"] / 10_000_000.0
                txt = str(chunk.get("text", "")).strip()
                if txt:
                    word_events.append(WordTiming(text=txt, start=st, end=st + max(dur, 0.04)))

        raw_bytes = bytes(audio_buf)
        if settings.normalize_novel_text and "~" in parsed.display_body and raw_bytes:
            with tempfile.TemporaryDirectory(prefix="notcher_prev_") as td:
                tmp_mp3 = Path(td) / "preview.mp3"
                tmp_mp3.write_bytes(raw_bytes)
                dur = probe_audio_duration(str(tmp_mp3)) or (word_events[-1].end if word_events else 0.0)
                aligned = align_words_with_original_text(
                    original_text=parsed.display_body,
                    boundary_words=word_events,
                    paragraph_id=0,
                    total_duration=dur,
                )
                await _stretch_tilde_words_in_mp3(tmp_mp3, aligned, dur, enabled=True)
                return tmp_mp3.read_bytes()
        return raw_bytes

    async def _synthesize_single_chunk(
        self,
        chunk_text: str,
        settings: VoiceSettings,
        out_mp3: Path,
        paragraph_id: int = 0,
        cancel_event: Optional[asyncio.Event] = None,
        tts_text_override: Optional[str] = None,
        display_prefix: str = "",
        on_reconnect_wait: Optional[Callable[[], None]] = None,
    ) -> tuple[list[WordTiming], float]:
        tts_text = (tts_text_override or "").strip() or _prepare_tts_input(chunk_text)
        if not _has_speakable_text(tts_text):
            return [], 0.0

        last_err: Optional[Exception] = None
        non_net_attempts = 0
        net_wait_started: Optional[float] = None

        while True:
            if cancel_event and cancel_event.is_set():
                raise asyncio.CancelledError("Render cancelled during TTS.")
            try:
                # On retry after empty audio, fall back to alphanumeric+basic punctuation only
                send_text = tts_text
                if non_net_attempts >= 2:
                    send_text = re.sub(r"[^\w\s.,!?'\u0600-\u06FF\u0590-\u05FF\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]+", " ", tts_text)
                    send_text = re.sub(r"\s+", " ", send_text).strip()
                    if not _has_speakable_text(send_text):
                        return [], 0.0

                comm = edge_tts.Communicate(
                    send_text,
                    voice=settings.voice,
                    rate=format_rate(settings.speed),
                    pitch=format_pitch(settings.pitch),
                    volume=f"{settings.volume:+d}%",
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
                aligned, chunk_dur = await _stretch_tilde_words_in_mp3(
                    out_mp3,
                    aligned,
                    chunk_dur,
                    enabled=settings.normalize_novel_text,
                )
                aligned = prepend_silent_prefix(aligned, display_prefix, paragraph_id)
                return aligned, chunk_dur
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last_err = exc
                if _is_network_disconnect_error(exc):
                    now = time.monotonic()
                    if net_wait_started is None:
                        net_wait_started = now
                    elapsed = now - net_wait_started
                    if elapsed < TTS_RECONNECT_MAX_WAIT_SECONDS:
                        if on_reconnect_wait:
                            on_reconnect_wait()
                        await _sleep_cancelable(TTS_RECONNECT_POLL_SECONDS, cancel_event)
                        continue
                    break
                else:
                    non_net_attempts += 1
                    if non_net_attempts < 4:
                        await _sleep_cancelable(1.2 * non_net_attempts, cancel_event)
                        continue
                    break

        # If a short soundless/weird fragment still yields no audio, skip cleanly rather than failing the whole chapter
        if len(tts_text) <= 24 and "without sending any audio" in str(last_err).lower():
            return [], 0.0
        raise RuntimeError(f"Edge TTS connection failed: {last_err}")


async def _assemble_narration_audio(
    ffmpeg: str,
    segments: list[_TTSSegment],
    results: list[Optional[tuple[Path, list[WordTiming], float]]],
    work_dir: Path,
) -> SynthesisResult:
    """Stitch synthesized segment MP3s with exact silence gaps into a single drift-free narration track."""
    silence_cache: dict[float, tuple[Path, float]] = {}
    needed_pauses = sorted({seg.pause_after for seg in segments if seg.pause_after > 0})
    for pause_sec in needed_pauses:
        s_path = work_dir / f"silence_{int(round(pause_sec * 1000))}ms.mp3"
        actual_dur = await _generate_silence_mp3(ffmpeg, pause_sec, s_path)
        silence_cache[pause_sec] = (s_path, actual_dur)

    concat_files: list[Path] = []
    all_words: list[WordTiming] = []
    timings: list[SegmentTiming] = []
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
                        silent_label=w.silent_label,
                        speaker=seg.speaker,
                        emotion=seg.emotion,
                    )
                )
            timings.append(
                SegmentTiming(
                    line_id=seg.line_id,
                    paragraph_id=seg.paragraph_id,
                    start=round(cumulative_offset, 3),
                    end=round(cumulative_offset + seg_dur, 3),
                    emotion=seg.emotion,
                    sfx=seg.sfx,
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
        raise RuntimeError("No audio segments were produced by TTS.")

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
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=SUBPROCESS_NO_WINDOW,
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
        segments=timings,
    )


class HybridTTSProvider(TTSProvider):
    """Routes each line to its engine: Edge TTS, local Kokoro/Piper, or an expressive voice."""

    def __init__(self, online: EdgeTTSProvider) -> None:
        self.online = online

    async def list_voices(self) -> list[VoiceInfo]:
        from backend.services.expressive_tts import expressive_tts_provider
        from backend.services.local_tts import local_tts_provider

        local_voices = [*local_tts_provider.list_voices(), *await expressive_tts_provider.list_voices()]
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
        from backend.services.expressive_tts import is_expressive_voice
        from backend.services.local_tts import is_local_voice, local_tts_provider

        if is_expressive_voice(settings.voice):
            line = ScriptLine(id="preview", text=extract_preview_sentence(text))
            return await self.synthesize_line(line, settings, settings.voice)
        if is_local_voice(settings.voice):
            return await local_tts_provider.synthesize_preview(text, settings)
        return await self.online.synthesize_preview(text, settings)

    @staticmethod
    def _cache_key(seg: _TTSSegment, settings: VoiceSettings) -> str:
        return _segment_cache_key(
            display_text=seg.text,
            tts_text=seg.tts_text,
            display_prefix=seg.display_prefix,
            voice_id=seg.voice_id,
            speed=seg.speed,
            pitch=seg.pitch,
            is_title=seg.is_title,
            normalize_novel_text=settings.normalize_novel_text,
            volume=seg.volume,
            style=seg.style,
            intensity=seg.intensity,
            take=seg.take,
        )

    async def _speak_segment(
        self,
        seg: _TTSSegment,
        settings: VoiceSettings,
        out_mp3: Path,
        cancel_event: Optional[asyncio.Event] = None,
        on_wait: Optional[Callable[[], None]] = None,
    ) -> tuple[list[WordTiming], float]:
        from backend.services.expressive_tts import expressive_tts_provider, is_expressive_voice
        from backend.services.local_tts import is_local_voice, local_tts_provider

        seg_settings = settings.model_copy(
            update={"voice": seg.voice_id, "speed": seg.speed, "pitch": seg.pitch, "volume": seg.volume}
        )
        shared = dict(
            display_text=seg.text,
            tts_text=seg.tts_text,
            display_prefix=seg.display_prefix,
            settings=seg_settings,
            out_mp3=out_mp3,
            paragraph_id=seg.paragraph_id,
            is_title=seg.is_title,
            cancel_event=cancel_event,
        )
        if is_expressive_voice(seg.voice_id):
            return await expressive_tts_provider.synthesize_segment_mp3(
                **shared, style=seg.style, intensity=seg.intensity, on_wait=on_wait
            )
        if is_local_voice(seg.voice_id):
            return await local_tts_provider.synthesize_segment_mp3(**shared)
        return await self.online._synthesize_single_chunk(
            chunk_text=seg.text,
            settings=seg_settings,
            out_mp3=out_mp3,
            paragraph_id=seg.paragraph_id,
            cancel_event=cancel_event,
            tts_text_override=seg.tts_text,
            display_prefix=seg.display_prefix,
            on_reconnect_wait=on_wait,
        )

    async def synthesize_line(self, line: ScriptLine, settings: VoiceSettings, voice_id: str) -> bytes:
        """One line exactly as the full narration will read it, sharing its cache."""
        seg = segment_for_line(line, voice_id or settings.voice, settings)
        if not _has_speakable_text(seg.tts_text):
            raise ValueError("This line has nothing to read aloud.")
        with tempfile.TemporaryDirectory(prefix="notcher_line_") as td:
            out = Path(td) / "line.mp3"
            key = self._cache_key(seg, settings)
            if _load_cached_segment(key, out, seg.paragraph_id) is None:
                words, duration = await self._speak_segment(seg, settings, out)
                _save_cached_segment(key, out, words, duration)
            return out.read_bytes()

    async def synthesize_chapter(
        self,
        text: str,
        settings: VoiceSettings,
        work_dir: Path,
        title: str = "",
        on_progress: Optional[Callable[[int, int], None]] = None,
        cancel_event: Optional[asyncio.Event] = None,
        on_status: Optional[Callable[[str], None]] = None,
        script: Optional[list[ScriptLine]] = None,
    ) -> SynthesisResult:
        from backend.services.expressive_tts import is_expressive_voice
        from backend.services.local_tts import is_local_voice, local_tts_provider

        _prune_old_tts_cache()

        available_voices: list[VoiceInfo] = []
        try:
            available_voices = await self.list_voices()
        except Exception:
            available_voices = local_tts_provider.list_voices()

        segments = _build_segments(
            text,
            title=title,
            max_chars=1800,
            settings=settings,
            available_voices=available_voices,
            script=script,
        )
        if not segments:
            raise ValueError("Chapter text has no speakable words.")

        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("FFmpeg not found.")

        total_segments = len(segments)
        results: list[Optional[tuple[Path, list[WordTiming], float]]] = [None] * total_segments
        pending_indices: list[tuple[int, _TTSSegment, str]] = []
        completed_count = 0

        # 1) Fast-resume pass: immediately restore any segments already cached from an earlier run!
        for idx, seg in enumerate(segments):
            cache_key = self._cache_key(seg, settings)
            out_mp3 = work_dir / f"seg_{idx:04d}.mp3"
            cached = _load_cached_segment(cache_key, out_mp3, paragraph_id=seg.paragraph_id)
            if cached is not None:
                c_words, c_dur = cached
                results[idx] = (out_mp3, c_words, c_dur)
                completed_count += 1
            else:
                pending_indices.append((idx, seg, cache_key))

        if completed_count > 0:
            if on_progress:
                on_progress(completed_count, total_segments)
            if on_status and pending_indices:
                on_status(f"Resumed {completed_count}/{total_segments} saved segments — continuing...")

        # 2) Synthesize only missing segments, saving EVERY finished segment atomically to cache!
        online_sem = asyncio.Semaphore(2)
        local_lock = asyncio.Lock()

        async def run_one(idx: int, seg: _TTSSegment, cache_key: str) -> None:
            nonlocal completed_count
            out_mp3 = work_dir / f"seg_{idx:04d}.mp3"
            expressive = is_expressive_voice(seg.voice_id)

            def notify_wait() -> None:
                if on_status:
                    reason = "Voice service is busy — waiting" if expressive else "Connection lost — waiting to reconnect"
                    on_status(f"{reason} ({completed_count}/{total_segments} saved)...")

            one_at_a_time = is_local_voice(seg.voice_id) or seg.voice_id.startswith("chatterbox:")
            async with local_lock if one_at_a_time else online_sem:
                if cancel_event and cancel_event.is_set():
                    raise asyncio.CancelledError("Render cancelled.")
                words, dur = await self._speak_segment(seg, settings, out_mp3, cancel_event, notify_wait)

            if dur > 0 and out_mp3.exists() and out_mp3.stat().st_size > 0:
                _save_cached_segment(cache_key, out_mp3, words, dur)

            results[idx] = (out_mp3, words, dur)
            completed_count += 1
            if on_progress:
                on_progress(completed_count, total_segments)

        if pending_indices:
            tasks = [asyncio.create_task(run_one(*item)) for item in pending_indices]
            try:
                await asyncio.gather(*tasks)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if completed_count > 0:
                    raise RuntimeError(
                        f"Narration interrupted at {completed_count}/{total_segments} ({exc}). "
                        f"All {completed_count} finished parts are saved — try again to continue from there."
                    ) from exc
                raise
            finally:
                # One failed line must not leave the others talking to the voice service
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

        return await _assemble_narration_audio(ffmpeg, segments, results, work_dir)


edge_tts_provider = EdgeTTSProvider()
tts_provider = HybridTTSProvider(edge_tts_provider)
