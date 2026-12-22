from __future__ import annotations

import asyncio
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from backend.models import RenderRequest, RenderStatus
from backend.services.renderer import render_manager

router = APIRouter(prefix="/render", tags=["render"])


@router.post("/start", response_model=RenderStatus)
async def start_render(req: RenderRequest) -> RenderStatus:
    return render_manager.start_job(req)


@router.get("", response_model=list[RenderStatus])
async def list_renders() -> list[RenderStatus]:
    return render_manager.list_statuses()


@router.post("/clear-finished")
async def clear_finished() -> dict[str, bool]:
    render_manager.clear_finished()
    return {"ok": True}


@router.get("/{job_id}", response_model=RenderStatus)
async def get_render_status(job_id: str) -> RenderStatus:
    status = render_manager.get_status(job_id)
    if not status:
        raise HTTPException(status_code=404, detail="Render job not found")
    return status


@router.post("/{job_id}/cancel")
async def cancel_render(job_id: str) -> dict[str, bool]:
    ok = await render_manager.cancel_job(job_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Render job not found")
    return {"cancelled": True}


@router.get("/{job_id}/events")
async def render_events(job_id: str):
    queue = render_manager.subscribe(job_id)
    if queue is None:
        raise HTTPException(status_code=404, detail="Render job not found")

    async def event_stream():
        try:
            while True:
                try:
                    status = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield f"data: {status.model_dump_json()}\n\n"
                    if status.state in ("done", "cancelled", "error"):
                        break
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            render_manager.unsubscribe(job_id, queue)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
