"""Voices that can act: Google Gemini TTS (cloud) and a self-hosted Chatterbox server."""
from __future__ import annotations

import asyncio
import base64
import io
import re
import time
import wave
from pathlib import Path
from typing import Any, Callable, Optional

import httpx
import numpy as np

from backend.models import TTSEngineSettings, VoiceInfo, VoiceSettings
from backend.services.config_store import load_config
from backend.services.ffmpeg_locator import find_ffmpeg
from backend.services.video_probe import probe_audio_duration

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models"
GEMINI_TTS_MODELS = ("gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts")
RATE_LIMIT_MAX_WAIT_SECONDS = 70.0
RATE_LIMIT_ATTEMPTS = 4

# name, character, gender
GEMINI_VOICES: list[tuple[str, str, str]] = [
    ("Charon", "Informative", "Male"), ("Kore", "Firm", "Female"), ("Puck", "Upbeat", "Male"),
    ("Aoede", "Breezy", "Female"), ("Fenrir", "Excitable", "Male"), ("Leda", "Youthful", "Female"),
    ("Algieba", "Smooth", "Male"), ("Sulafat", "Warm", "Female"), ("Algenib", "Gravelly", "Male"),
    ("Vindemiatrix", "Gentle", "Female"), ("Enceladus", "Breathy", "Male"), ("Achernar", "Soft", "Female"),
    ("Orus", "Firm", "Male"), ("Gacrux", "Mature", "Female"), ("Iapetus", "Clear", "Male"),
    ("Zephyr", "Bright", "Female"), ("Umbriel", "Easy-going", "Male"), ("Despina", "Smooth", "Female"),
    ("Rasalgethi", "Informative", "Male"), ("Callirrhoe", "Easy-going", "Female"), ("Alnilam", "Firm", "Male"),
    ("Autonoe", "Bright", "Female"), ("Schedar", "Even", "Male"), ("Erinome", "Clear", "Female"),
    ("Achird", "Friendly", "Male"), ("Laomedeia", "Upbeat", "Female"), ("Zubenelgenubi", "Casual", "Male"),
    ("Pulcherrima", "Forward", "Female"), ("Sadachbia", "Lively", "Male"), ("Sadaltager", "Knowledgeable", "Male"),
]


def is_expressive_voice(voice_id: str) -> bool:
    return (voice_id or "").startswith(("gemini:", "chatterbox:"))


def load_engine_settings() -> TTSEngineSettings:
    """Engine settings, reusing a Gemini key already entered in AI Studio."""
    cfg = load_config()
    try:
        engines = TTSEngineSettings(**(cfg.get("tts_engines") or {}))
    except Exception:
        engines = TTSEngineSettings()
    if not engines.gemini_api_key.strip():
        ai = cfg.get("ai_settings") or {}
        for provider, wanted, key in (
            ("text_provider", "gemini", "text_api_key"),
            ("image_provider", "gemini_image", "image_api_key"),
        ):
            if ai.get(provider) == wanted and str(ai.get(key) or "").strip():
                return engines.model_copy(update={"gemini_api_key": str(ai[key]).strip()})
    return engines


def _voice(short: str, label: str, gender: str) -> VoiceInfo:
    return VoiceInfo(
        short_name=short, display_name=label, locale="", language_code="multi",
        language_name="Any language", gender=gender, curated=True, source="expressive",
    )


# ------------------------------------------------------------ word timing


def _pauses(samples: np.ndarray, sr: int, min_len: float = 0.09) -> list[tuple[float, float]]:
    """Silent stretches inside the clip, as (start, end) seconds."""
    hop = max(1, sr // 100)
    frames = len(samples) // hop
    if frames < 5:
        return []
    rms = np.sqrt(np.mean(samples[: frames * hop].reshape(frames, hop) ** 2, axis=1))
    loud = float(np.percentile(rms, 90))
    if loud <= 1e-5:
        return []
    quiet = np.concatenate(([False], rms < loud * 0.07, [False]))
    edges = np.flatnonzero(quiet[1:] != quiet[:-1])
    spans = [(a * hop / sr, b * hop / sr) for a, b in zip(edges[::2], edges[1::2])]
    return [(a, b) for a, b in spans if b - a >= min_len]


def time_words_from_audio(text: str, samples: np.ndarray, sr: int, offset: float = 0.0):
    """
    Place words in time using the audible pauses, for engines that report no word timing.
    Punctuation is matched to real silences, and words share the speech between them by length.
    """
    from backend.services.tts import interpolate_sentence_words

    total = len(samples) / float(sr)
    words = interpolate_sentence_words(text, 0.0, total)
    if not words or total <= 0:
        return words
    pauses = _pauses(samples, sr)
    lead = pauses[0][1] if pauses and pauses[0][0] <= 0.02 else 0.0
    tail = pauses[-1][0] if pauses and pauses[-1][1] >= total - 0.03 and pauses[-1][0] > lead else total
    inner = [p for p in pauses if p[0] > lead + 0.05 and p[1] < tail - 0.05]
    breaks = [i for i, w in enumerate(words[:-1]) if re.search(r"[.,!?;:…—–،؛؟。、！？][\"'”’\])»」]*$", w.text)]

    # Best in-order matching of punctuation to silences; either side may be skipped
    nb, np_ = len(breaks), len(inner)
    skip = 0.45
    cost = [[0.0] * (np_ + 1) for _ in range(nb + 1)]
    for i in range(1, nb + 1):
        cost[i][0] = i * skip
    scale = (tail - lead) / total
    for i in range(1, nb + 1):
        expected = lead + words[breaks[i - 1]].end * scale
        for j in range(1, np_ + 1):
            a, b = inner[j - 1]
            match = cost[i - 1][j - 1] + abs(expected - (a + b) / 2) - min(0.2, b - a)
            cost[i][j] = min(match, cost[i - 1][j] + skip, cost[i][j - 1])
    matched: list[tuple[int, tuple[float, float]]] = []
    i, j = nb, np_
    while i > 0 and j > 0:
        if cost[i][j] == cost[i][j - 1]:
            j -= 1
        elif cost[i][j] == cost[i - 1][j] + skip:
            i -= 1
        else:
            matched.append((breaks[i - 1], inner[j - 1]))
            i, j = i - 1, j - 1
    matched.reverse()

    first, cursor = 0, lead
    for last, (a, b) in [*matched, (len(words) - 1, (tail, tail))]:
        group = words[first : last + 1]
        weights = [max(1.0, sum(c.isalnum() for c in w.text)) + 0.8 for w in group]
        span, unit = max(0.05, a - cursor), sum(weights)
        for w, weight in zip(group, weights):
            w.start = cursor + offset
            cursor += span * weight / unit
            w.end = cursor + offset
        first, cursor = last + 1, b
    return words


def _decode_wav(data: bytes) -> tuple[np.ndarray, int]:
    if data[:4] != b"RIFF":  # headerless 24 kHz PCM, as older Gemini models return
        return np.frombuffer(data[: len(data) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0, 24000
    ffmpeg_needed = False
    try:
        with wave.open(io.BytesIO(data), "rb") as wf:
            sr, channels, width = wf.getframerate(), wf.getnchannels(), wf.getsampwidth()
            raw = wf.readframes(wf.getnframes())
        ffmpeg_needed = width != 2
    except wave.Error:  # float WAV and other unusual layouts
        ffmpeg_needed = True
    if ffmpeg_needed:
        return _decode_with_ffmpeg(data)
    pcm = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    return (pcm.reshape(-1, channels).mean(axis=1) if channels > 1 else pcm), sr


def _decode_with_ffmpeg(data: bytes) -> tuple[np.ndarray, int]:
    import subprocess

    from backend.services.ffmpeg_locator import SUBPROCESS_NO_WINDOW

    res = subprocess.run(
        [find_ffmpeg() or "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", "pipe:0",
         "-f", "s16le", "-ac", "1", "-ar", "24000", "pipe:1"],
        input=data, capture_output=True, creationflags=SUBPROCESS_NO_WINDOW,
    )
    if res.returncode != 0 or not res.stdout:
        raise RuntimeError("The voice server returned audio that could not be read.")
    return np.frombuffer(res.stdout, dtype="<i2").astype(np.float32) / 32768.0, 24000


# ----------------------------------------------------------------- engine


class ExpressiveTTSProvider:
    def __init__(self) -> None:
        self._chatterbox_cache: tuple[float, str, list[VoiceInfo], str] = (0.0, "", [], "")

    async def list_voices(self) -> list[VoiceInfo]:
        engines = load_engine_settings()
        voices: list[VoiceInfo] = []
        if engines.gemini_api_key.strip():
            voices += [_voice(f"gemini:{n}", f"{n} — Gemini {g} ({d})", g) for n, d, g in GEMINI_VOICES]
        if engines.chatterbox_url.strip():
            try:
                voices += (await self._chatterbox(engines.chatterbox_url))[0]
            except Exception:
                pass  # server is not running right now
        return voices

    async def _chatterbox(self, base_url: str) -> tuple[list[VoiceInfo], str]:
        """Voices and API flavour ('tts' or 'openai') of the Chatterbox server."""
        url = base_url.strip().rstrip("/")
        ts, cached_url, voices, flavour = self._chatterbox_cache
        if cached_url == url and voices and time.monotonic() - ts < 60:
            return voices, flavour
        async with httpx.AsyncClient(timeout=4.0) as client:
            for path, kind in (("/get_predefined_voices", "tts"), ("/voices", "openai")):
                res = await client.get(f"{url}{path}")
                if res.status_code != 200:
                    continue
                try:
                    body: Any = res.json()
                except ValueError:
                    continue
                items = body if isinstance(body, list) else (body.get("voices") or body.get("data") or [])
                found: list[VoiceInfo] = []
                for item in items:
                    info = item if isinstance(item, dict) else {"name": str(item)}
                    vid = str(info.get("filename") or info.get("name") or info.get("id") or "").strip()
                    if vid:
                        label = str(info.get("display_name") or info.get("name") or Path(vid).stem)
                        found.append(_voice(f"chatterbox:{vid}", f"{label} — Chatterbox", ""))
                if kind == "openai":
                    found.insert(0, _voice("chatterbox:default", "Default — Chatterbox", ""))
                if found:
                    self._chatterbox_cache = (time.monotonic(), url, found, kind)
                    return found, kind
        raise RuntimeError(f"No Chatterbox voices found at {url}. Is the server running?")

    async def _request(
        self,
        send: Callable[[httpx.AsyncClient], Any],
        label: str,
        cancel_event: Optional[asyncio.Event],
        on_wait: Optional[Callable[[], None]],
    ) -> httpx.Response:
        """Send with patience for short rate limits; daily limits fail with a clear message."""
        from backend.services.ai_providers import _raise_friendly_http_error
        from backend.services.tts import _sleep_cancelable

        async with httpx.AsyncClient(timeout=httpx.Timeout(240.0, connect=10.0)) as client:
            for attempt in range(RATE_LIMIT_ATTEMPTS):
                res = await send(client)
                last_try = attempt == RATE_LIMIT_ATTEMPTS - 1
                if res.status_code in (429, 500, 503) and not last_try:
                    hint = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', res.text or "")
                    wait = float(hint.group(1)) + 1 if hint else 6.0 * (attempt + 1)
                    if wait <= RATE_LIMIT_MAX_WAIT_SECONDS and "PerDay" not in res.text:
                        if on_wait:
                            on_wait()
                        await _sleep_cancelable(wait, cancel_event)
                        continue
                _raise_friendly_http_error(res, label)
                return res
        raise RuntimeError(f"{label} did not respond.")

    async def _gemini(
        self, text: str, voice: str, style: str, cancel_event: Optional[asyncio.Event],
        on_wait: Optional[Callable[[], None]],
    ) -> bytes:
        engines = load_engine_settings()
        key = engines.gemini_api_key.strip()
        if not key:
            raise ValueError("Add a Gemini API key under Voice > Expressive to use Gemini voices.")
        model = engines.gemini_model.strip() or GEMINI_TTS_MODELS[0]
        # 3.8 models take the direction in its own field; older previews read it from the text
        modern = not re.match(r"gemini-(2|3\.[0-7])", model)
        part: dict[str, Any] = {"text": text}
        voice_config: dict[str, Any] = {"voice": voice}
        if not modern:
            voice_config = {"prebuiltVoiceConfig": {"voiceName": voice}}
            if style:
                part["text"] = f"Say in a {style} voice: {text}"
        elif style:
            part["speech_metadata"] = {"style": style}
        payload = {
            "contents": [{"role": "user", "parts": [part]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": voice_config},
            },
        }
        res = await self._request(
            lambda c: c.post(f"{GEMINI_URL}/{model}:generateContent", headers={"x-goog-api-key": key}, json=payload),
            "Gemini voices", cancel_event, on_wait,
        )
        for cand in res.json().get("candidates") or []:
            for p in (cand.get("content") or {}).get("parts") or []:
                data = (p.get("inlineData") or p.get("inline_data") or {}).get("data")
                if data:
                    return base64.b64decode(data)
        raise RuntimeError("Gemini returned no audio for a line. It may have been blocked by its content filter.")

    async def _chatterbox_speak(
        self, text: str, voice: str, intensity: float, cancel_event: Optional[asyncio.Event],
        on_wait: Optional[Callable[[], None]],
    ) -> bytes:
        url = load_engine_settings().chatterbox_url.strip().rstrip("/")
        if not url:
            raise ValueError("Add your Chatterbox server address under Voice > Expressive.")
        _, flavour = await self._chatterbox(url)
        # Chatterbox's own default is 0.5; dramatic speech sits around 0.7 and up with a lower cfg
        acting = {"exaggeration": round(0.4 + 0.6 * intensity, 2), "cfg_weight": round(0.5 - 0.2 * intensity, 2)}
        if flavour == "tts":
            path, payload = "/tts", {
                "text": text, "voice_mode": "predefined", "predefined_voice_id": voice, "output_format": "wav", **acting,
            }
        else:
            path, payload = "/v1/audio/speech", {"input": text, **acting}
            if voice != "default":
                payload["voice"] = voice
        res = await self._request(lambda c: c.post(f"{url}{path}", json=payload), "Chatterbox", cancel_event, on_wait)
        return res.content

    async def synthesize_segment_mp3(
        self,
        display_text: str,
        tts_text: str,
        display_prefix: str,
        settings: VoiceSettings,
        out_mp3: Path,
        paragraph_id: int = 0,
        is_title: bool = False,
        style: str = "",
        intensity: float = 0.0,
        cancel_event: Optional[asyncio.Event] = None,
        on_wait: Optional[Callable[[], None]] = None,
    ):
        from backend.services.local_tts import _encode_wav_to_audio, _float32_to_wav_bytes
        from backend.services.tts import prepend_silent_prefix

        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("FFmpeg not found.")
        engine, voice = settings.voice.split(":", 1)
        if engine == "gemini":
            raw = await self._gemini(tts_text, voice, style, cancel_event, on_wait)
        else:
            raw = await self._chatterbox_speak(tts_text, voice, intensity, cancel_event, on_wait)

        def finish():
            samples, sr = _decode_wav(raw)
            if len(samples) < sr // 50:
                raise RuntimeError("The voice returned an empty clip.")
            words = [] if is_title else time_words_from_audio(display_text, samples, sr)
            _encode_wav_to_audio(
                ffmpeg, _float32_to_wav_bytes(samples, sr), settings.pitch, sr,
                out_path=out_mp3, volume=settings.volume, tempo=settings.speed,
            )
            planned = len(samples) / float(sr)
            actual = probe_audio_duration(str(out_mp3)) or planned / settings.speed
            for w in words:
                w.start *= actual / planned
                w.end *= actual / planned
                w.paragraph_id = paragraph_id
            return words, actual

        words, duration = await asyncio.to_thread(finish)
        return prepend_silent_prefix(words, display_prefix, paragraph_id), duration


expressive_tts_provider = ExpressiveTTSProvider()
