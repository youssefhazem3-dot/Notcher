from __future__ import annotations

import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Optional

from backend.models import EncoderInfo

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LOCAL_BIN_DIR = PROJECT_ROOT / "bin"
FONTS_DIR = PROJECT_ROOT / "assets" / "fonts"


def find_ffmpeg() -> Optional[str]:
    local = LOCAL_BIN_DIR / "ffmpeg.exe"
    if local.exists():
        return str(local)
    return shutil.which("ffmpeg")


def find_ffprobe() -> Optional[str]:
    local = LOCAL_BIN_DIR / "ffprobe.exe"
    if local.exists():
        return str(local)
    return shutil.which("ffprobe")


def _probe_encoder(ffmpeg_path: str, codec: str, extra_args: list[str] | None = None) -> bool:
    cmd = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=256x256:d=0.1",
        "-frames:v",
        "2",
        "-c:v",
        codec,
        *(extra_args or []),
        "-f",
        "null",
        "-",
    ]
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        res = subprocess.run(
            cmd,
            capture_output=True,
            timeout=6,
            creationflags=creationflags,
        )
        return res.returncode == 0
    except Exception:
        return False


@lru_cache(maxsize=1)
def detect_best_encoder() -> EncoderInfo:
    ffmpeg_path = find_ffmpeg()
    if not ffmpeg_path:
        return EncoderInfo(codec="libx264", label="FFmpeg Missing", hardware=False)

    if _probe_encoder(ffmpeg_path, "h264_qsv", ["-pix_fmt", "nv12"]):
        return EncoderInfo(codec="h264_qsv", label="Intel QuickSync", hardware=True)

    return EncoderInfo(codec="libx264", label="CPU x264", hardware=False)


def reset_encoder_cache() -> None:
    detect_best_encoder.cache_clear()
