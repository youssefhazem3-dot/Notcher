"""Background music and sound effects: built-in sounds, mood matching and the final mix."""
from __future__ import annotations

import asyncio
import tempfile
import wave
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

import numpy as np

from backend.models import MusicSettings, MusicTrack
from backend.services.ffmpeg_locator import run_ffmpeg_with_progress
from backend.services.tts import SegmentTiming, SynthesisResult

SOUND_DIR = Path(tempfile.gettempdir()) / "notcher_sounds_v1"
SR = 44100
MIN_REGION_SECONDS = 20.0
CROSSFADE_SECONDS = 2.0

# name -> (label, mood). Generated on first use, so there is nothing to license or download.
BUILTIN_MUSIC: dict[str, tuple[str, str]] = {
    "calm_pad": ("Calm pad", "calm"),
    "warm_pad": ("Warm pad", "happy"),
    "sorrow_pad": ("Sorrow pad", "sad"),
    "dread_drone": ("Dread drone", "tense"),
    "battle_pulse": ("Battle pulse", "action"),
    "mystery_pad": ("Mystery pad", "mystery"),
    "rain": ("Rain", "any"),
    "wind": ("Wind", "any"),
    "fireplace": ("Fireplace", "any"),
}
BUILTIN_SFX: dict[str, str] = {
    "thunder": "Thunder", "knock": "Door knock", "heartbeat": "Heartbeat",
    "impact": "Impact", "whoosh": "Whoosh", "bell": "Bell",
}

_EMOTION_MOOD = {
    "happy": "happy", "excited": "happy", "teasing": "happy", "tender": "calm",
    "sad": "sad", "somber": "sad", "fearful": "tense", "whispering": "mystery",
    "angry": "tense", "shouting": "action", "serious": "tense",
}


# --------------------------------------------------------- built-in sounds


def _noise(n: int, low: float, high: float, rng: np.random.Generator) -> np.ndarray:
    """Band-limited noise that loops seamlessly (it is periodic by construction)."""
    freqs = np.fft.rfftfreq(n, 1 / SR)
    spectrum = np.exp(1j * rng.uniform(0, 2 * np.pi, len(freqs)))
    spectrum[(freqs < low) | (freqs > high)] = 0
    out = np.fft.irfft(spectrum / np.sqrt(np.maximum(freqs, 20)), n)
    return out / (np.abs(out).max() or 1)


def _pad(chords: list[list[float]], seconds: float, bright: float, rng: np.random.Generator) -> np.ndarray:
    """Slow evolving chords; the last one melts back into the first so it loops."""
    n = int(SR * seconds)
    step = n // len(chords)
    out = np.zeros(n)
    window = np.sin(np.linspace(0, np.pi, step * 2)) ** 2
    t = np.arange(step * 2) / SR
    for i, chord in enumerate(chords):
        voice = np.zeros(step * 2)
        for note in chord:
            freq = 440.0 * 2 ** ((note - 69) / 12)
            for detune in (-0.0025, 0.0, 0.0025):
                for harmonic in range(1, 6):
                    level = bright ** (harmonic - 1) / harmonic
                    voice += level * np.sin(2 * np.pi * freq * harmonic * (1 + detune) * t + rng.uniform(0, 6.28))
        out[(np.arange(step * 2) + i * step) % n] += voice * window
    return out / (np.abs(out).max() or 1)


def _render_builtin(name: str) -> np.ndarray:
    rng = np.random.default_rng(sum(map(ord, name)))

    def times(seconds: float) -> np.ndarray:
        return np.arange(int(SR * seconds)) / SR

    if name == "calm_pad":
        return _pad([[48, 55, 64, 71], [45, 52, 60, 67], [41, 53, 60, 64], [43, 55, 62, 67]], 32, 0.35, rng)
    if name == "warm_pad":
        return _pad([[48, 60, 64, 67], [53, 60, 65, 69], [55, 59, 62, 67], [48, 60, 64, 72]], 24, 0.5, rng)
    if name == "sorrow_pad":
        return _pad([[45, 57, 60, 64], [41, 53, 57, 60], [38, 53, 57, 62], [40, 52, 56, 59]], 36, 0.3, rng)
    if name == "mystery_pad":
        return _pad([[40, 52, 59, 66], [41, 53, 60, 66], [40, 52, 58, 64], [39, 51, 58, 65]], 32, 0.4, rng)
    if name == "dread_drone":
        base = _pad([[28, 35, 40], [28, 34, 41]], 30, 0.7, rng)
        return base * 0.8 + _noise(len(base), 40, 220, rng) * 0.3
    if name == "battle_pulse":
        out = _pad([[33, 45, 52], [33, 45, 53], [36, 48, 55], [31, 43, 50]], 16, 0.7, rng) * 0.5
        beat = SR // 2
        t = times(0.4)
        drum = np.sin(2 * np.pi * (48 * t + 9 * (1 - np.exp(-t * 28)))) * np.exp(-t * 11)
        for i in range(len(out) // beat):
            out[i * beat : i * beat + len(drum)] += drum[: len(out) - i * beat] * (1.0 if i % 4 == 0 else 0.55)
        return out
    if name in ("rain", "wind", "fireplace"):
        n = SR * 20
        swell = 1 + 0.35 * np.sin(2 * np.pi * np.arange(n) / n * 3)
        if name == "wind":
            return _noise(n, 80, 700, rng) * swell**2
        out = _noise(n, 500, 9000, rng) if name == "rain" else _noise(n, 40, 400, rng) * 0.4
        drops, size = (900, 0.35) if name == "rain" else (260, 0.8)
        for start in rng.integers(0, n - 900, drops):
            out[start : start + 900] += rng.normal(0, size, 900) * np.exp(-np.arange(900) / rng.uniform(30, 160)) * rng.random()
        return out
    if name == "thunder":
        t = times(4.5)
        crack = _noise(len(t), 30, 2500, rng) * np.exp(-t * 5)
        return crack + _noise(len(t), 20, 160, rng) * np.exp(-t * 0.9) * np.minimum(1, t * 6) * 1.4
    if name == "knock":
        out, t = np.zeros(int(SR * 1.2)), times(0.18)
        hit = (np.sin(2 * np.pi * 150 * t) + 0.6 * np.sin(2 * np.pi * 320 * t)) * np.exp(-t * 38)
        for start in (0.0, 0.26, 0.52):
            out[int(start * SR) : int(start * SR) + len(hit)] += hit
        return out
    if name == "heartbeat":
        out, t = np.zeros(int(SR * 3.6)), times(0.22)
        hit = np.sin(2 * np.pi * 52 * t) * np.exp(-t * 20)
        for i in range(4):
            for offset, level in ((0.0, 1.0), (0.28, 0.7)):
                start = int((i * 0.9 + offset) * SR)
                out[start : start + len(hit)] += hit[: len(out) - start] * level
        return out
    if name == "impact":
        t = times(1.6)
        return np.sin(2 * np.pi * (38 * t + 6 * (1 - np.exp(-t * 20)))) * np.exp(-t * 4) + _noise(len(t), 60, 3000, rng) * np.exp(-t * 16)
    if name == "whoosh":
        t = times(0.9)
        return _noise(len(t), 400, 6000, rng) * np.sin(np.pi * t / t[-1]) ** 3
    if name == "bell":
        t = times(4.0)
        partials = ((1, 1.0, 1.0), (2.0, 0.6, 1.6), (2.4, 0.5, 1.9), (3.0, 0.3, 2.6), (4.5, 0.25, 4.0))
        return sum(a * np.sin(2 * np.pi * 330 * r * t) * np.exp(-t * d) for r, a, d in partials)
    raise ValueError(f"Unknown built-in sound: {name}")


def resolve_sound(path: str) -> Path:
    """Turn 'builtin:rain' or a file path into a real file."""
    if not path.startswith("builtin:"):
        target = Path(path)
        if not target.is_file():
            raise FileNotFoundError(f"Sound file not found: {path}")
        return target
    name = path.split(":", 1)[1]
    if name not in BUILTIN_MUSIC and name not in BUILTIN_SFX:
        raise ValueError(f"Unknown built-in sound: {name}")
    dest = SOUND_DIR / f"{name}.wav"
    if not dest.exists():
        SOUND_DIR.mkdir(parents=True, exist_ok=True)
        samples = _render_builtin(name)
        # Match loudness, so one volume slider suits every track
        samples = samples * (0.12 if name in BUILTIN_MUSIC else 0.2) / (np.sqrt(np.mean(samples**2)) or 1)
        pcm = (np.clip(samples, -0.98, 0.98) * 32767).astype("<i2")
        part = dest.with_suffix(".part")
        with wave.open(str(part), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SR)
            wf.writeframes(pcm.tobytes())
        part.replace(dest)
    return dest


# ------------------------------------------------------------ arrangement


@dataclass
class MusicRegion:
    start: float
    end: float
    track: MusicTrack


def plan_music(segments: list[SegmentTiming], duration: float, music: MusicSettings) -> list[MusicRegion]:
    """Follow the story's mood, changing track only when a new mood really settles in."""
    if not music.enabled or not music.tracks:
        return []
    if not music.match_mood or len(music.tracks) == 1 or not segments:
        return [MusicRegion(0.0, duration, music.tracks[0])]

    moods: list[tuple[float, str]] = []
    window_start, votes = 0.0, Counter()
    for seg in segments:
        if seg.start - window_start >= MIN_REGION_SECONDS and votes:
            moods.append((window_start, votes.most_common(1)[0][0]))
            window_start, votes = seg.start, Counter()
        mood = _EMOTION_MOOD.get(seg.emotion)
        # Narration is mostly neutral, so it must not drown out the emotional lines
        votes[mood or "calm"] += (seg.end - seg.start) * (1.0 if mood else 0.35)
    if votes:
        if moods and duration - window_start < MIN_REGION_SECONDS / 2:
            pass  # too short to deserve its own track
        else:
            moods.append((window_start, votes.most_common(1)[0][0]))

    def pick(mood: str) -> MusicTrack:
        for wanted in (mood, "any"):
            for track in music.tracks:
                if track.mood == wanted:
                    return track
        return music.tracks[0]

    regions: list[MusicRegion] = []
    for start, mood in moods:
        track = pick(mood)
        if regions and regions[-1].track.path == track.path:
            continue
        if regions:
            regions[-1].end = start
        regions.append(MusicRegion(0.0 if not regions else start, duration, track))
    return regions


async def mix_soundtrack(
    ffmpeg: str,
    synth: SynthesisResult,
    music: MusicSettings,
    normalize: bool,
    work_dir: Path,
    cancel_event: asyncio.Event,
    set_active_proc: Optional[Callable] = None,
) -> Path:
    """Level the narration, then lay music (ducked under speech) and effects beneath it."""
    regions = await asyncio.to_thread(plan_music, synth.segments, synth.duration, music)
    effects = [s for s in synth.segments if s.sfx] if music.sfx_enabled else []
    if not regions and not effects and not normalize:
        return synth.audio_path

    inputs: list[str] = ["-i", str(synth.audio_path)]
    chains: list[str] = []
    # Single-pass loudnorm resamples internally, so pin the rate afterwards
    level = "loudnorm=I=-16:TP=-1.5:LRA=11," if normalize else ""
    chains.append(f"[0:a]{level}aresample=48000,aformat=channel_layouts=stereo[voice]")
    voice, beds = "[voice]", []

    for i, region in enumerate(regions):
        source = await asyncio.to_thread(resolve_sound, region.track.path)
        idx = inputs.count("-i")
        inputs += ["-stream_loop", "-1", "-i", str(source)]
        # Neighbouring tracks overlap while one fades into the other
        start = max(0.0, region.start - (CROSSFADE_SECONDS / 2 if i else 0))
        end = min(synth.duration, region.end + (CROSSFADE_SECONDS / 2 if i + 1 < len(regions) else 0))
        length = max(0.5, end - start)
        fade = min(CROSSFADE_SECONDS, length / 3)
        chains.append(
            f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=duration={length:.3f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:d={fade:.2f},afade=t=out:st={length - fade:.3f}:d={fade:.2f},"
            f"adelay={int(start * 1000)}:all=1[m{i}]"
        )
        beds.append(f"[m{i}]")

    layers: list[str] = []
    if beds:
        merged = "".join(beds) + (f"amix=inputs={len(beds)}:normalize=0:duration=longest," if len(beds) > 1 else "")
        chains.append(f"{merged}volume={music.volume / 100 * 1.6:.3f}[bed]")
        if music.ducking:
            chains.append("[voice]asplit=2[voice1][key]")
            voice = "[voice1]"
            chains.append("[bed][key]sidechaincompress=threshold=0.03:ratio=5:attack=60:release=700[music]")
            layers.append("[music]")
        else:
            layers.append("[bed]")

    for i, seg in enumerate(effects):
        source = await asyncio.to_thread(resolve_sound, seg.sfx)
        idx = inputs.count("-i")
        inputs += ["-i", str(source)]
        chains.append(
            f"[{idx}:a]aresample=48000,aformat=channel_layouts=stereo,atrim=duration=8,"
            f"volume={music.sfx_volume / 100 * 1.6:.3f},adelay={int(seg.start * 1000)}:all=1[fx{i}]"
        )
        layers.append(f"[fx{i}]")

    if layers:
        chains.append(
            f"{voice}{''.join(layers)}amix=inputs={len(layers) + 1}:normalize=0:duration=first,"
            "alimiter=limit=0.95:level=disabled[out]"
        )
        final = "[out]"
    else:
        final = voice

    out = work_dir / "soundtrack.m4a"
    graph = ["-filter_complex", ";".join(chains)]
    if len(graph[1]) > 16000:  # Windows caps command length; long mixes go through a file
        script = work_dir / "mix.txt"
        script.write_text(graph[1], encoding="utf-8")
        graph = ["-/filter_complex", str(script)]
    ok, err = await run_ffmpeg_with_progress(
        cmd=[
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error", *inputs,
            *graph, "-map", final,
            "-t", f"{synth.duration:.3f}", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-progress", "pipe:1", "-nostats", str(out),
        ],
        expected_duration=synth.duration,
        cancel_event=cancel_event,
        set_active_proc=set_active_proc,
    )
    if not ok:
        raise RuntimeError(f"Could not mix the soundtrack: {err or 'unknown error'}")
    return out
