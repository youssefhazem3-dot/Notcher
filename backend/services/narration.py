"""Full-chapter narration previews: hear the whole reading, in sync, before rendering any video."""
from __future__ import annotations

import asyncio
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from backend.models import NarrationLineTiming, NarrationRequest, NarrationStatus, NarrationWord
from backend.services.tts import tts_provider

NARRATION_DIR = Path(tempfile.gettempdir()) / "notcher_narrations"
KEEP_SECONDS = 24 * 3600


@dataclass
class _Job:
    status: NarrationStatus
    cancel: asyncio.Event = field(default_factory=asyncio.Event)
    task: Optional[asyncio.Task] = None


class NarrationManager:
    """Runs one preview at a time; starting another replaces the one in progress."""

    def __init__(self) -> None:
        self.jobs: dict[str, _Job] = {}

    def get(self, job_id: str) -> Optional[NarrationStatus]:
        job = self.jobs.get(job_id)
        return job.status if job else None

    def cancel(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        if not job:
            return False
        job.cancel.set()
        return True

    def start(self, req: NarrationRequest) -> NarrationStatus:
        for job in self.jobs.values():
            job.cancel.set()
        self.jobs = {k: j for k, j in self.jobs.items() if j.status.state == "working"}
        self._prune()
        status = NarrationStatus(job_id=uuid.uuid4().hex[:12], stage_label="Starting narration...")
        job = _Job(status=status)
        self.jobs[status.job_id] = job
        job.task = asyncio.create_task(self._run(job, req))
        return status

    @staticmethod
    def _prune() -> None:
        if not NARRATION_DIR.exists():
            return
        cutoff = time.time() - KEEP_SECONDS
        for old in NARRATION_DIR.glob("*.m*"):
            try:
                if old.stat().st_mtime < cutoff:
                    old.unlink()
            except OSError:
                pass  # still open in the player

    async def _run(self, job: _Job, req: NarrationRequest) -> None:
        def update(**changes) -> None:
            job.status = job.status.model_copy(update=changes)

        work_dir = Path(tempfile.mkdtemp(prefix="notcher_narr_"))
        try:
            synth = await tts_provider.synthesize_chapter(
                text=req.text,
                settings=req.voice,
                work_dir=work_dir,
                title=req.title,
                script=req.script,
                cancel_event=job.cancel,
                on_progress=lambda done, total: update(
                    progress=round(95.0 * done / max(1, total), 1), stage_label=f"Reading {done}/{total} lines..."
                ),
                on_status=lambda message: update(stage_label=message),
            )
            if job.cancel.is_set():
                raise asyncio.CancelledError()
            NARRATION_DIR.mkdir(parents=True, exist_ok=True)
            dest = NARRATION_DIR / f"{job.status.job_id}{synth.audio_path.suffix}"
            await asyncio.to_thread(shutil.copyfile, synth.audio_path, dest)
            update(
                state="done",
                progress=100.0,
                stage_label="Narration ready",
                audio_path=str(dest),
                duration=synth.duration,
                title_duration=synth.title_duration,
                words=[
                    NarrationWord(
                        text=w.text, start=round(w.start, 3), end=round(w.end, 3), paragraph=w.paragraph_id,
                        silent=w.silent_label, speaker=w.speaker, emotion=w.emotion,
                    )
                    for w in synth.words
                ],
                lines=[
                    NarrationLineTiming(line_id=s.line_id, paragraph=s.paragraph_id, start=s.start, end=s.end)
                    for s in synth.segments
                ],
            )
        except asyncio.CancelledError:
            update(state="cancelled", stage_label="Narration cancelled")
        except Exception as exc:
            update(state="error", stage_label="Narration failed", error=str(exc) or type(exc).__name__)
        finally:
            await asyncio.to_thread(shutil.rmtree, work_dir, True)


narration_manager = NarrationManager()
