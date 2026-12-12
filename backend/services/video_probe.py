from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from backend.models import AspectPreset, Orientation, OutputQuality, VideoInfo
from backend.services.ffmpeg_locator import find_ffprobe

IMAGE_EXTENSIONS: frozenset[str] = frozenset({
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".bmp",
    ".tif",
    ".tiff",
})

DEFAULT_IMAGE_DURATION_SEC = 6.0


def is_image_path(path: str | Path) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXTENSIONS


COMMON_ASPECTS: list[tuple[float, str]] = [
    (16 / 9, "16:9"),
    (9 / 16, "9:16"),
    (1.0, "1:1"),
    (4 / 3, "4:3"),
    (3 / 4, "3:4"),
    (4 / 5, "4:5"),
    (5 / 4, "5:4"),
    (21 / 9, "21:9"),
    (9 / 21, "9:21"),
    (3 / 2, "3:2"),
    (2 / 3, "2:3"),
]


def _parse_fraction(value: str | None) -> float:
    if not value or value == "0/0":
        return 30.0
    if "/" in value:
        num, den = value.split("/", 1)
        try:
            d = float(den)
            return float(num) / d if d != 0 else 30.0
        except ValueError:
            return 30.0
    try:
        return float(value)
    except ValueError:
        return 30.0


def extract_rotation(stream: dict[str, Any]) -> int:
    tags = stream.get("tags") or {}
    if "rotate" in tags:
        try:
            return int(round(float(tags["rotate"])))
        except (ValueError, TypeError):
            pass

    for side in stream.get("side_data_list") or []:
        if "rotation" in side:
            try:
                return int(round(float(side["rotation"])))
            except (ValueError, TypeError):
                pass
    return 0


def format_aspect_label(width: int, height: int) -> str:
    if height <= 0 or width <= 0:
        return "16:9"
    ratio = width / height
    for target, label in COMMON_ASPECTS:
        if abs(ratio - target) / target < 0.035:
            return label
    g = math.gcd(width, height)
    rw, rh = width // g, height // g
    if rw <= 32 and rh <= 32:
        return f"{rw}:{rh}"
    return f"{ratio:.2f}:1"


def classify_orientation(width: int, height: int) -> Orientation:
    ratio = width / max(height, 1)
    if ratio < 0.85:
        return "portrait"
    if ratio > 1.25:
        return "landscape"
    return "square"


def compute_effective_dimensions(raw_width: int, raw_height: int, rotation: int) -> tuple[int, int]:
    if abs(rotation) % 180 == 90:
        w, h = raw_height, raw_width
    else:
        w, h = raw_width, raw_height
    even_w = max(2, (w // 2) * 2)
    even_h = max(2, (h // 2) * 2)
    return even_w, even_h


def suggested_words_for_orientation(orientation: Orientation) -> int:
    if orientation == "portrait":
        return 4
    if orientation == "square":
        return 5
    return 6


ASPECT_PRESET_RATIOS: dict[str, tuple[int, int]] = {
    "16:9": (16, 9),
    "9:16": (9, 16),
    "1:1": (1, 1),
    "4:5": (4, 5),
}


def compute_target_dimensions(
    video: VideoInfo,
    output_quality: OutputQuality = "auto_1080p",
    aspect_preset: AspectPreset = "auto",
) -> tuple[int, int]:
    """Compute final output WxH honoring the chosen aspect preset and resolution quality."""
    w, h = video.width, video.height
    short_side = min(w, h)

    if output_quality == "original":
        desired_short = short_side
    else:
        targets = {
            "auto_1080p": max(short_side, 1080),
            "720p": 720,
            "1080p": 1080,
            "1440p": 1440,
        }
        desired_short = targets.get(output_quality, max(short_side, 1080))

    if aspect_preset in ASPECT_PRESET_RATIOS:
        rw, rh = ASPECT_PRESET_RATIOS[aspect_preset]
        if rw >= rh:
            out_h = max(2, int(round(desired_short / 2.0)) * 2)
            out_w = max(2, int(round((out_h * rw / rh) / 2.0)) * 2)
        else:
            out_w = max(2, int(round(desired_short / 2.0)) * 2)
            out_h = max(2, int(round((out_w * rh / rw) / 2.0)) * 2)
        return out_w, out_h

    if desired_short == short_side:
        return max(2, (w // 2) * 2), max(2, (h // 2) * 2)

    scale = desired_short / max(short_side, 1)
    out_w = max(2, int(round(w * scale / 2.0)) * 2)
    out_h = max(2, int(round(h * scale / 2.0)) * 2)
    return out_w, out_h


def probe_image_info(image_path: str) -> VideoInfo:
    path = Path(image_path)
    if not path.exists():
        raise FileNotFoundError(f"Image file not found: {image_path}")

    with Image.open(path) as img:
        transposed = ImageOps.exif_transpose(img)
        raw_w, raw_h = transposed.size

    if raw_w <= 0 or raw_h <= 0:
        raise ValueError("Could not determine image resolution.")

    width, height = compute_effective_dimensions(raw_w, raw_h, 0)
    orientation = classify_orientation(width, height)
    aspect_label = format_aspect_label(width, height)

    return VideoInfo(
        path=str(path.resolve()),
        filename=path.name,
        media_type="image",
        width=width,
        height=height,
        aspect_ratio=round(width / height, 4),
        aspect_label=aspect_label,
        orientation=orientation,
        duration=DEFAULT_IMAGE_DURATION_SEC,
        fps=30.0,
        suggested_words_per_chunk=suggested_words_for_orientation(orientation),
        suggested_font_size=100,
    )


def probe_video_info(video_path: str) -> VideoInfo:
    path = Path(video_path)
    if not path.exists():
        raise FileNotFoundError(f"Media file not found: {video_path}")

    if is_image_path(path):
        return probe_image_info(str(path))

    ffprobe = find_ffprobe()
    if not ffprobe:
        raise RuntimeError("ffprobe is not installed or could not be found in c:\\Notcher\\bin.")

    cmd = [
        ffprobe,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_streams",
        "-show_format",
        str(path),
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=15, creationflags=creationflags)
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed to inspect video: {res.stderr.strip()}")

    data = json.loads(res.stdout)
    streams = data.get("streams") or []
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not video_stream:
        raise ValueError("The selected file does not contain a readable video stream.")

    raw_w = int(video_stream.get("width") or 0)
    raw_h = int(video_stream.get("height") or 0)
    if raw_w <= 0 or raw_h <= 0:
        raise ValueError("Could not determine video resolution.")

    rotation = extract_rotation(video_stream)
    width, height = compute_effective_dimensions(raw_w, raw_h, rotation)

    fmt = data.get("format") or {}
    duration_raw = video_stream.get("duration") or fmt.get("duration") or 0.0
    try:
        duration = max(0.0, float(duration_raw))
    except (ValueError, TypeError):
        duration = 0.0

    fps = _parse_fraction(video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate"))
    if fps <= 0 or fps > 240:
        fps = 30.0

    orientation = classify_orientation(width, height)
    aspect_label = format_aspect_label(width, height)

    return VideoInfo(
        path=str(path.resolve()),
        filename=path.name,
        width=width,
        height=height,
        aspect_ratio=round(width / height, 4),
        aspect_label=aspect_label,
        orientation=orientation,
        duration=round(duration, 3),
        fps=round(fps, 2),
        suggested_words_per_chunk=suggested_words_for_orientation(orientation),
        suggested_font_size=100,
    )


def probe_audio_duration(audio_path: str) -> float:
    ffprobe = find_ffprobe()
    if not ffprobe:
        raise RuntimeError("ffprobe is not installed.")
    cmd = [
        ffprobe,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        str(audio_path),
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=15, creationflags=creationflags)
    if res.returncode != 0:
        return 0.0
    data = json.loads(res.stdout)
    try:
        return max(0.0, float((data.get("format") or {}).get("duration") or 0.0))
    except (ValueError, TypeError):
        return 0.0
