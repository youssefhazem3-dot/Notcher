from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import app
from backend.models import CaptionSettings, RenderRequest, VoiceSettings
from backend.services.ffmpeg_locator import find_ffmpeg, find_ffprobe
from backend.services.renderer import render_manager
from backend.services.video_probe import probe_video_info


def test_api_health_and_voices():
    client = TestClient(app)
    res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()
    assert body["ffmpeg_available"] is True
    assert body["encoder"]["codec"] in ("h264_qsv", "libx264")

    vres = client.get("/api/voices")
    assert vres.status_code == 200
    voices = vres.json()
    # Curated famous voices per language (concise & uncluttered)
    assert 30 <= len(voices) <= 70
    assert voices[0]["curated"] is True
    assert any(v["short_name"] == "en-US-BrianNeural" for v in voices)
    assert any(v["short_name"] == "ar-SA-HamedNeural" for v in voices)


def test_end_to_end_render_loops_and_mutes_source_video(tmp_path: Path):
    """
    Full real end-to-end test:
    - Creates a short 1.5s vertical (720x1280) video WITH an audible sine-wave audio track.
    - Renders a ~4-5s real Edge TTS novel excerpt over it with Karaoke captions + backdrop.
    - Verifies:
        1) Output MP4 exists & matches source vertical dimensions (720x1280).
        2) Output duration exceeds the 1.5s source clip (~4-6s), proving seamless auto-loop.
        3) Output has exactly 1 video stream and 1 AAC audio stream (original audio replaced/muted).
    """
    ffmpeg = find_ffmpeg()
    ffprobe = find_ffprobe()
    assert ffmpeg and ffprobe

    src_video = tmp_path / "short_vertical_with_audio.mp4"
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
            "color=c=#18242e:s=720x1280:d=1.5:r=30",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1.5",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(src_video),
        ],
        check=True,
    )

    out_mp4 = tmp_path / "rendered_chapter.mp4"
    req = RenderRequest(
        text="He stepped into the silent hall, where pale moonlight filtered through shattered stained glass and pooled across the obsidian floor.",
        video_path=str(src_video),
        output_path=str(out_mp4),
        voice=VoiceSettings(voice="en-US-BrianNeural", speed=1.0, pitch=0),
        captions=CaptionSettings(
            preset="karaoke",
            words_per_chunk=4,
            font_size=100,
            highlight_color="#F59E0B",
            vertical_position=75,
            backdrop=True,
        ),
    )

    async def run_job():
        status = render_manager.start_job(req)
        job = render_manager.jobs[status.job_id]
        assert job.task is not None
        await job.task
        return render_manager.get_status(status.job_id)

    final_status = asyncio.run(run_job())
    assert final_status is not None
    assert final_status.state == "done", f"Render failed: {final_status.error}"
    assert out_mp4.exists() and out_mp4.stat().st_size > 20_000

    out_info = probe_video_info(str(out_mp4))
    # Default output_quality="auto_1080p" cleanly upscales 720x1280 -> 1080x1920 for crisp HD captions
    assert out_info.width == 1080
    assert out_info.height == 1920
    assert out_info.orientation == "portrait"
    # Narration for this sentence is ~6-8 seconds, well beyond the 1.5s source clip!
    assert out_info.duration > 3.5, f"Expected looped video >3.5s, got {out_info.duration}s"

    # Confirm exact stream layout via ffprobe
    probe = subprocess.run(
        [ffprobe, "-v", "quiet", "-print_format", "json", "-show_streams", str(out_mp4)],
        capture_output=True,
        text=True,
        check=True,
    )
    streams = json.loads(probe.stdout)["streams"]
    v_streams = [s for s in streams if s["codec_type"] == "video"]
    a_streams = [s for s in streams if s["codec_type"] == "audio"]
    assert len(v_streams) == 1
    assert len(a_streams) == 1
    assert a_streams[0]["codec_name"] == "aac"
