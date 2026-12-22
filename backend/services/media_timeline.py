from __future__ import annotations

import asyncio
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from PIL import Image, ImageOps

from backend.models import MediaKind, MediaTimelineItem, MediaTransition, RenderRequest, VideoInfo
from backend.services.ffmpeg_locator import build_h264_codec_args, run_ffmpeg_with_progress
from backend.services.video_probe import probe_video_info

TIMELINE_FPS = 30
MIN_SCENE_SECONDS = 1.2


@dataclass
class ResolvedSegment:
    path: Path
    media_type: MediaKind
    duration: float
    source_duration: float
    trim_start: float
    trim_end: Optional[float]
    ken_burns: bool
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
    oversample: float = 1.0,
) -> Path:
    """Load any image with EXIF auto-rotation, center cover-crop, and save clean RGB PNG."""
    out_w = max(2, int(round((target_w * oversample) / 2.0)) * 2)
    out_h = max(2, int(round((target_h * oversample) / 2.0)) * 2)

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
            (out_w, out_h),
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.5),
        )
        fitted.save(dest_path, format="PNG", compress_level=1)

    return dest_path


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
        crossfading = req.media_transition == "crossfade" and req.transition_duration > 0.05
        raw_items = sync_items_to_narration(
            raw_items, paragraph_starts, audio_duration, req.transition_duration if crossfading else 0.0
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
                ken_burns=info0.media_type == "image",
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
                        ken_burns=False,
                    )
                ],
                primary_info=primary_info,
                loop_cycle=True,
                use_direct_video_fast_path=True,
                effective_cycle_duration=max(0.5, info0.duration or audio_duration),
            )

    segments: list[ResolvedSegment] = []
    for item, info in probed:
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
                    ken_burns=bool(item.ken_burns),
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
                    ken_burns=False,
                    needs_internal_loop=needs_internal_loop,
                )
            )

    def crossfade_overlap(prev_dur: float, cur_dur: float) -> float:
        if req.media_transition == "crossfade" and req.transition_duration > 0.05:
            return min(req.transition_duration, prev_dur * 0.35, cur_dur * 0.35)
        return 0.0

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
) -> tuple[bool, Path, str]:
    """Compose all images & video clips into a single normalized 30fps MP4 track."""
    out_mp4 = work_dir / "timeline_track.mp4"
    input_args: list[str] = []
    filter_parts: list[str] = []
    stream_labels: list[str] = []
    seg_durations: list[float] = []

    for idx, seg in enumerate(timeline.segments):
        if cancel_event.is_set():
            raise asyncio.CancelledError("Render cancelled by user.")

        if seg.media_type == "image":
            oversample = 1.15 if seg.ken_burns else 1.0
            prep_png = work_dir / f"slide_{idx:03d}.png"
            await asyncio.to_thread(
                prepare_image_canvas,
                seg.path,
                prep_png,
                target_w,
                target_h,
                oversample,
            )
            dur = max(0.4, seg.duration)
            frames = max(2, int(round(dur * TIMELINE_FPS)))

            if seg.ken_burns:
                # Subtle, steady zoom-in from 1.0x -> 1.07x centered over exact frame count
                input_args.extend(["-i", str(prep_png)])
                denom = max(1, frames - 1)
                vf = (
                    f"[{idx}:v]zoompan="
                    f"z='1+0.07*on/{denom}':"
                    f"x='iw/2-(iw/zoom/2)':"
                    f"y='ih/2-(ih/zoom/2)':"
                    f"d={frames}:s={target_w}x{target_h}:fps={TIMELINE_FPS},"
                    f"format=yuv420p,setsar=1,settb=1/30000,setpts=PTS-STARTPTS[v{idx}]"
                )
            else:
                input_args.extend([
                    "-loop", "1",
                    "-framerate", str(TIMELINE_FPS),
                    "-t", f"{dur:.3f}",
                    "-i", str(prep_png),
                ])
                vf = (
                    f"[{idx}:v]fps={TIMELINE_FPS},"
                    f"format=yuv420p,setsar=1,settb=1/30000,setpts=PTS-STARTPTS[v{idx}]"
                )
            filter_parts.append(vf)
            stream_labels.append(f"[v{idx}]")
            seg_durations.append(dur)
        else:
            dur = max(0.4, seg.duration)
            if seg.needs_internal_loop and seg.trim_start <= 0.05 and seg.trim_end is None:
                input_args.extend([
                    "-stream_loop", "-1",
                    "-t", f"{dur:.3f}",
                    "-i", str(seg.path),
                ])
                extra_trim = ""
            elif seg.needs_internal_loop:
                # Loop a trimmed subsection inside filtergraph
                avail = max(0.3, (seg.trim_end or seg.source_duration) - seg.trim_start)
                loop_frames = max(2, int(math.ceil(avail * TIMELINE_FPS)))
                input_args.extend([
                    "-ss", f"{seg.trim_start:.3f}",
                    "-t", f"{avail:.3f}",
                    "-i", str(seg.path),
                ])
                extra_trim = f",loop=loop=-1:size={loop_frames}:start=0,trim=duration={dur:.3f}"
            else:
                input_args.extend([
                    "-ss", f"{seg.trim_start:.3f}",
                    "-t", f"{dur:.3f}",
                    "-i", str(seg.path),
                ])
                extra_trim = ""

            tpad_part = ""
            eff_dur = dur
            if seg.hold_extra > 0.05:
                tpad_part = f",tpad=stop_mode=clone:stop_duration={seg.hold_extra:.3f}"
                eff_dur += seg.hold_extra

            vf = (
                f"[{idx}:v]scale={target_w}:{target_h}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={target_w}:{target_h},fps={TIMELINE_FPS}"
                f"{extra_trim}{tpad_part},"
                f"format=yuv420p,setsar=1,settb=1/30000,setpts=PTS-STARTPTS[v{idx}]"
            )
            filter_parts.append(vf)
            stream_labels.append(f"[v{idx}]")
            seg_durations.append(eff_dur)

    if len(stream_labels) == 1:
        out_label = stream_labels[0]
    elif transition == "crossfade" and transition_duration > 0.05:
        cur_label = stream_labels[0]
        running_dur = seg_durations[0]
        for idx in range(1, len(stream_labels)):
            next_label = stream_labels[idx]
            next_dur = seg_durations[idx]
            td = min(transition_duration, seg_durations[idx - 1] * 0.35, next_dur * 0.35)
            out_lbl = f"[xf{idx}]"
            if td >= 0.08:
                offset = max(0.0, running_dur - td)
                filter_parts.append(
                    f"{cur_label}{next_label}xfade=transition=fade:duration={td:.3f}:offset={offset:.3f}{out_lbl}"
                )
                running_dur = running_dur + next_dur - td
            else:
                filter_parts.append(f"{cur_label}{next_label}concat=n=2:v=1:a=0{out_lbl}")
                running_dur += next_dur
            cur_label = out_lbl
        out_label = cur_label
    else:
        concat_inputs = "".join(stream_labels)
        filter_parts.append(f"{concat_inputs}concat=n={len(stream_labels)}:v=1:a=0[vcat]")
        out_label = "[vcat]"

    filter_complex = ";".join(filter_parts)

    async def run_pass(hw: bool) -> tuple[bool, str]:
        codec_args = build_h264_codec_args(hw, quality=16, cpu_preset="veryfast", qsv_preset="fast")
        cmd = [
            ffmpeg,
            "-y",
            "-hide_banner",
            "-loglevel", "error",
            *input_args,
            "-filter_complex", filter_complex,
            "-map", out_label,
            "-an",
            *codec_args,
            "-r", str(TIMELINE_FPS),
            "-progress", "pipe:1",
            "-nostats",
            str(out_mp4),
        ]
        return await run_ffmpeg_with_progress(
            cmd=cmd,
            expected_duration=max(0.5, timeline.effective_cycle_duration),
            cancel_event=cancel_event,
            on_progress=on_progress,
            set_active_proc=set_active_proc,
        )

    ok, err = await run_pass(use_qsv)
    if not ok and use_qsv:
        ok, err = await run_pass(False)

    return ok, out_mp4, err
