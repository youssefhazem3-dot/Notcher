from __future__ import annotations

import asyncio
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


@dataclass
class WordTiming:
    text: str
    start: float
    end: float


@dataclass
class SynthesisResult:
    audio_path: Path
    duration: float
    words: list[WordTiming]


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
FAMOUS_LOOKUP = {short: (idx, label, lang_code, lang_name) for idx, (short, label, lang_code, lang_name) in enumerate(FAMOUS_VOICES)}

DEFAULT_PREVIEW_LINE = (
    "He stepped into the silent hall, where pale moonlight filtered through shattered stained glass."
)


def normalize_chapter_text(text: str) -> str:
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = cleaned.replace("\u2018", "'").replace("\u2019", "'")
    cleaned = cleaned.replace("\u201c", '"').replace("\u201d", '"')
    cleaned = cleaned.replace("\u2014", " — ").replace("\u2013", " – ")
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def split_text_for_tts(text: str, max_chars: int = 1800) -> list[str]:
    """Split long novel chapters on paragraph / sentence boundaries so Edge TTS stays reliable."""
    normalized = normalize_chapter_text(text)
    if not normalized:
        return []
    if len(normalized) <= max_chars:
        return [normalized]

    paragraphs = [p.strip() for p in normalized.split("\n\n") if p.strip()]
    chunks: list[str] = []
    current = ""

    for para in paragraphs:
        if len(para) <= max_chars:
            candidate = f"{current}\n\n{para}".strip() if current else para
            if len(candidate) <= max_chars:
                current = candidate
            else:
                if current:
                    chunks.append(current)
                current = para
        else:
            if current:
                chunks.append(current)
                current = ""
            sentences = re.split(r"(?<=[.!?…\"'])\s+", para)
            buf = ""
            for sent in sentences:
                sent = sent.strip()
                if not sent:
                    continue
                if len(sent) > max_chars:
                    if buf:
                        chunks.append(buf)
                        buf = ""
                    # Hard word-boundary split for ultra-long run-on sentences
                    words = sent.split()
                    sub = ""
                    for w in words:
                        cand = f"{sub} {w}".strip() if sub else w
                        if len(cand) <= max_chars:
                            sub = cand
                        else:
                            if sub:
                                chunks.append(sub)
                            sub = w
                    if sub:
                        chunks.append(sub)
                else:
                    cand = f"{buf} {sent}".strip() if buf else sent
                    if len(cand) <= max_chars:
                        buf = cand
                    else:
                        if buf:
                            chunks.append(buf)
                        buf = sent
            if buf:
                current = buf

    if current:
        chunks.append(current)
    return chunks


def extract_preview_sentence(text: str) -> str:
    normalized = normalize_chapter_text(text)
    if not normalized:
        return DEFAULT_PREVIEW_LINE
    first_para = normalized.split("\n\n")[0].strip()
    sentences = re.split(r"(?<=[.!?])\s+", first_para)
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
    raw_words = [w for w in cleaned.split() if w]
    # Handle CJK sentences without whitespace by grouping 2-3 characters per token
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
        cancel_event: Optional[asyncio.Event] = None,
    ) -> list[WordTiming]:
        last_err: Optional[Exception] = None
        for attempt in range(3):
            if cancel_event and cancel_event.is_set():
                raise asyncio.CancelledError("Render cancelled during TTS.")
            try:
                comm = edge_tts.Communicate(
                    chunk_text,
                    voice=settings.voice,
                    rate=format_rate(settings.speed),
                    pitch=format_pitch(settings.pitch),
                    boundary="WordBoundary",
                )
                word_events: list[WordTiming] = []
                sentence_events: list[WordTiming] = []
                with out_mp3.open("wb") as f:
                    async for msg in comm.stream():
                        if cancel_event and cancel_event.is_set():
                            raise asyncio.CancelledError("Render cancelled during TTS.")
                        mtype = msg.get("type")
                        if mtype == "audio":
                            f.write(msg["data"])
                        elif mtype == "WordBoundary":
                            start_s = msg["offset"] / 10_000_000.0
                            dur_s = msg["duration"] / 10_000_000.0
                            txt = str(msg.get("text", "")).strip()
                            if txt:
                                word_events.append(WordTiming(text=txt, start=start_s, end=start_s + max(dur_s, 0.04)))
                        elif mtype == "SentenceBoundary":
                            start_s = msg["offset"] / 10_000_000.0
                            dur_s = msg["duration"] / 10_000_000.0
                            txt = str(msg.get("text", "")).strip()
                            if txt:
                                sentence_events.extend(interpolate_sentence_words(txt, start_s, dur_s))

                if word_events:
                    return word_events
                if sentence_events:
                    return sentence_events
                # Ultimate fallback: distribute words across probed chunk duration
                dur = probe_audio_duration(str(out_mp3))
                return interpolate_sentence_words(chunk_text, 0.0, dur)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last_err = exc
                if attempt < 2:
                    await asyncio.sleep(1.0 * (attempt + 1))
        raise RuntimeError(f"Edge TTS failed after 3 attempts: {last_err}")

    async def synthesize_chapter(
        self,
        text: str,
        settings: VoiceSettings,
        work_dir: Path,
        on_progress: Optional[Callable[[int, int], None]] = None,
        cancel_event: Optional[asyncio.Event] = None,
    ) -> SynthesisResult:
        chunks = split_text_for_tts(text, max_chars=1800)
        if not chunks:
            raise ValueError("Chapter text is empty.")

        chunk_files: list[Path] = []
        all_words: list[WordTiming] = []
        cumulative_offset = 0.0

        for idx, chunk_text in enumerate(chunks):
            if cancel_event and cancel_event.is_set():
                raise asyncio.CancelledError("Render cancelled.")
            chunk_mp3 = work_dir / f"chunk_{idx:04d}.mp3"
            chunk_words = await self._synthesize_single_chunk(
                chunk_text=chunk_text,
                settings=settings,
                out_mp3=chunk_mp3,
                cancel_event=cancel_event,
            )
            chunk_dur = probe_audio_duration(str(chunk_mp3))
            if chunk_dur <= 0 and chunk_words:
                chunk_dur = chunk_words[-1].end

            for w in chunk_words:
                all_words.append(
                    WordTiming(
                        text=w.text,
                        start=w.start + cumulative_offset,
                        end=w.end + cumulative_offset,
                    )
                )

            chunk_files.append(chunk_mp3)
            cumulative_offset += chunk_dur
            if on_progress:
                on_progress(idx + 1, len(chunks))

        final_audio = work_dir / "narration.m4a"
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("FFmpeg not found.")

        if len(chunk_files) == 1:
            final_audio = chunk_files[0]
            total_duration = probe_audio_duration(str(final_audio)) or cumulative_offset
        else:
            concat_list = work_dir / "concat.txt"
            lines = [f"file '{p.as_posix()}'" for p in chunk_files]
            concat_list.write_text("\n".join(lines), encoding="utf-8")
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
                raise RuntimeError(f"Failed to concatenate narration chunks: {stderr.decode(errors='replace')}")
            total_duration = probe_audio_duration(str(final_audio)) or cumulative_offset

        return SynthesisResult(
            audio_path=final_audio,
            duration=round(total_duration, 3),
            words=all_words,
        )


tts_provider = EdgeTTSProvider()
