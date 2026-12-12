from __future__ import annotations

import asyncio
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from backend.models import RenderRequest, RenderStatus
from backend.services.captions import write_ass_file
from backend.services.ffmpeg_locator import FONTS_DIR, detect_best_encoder, find_ffmpeg
from backend.services.media_timeline import build_timeline_video, resolve_timeline
from backend.services.title_card import render_reddit_title_card
from backend.services.tts import tts_provider
from backend.services.video_probe import compute_target_dimensions, probe_video_info


def escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape Windows path for FFmpeg libass filter arguments (e.g. C\\:/dir/file.ass)."""
    posix = path.resolve().as_posix()
    posix = posix.replace("\\", "/")
    posix = posix.replace(":", r"\:")
    posix = posix.replace("'", r"\'")
    return posix


@dataclass
class RenderJob:
    job_id: str
    status: RenderStatus
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    subscribers: list[asyncio.Queue[RenderStatus]] = field(default_factory=list)
    active_proc: Optional[asyncio.subprocess.Process] = None
    task: Optional[asyncio.Task] = None


class RenderManager:
    def __init__(self) -> None:
        self.jobs: dict[str, RenderJob] = {}

    def get_status(self, job_id: str) -> Optional[RenderStatus]:
        job = self.jobs.get(job_id)
        return job.status if job else None

    def subscribe(self, job_id: str) -> Optional[asyncio.Queue[RenderStatus]]:
        job = self.jobs.get(job_id)
        if not job:
            return None
        q: asyncio.Queue[RenderStatus] = asyncio.Queue()
        q.put_nowait(job.status)
        job.subscribers.append(q)
        return q

    def unsubscribe(self, job_id: str, queue: asyncio.Queue[RenderStatus]) -> None:
        job = self.jobs.get(job_id)
        if job and queue in job.subscribers:
            job.subscribers.remove(queue)

    def _emit(self, job: RenderJob, **updates) -> None:
        job.status = job.status.model_copy(update=updates)
        for q in list(job.subscribers):
            q.put_nowait(job.status)

    def start_job(self, req: RenderRequest) -> RenderStatus:
        job_id = uuid.uuid4().hex[:12]
        status = RenderStatus(
            job_id=job_id,
            state="queued",
            stage_label="Preparing render...",
            progress=0.0,
            output_path=req.output_path,
        )
        job = RenderJob(job_id=job_id, status=status)
        self.jobs[job_id] = job
        job.task = asyncio.create_task(self._run_job(job, req))
        return status

    async def cancel_job(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        if not job:
            return False
        job.cancel_event.set()
        if job.active_proc and job.active_proc.returncode is None:
            try:
                job.active_proc.kill()
            except Exception:
                pass
        if job.status.state not in ("done", "error", "cancelled"):
            self._emit(job, state="cancelled", stage_label="Render cancelled")
        return True

    async def _run_ffmpeg_encode(
        self,
        job: RenderJob,
        ffmpeg: str,
        bg_video: Path,
        narration_audio: Path,
        ass_file: Path,
        temp_mp4: Path,
        total_duration: float,
        target_w: int,
        target_h: int,
        use_qsv: bool,
        title_card_path: Optional[Path] = None,
        title_duration: float = 0.0,
        loop_bg: bool = True,
        already_scaled: bool = False,
        progress_start: float = 35.0,
        progress_span: float = 63.0,
    ) -> tuple[bool, str]:
        ass_escaped = escape_ffmpeg_filter_path(ass_file)
        fonts_escaped = escape_ffmpeg_filter_path(FONTS_DIR)
        if already_scaled:
            base_vf = f"ass='{ass_escaped}':fontsdir='{fonts_escaped}'"
        else:
            base_vf = (
                f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={target_w}:{target_h},"
                f"ass='{ass_escaped}':fontsdir='{fonts_escaped}'"
            )

        bg_input_args = (["-stream_loop", "-1"] if loop_bg else []) + ["-i", str(bg_video)]

        if use_qsv:
            video_codec_args = [
                "-c:v",
                "h264_qsv",
                "-global_quality",
                "18",
                "-preset",
                "medium",
                "-pix_fmt",
                "nv12",
            ]
        else:
            video_codec_args = [
                "-c:v",
                "libx264",
                "-preset",
                "fast",
                "-crf",
                "18",
                "-pix_fmt",
                "yuv420p",
            ]

        if title_card_path and title_duration > 0:
            fade_d = min(0.18, title_duration * 0.25)
            fade_out_st = max(0.0, title_duration - fade_d)
            card_loop_dur = title_duration + 0.15
            filter_complex = (
                f"[0:v]{base_vf}[base];"
                f"[2:v]format=rgba,fade=t=in:st=0:d={fade_d:.3f}:alpha=1,"
                f"fade=t=out:st={fade_out_st:.3f}:d={fade_d:.3f}:alpha=1[card];"
                f"[base][card]overlay=0:0:eof_action=pass:enable='between(t,0,{title_duration:.3f})'[vout]"
            )
            cmd = [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                *bg_input_args,
                "-i",
                str(narration_audio),
                "-loop",
                "1",
                "-t",
                f"{card_loop_dur:.3f}",
                "-i",
                str(title_card_path),
                "-filter_complex",
                filter_complex,
                "-map",
                "[vout]",
                "-map",
                "1:a:0",
                "-shortest",
                *video_codec_args,
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                "-progress",
                "pipe:1",
                "-nostats",
                str(temp_mp4),
            ]
        else:
            cmd = [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                *bg_input_args,
                "-i",
                str(narration_audio),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-shortest",
                "-vf",
                base_vf,
                *video_codec_args,
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                "-progress",
                "pipe:1",
                "-nostats",
                str(temp_mp4),
            ]

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            creationflags=creationflags,
        )
        job.active_proc = proc

        assert proc.stdout is not None
        assert proc.stderr is not None

        async def read_progress() -> None:
            while True:
                line_bytes = await proc.stdout.readline()
                if not line_bytes:
                    break
                if job.cancel_event.is_set():
                    try:
                        proc.kill()
                    except Exception:
                        break
                line = line_bytes.decode("utf-8", errors="replace").strip()
                if line.startswith("out_time_us="):
                    raw_val = line.split("=", 1)[1].strip()
                    if raw_val.isdigit() and total_duration > 0:
                        rendered_sec = int(raw_val) / 1_000_000.0
                        ratio = min(1.0, max(0.0, rendered_sec / total_duration))
                        pct = progress_start + ratio * progress_span
                        self._emit(
                            job,
                            state="rendering",
                            stage_label=f"Rendering MP4 ({int(ratio * 100)}%)...",
                            progress=round(pct, 1),
                        )

        stderr_task = asyncio.create_task(proc.stderr.read())
        await read_progress()
        await proc.wait()
        stderr_bytes = await stderr_task
        job.active_proc = None

        if job.cancel_event.is_set():
            raise asyncio.CancelledError("Render cancelled by user.")

        return proc.returncode == 0, stderr_bytes.decode("utf-8", errors="replace").strip()

    async def _run_job(self, job: RenderJob, req: RenderRequest) -> None:
        work_dir = Path(tempfile.mkdtemp(prefix="notcher_job_"))
        output_path = Path(req.output_path)
        try:
            ffmpeg = find_ffmpeg()
            if not ffmpeg:
                raise RuntimeError("FFmpeg could not be found in c:\\Notcher\\bin or PATH.")

            self._emit(job, state="tts", stage_label="Inspecting media & starting narration...", progress=4.0)
            # Validate media exists early before spending time on TTS
            first_media_path = req.media_items[0].path if req.media_items else req.video_path
            if not first_media_path:
                raise ValueError("Attach at least one background video or image.")
            if not Path(first_media_path).exists():
                raise FileNotFoundError(f"Background media not found: {first_media_path}")
            for item in req.media_items:
                if not Path(item.path).exists():
                    raise FileNotFoundError(f"Background media not found: {item.path}")

            def on_tts_progress(done_chunks: int, total_chunks: int) -> None:
                pct = 5.0 + (done_chunks / max(total_chunks, 1)) * 25.0
                self._emit(
                    job,
                    state="tts",
                    stage_label=f"Generating narration ({done_chunks}/{total_chunks})...",
                    progress=round(pct, 1),
                )

            synth = await tts_provider.synthesize_chapter(
                text=req.text,
                settings=req.voice,
                work_dir=work_dir,
                title=req.title,
                on_progress=on_tts_progress,
                cancel_event=job.cancel_event,
            )

            if job.cancel_event.is_set():
                raise asyncio.CancelledError()

            self._emit(
                job,
                state="captions",
                stage_label="Syncing timed captions...",
                progress=32.0,
                duration_seconds=synth.duration,
            )
            timeline = await asyncio.to_thread(resolve_timeline, req, synth.duration)
            video_info = timeline.primary_info
            target_w, target_h = compute_target_dimensions(video_info, req.output_quality, req.aspect_ratio)
            ass_path = work_dir / "captions.ass"
            await asyncio.to_thread(
                write_ass_file,
                synth.words,
                video_info,
                req.captions,
                ass_path,
                None,
                (target_w, target_h),
                req.text,
            )

            title_card_path: Optional[Path] = None
            if req.title.strip() and synth.title_duration > 0:
                title_card_path = work_dir / "title_card.png"
                await asyncio.to_thread(
                    render_reddit_title_card,
                    req.title,
                    target_w,
                    target_h,
                    title_card_path,
                )

            encoder = detect_best_encoder()

            if timeline.use_direct_video_fast_path:
                bg_source = timeline.segments[0].path
                loop_bg = True
                already_scaled = False
                prog_start = 35.0
                prog_span = 63.0
            else:
                self._emit(
                    job,
                    state="rendering",
                    stage_label=f"Composing media timeline ({len(timeline.segments)} item{'s' if len(timeline.segments) != 1 else ''})...",
                    progress=35.0,
                )

                def on_timeline_progress(ratio: float) -> None:
                    self._emit(
                        job,
                        state="rendering",
                        stage_label=f"Composing media timeline ({int(ratio * 100)}%)...",
                        progress=round(35.0 + ratio * 18.0, 1),
                    )

                def set_proc(p: Optional[asyncio.subprocess.Process]) -> None:
                    job.active_proc = p

                ok_tl, tl_mp4, err_tl = await build_timeline_video(
                    ffmpeg=ffmpeg,
                    timeline=timeline,
                    target_w=target_w,
                    target_h=target_h,
                    transition=req.media_transition,
                    transition_duration=req.transition_duration,
                    work_dir=work_dir,
                    use_qsv=encoder.hardware,
                    cancel_event=job.cancel_event,
                    on_progress=on_timeline_progress,
                    set_active_proc=set_proc,
                )
                if not ok_tl:
                    raise RuntimeError(f"Media timeline composition failed: {err_tl or 'unknown error'}")
                bg_source = tl_mp4
                loop_bg = timeline.loop_cycle
                already_scaled = True
                prog_start = 54.0
                prog_span = 44.0

            temp_mp4 = work_dir / "render_part.mp4"
            self._emit(
                job,
                state="rendering",
                stage_label=f"Rendering {target_w}×{target_h} MP4 ({encoder.label})...",
                progress=prog_start,
            )

            ok, err_msg = await self._run_ffmpeg_encode(
                job=job,
                ffmpeg=ffmpeg,
                bg_video=bg_source,
                narration_audio=synth.audio_path,
                ass_file=ass_path,
                temp_mp4=temp_mp4,
                total_duration=synth.duration,
                target_w=target_w,
                target_h=target_h,
                use_qsv=encoder.hardware,
                title_card_path=title_card_path,
                title_duration=synth.title_duration,
                loop_bg=loop_bg,
                already_scaled=already_scaled,
                progress_start=prog_start,
                progress_span=prog_span,
            )

            # Seamless fallback to CPU libx264 if hardware encoder fails on unusual source format
            if not ok and encoder.hardware:
                self._emit(
                    job,
                    state="rendering",
                    stage_label="Retrying render with CPU x264...",
                    progress=prog_start + 1.0,
                )
                ok, err_msg = await self._run_ffmpeg_encode(
                    job=job,
                    ffmpeg=ffmpeg,
                    bg_video=bg_source,
                    narration_audio=synth.audio_path,
                    ass_file=ass_path,
                    temp_mp4=temp_mp4,
                    total_duration=synth.duration,
                    target_w=target_w,
                    target_h=target_h,
                    use_qsv=False,
                    title_card_path=title_card_path,
                    title_duration=synth.title_duration,
                    loop_bg=loop_bg,
                    already_scaled=already_scaled,
                    progress_start=prog_start,
                    progress_span=prog_span,
                )

            if not ok:
                raise RuntimeError(f"FFmpeg render failed: {err_msg or 'unknown error'}")

            output_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(temp_mp4), str(output_path))

            self._emit(
                job,
                state="done",
                stage_label="Video ready!",
                progress=100.0,
                output_path=str(output_path),
                duration_seconds=synth.duration,
            )
        except asyncio.CancelledError:
            self._emit(job, state="cancelled", stage_label="Render cancelled")
        except Exception as exc:
            self._emit(job, state="error", stage_label="Render failed", error=str(exc))
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)


render_manager = RenderManager()
