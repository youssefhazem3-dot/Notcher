from __future__ import annotations

import subprocess
from pathlib import Path

from backend.models import VideoInfo
from backend.services.ffmpeg_locator import find_ffmpeg
from backend.services.video_probe import (
    classify_orientation,
    compute_effective_dimensions,
    compute_target_dimensions,
    format_aspect_label,
    probe_video_info,
)


def test_dimension_math_and_rotation():
    # Normal 16:9
    assert compute_effective_dimensions(1920, 1080, 0) == (1920, 1080)
    # Phone vertical clip encoded as 1920x1080 rotated -90°
    assert compute_effective_dimensions(1920, 1080, -90) == (1080, 1920)
    assert compute_effective_dimensions(1920, 1080, 90) == (1080, 1920)
    # Odd pixel sizes rounded down to even for H.264
    assert compute_effective_dimensions(1081, 1919, 0) == (1080, 1918)


def test_aspect_labels_and_orientation():
    assert format_aspect_label(1920, 1080) == "16:9"
    assert format_aspect_label(1080, 1920) == "9:16"
    assert format_aspect_label(1080, 1080) == "1:1"
    assert format_aspect_label(1080, 1350) == "4:5"

    assert classify_orientation(1080, 1920) == "portrait"
    assert classify_orientation(1920, 1080) == "landscape"
    assert classify_orientation(1080, 1080) == "square"


def test_target_resolution_upscaling():
    v360 = VideoInfo(
        path="a.mp4", filename="a.mp4", width=640, height=360,
        aspect_ratio=16/9, aspect_label="16:9", orientation="landscape",
        duration=10.0, fps=30.0, suggested_words_per_chunk=6,
    )
    assert compute_target_dimensions(v360, "auto_1080p") == (1920, 1080)
    assert compute_target_dimensions(v360, "original") == (640, 360)
    assert compute_target_dimensions(v360, "720p") == (1280, 720)

    v1440 = v360.model_copy(update={"width": 2560, "height": 1440})
    assert compute_target_dimensions(v1440, "auto_1080p") == (2560, 1440)
    assert compute_target_dimensions(v1440, "1080p") == (1920, 1080)

    # Common aspect ratio presets
    assert compute_target_dimensions(v360, "auto_1080p", "9:16") == (1080, 1920)
    assert compute_target_dimensions(v360, "auto_1080p", "1:1") == (1080, 1080)
    assert compute_target_dimensions(v360, "auto_1080p", "4:5") == (1080, 1350)
    assert compute_target_dimensions(v360, "720p", "9:16") == (720, 1280)


def test_probe_synthetic_videos(tmp_path: Path):
    ffmpeg = find_ffmpeg()
    assert ffmpeg is not None, "Portable FFmpeg should be installed in c:\\Notcher\\bin"

    cases = [
        ("portrait.mp4", 720, 1280, "portrait", "9:16", 4),
        ("landscape.mp4", 1280, 720, "landscape", "16:9", 6),
        ("square.mp4", 720, 720, "square", "1:1", 5),
    ]
    for name, w, h, exp_orient, exp_aspect, exp_words in cases:
        clip = tmp_path / name
        subprocess.run(
            [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"color=c=#1a1f2e:s={w}x{h}:d=1.2:r=30",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(clip),
            ],
            check=True,
        )
        info = probe_video_info(str(clip))
        assert info.width == w
        assert info.height == h
        assert info.orientation == exp_orient
        assert info.aspect_label == exp_aspect
        assert info.suggested_words_per_chunk == exp_words
        assert info.duration >= 1.0
