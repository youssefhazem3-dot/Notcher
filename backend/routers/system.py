from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.models import DialogPathResponse, SystemHealth, VideoInfo
from backend.services.config_store import load_config, save_config
from backend.services.ffmpeg_locator import detect_best_encoder, find_ffmpeg, find_ffprobe
from backend.services.local_tts import local_tts_provider
from backend.services.native_dialogs import (
    open_file_default,
    open_in_explorer,
    pick_background_media,
    pick_background_video,
    pick_save_mp4_path,
)
from backend.services.video_probe import probe_video_info

router = APIRouter(tags=["system"])


class SaveDialogRequest(BaseModel):
    title: str = ""
    chapter_text: str = ""


class OpenVideoDialogResponse(BaseModel):
    cancelled: bool = False
    video: Optional[VideoInfo] = None


class OpenMediaDialogResponse(BaseModel):
    cancelled: bool = False
    items: list[VideoInfo] = []


class PathActionRequest(BaseModel):
    path: Optional[str] = None


@router.get("/health", response_model=SystemHealth)
async def get_health() -> SystemHealth:
    ffmpeg = find_ffmpeg()
    ffprobe = find_ffprobe()
    encoder = await asyncio.to_thread(detect_best_encoder)
    cfg = load_config()
    return SystemHealth(
        status="ok",
        ffmpeg_available=bool(ffmpeg and ffprobe),
        ffmpeg_path=ffmpeg,
        ffprobe_path=ffprobe,
        encoder=encoder,
        edge_tts_ready=True,
        local_tts_ready=local_tts_provider.is_ready(),
        last_save_dir=cfg.get("last_save_dir"),
    )


@router.get("/config")
async def get_config() -> dict[str, Any]:
    return load_config()


@router.post("/config")
async def update_config(payload: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "voice_settings",
        "caption_settings",
        "output_quality",
        "aspect_ratio",
        "media_fit_mode",
        "media_transition",
        "ai_settings",
    }
    filtered = {k: v for k, v in payload.items() if k in allowed}
    return save_config(filtered)


@router.post("/dialogs/open-media", response_model=OpenMediaDialogResponse)
async def dialog_open_media() -> OpenMediaDialogResponse:
    selected_paths = await pick_background_media()
    if not selected_paths:
        return OpenMediaDialogResponse(cancelled=True, items=[])
    items: list[VideoInfo] = []
    errors: list[str] = []
    for p in selected_paths:
        try:
            info = await asyncio.to_thread(probe_video_info, p)
            items.append(info)
        except Exception as exc:
            errors.append(f"{Path(p).name}: {exc}")
    if not items and errors:
        raise HTTPException(status_code=400, detail="; ".join(errors))
    return OpenMediaDialogResponse(cancelled=False, items=items)


@router.post("/dialogs/open-video", response_model=OpenVideoDialogResponse)
async def dialog_open_video() -> OpenVideoDialogResponse:
    selected = await pick_background_video()
    if not selected:
        return OpenVideoDialogResponse(cancelled=True)
    try:
        info = await asyncio.to_thread(probe_video_info, selected)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return OpenVideoDialogResponse(cancelled=False, video=info)


@router.post("/dialogs/save-mp4", response_model=DialogPathResponse)
async def dialog_save_mp4(req: SaveDialogRequest) -> DialogPathResponse:
    selected = await pick_save_mp4_path(req.title.strip() or req.chapter_text)
    if not selected:
        return DialogPathResponse(cancelled=True, path=None)
    return DialogPathResponse(cancelled=False, path=selected)


@router.post("/system/open-folder")
async def system_open_folder(req: PathActionRequest) -> dict[str, bool]:
    target = req.path
    if not target:
        cfg = load_config()
        target = cfg.get("last_save_dir") or str(Path.home() / "Videos")
    ok = open_in_explorer(target)
    return {"ok": ok}


@router.post("/system/open-file")
async def system_open_file(req: PathActionRequest) -> dict[str, bool]:
    if not req.path:
        raise HTTPException(status_code=400, detail="Missing path")
    ok = open_file_default(req.path)
    return {"ok": ok}
