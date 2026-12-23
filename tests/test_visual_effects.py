from __future__ import annotations

import asyncio
import re
import subprocess
from pathlib import Path
from typing import get_args

import numpy as np
import pytest
from PIL import Image

from backend.models import Look, MediaTimelineItem, MediaTransition, Motion, Overlay, RenderRequest
from backend.services import media_timeline as timeline
from backend.services import visual_effects as fx
from backend.services.ffmpeg_locator import find_ffmpeg, find_ffprobe

W, H = 320, 180
FFMPEG = find_ffmpeg()
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="FFmpeg missing")


def _picture(path: Path) -> Path:
    y, x = np.mgrid[0:H, 0:W]
    rgb = np.stack([x * 255 // W, y * 255 // H, 128 + 90 * np.sin(x / 17) * np.cos(y / 13)], axis=-1)
    Image.fromarray(rgb.astype(np.uint8)).save(path)
    return path


def _homography(frame, corners):
    rows, rhs = [], []
    for (x, y), (u, v) in zip(frame, corners):
        rows += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        rhs += [u, v]
    return np.linalg.solve(np.array(rows, float), np.array(rhs, float)).tolist()


@pytest.mark.parametrize("motion", get_args(Motion))
def test_camera_moves_stay_inside_the_picture(motion):
    for duration in (1.0, 9.0, 147.0):
        for strength in (0.25, 1.0, 2.0):
            for w, h in ((640, 360), (360, 640), (500, 500)):
                plan = fx.camera_plan(motion, duration, [(0.02, 0.98), (0.9, 0.1), (0.5, 0.5)], strength, 1)
                for t in np.linspace(0, duration, 40):
                    for x, y in fx.camera_corners(plan, float(t), w, h):
                        assert -0.01 <= x <= w + 0.01 and -0.01 <= y <= h + 0.01


def test_long_pictures_keep_moving():
    """The old slow zoom crept 7% over the whole picture, which nobody could see on a long one."""
    for motion in ("director", "zoom_in", "pan_left", "drift"):
        plan = fx.camera_plan(motion, 147.0, fx.CENTER, 1.0, 0)
        for start in range(0, 130, 10):
            corners = [np.array(fx.camera_corners(plan, start + s, 1920, 1080)) for s in range(0, 13)]
            assert max(np.abs(c - corners[0]).max() for c in corners) > 60, (motion, start)


@needs_ffmpeg
def test_export_camera_matches_its_plan(tmp_path):
    source = _picture(tmp_path / "p.png")
    base = Image.open(source)
    for motion in [m for m in get_args(Motion) if m != "none"]:
        plan = fx.camera_plan(motion, 30.0, [(0.3, 0.4), (0.7, 0.5), (0.5, 0.6)], 1.0, 2)
        script = tmp_path / "graph.txt"
        # A stretch from the middle, the way long pictures are split up
        camera = fx.camera_filter(plan, 250, 31, W, H)
        script.write_text(f"[0:v]format=yuv444p,loop=-1:1:0,trim=end_frame=31,setpts=N/30/TB,{camera},format=rgb24[out]")
        run = subprocess.run(
            [FFMPEG, "-v", "error", "-framerate", "30", "-i", str(source), "-/filter_complex", str(script), "-map", "[out]",
             "-f", "rawvideo", "-"], capture_output=True)
        assert run.returncode == 0, run.stderr.decode()
        frames = np.frombuffer(run.stdout, np.uint8).reshape(-1, H, W, 3).astype(float)
        assert len(frames) == 31
        for k in (0, 30):
            corners = fx.camera_corners(plan, (250 + k) / 30, W, H)
            wanted = base.transform((W, H), Image.Transform.PERSPECTIVE,
                                    _homography([(0, 0), (W, 0), (0, H), (W, H)], corners), Image.Resampling.BILINEAR)
            assert np.abs(np.asarray(wanted, float) - frames[k]).mean() < 4, (motion, k)


def test_looks_change_colors_and_scale_with_strength(tmp_path):
    base = Image.open(_picture(tmp_path / "p.png"))
    a = np.asarray(base, float)
    for look in [x for x in get_args(Look) if x != "none"]:
        half, full = (np.abs(np.asarray(fx.apply_look(base, look, s), float) - a).mean() for s in (0.5, 1.0))
        assert full > half > 1, look


def test_preview_and_export_agree_on_their_lists():
    """effects.ts repeats these by hand."""
    ts = (Path(__file__).parents[1] / "frontend/src/utils/effects.ts").read_text(encoding="utf-8")
    for name, kind in (("MOTIONS", Motion), ("OVERLAYS", Overlay), ("LOOKS", Look), ("TRANSITIONS", MediaTransition)):
        block = ts.split(f"export const {name}")[1].split("];")[0]
        assert set(re.findall(r'id: "(\w+)"', block)) == set(get_args(kind)), name
    mix = ts.split("const MIX_ORDER: MediaTransition[] = [")[1].split("]")[0]
    assert re.findall(r'"(\w+)"', mix) == timeline.MIX_ORDER
    shades = ts.split("const VIGNETTE")[1].split("= {")[1].split("}")[0]
    assert {k: float(v) for k, v in re.findall(r"(\w+): ([\d.]+)", shades)} == fx.VIGNETTE
    assert set(timeline._XFADE) | {"cut", "mix"} == set(get_args(MediaTransition))


@needs_ffmpeg
def test_overlay_loops_are_seamless(tmp_path, monkeypatch):
    monkeypatch.setattr(fx, "FX_DIR", tmp_path)
    assert all(fx.overlay_still(name).stat().st_size > 500 for name in get_args(Overlay) if name != "none")
    for name in ("dust", "fog", "rain", "sakura", "light_rays", "light_leak", "bokeh"):
        draw = fx._painter(name, 160, 90)
        n = fx.overlay_frames(name)
        across, usual = np.abs(draw(n - 1) - draw(0)).mean(), np.abs(draw(1) - draw(0)).mean()
        assert across < usual * 2 + 1e-4, name


@needs_ffmpeg
def test_every_transition_and_layer_keeps_exact_timing(tmp_path, monkeypatch):
    monkeypatch.setattr(fx, "_SHAPES", {"landscape": (4, 2)})  # small loops: this checks plumbing, not beauty
    monkeypatch.setattr(fx, "FX_DIR", tmp_path / "fx")
    monkeypatch.setattr(timeline, "PIECE_FRAMES", 20)
    picture = _picture(tmp_path / "p.png")
    clip = tmp_path / "clip.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc=s=320x180:r=25:d=2", "-pix_fmt", "yuv420p", str(clip)], check=True)
    kinds = [k for k in get_args(MediaTransition) if k not in ("cut", "mix")]
    items = [
        MediaTimelineItem(path=str(clip), media_type="video", duration=1.7, trim_start=0.4, look="noir", overlay="speed_lines")
        if i == 1 else
        MediaTimelineItem(path=str(clip), media_type="video", duration=3.0, motion="orbit") if i == 2 else
        MediaTimelineItem(path=str(picture), media_type="image", duration=1.5, look="horror" if i % 2 else "none")
        for i in range(len(timeline.MIX_ORDER) + 1)
    ]
    assert MediaTimelineItem(path="x").motion is None

    async def build(transition, chosen):
        req = RenderRequest(text="x", output_path="x.mp4", media_items=chosen, media_transition=transition, transition_duration=0.4)
        resolved = timeline.resolve_timeline(req, 60.0)
        assert [s.motion for s in resolved.segments[:3]] == ["director", "none", "orbit"][: len(chosen)]
        work = tmp_path / transition
        work.mkdir()
        ok, out, err = await timeline.build_timeline_video(
            FFMPEG, resolved, W, H, transition, 0.4, work, False, asyncio.Event())
        assert ok, err
        count = subprocess.run([find_ffprobe(), "-v", "error", "-count_frames", "-select_streams", "v", "-show_entries",
                                "stream=nb_read_frames", "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout
        total = sum(round(s.duration * 30) for s in resolved.segments)
        assert int(count) == total - (0 if transition == "cut" else 12 * (len(chosen) - 1))

    asyncio.run(build("mix", items))
    asyncio.run(build("cut", items[:3]))
    # The kinds the mix leaves out
    for kind in set(kinds) - set(timeline.MIX_ORDER):
        asyncio.run(build(kind, items[:2]))


def test_ai_picks_effects_for_each_picture(monkeypatch):
    from backend.models import AISettings, EffectPick, PictureStory
    from backend.services import ai_providers, effects_director as director

    # The prompt must offer exactly what exists
    for menu, kind in ((director._MOTIONS, Motion), (director._OVERLAYS, Overlay), (director._LOOKS, Look)):
        assert set(menu) == set(get_args(kind))
    asked = []

    async def brain(system, prompt, ai):
        asked.append(prompt)
        return """Sure! {"pictures":[{"i":0,"motion":"Zoom In","motion_strength":9,"overlay":"rain","look":"moonlight"},
            {"i":1,"motion":"quake","overlay":"lasers","look":"neon","fx_strength":"strong"}]}"""

    monkeypatch.setattr(ai_providers, "call_text_brain", brain)
    pictures = [PictureStory(id="a", name="Rooftop", text="It rained. " * 400), PictureStory(id="b", is_image=False),
                PictureStory(id="c")]
    picks = asyncio.run(director.pick_effects(pictures, [EffectPick(look="noir")], AISettings()))
    assert [p.id for p in picks] == ["a", "b"]  # the one the model forgot is left out, not invented
    assert (picks[0].motion, picks[0].motion_strength, picks[0].overlay, picks[0].look) == ("zoom_in", 1.6, "rain", "moonlight")
    assert (picks[1].motion, picks[1].overlay, picks[1].look, picks[1].fx_strength) == ("none", "none", "neon", 1.0)
    assert "look noir" in asked[0] and len(asked[0]) < 3500
