from __future__ import annotations

import asyncio
import io
import re
import subprocess
import wave
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from backend.models import VoiceInfo, VoiceSettings
from backend.services.ffmpeg_locator import PROJECT_ROOT, find_ffmpeg
from backend.services.video_probe import probe_audio_duration

MODELS_DIR = PROJECT_ROOT / "assets" / "models"
KOKORO_MODEL_CANDIDATES = (
    MODELS_DIR / "kokoro-v1.0.int8.onnx",
    MODELS_DIR / "kokoro-v1.0.onnx",
)
KOKORO_VOICES_PATH = MODELS_DIR / "voices-v1.0.bin"
PIPER_MODELS_DIR = MODELS_DIR / "piper"


def resolve_kokoro_model_path() -> Optional[Path]:
    for cand in KOKORO_MODEL_CANDIDATES:
        if cand.exists() and cand.stat().st_size > 1_000_000:
            return cand
    return None

# Curated local offline voices: (short_name, display_name, locale, lang_code, lang_name, gender, engine_lang)
LOCAL_KOKORO_VOICES: list[tuple[str, str, str, str, str, str, str]] = [
    # English
    ("local:kokoro:am_michael", "Michael — US Male (Warm Narrator)", "en-US", "en", "English", "Male", "en-us"),
    ("local:kokoro:am_fenrir", "Fenrir — US Male (Deep Storyteller)", "en-US", "en", "English", "Male", "en-us"),
    ("local:kokoro:am_adam", "Adam — US Male (Dramatic Classic)", "en-US", "en", "English", "Male", "en-us"),
    ("local:kokoro:af_heart", "Heart — US Female (Expressive)", "en-US", "en", "English", "Female", "en-us"),
    ("local:kokoro:af_bella", "Bella — US Female (Smooth & Natural)", "en-US", "en", "English", "Female", "en-us"),
    ("local:kokoro:bm_george", "George — UK Male (Literary)", "en-GB", "en", "English", "Male", "en-gb"),
    ("local:kokoro:bm_daniel", "Daniel — UK Male (Crisp)", "en-GB", "en", "English", "Male", "en-gb"),
    ("local:kokoro:bf_emma", "Emma — UK Female (Clear)", "en-GB", "en", "English", "Female", "en-gb"),
    # Spanish
    ("local:kokoro:em_alex", "Alex — Spanish Male", "es-ES", "es", "Spanish", "Male", "es"),
    ("local:kokoro:ef_dora", "Dora — Spanish Female", "es-ES", "es", "Spanish", "Female", "es"),
    # French
    ("local:kokoro:ff_siwis", "Siwis — French Female", "fr-FR", "fr", "French", "Female", "fr-fr"),
    # Italian
    ("local:kokoro:im_nicola", "Nicola — Italian Male", "it-IT", "it", "Italian", "Male", "it"),
    ("local:kokoro:if_sara", "Sara — Italian Female", "it-IT", "it", "Italian", "Female", "it"),
    # Portuguese
    ("local:kokoro:pm_alex", "Alex — Brazil Male", "pt-BR", "pt", "Portuguese", "Male", "pt-br"),
    ("local:kokoro:pf_dora", "Dora — Brazil Female", "pt-BR", "pt", "Portuguese", "Female", "pt-br"),
    # Hindi
    ("local:kokoro:hm_omega", "Omega — Hindi Male", "hi-IN", "hi", "Hindi", "Male", "hi"),
    ("local:kokoro:hf_alpha", "Alpha — Hindi Female", "hi-IN", "hi", "Hindi", "Female", "hi"),
]

LOCAL_PIPER_VOICES: list[tuple[str, str, str, str, str, str, str]] = [
    ("local:piper:ar_JO-kareem-medium", "Kareem — Arabic Male (Offline)", "ar-JO", "ar", "Arabic", "Male", "ar_JO-kareem-medium.onnx"),
]

KOKORO_LANG_MAP = {short: eng_lang for short, _, _, _, _, _, eng_lang in LOCAL_KOKORO_VOICES}
PIPER_FILE_MAP = {short: fname for short, _, _, _, _, _, fname in LOCAL_PIPER_VOICES}

SENTENCE_PAUSE_SEC = 0.22


def is_local_voice(voice_short_name: str) -> bool:
    return (voice_short_name or "").startswith("local:")


def _split_into_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?…\"'”\]؟。！？])\s+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def _float32_to_wav_bytes(samples: np.ndarray, sample_rate: int) -> bytes:
    clipped = np.clip(samples, -1.0, 1.0)
    pcm16 = (clipped * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())
    return buf.getvalue()


def _write_float32_wav(samples: np.ndarray, sample_rate: int, dest: Path) -> None:
    dest.write_bytes(_float32_to_wav_bytes(samples, sample_rate))


def _encode_wav_to_audio(
    ffmpeg: str,
    wav_bytes: bytes,
    pitch: int,
    sample_rate: int,
    out_format: str = "mp3",
    out_path: Optional[Path] = None,
) -> bytes:
    """Encode raw WAV bytes via FFmpeg, applying natural pitch shift if pitch != 0."""
    af_parts: list[str] = []
    if pitch != 0:
        # Subtle natural pitch shift: +/-15Hz maps to roughly +/-1.5 semitones
        factor = 2.0 ** (pitch / 120.0)
        new_rate = max(8000, int(round(sample_rate * factor)))
        inv_tempo = max(0.5, min(2.0, 1.0 / factor))
        af_parts.append(f"asetrate={new_rate},aresample={sample_rate},atempo={inv_tempo:.5f}")

    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "wav", "-i", "pipe:0"]
    if af_parts:
        cmd.extend(["-af", ",".join(af_parts)])

    if out_path is not None:
        if out_format == "m4a":
            cmd.extend(["-c:a", "aac", "-b:a", "192k", "-ar", "48000", str(out_path)])
        else:
            cmd.extend(["-c:a", "libmp3lame", "-b:a", "128k", "-ar", "24000", str(out_path)])
    else:
        cmd.extend(["-f", "mp3", "-c:a", "libmp3lame", "-b:a", "128k", "pipe:1"])

    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    res = subprocess.run(cmd, input=wav_bytes, capture_output=True, creationflags=creationflags)
    if res.returncode != 0:
        raise RuntimeError(f"FFmpeg audio encode failed: {res.stderr.decode(errors='replace').strip()}")
    return res.stdout


class LocalTTSProvider:
    """100% offline local neural TTS combining Kokoro-82M (English/European) and Piper (Arabic)."""

    def __init__(self) -> None:
        self._kokoro = None
        self._piper_cache: dict[str, object] = {}

    def has_kokoro(self) -> bool:
        return resolve_kokoro_model_path() is not None and KOKORO_VOICES_PATH.exists() and KOKORO_VOICES_PATH.stat().st_size > 100_000

    def has_piper_voice(self, short_name: str) -> bool:
        fname = PIPER_FILE_MAP.get(short_name)
        if not fname:
            return False
        onnx = PIPER_MODELS_DIR / fname
        cfg = PIPER_MODELS_DIR / f"{fname}.json"
        return onnx.exists() and cfg.exists()

    def is_ready(self) -> bool:
        return self.has_kokoro() or any(self.has_piper_voice(s) for s in PIPER_FILE_MAP)

    def list_voices(self) -> list[VoiceInfo]:
        voices: list[VoiceInfo] = []
        if self.has_kokoro():
            for short, label, locale, lcode, lname, gender, _ in LOCAL_KOKORO_VOICES:
                voices.append(
                    VoiceInfo(
                        short_name=short,
                        display_name=label,
                        locale=locale,
                        language_code=lcode,
                        language_name=lname,
                        gender=gender,
                        curated=True,
                        source="local",
                    )
                )
        for short, label, locale, lcode, lname, gender, _ in LOCAL_PIPER_VOICES:
            if self.has_piper_voice(short):
                voices.append(
                    VoiceInfo(
                        short_name=short,
                        display_name=label,
                        locale=locale,
                        language_code=lcode,
                        language_name=lname,
                        gender=gender,
                        curated=True,
                        source="local",
                    )
                )
        return voices

    def _get_kokoro(self):
        if self._kokoro is None:
            model_path = resolve_kokoro_model_path()
            if model_path is None or not KOKORO_VOICES_PATH.exists():
                raise RuntimeError(
                    "Local Kokoro-82M model files not found in assets/models/. "
                    "Run scripts/download_local_voices.ps1 to download them."
                )
            from kokoro_onnx import Kokoro

            self._kokoro = Kokoro(str(model_path), str(KOKORO_VOICES_PATH))
        return self._kokoro

    def _get_piper(self, short_name: str):
        if short_name not in self._piper_cache:
            fname = PIPER_FILE_MAP.get(short_name)
            if not fname or not self.has_piper_voice(short_name):
                raise RuntimeError(f"Local Piper model not found for {short_name}.")
            try:
                from piper_tts.voice import PiperVoice
            except ImportError:
                from piper.voice import PiperVoice

            onnx_path = PIPER_MODELS_DIR / fname
            self._piper_cache[short_name] = PiperVoice.load(str(onnx_path))
        return self._piper_cache[short_name]

    def _synth_text_samples(self, text: str, settings: VoiceSettings) -> tuple[np.ndarray, int]:
        voice_id = settings.voice
        if voice_id.startswith("local:kokoro:"):
            kokoro = self._get_kokoro()
            k_name = voice_id.split(":", 2)[2]
            lang = KOKORO_LANG_MAP.get(voice_id, "en-us")
            samples, sr = kokoro.create(
                text,
                voice=k_name,
                speed=float(settings.speed),
                lang=lang,
                trim=True,
            )
            return np.asarray(samples, dtype=np.float32), int(sr)

        if voice_id.startswith("local:piper:"):
            piper_voice = self._get_piper(voice_id)
            sr = int(getattr(piper_voice.config, "sample_rate", 22050))
            length_scale = max(0.5, min(2.0, 1.0 / max(0.5, float(settings.speed))))
            syn_cfg = None
            try:
                from piper_tts.config import SynthesisConfig

                syn_cfg = SynthesisConfig(length_scale=length_scale)
            except Exception:
                try:
                    from piper.config import SynthesisConfig

                    syn_cfg = SynthesisConfig(length_scale=length_scale)
                except Exception:
                    syn_cfg = None

            chunks: list[np.ndarray] = []
            if syn_cfg is not None:
                for audio_chunk in piper_voice.synthesize(text, syn_config=syn_cfg):
                    arr = getattr(audio_chunk, "audio_float_array", None)
                    if arr is not None:
                        chunks.append(np.asarray(arr, dtype=np.float32))
                    else:
                        raw = getattr(audio_chunk, "audio_int16_bytes", b"")
                        if raw:
                            chunks.append(np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0)
            else:
                buf = io.BytesIO()
                with wave.open(buf, "wb") as wf:
                    piper_voice.synthesize_wav(text, wf)
                buf.seek(0)
                with wave.open(buf, "rb") as rf:
                    sr = rf.getframerate()
                    pcm = np.frombuffer(rf.readframes(rf.getnframes()), dtype=np.int16)
                    chunks.append(pcm.astype(np.float32) / 32768.0)

            if not chunks:
                return np.zeros(int(sr * 0.1), dtype=np.float32), sr
            return np.concatenate(chunks), sr

        raise ValueError(f"Unknown local voice id: {voice_id}")

    async def synthesize_preview(self, text: str, settings: VoiceSettings) -> bytes:
        import tempfile
        from backend.services.novel_parser import parse_novel_paragraph
        from backend.services.tts import (
            _stretch_tilde_words_in_mp3,
            extract_preview_sentence,
            interpolate_sentence_words,
        )

        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("FFmpeg not found.")

        raw_sample = extract_preview_sentence(text)
        parsed = parse_novel_paragraph(raw_sample, settings)
        sample_text = parsed.tts_text or "He stepped into the silent hall."
        eff_speed = max(0.75, min(1.5, settings.speed + parsed.speed_delta))
        eff_pitch = max(-15, min(15, settings.pitch + parsed.pitch_delta))
        eff_settings = settings.model_copy(update={"speed": eff_speed, "pitch": eff_pitch})

        def run() -> tuple[bytes, float]:
            samples, sr = self._synth_text_samples(sample_text, eff_settings)
            wav_bytes = _float32_to_wav_bytes(samples, sr)
            mp3_bytes = _encode_wav_to_audio(ffmpeg, wav_bytes, eff_pitch, sr)
            return mp3_bytes, len(samples) / float(sr)

        mp3_bytes, est_dur = await asyncio.to_thread(run)
        if settings.normalize_novel_text and "~" in parsed.display_body and mp3_bytes:
            with tempfile.TemporaryDirectory(prefix="notcher_lprev_") as td:
                tmp_mp3 = Path(td) / "preview.mp3"
                tmp_mp3.write_bytes(mp3_bytes)
                dur = probe_audio_duration(str(tmp_mp3)) or est_dur
                words = interpolate_sentence_words(parsed.display_body, 0.0, dur)
                await _stretch_tilde_words_in_mp3(tmp_mp3, words, dur, enabled=True)
                return tmp_mp3.read_bytes()
        return mp3_bytes

    async def synthesize_segment_mp3(
        self,
        display_text: str,
        tts_text: str,
        display_prefix: str,
        settings: VoiceSettings,
        out_mp3: Path,
        paragraph_id: int = 0,
        is_title: bool = False,
        cancel_event: Optional[asyncio.Event] = None,
    ):
        """Synthesize one segment locally (Kokoro/Piper) to 24kHz MP3 with per-segment voice/speed/pitch."""
        from backend.services.novel_parser import normalize_novel_text_for_tts
        from backend.services.tts import (
            WordTiming,
            _has_speakable_text,
            _stretch_tilde_words_in_mp3,
            interpolate_sentence_words,
            prepend_silent_prefix,
        )

        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("FFmpeg not found.")

        def run_seg() -> tuple[list[WordTiming], float]:
            if cancel_event and cancel_event.is_set():
                raise asyncio.CancelledError("Render cancelled.")

            if is_title:
                speak = tts_text.strip()
                if not _has_speakable_text(speak):
                    return [], 0.0
                samples, sr = self._synth_text_samples(speak, settings)
                wav_bytes = _float32_to_wav_bytes(samples, sr)
                _encode_wav_to_audio(ffmpeg, wav_bytes, settings.pitch, sr, out_format="mp3", out_path=out_mp3)
                dur = probe_audio_duration(str(out_mp3)) or (len(samples) / float(sr))
                return [], dur

            # Sentence-level synthesis keeps exact millisecond sync at every sentence boundary
            sentences = _split_into_sentences(display_text)
            if not sentences:
                return [], 0.0

            seg_audio: list[np.ndarray] = []
            seg_words: list[WordTiming] = []
            sr = 24000
            cursor = 0.0

            for s_idx, sent in enumerate(sentences):
                if cancel_event and cancel_event.is_set():
                    raise asyncio.CancelledError("Render cancelled.")
                speak_sent = normalize_novel_text_for_tts(sent, enabled=settings.normalize_novel_text)
                if not _has_speakable_text(speak_sent):
                    continue
                samples, sr = self._synth_text_samples(speak_sent, settings)
                dur = len(samples) / float(sr)
                if dur <= 0.01:
                    continue

                # Align timings back onto exact verbatim sentence text
                sent_words = interpolate_sentence_words(sent, cursor, dur)
                for w in sent_words:
                    seg_words.append(
                        WordTiming(
                            text=w.text,
                            start=w.start,
                            end=w.end,
                            paragraph_id=paragraph_id,
                        )
                    )
                seg_audio.append(samples)
                cursor += dur

                if s_idx < len(sentences) - 1:
                    gap = np.zeros(int(round(sr * SENTENCE_PAUSE_SEC)), dtype=np.float32)
                    seg_audio.append(gap)
                    cursor += len(gap) / float(sr)

            if not seg_audio:
                return [], 0.0

            combined = np.concatenate(seg_audio)
            wav_bytes = _float32_to_wav_bytes(combined, sr)
            _encode_wav_to_audio(ffmpeg, wav_bytes, settings.pitch, sr, out_format="mp3", out_path=out_mp3)
            actual_dur = probe_audio_duration(str(out_mp3)) or cursor

            # Rescale word timings softly if MP3 encoder padding shifted total length slightly
            if actual_dur > 0 and cursor > 0 and abs(actual_dur - cursor) > 0.04:
                scale = actual_dur / cursor
                for w in seg_words:
                    w.start *= scale
                    w.end *= scale

            return seg_words, actual_dur

        seg_words, actual_dur = await asyncio.to_thread(run_seg)
        if not is_title and seg_words and "~" in display_text:
            seg_words, actual_dur = await _stretch_tilde_words_in_mp3(
                out_mp3,
                seg_words,
                actual_dur,
                enabled=settings.normalize_novel_text,
            )
        if not is_title and seg_words:
            seg_words = prepend_silent_prefix(seg_words, display_prefix, paragraph_id)
        return seg_words, actual_dur

    async def synthesize_chapter(
        self,
        text: str,
        settings: VoiceSettings,
        work_dir: Path,
        title: str = "",
        on_progress: Optional[Callable[[int, int], None]] = None,
        cancel_event: Optional[asyncio.Event] = None,
    ):
        from backend.services.tts import (
            SynthesisResult,
            WordTiming,
            _build_segments,
            _has_speakable_text,
            _prepare_tts_input,
            interpolate_sentence_words,
        )

        segments = _build_segments(text, title=title, max_chars=1800)
        if not segments:
            raise ValueError("Chapter text has no speakable words.")

        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("FFmpeg not found.")

        def synth_all() -> SynthesisResult:
            all_audio: list[np.ndarray] = []
            all_words: list[WordTiming] = []
            sample_rate = 24000
            cumulative_sec = 0.0
            title_duration = 0.0
            title_pause = 0.0
            total = len(segments)

            for idx, seg in enumerate(segments):
                if cancel_event and cancel_event.is_set():
                    raise asyncio.CancelledError("Render cancelled.")

                if seg.is_title:
                    speak = _prepare_tts_input(seg.text)
                    samples, sample_rate = self._synth_text_samples(speak, settings)
                    dur = len(samples) / float(sample_rate)
                    all_audio.append(samples)
                    title_duration = round(dur, 3)
                    cumulative_sec += dur
                else:
                    # Sentence-level synthesis gives exact millisecond sync at every sentence start
                    sentences = _split_into_sentences(seg.text)
                    for s_idx, sent in enumerate(sentences):
                        if cancel_event and cancel_event.is_set():
                            raise asyncio.CancelledError("Render cancelled.")
                        speak = _prepare_tts_input(sent)
                        if not _has_speakable_text(speak):
                            continue
                        samples, sample_rate = self._synth_text_samples(speak, settings)
                        dur = len(samples) / float(sample_rate)
                        if dur <= 0.01:
                            continue

                        sent_words = interpolate_sentence_words(sent, cumulative_sec, dur)
                        for w in sent_words:
                            all_words.append(
                                WordTiming(
                                    text=w.text,
                                    start=w.start,
                                    end=w.end,
                                    paragraph_id=seg.paragraph_id,
                                )
                            )
                        all_audio.append(samples)
                        cumulative_sec += dur

                        if s_idx < len(sentences) - 1:
                            gap_samples = np.zeros(int(round(sample_rate * SENTENCE_PAUSE_SEC)), dtype=np.float32)
                            all_audio.append(gap_samples)
                            cumulative_sec += len(gap_samples) / float(sample_rate)

                if seg.pause_after > 0:
                    pause_samples = np.zeros(int(round(sample_rate * seg.pause_after)), dtype=np.float32)
                    all_audio.append(pause_samples)
                    pause_dur = len(pause_samples) / float(sample_rate)
                    if seg.is_title:
                        title_pause = round(pause_dur, 3)
                    cumulative_sec += pause_dur

                if on_progress:
                    on_progress(idx + 1, total)

            if not all_audio:
                raise RuntimeError("Local TTS produced no audio.")

            combined = np.concatenate(all_audio)
            wav_bytes = _float32_to_wav_bytes(combined, sample_rate)
            final_audio = work_dir / "narration.m4a"
            _encode_wav_to_audio(
                ffmpeg,
                wav_bytes,
                settings.pitch,
                sample_rate,
                out_format="m4a",
                out_path=final_audio,
            )
            probed_dur = probe_audio_duration(str(final_audio)) or cumulative_sec

            return SynthesisResult(
                audio_path=final_audio,
                duration=round(probed_dur, 3),
                words=all_words,
                title_duration=title_duration,
                title_pause=title_pause,
            )

        return await asyncio.to_thread(synth_all)


local_tts_provider = LocalTTSProvider()
