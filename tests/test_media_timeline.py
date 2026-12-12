from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from backend.main import app
from backend.models import CaptionSettings, MediaTimelineItem, RenderRequest, VoiceSettings
from backend.services.ffmpeg_locator import find_ffmpeg
from backend.services.media_timeline import resolve_timeline
from backend.services.renderer import render_manager
from backend.services.video_probe import probe_video_info


def _make_test_image(path: Path, size: tuple[int, int], color: tuple[int, int, int]) -> Path:
    img = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, size[0] - 20, size[1] - 20], outline=(245, 158, 11), width=6)
    img.save(path)
    return path


def _make_test_video(path: Path, size: str = "640x360", duration: float = 2.0, color: str = "#1a2838") -> Path:
    ffmpeg = find_ffmpeg()
    assert ffmpeg
    subprocess.run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"color=c={color}:s={size}:d={duration}:r=30",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(path),
        ],
        check=True,
    )
    return path


def test_probe_image_and_thumbnail(tmp_path: Path):
    img_path = _make_test_image(tmp_path / "scene_portrait.png", (900, 1600), (24, 32, 48))
    info = probe_video_info(str(img_path))
    assert info.media_type == "image"
    assert info.width == 900
    assert info.height == 1600
    assert info.orientation == "portrait"
    assert info.aspect_label == "9:16"
    assert info.duration == 6.0

    client = TestClient(app)
    resp = client.get("/api/media/thumbnail", params={"path": str(img_path)})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/jpeg")
    assert len(resp.content) > 500


def test_timeline_fit_modes(tmp_path: Path):
    img1 = _make_test_image(tmp_path / "a.png", (1280, 720), (30, 30, 60))
    img2 = _make_test_image(tmp_path / "b.png", (1280, 720), (60, 30, 30))

    items = [
        MediaTimelineItem(id="1", path=str(img1), media_type="image", duration=2.0, ken_burns=True),
        MediaTimelineItem(id="2", path=str(img2), media_type="image", duration=2.0, ken_burns=False),
    ]

    # 1) Stretch mode expands 4s total images to cover 10s audio
    req_stretch = RenderRequest(
        text="Test narration.",
        media_items=items,
        media_fit_mode="stretch",
        media_transition="cut",
        output_path=str(tmp_path / "out.mp4"),
    )
    tl_stretch = resolve_timeline(req_stretch, audio_duration=10.0)
    assert tl_stretch.loop_cycle is False
    assert tl_stretch.effective_cycle_duration >= 10.0
    assert sum(s.duration for s in tl_stretch.segments) >= 10.0

    # 2) Loop mode keeps 4s cycle and marks loop_cycle=True
    req_loop = req_stretch.model_copy(update={"media_fit_mode": "loop"})
    tl_loop = resolve_timeline(req_loop, audio_duration=10.0)
    assert tl_loop.loop_cycle is True
    assert 3.8 <= tl_loop.effective_cycle_duration <= 4.2

    # 3) Hold last mode extends last image to cover 10s audio
    req_hold = req_stretch.model_copy(update={"media_fit_mode": "hold_last"})
    tl_hold = resolve_timeline(req_hold, audio_duration=10.0)
    assert tl_hold.loop_cycle is False
    assert tl_hold.segments[0].duration == 2.0
    assert tl_hold.segments[1].duration >= 8.0

    # 4) Longer timeline than audio prunes excess segments cleanly
    req_cut = RenderRequest(
        text="Short.",
        media_items=[
            MediaTimelineItem(id="1", path=str(img1), media_type="image", duration=10.0),
            MediaTimelineItem(id="2", path=str(img2), media_type="image", duration=10.0),
        ],
        media_fit_mode="loop",
        output_path=str(tmp_path / "out_cut.mp4"),
    )
    tl_cut = resolve_timeline(req_cut, audio_duration=3.0)
    assert len(tl_cut.segments) == 1
    assert tl_cut.loop_cycle is False
    assert tl_cut.segments[0].duration < 5.0


def test_e2e_mixed_image_video_timeline_render(tmp_path: Path):
    """Render a mixed sequence (Image with Slow Zoom + Trimmed Video + Image) with crossfade over offline TTS."""
    img1 = _make_test_image(tmp_path / "s1.png", (1280, 720), (22, 34, 56))
    vid1 = _make_test_video(tmp_path / "clip.mp4", size="640x360", duration=2.5)
    img2 = _make_test_image(tmp_path / "s2.jpg", (800, 1000), (54, 24, 34))
    out_mp4 = tmp_path / "mixed_timeline.mp4"

    req = RenderRequest(
        title="Mixed Media Test",
        text="He stepped through the frost-covered gate and watched the lantern flicker.\n\nFootsteps echoed behind the archway.",
        media_items=[
            MediaTimelineItem(id="m1", path=str(img1), media_type="image", duration=1.8, ken_burns=True),
            MediaTimelineItem(id="m2", path=str(vid1), media_type="video", duration=1.6, trim_start=0.5),
            MediaTimelineItem(id="m3", path=str(img2), media_type="image", duration=1.8, ken_burns=False),
        ],
        media_fit_mode="loop",
        media_transition="crossfade",
        transition_duration=0.35,
        output_path=str(out_mp4),
        output_quality="720p",
        aspect_ratio="16:9",
        voice=VoiceSettings(voice="local:kokoro:am_michael", speed=1.05, pitch=0),
        captions=CaptionSettings(preset="karaoke", words_per_chunk=4, backdrop=True),
    )

    async def run_job():
        st = render_manager.start_job(req)
        await render_manager.jobs[st.job_id].task
        return render_manager.get_status(st.job_id)

    final_st = asyncio.run(run_job())
    assert final_st is not None and final_st.state == "done", f"Mixed render failed: {final_st.error if final_st else ''}"
    assert out_mp4.exists() and out_mp4.stat().st_size > 30_000
    out_info = probe_video_info(str(out_mp4))
    assert out_info.width == 1280
    assert out_info.height == 720
    assert out_info.duration > 4.0
