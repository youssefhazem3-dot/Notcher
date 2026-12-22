from __future__ import annotations

import asyncio

from fastapi import APIRouter, HTTPException, Response
from fastapi.responses import FileResponse

from backend.models import (
    BuildScriptRequest,
    BuildScriptResponse,
    LinePreviewRequest,
    NarrationRequest,
    NarrationStatus,
)
from backend.services.narration import narration_manager
from backend.services.novel_parser import detect_cast
from backend.services.script import DirectionProblem, direct_script, resolve_script
from backend.services.soundscape import BUILTIN_MUSIC, BUILTIN_SFX, resolve_sound
from backend.services.tts import tts_provider

router = APIRouter(prefix="/narration", tags=["narration"])


@router.post("/script", response_model=BuildScriptResponse)
async def build(req: BuildScriptRequest) -> BuildScriptResponse:
    lines = resolve_script(req.text, req.previous)
    brain, problem = "Built-in", {}
    if req.use_ai and lines:
        if not req.ai.enabled or req.ai.text_provider == "builtin":
            raise HTTPException(
                status_code=400,
                detail="Choose a Story Brain under AI Studio > AI Models first (Gemini, Ollama or an OpenAI-compatible model).",
            )
        try:
            lines = await direct_script(lines, req.ai, req.known_characters, req.direct_ids, req.direct_context)
        except DirectionProblem as exc:
            problem = {"problem": exc.kind, "problem_reason": str(exc), "retry_after": exc.retry_after}
        brain = req.ai.text_model
    try:
        voices = await tts_provider.list_voices()
    except Exception:
        voices = []
    matching = [v for v in voices if v.source == req.source_preference]
    cast = detect_cast(lines, req.text, req.narrator_voice, matching or voices)
    return BuildScriptResponse(lines=lines, characters=cast, used_brain=brain, **problem)


@router.post("/line")
async def preview_line(req: LinePreviewRequest) -> Response:
    try:
        audio = await tts_provider.synthesize_line(req.line, req.voice, req.voice_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not read this line: {exc}")
    return Response(content=audio, media_type="audio/mpeg")


@router.get("/sounds")
async def builtin_sounds() -> dict[str, list[dict[str, str]]]:
    return {
        "music": [{"path": f"builtin:{k}", "label": label, "mood": mood} for k, (label, mood) in BUILTIN_MUSIC.items()],
        "sfx": [{"path": f"builtin:{k}", "label": label} for k, label in BUILTIN_SFX.items()],
    }


@router.get("/sound")
async def play_builtin_sound(name: str) -> FileResponse:
    try:
        path = await asyncio.to_thread(resolve_sound, f"builtin:{name}")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return FileResponse(path, media_type="audio/wav")


@router.post("/start", response_model=NarrationStatus)
async def start(req: NarrationRequest) -> NarrationStatus:
    return narration_manager.start(req)


@router.get("/{job_id}", response_model=NarrationStatus)
async def status(job_id: str) -> NarrationStatus:
    found = narration_manager.get(job_id)
    if not found:
        raise HTTPException(status_code=404, detail="Narration not found")
    return found


@router.post("/{job_id}/cancel")
async def cancel(job_id: str) -> dict[str, bool]:
    return {"cancelled": narration_manager.cancel(job_id)}
