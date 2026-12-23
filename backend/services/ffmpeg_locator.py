from __future__ import annotations

import asyncio
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional

from backend.models import EncoderInfo

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LOCAL_BIN_DIR = PROJECT_ROOT / "bin"
FONTS_DIR = PROJECT_ROOT / "assets" / "fonts"
SUBPROCESS_NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)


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


def escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape Windows path for FFmpeg libass filter arguments (e.g. C\\:/dir/file.ass)."""
    posix = path.resolve().as_posix()
    posix = posix.replace("\\", "/")
    posix = posix.replace(":", r"\:")
    posix = posix.replace("'", r"\'")
    return posix


def build_h264_codec_args(
    use_qsv: bool,
    quality: int = 18,
    cpu_preset: str = "fast",
    qsv_preset: str = "medium",
) -> list[str]:
    if use_qsv:
        return [
            "-c:v", "h264_qsv",
            "-global_quality", str(quality),
            "-preset", qsv_preset,
            "-pix_fmt", "nv12",
        ]
    return [
        "-c:v", "libx264",
        "-preset", cpu_preset,
        "-crf", str(quality),
        "-pix_fmt", "yuv420p",
    ]


async def run_ffmpeg_with_progress(
    cmd: list[str],
    expected_duration: float,
    cancel_event: asyncio.Event,
    on_progress: Optional[Callable[[float], None]] = None,
    set_active_proc: Optional[Callable[[Optional[asyncio.subprocess.Process]], None]] = None,
) -> tuple[bool, str]:
    """Run an FFmpeg command configured with `-progress pipe:1`, reporting [0..1] progress."""
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        creationflags=SUBPROCESS_NO_WINDOW,
    )
    if set_active_proc:
        set_active_proc(proc)

    assert proc.stdout is not None
    assert proc.stderr is not None

    async def read_progress() -> None:
        while True:
            line_bytes = await proc.stdout.readline()
            if not line_bytes:
                break
            if cancel_event.is_set():
                try:
                    proc.kill()
                except Exception:
                    break
            line = line_bytes.decode("utf-8", errors="replace").strip()
            if line.startswith("out_time_us=") and expected_duration > 0 and on_progress:
                raw_val = line.split("=", 1)[1].strip()
                if raw_val.isdigit():
                    ratio = min(1.0, max(0.0, (int(raw_val) / 1_000_000.0) / expected_duration))
                    on_progress(ratio)

    stderr_task = asyncio.create_task(proc.stderr.read())
    await read_progress()
    await proc.wait()
    stderr_bytes = await stderr_task
    if set_active_proc:
        set_active_proc(None)

    if cancel_event.is_set():
        raise asyncio.CancelledError("Render cancelled by user.")

    return proc.returncode == 0, stderr_bytes.decode("utf-8", errors="replace").strip()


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
        res = subprocess.run(
            cmd,
            capture_output=True,
            timeout=6,
            creationflags=SUBPROCESS_NO_WINDOW,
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
