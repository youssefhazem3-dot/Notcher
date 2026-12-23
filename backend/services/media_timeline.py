from __future__ import annotations

import asyncio
import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from PIL import Image, ImageFilter, ImageOps

from backend.models import (
    Look,
    MediaKind,
    MediaTimelineItem,
    MediaTransition,
    Motion,
    Overlay,
    RenderRequest,
    VideoInfo,
)
from backend.services.ffmpeg_locator import (
    build_h264_codec_args,
    escape_ffmpeg_filter_path,
    run_ffmpeg_with_progress,
)
from backend.services.video_probe import probe_video_info
from backend.services.visual_effects import (
    VIGNETTE,
    CameraPlan,
    apply_look,
    camera_filter,
    camera_plan,
    find_focus,
    overlay_file,
    overlay_frames,
    shape_of,
    write_lut,
    write_vignette,
)

TIMELINE_FPS = 30
MIN_SCENE_SECONDS = 1.2
# Long pictures are rendered in stretches of this many frames, several at a time
PIECE_FRAMES = 1200

_XFADE = {
    "crossfade": "fade", "dip_black": "fadeblack", "flash": "fadewhite", "dissolve": "dissolve", "blur": "hblur",
    "zoom": "zoomin", "slide": "slideleft", "rise": "slideup", "wipe": "smoothleft", "circle": "circleopen",
    "clock": "radial", "pixels": "pixelize",
}
# "mix" walks through these (same order as effects.ts)
MIX_ORDER = ["crossfade", "zoom", "blur", "wipe", "dip_black", "circle", "crossfade", "slide", "flash"]


def overlap_seconds(transition: MediaTransition, transition_duration: float) -> float:
    """How long two neighbours share the screen."""
    return transition_duration if transition != "cut" and transition_duration > 0.05 else 0.0


@dataclass
class ResolvedSegment:
    path: Path
    media_type: MediaKind
    duration: float
    source_duration: float
    trim_start: float
    trim_end: Optional[float]
    motion: Motion = "none"
    motion_strength: float = 1.0
    look: Look = "none"
    overlay: Overlay = "none"
    fx_strength: float = 1.0
    seed: int = 0
    hold_extra: float = 0.0
    needs_internal_loop: bool = False


@dataclass
class ResolvedTimeline:
    segments: list[ResolvedSegment]
    primary_info: VideoInfo
    loop_cycle: bool
    use_direct_video_fast_path: bool
    effective_cycle_duration: float


def prepare_image_canvas(
    src_path: Path,
    dest_path: Path,
    target_w: int,
    target_h: int,
    look: Look = "none",
    look_strength: float = 1.0,
    sharpen: bool = False,
) -> tuple[Path, list[tuple[float, float]]]:
    """Load any image with EXIF auto-rotation, center cover-crop, recolor, and save clean RGB PNG.

    Also returns the spots in the picture the camera may move to.
    """

    with Image.open(src_path) as raw:
        im = ImageOps.exif_transpose(raw)
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            bg = Image.new("RGBA", rgba.size, (14, 14, 16, 255))
            im = Image.alpha_composite(bg, rgba).convert("RGB")
        else:
            im = im.convert("RGB")

        fitted = ImageOps.fit(
            im,
            (target_w, target_h),
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.5),
        )
        focus = find_focus(fitted)
        if sharpen:  # makes up for the slight softness of a camera moving between pixels
            fitted = fitted.filter(ImageFilter.UnsharpMask(radius=1.4, percent=45, threshold=2))
        apply_look(fitted, look, look_strength).save(dest_path, format="PNG", compress_level=1)

    return dest_path, focus


def sync_items_to_narration(
    items: list[MediaTimelineItem],
    paragraph_starts: dict[int, float],
    audio_duration: float,
    overlap: float,
) -> list[MediaTimelineItem]:
    """
    Give each scene exactly the time its paragraphs take to read. Starts land on whole
    frames so rounding never accumulates, and `overlap` is added back for crossfades.
    """
    if not paragraph_starts or any(it.paragraph_start is None for it in items):
        return items
    last_para = max(paragraph_starts)
    ordered = sorted(items, key=lambda it: it.paragraph_start or 0)
    starts: list[float] = []
    for it in ordered:
        para = min(it.paragraph_start or 0, last_para)
        while para not in paragraph_starts and para < last_para:
            para += 1
        starts.append(paragraph_starts.get(para, 0.0))
    starts[0] = 0.0  # the first picture also covers the title card
    for i in range(1, len(starts)):
        starts[i] = max(starts[i], starts[i - 1] + MIN_SCENE_SECONDS)
    starts = [round(s * TIMELINE_FPS) / TIMELINE_FPS for s in starts]

    synced: list[MediaTimelineItem] = []
    for i, it in enumerate(ordered):
        if i + 1 < len(ordered):
            length = starts[i + 1] - starts[i] + overlap
        else:
            length = max(MIN_SCENE_SECONDS, audio_duration - starts[i]) + 0.5
        synced.append(it.model_copy(update={"duration": round(length, 4)}))
    return synced


def resolve_timeline(
    req: RenderRequest,
    audio_duration: float,
    paragraph_starts: Optional[dict[int, float]] = None,
) -> ResolvedTimeline:
    """Resolve user media items + fit mode into concrete render segments."""
    raw_items: list[MediaTimelineItem] = list(req.media_items)
    if req.sync_scenes and paragraph_starts and len(raw_items) > 1:
        raw_items = sync_items_to_narration(
            raw_items, paragraph_starts, audio_duration, overlap_seconds(req.media_transition, req.transition_duration)
        )
    if not raw_items:
        if not req.video_path:
            raise ValueError("Attach at least one background video or image.")
        info0 = probe_video_info(req.video_path)
        raw_items = [
            MediaTimelineItem(
                id="legacy-0",
                path=info0.path,
                media_type=info0.media_type,
                duration=info0.duration if info0.media_type == "video" and info0.duration > 0.2 else 6.0,
                trim_start=0.0,
                trim_end=None,
            )
        ]

    probed: list[tuple[MediaTimelineItem, VideoInfo]] = []
    for item in raw_items:
        p = Path(item.path)
        if not p.exists():
            raise FileNotFoundError(f"Background media not found: {item.path}")
        info = probe_video_info(str(p))
        probed.append((item, info))

    primary_info = probed[0][1]

    # Ultra-fast direct path: 1 un-trimmed video in loop mode with no crossfade
    if len(probed) == 1:
        item0, info0 = probed[0]
        if (
            info0.media_type == "video"
            and req.media_fit_mode == "loop"
            and item0.trim_start <= 0.05
            and item0.trim_end is None
            and item0.motion in (None, "none")
            and item0.look == item0.overlay == "none"
            and (info0.duration <= 0 or abs(item0.duration - info0.duration) <= 0.25)
        ):
            return ResolvedTimeline(
                segments=[
                    ResolvedSegment(
                        path=Path(info0.path),
                        media_type="video",
                        duration=max(0.5, info0.duration or audio_duration),
                        source_duration=info0.duration,
                        trim_start=0.0,
                        trim_end=None,
                    )
                ],
                primary_info=primary_info,
                loop_cycle=True,
                use_direct_video_fast_path=True,
                effective_cycle_duration=max(0.5, info0.duration or audio_duration),
            )

    segments: list[ResolvedSegment] = []
    for seed, (item, info) in enumerate(probed):
        effects = {
            "motion": item.motion or ("director" if info.media_type == "image" else "none"),
            "motion_strength": item.motion_strength,
            "look": item.look,
            "overlay": item.overlay,
            "fx_strength": item.fx_strength,
            "seed": seed,
        }
        if info.media_type == "image":
            dur = max(0.5, float(item.duration))
            segments.append(
                ResolvedSegment(
                    path=Path(info.path),
                    media_type="image",
                    duration=dur,
                    source_duration=dur,
                    trim_start=0.0,
                    trim_end=None,
                    **effects,
                )
            )
        else:
            src_dur = max(0.5, info.duration)
            trim_start = max(0.0, min(float(item.trim_start), max(0.0, src_dur - 0.3)))
            trim_end = item.trim_end
            if trim_end is not None and trim_end <= trim_start + 0.25:
                trim_end = None
            if trim_end is not None:
                trim_end = min(float(trim_end), src_dur)
                avail = max(0.3, trim_end - trim_start)
            else:
                avail = max(0.3, src_dur - trim_start)

            dur = max(0.5, float(item.duration))
            needs_internal_loop = dur > avail + 0.08
            segments.append(
                ResolvedSegment(
                    path=Path(info.path),
                    media_type="video",
                    duration=dur,
                    source_duration=src_dur,
                    trim_start=trim_start,
                    trim_end=trim_end,
                    **effects,
                    needs_internal_loop=needs_internal_loop,
                )
            )

    def crossfade_overlap(prev_dur: float, cur_dur: float) -> float:
        return min(overlap_seconds(req.media_transition, req.transition_duration), prev_dur * 0.35, cur_dur * 0.35)

    def estimate_cycle_len(segs: list[ResolvedSegment]) -> float:
        if not segs:
            return 0.0
        total = segs[0].duration
        for idx in range(1, len(segs)):
            total += segs[idx].duration - crossfade_overlap(segs[idx - 1].duration, segs[idx].duration)
        return max(0.5, total)

    cycle_len = estimate_cycle_len(segments)
    target_audio = max(0.5, audio_duration)
    loop_cycle = False

    if cycle_len >= target_audio:
        # Prune trailing segments that begin strictly after the audio has already ended
        pruned: list[ResolvedSegment] = []
        acc = 0.0
        for idx, seg in enumerate(segments):
            if acc >= target_audio + 0.4 and pruned:
                break
            pruned.append(seg)
            overlap = crossfade_overlap(segments[idx - 1].duration, seg.duration) if idx > 0 else 0.0
            acc += seg.duration - overlap
        # Clamp the final segment if it's way longer than needed (saves huge render time on 10-min background clips)
        if pruned:
            cycle_before_last = estimate_cycle_len(pruned[:-1]) if len(pruned) > 1 else 0.0
            last = pruned[-1]
            needed_last = max(0.5, (target_audio - cycle_before_last) + 0.6)
            if last.duration > needed_last + 0.5:
                last.duration = needed_last
                avail = max(0.3, (last.trim_end or last.source_duration) - last.trim_start)
                last.needs_internal_loop = last.media_type == "video" and last.duration > avail + 0.08
        segments = pruned
        cycle_len = estimate_cycle_len(segments)
        if segments and cycle_len < target_audio + 0.2:
            pad = (target_audio + 0.25) - cycle_len
            if segments[-1].media_type == "image":
                segments[-1].duration = round(segments[-1].duration + pad, 3)
            else:
                segments[-1].hold_extra = round(segments[-1].hold_extra + pad, 3)
            cycle_len = estimate_cycle_len(segments) + segments[-1].hold_extra
        loop_cycle = False
    else:
        # Visual sequence is shorter than audio
        if req.media_fit_mode == "stretch":
            image_segs = [s for s in segments if s.media_type == "image"]
            if image_segs:
                deficit = (target_audio - cycle_len) + 0.25
                img_sum = sum(s.duration for s in image_segs)
                scale = (img_sum + deficit) / max(img_sum, 0.1)
                for s in image_segs:
                    s.duration = round(s.duration * scale, 3)
                cycle_len = estimate_cycle_len(segments)
                loop_cycle = False
            else:
                # Only videos present; loop cleanly instead of distorting playback speed
                loop_cycle = True
        elif req.media_fit_mode == "hold_last":
            deficit = (target_audio - cycle_len) + 0.35
            last = segments[-1]
            if last.media_type == "image":
                last.duration = round(last.duration + deficit, 3)
            else:
                last.hold_extra = round(deficit, 3)
            cycle_len = estimate_cycle_len(segments) + last.hold_extra
            loop_cycle = False
        else:
            # Default: loop the compiled cycle cleanly
            loop_cycle = True

    return ResolvedTimeline(
        segments=segments,
        primary_info=primary_info,
        loop_cycle=loop_cycle,
        use_direct_video_fast_path=False,
        effective_cycle_duration=cycle_len,
    )


@dataclass
class Finish:
    """Captions and title card to draw while the pictures render, which saves encoding everything twice."""

    captions: Path
    fonts: Path
    title_card: Optional[Path] = None
    title_seconds: float = 0.0


def _finish_graph(finish: Finish, start: int, args: list[str]) -> str:
    """From [pic] to [out], for a piece that begins at frame `start` of the video."""
    clock = f"setpts=(N+{start})/{TIMELINE_FPS}/TB"
    graph = (
        f"[pic]settb=1/90000,{clock},ass='{escape_ffmpeg_filter_path(finish.captions)}'"
        f":fontsdir='{escape_ffmpeg_filter_path(finish.fonts)}'"
    )
    if finish.title_card and start < finish.title_seconds * TIMELINE_FPS:
        args.extend(["-framerate", str(TIMELINE_FPS), "-i", str(finish.title_card)])
        fade = min(0.18, finish.title_seconds * 0.25)
        graph += (
            f"[base];[{args.count('-i') - 1}:v]format=rgba,loop=loop=-1:size=1:start=0,settb=1/90000,{clock},"
            f"fade=t=in:st=0:d={fade:.3f}:alpha=1,fade=t=out:st={finish.title_seconds - fade:.3f}:d={fade:.3f}:alpha=1[card];"
            f"[base][card]overlay=0:0:shortest=1:enable='lt(t,{finish.title_seconds:.3f})'"
        )
    return f"{graph},format=yuv420p,settb=1/{TIMELINE_FPS},setpts=N[out]"


@dataclass
class _Shot:
    """A segment made ready for FFmpeg."""

    seg: ResolvedSegment
    frames: int
    source: Path
    camera: Optional[CameraPlan] = None
    lut: Optional[Path] = None
    vignette: Optional[Path] = None
    overlay: Optional[Path] = None


def _prepare_shot(seg: ResolvedSegment, idx: int, w: int, h: int, work_dir: Path) -> _Shot:
    frames = max(12, round((seg.duration + seg.hold_extra) * TIMELINE_FPS))
    shot = _Shot(seg, frames, seg.path)
    focus: list[tuple[float, float]] = []
    if seg.media_type == "image":
        shot.source, focus = prepare_image_canvas(
            seg.path, work_dir / f"slide_{idx:03d}.png", w, h, seg.look, seg.fx_strength, sharpen=seg.motion != "none"
        )
    elif seg.look != "none":
        shot.lut = write_lut(seg.look, seg.fx_strength, work_dir / f"look_{idx:03d}.cube")
    if seg.motion != "none":
        shot.camera = camera_plan(seg.motion, frames / TIMELINE_FPS, focus, seg.motion_strength, seg.seed)
    if VIGNETTE.get(seg.look):
        shot.vignette = write_vignette(seg.look, seg.fx_strength, w, h, work_dir / f"vignette_{idx:03d}.png")
    if seg.overlay != "none":
        shot.overlay = overlay_file(seg.overlay, shape_of(w, h))
    return shot


def _shot_graph(shot: _Shot, first: int, count: int, w: int, h: int, args: list[str], tag: str) -> str:
    """Filters for frames [first, first + count) of a shot. Its inputs are added to `args`; it ends in [tag]."""
    seg = shot.seg

    def add_input(*parts: str) -> int:
        args.extend(parts)
        return args.count("-i") - 1

    if seg.media_type == "image":
        n = add_input("-framerate", str(TIMELINE_FPS), "-i", str(shot.source))
        chain = f"[{n}:v]format=yuv420p,setsar=1,loop=loop=-1:size=1:start=0,trim=end_frame={count}"
    else:
        dur = max(0.4, seg.duration)
        loop = ""
        if seg.needs_internal_loop and seg.trim_start <= 0.05 and seg.trim_end is None:
            n = add_input("-stream_loop", "-1", "-t", f"{dur:.3f}", "-i", str(seg.path))
        elif seg.needs_internal_loop:
            # Loop a trimmed subsection inside the filtergraph
            avail = max(0.3, (seg.trim_end or seg.source_duration) - seg.trim_start)
            n = add_input("-ss", f"{seg.trim_start:.3f}", "-t", f"{avail:.3f}", "-i", str(seg.path))
            loop = f",loop=loop=-1:size={max(2, math.ceil(avail * TIMELINE_FPS))}:start=0"
        else:
            n = add_input("-ss", f"{seg.trim_start:.3f}", "-t", f"{dur:.3f}", "-i", str(seg.path))
        look = f",lut3d=file='{escape_ffmpeg_filter_path(shot.lut)}'" if shot.lut else ""
        chain = (
            f"[{n}:v]scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},fps={TIMELINE_FPS}"
            # The last frame is held, so a clip a few frames short never shifts what follows
            f"{loop},tpad=stop=-1:stop_mode=clone,trim=start_frame={first}:end_frame={first + count}{look},format=yuv420p,setsar=1"
        )
    chain += f",setpts=N/{TIMELINE_FPS}/TB"
    if shot.camera:
        chain += "," + camera_filter(shot.camera, first, count, w, h)

    layers: list[tuple[str, str]] = []  # filters making the layer, how it blends
    if shot.vignette:
        n = add_input("-framerate", str(TIMELINE_FPS), "-i", str(shot.vignette))
        # Only brightness is multiplied. The gray levels are used as they are, not as video levels.
        layers.append((
            f"[{n}:v]format=gray,format=yuv420p:color_ranges=pc,loop=loop=-1:size=1:start=0,setpts=N/{TIMELINE_FPS}/TB",
            "c0_mode=multiply:c1_mode=normal:c2_mode=normal",
        ))
    if shot.overlay:
        n = add_input("-stream_loop", "-1", "-i", str(shot.overlay))
        start = (first + seg.seed * 97) % overlay_frames(seg.overlay)
        k = f"{seg.fx_strength:.3f}"
        layers.append((
            # Black becomes 0, so unlit parts leave the picture untouched
            f"[{n}:v]trim=start_frame={start},setpts=N/{TIMELINE_FPS}/TB,"
            f"lutyuv=y='clip((val-16)*{k},0,239)':u='clip((val-128)*{k}+128,0,255)':v='clip((val-128)*{k}+128,0,255)',"
            f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=bilinear,crop={w}:{h},setsar=1",
            "c0_mode=screen:c1_mode=grainmerge:c2_mode=grainmerge",
        ))
    for i, (layer, mode) in enumerate(layers):
        chain += f"[{tag}b{i}];{layer}[{tag}l{i}];[{tag}b{i}][{tag}l{i}]blend={mode}:shortest=1"
    return f"{chain},format=yuv420p,setsar=1,settb=1/{TIMELINE_FPS},setpts=N[{tag}]"


async def build_timeline_video(
    ffmpeg: str,
    timeline: ResolvedTimeline,
    target_w: int,
    target_h: int,
    transition: MediaTransition,
    transition_duration: float,
    work_dir: Path,
    use_qsv: bool,
    cancel_event: asyncio.Event,
    on_progress: Optional[Callable[[float], None]] = None,
    set_active_proc: Optional[Callable[[Optional[asyncio.subprocess.Process]], None]] = None,
    finish: Optional[Finish] = None,
) -> tuple[bool, Path, str]:
    """
    Compose all pictures & clips into one 30fps MP4. The track is cut into pieces (parts of a
    shot, and the transitions between shots) that render side by side and join without re-encoding.
    """
    out_mp4 = work_dir / "timeline_track.mp4"
    shots: list[_Shot] = []
    for idx, seg in enumerate(timeline.segments):
        if cancel_event.is_set():
            raise asyncio.CancelledError("Render cancelled by user.")
        shots.append(await asyncio.to_thread(_prepare_shot, seg, idx, target_w, target_h, work_dir))

    shared = overlap_seconds(transition, transition_duration)
    overlaps = [0]
    for a, b in zip(shots, shots[1:]):
        n = round(min(shared, a.frames / TIMELINE_FPS * 0.35, b.frames / TIMELINE_FPS * 0.35) * TIMELINE_FPS)
        overlaps.append(n if n >= 3 else 0)
    overlaps.append(0)

    last_label = "pic" if finish else "out"
    pieces: list[tuple[int, list[str], str]] = []  # frames, inputs, filters ending in [out]

    def add_piece(frames: int, args: list[str], graph: str) -> None:
        if finish:
            graph += ";" + _finish_graph(finish, sum(p[0] for p in pieces), args)
        pieces.append((frames, args, graph))

    for i, shot in enumerate(shots):
        if overlaps[i]:
            n, args = overlaps[i], []
            before = shots[i - 1]
            old = _shot_graph(before, before.frames - n, n, target_w, target_h, args, "old")
            new = _shot_graph(shot, 0, n, target_w, target_h, args, "new")
            kind = MIX_ORDER[(i - 1) % len(MIX_ORDER)] if transition == "mix" else transition
            join = f"[old][new]xfade=transition={_XFADE[kind]}:duration={n / TIMELINE_FPS:.5f}:offset=0[{last_label}]"
            add_piece(n, args, f"{old};{new};{join}")
        at, end = overlaps[i], shot.frames - overlaps[i + 1]
        # Clips stay whole: a later start would mean decoding everything before it again
        size = PIECE_FRAMES if shot.seg.media_type == "image" else end
        while at < end:
            n = end - at if end - at < size * 1.5 else size
            args = []
            add_piece(n, args, _shot_graph(shot, at, n, target_w, target_h, args, last_label))
            at += n

    total = sum(p[0] for p in pieces)
    workers = max(1, min(4, (os.cpu_count() or 2) // 4))  # each one already uses several cores

    async def run_pass(hw: bool) -> tuple[bool, str]:
        codec_args = build_h264_codec_args(hw, quality=23 if finish else 17, cpu_preset="veryfast", qsv_preset="fast")
        progress = [0.0] * len(pieces)
        errors: list[str] = []
        gate = asyncio.Semaphore(workers)

        def report(k: int, ratio: float) -> None:
            progress[k] = ratio * pieces[k][0]
            if on_progress:
                on_progress(sum(progress) / total)

        async def render(k: int) -> None:
            frames, args, graph = pieces[k]
            async with gate:
                if errors:
                    return
                if cancel_event.is_set():
                    raise asyncio.CancelledError("Render cancelled by user.")
                script = work_dir / f"piece_{k:04d}.txt"
                script.write_text(graph, encoding="utf-8")  # camera paths outgrow the Windows command line
                ok, err = await run_ffmpeg_with_progress(
                    cmd=[
                        ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-filter_complex_threads", "4",
                        *args, "-/filter_complex", str(script), "-map", "[out]", "-an",
                        # No B-frames, so the pieces join frame for frame
                        *codec_args, "-bf", "0", "-frames:v", str(frames), "-r", str(TIMELINE_FPS),
                        "-progress", "pipe:1", "-nostats", str(work_dir / f"piece_{k:04d}.mp4"),
                    ],
                    expected_duration=frames / TIMELINE_FPS,
                    cancel_event=cancel_event,
                    on_progress=lambda ratio: report(k, ratio),
                    set_active_proc=set_active_proc,
                )
                if not ok:
                    errors.append(err or "unknown error")
                report(k, 1.0)

        # Wait for every piece even after a failure: the folder they write to is about to be removed
        for result in await asyncio.gather(*(render(k) for k in range(len(pieces))), return_exceptions=True):
            if isinstance(result, BaseException):
                raise result
        if errors:
            return False, errors[0]
        listing = work_dir / "pieces.txt"
        listing.write_text("".join(f"file 'piece_{k:04d}.mp4'\n" for k in range(len(pieces))), encoding="ascii")
        return await run_ffmpeg_with_progress(
            cmd=[
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
                "-c", "copy", "-progress", "pipe:1", "-nostats", str(out_mp4),
            ],
            expected_duration=total / TIMELINE_FPS,
            cancel_event=cancel_event,
            set_active_proc=set_active_proc,
        )

    ok, err = await run_pass(use_qsv)
    if not ok and use_qsv:
        ok, err = await run_pass(False)

    return ok, out_mp4, err
