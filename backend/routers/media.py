from __future__ import annotations

import asyncio
import hashlib
import mimetypes
import subprocess
import tempfile
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from backend.models import VideoInfo
from backend.services.ffmpeg_locator import find_ffmpeg
from backend.services.video_probe import probe_video_info

router = APIRouter(prefix="/media", tags=["media"])

UPLOAD_CACHE_DIR = Path(tempfile.gettempdir()) / "notcher_uploads"
THUMB_CACHE_DIR = Path(tempfile.gettempdir()) / "notcher_thumbs"
UPLOAD_CACHE_DIR.mkdir(parents=True, exist_ok=True)
THUMB_CACHE_DIR.mkdir(parents=True, exist_ok=True)


class ProbeRequest(BaseModel):
    path: str


@router.post("/probe", response_model=VideoInfo)
async def probe_media(req: ProbeRequest) -> VideoInfo:
    try:
        return await asyncio.to_thread(probe_video_info, req.path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/upload", response_model=VideoInfo)
async def upload_media(file: UploadFile = File(...)) -> VideoInfo:
    """Drag-and-drop fallback when user drops a video directly onto the preview stage."""
    safe_name = Path(file.filename or "background.mp4").name
    dest = UPLOAD_CACHE_DIR / safe_name
    try:
        with dest.open("wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
        return await asyncio.to_thread(probe_video_info, str(dest))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not read dropped video: {exc}")


@router.get("/stream")
async def stream_media(request: Request, path: str = Query(...)):
    target = Path(path)
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Video file not found")

    file_size = target.stat().st_size
    content_type, _ = mimetypes.guess_type(str(target))
    media_type = content_type or "video/mp4"

    range_header = request.headers.get("range")
    if not range_header:
        def full_iter():
            with target.open("rb") as f:
                while True:
                    data = f.read(1024 * 512)
                    if not data:
                        break
                    yield data

        return StreamingResponse(
            full_iter(),
            media_type=media_type,
            headers={
                "Accept-Ranges": "bytes",
                "Content-Length": str(file_size),
            },
        )

    # Parse HTTP Range: bytes=start-end
    try:
        units, rng = range_header.strip().split("=", 1)
        if units.lower() != "bytes":
            raise ValueError("Unsupported range unit")
        start_str, end_str = rng.split("-", 1)
        start = int(start_str) if start_str else 0
        end = int(end_str) if end_str else min(start + 1024 * 1024 * 2 - 1, file_size - 1)
        end = min(end, file_size - 1)
        if start > end or start < 0:
            raise ValueError("Invalid range")
    except Exception:
        raise HTTPException(status_code=416, detail="Invalid Range header")

    chunk_len = end - start + 1

    def range_iter():
        with target.open("rb") as f:
            f.seek(start)
            remaining = chunk_len
            while remaining > 0:
                data = f.read(min(remaining, 1024 * 256))
                if not data:
                    break
                remaining -= len(data)
                yield data

    return StreamingResponse(
        range_iter(),
        status_code=206,
        media_type=media_type,
        headers={
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(chunk_len),
        },
    )


@router.get("/thumbnail")
async def media_thumbnail(path: str = Query(...)) -> Response:
    target = Path(path)
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Video file not found")

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise HTTPException(status_code=503, detail="FFmpeg missing")

    stat = target.stat()
    key = hashlib.md5(f"{target.resolve()}:{stat.st_mtime_ns}:{stat.st_size}".encode()).hexdigest()
    thumb_path = THUMB_CACHE_DIR / f"{key}.jpg"

    if not thumb_path.exists():
        def extract() -> bool:
            cmd = [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                "0.5",
                "-i",
                str(target),
                "-frames:v",
                "1",
                "-vf",
                "scale='min(320,iw)':-2",
                "-q:v",
                "4",
                str(thumb_path),
            ]
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            res = subprocess.run(cmd, capture_output=True, timeout=10, creationflags=creationflags)
            if res.returncode != 0 or not thumb_path.exists():
                # Retry at t=0 for ultra-short clips
                cmd[6] = "0"
                res = subprocess.run(cmd, capture_output=True, timeout=10, creationflags=creationflags)
            return res.returncode == 0 and thumb_path.exists()

        ok = await asyncio.to_thread(extract)
        if not ok:
            raise HTTPException(status_code=500, detail="Could not extract video thumbnail")

    return Response(content=thumb_path.read_bytes(), media_type="image/jpeg")
