from __future__ import annotations

import asyncio
import hashlib
import mimetypes
import os
import subprocess
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from PIL import Image, ImageOps

from backend.models import Look, Overlay, VideoInfo
from backend.services.ffmpeg_locator import SUBPROCESS_NO_WINDOW, find_ffmpeg
from backend.services.projects import media_dir
from backend.services.video_probe import is_image_path, probe_video_info
from backend.services.visual_effects import FX_DIR, apply_look, find_focus, overlay_file, overlay_still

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
async def upload_media(file: UploadFile = File(...), project_id: str = Form("")) -> VideoInfo:
    """Drag-and-drop fallback when user drops a video or image directly onto the preview stage."""
    orig_name = Path(file.filename or "background.mp4").name
    data = await file.read()
    digest = hashlib.md5(data).hexdigest()[:8]
    stem = Path(orig_name).stem[:64] or "media"
    suffix = Path(orig_name).suffix or ".mp4"
    try:
        dest = media_dir(project_id, "media", UPLOAD_CACHE_DIR) / f"{stem}_{digest}{suffix}"
        dest.write_bytes(data)
        info = await asyncio.to_thread(probe_video_info, str(dest))
        return info.model_copy(update={"filename": orig_name})
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not read dropped media: {exc}")


@router.get("/stream")
async def stream_media(request: Request, path: str = Query(...)):
    target = Path(path)
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Video file not found")

    file_size = target.stat().st_size
    content_type, _ = mimetypes.guess_type(str(target))
    if not content_type and target.suffix.lower() == ".webp":
        content_type = "image/webp"
    media_type = content_type or ("image/jpeg" if is_image_path(target) else "video/mp4")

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
        raise HTTPException(status_code=404, detail="Media file not found")

    stat = target.stat()
    key = hashlib.md5(f"{target.resolve()}:{stat.st_mtime_ns}:{stat.st_size}".encode()).hexdigest()
    thumb_path = THUMB_CACHE_DIR / f"{key}.jpg"

    if not thumb_path.exists():
        if is_image_path(target):
            def extract_image_thumb() -> bool:
                try:
                    with Image.open(target) as img:
                        im = ImageOps.exif_transpose(img).convert("RGB")
                        im.thumbnail((320, 320), Image.Resampling.LANCZOS)
                        im.save(thumb_path, format="JPEG", quality=85)
                    return thumb_path.exists()
                except Exception:
                    return False

            ok = await asyncio.to_thread(extract_image_thumb)
            if not ok:
                raise HTTPException(status_code=500, detail="Could not generate image thumbnail")
        else:
            ffmpeg = find_ffmpeg()
            if not ffmpeg:
                raise HTTPException(status_code=503, detail="FFmpeg missing")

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
                res = subprocess.run(cmd, capture_output=True, timeout=10, creationflags=SUBPROCESS_NO_WINDOW)
                if res.returncode != 0 or not thumb_path.exists():
                    # Retry at t=0 for ultra-short clips
                    cmd[6] = "0"
                    res = subprocess.run(cmd, capture_output=True, timeout=10, creationflags=SUBPROCESS_NO_WINDOW)
                return res.returncode == 0 and thumb_path.exists()

            ok = await asyncio.to_thread(extract)
            if not ok:
                raise HTTPException(status_code=500, detail="Could not extract video thumbnail")

    return Response(content=thumb_path.read_bytes(), media_type="image/jpeg")


@router.get("/focus")
def media_focus(path: str = Query(...)) -> list[tuple[float, float]]:
    """The spots in a picture the moving camera visits."""
    if not is_image_path(Path(path)) or not Path(path).is_file():
        return []
    try:
        with Image.open(path) as img:
            return find_focus(ImageOps.exif_transpose(img))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not read this picture: {exc}")


@router.get("/styled")
def styled_image(path: str, look: Look, strength: float = Query(1.0, ge=0.25, le=1.5), size: int = Query(1600, ge=64, le=2400)):
    """A picture with a color look applied, as the export will show it."""
    target = Path(path)
    if not is_image_path(target) or not target.is_file():
        raise HTTPException(status_code=404, detail="Picture not found")
    stat = target.stat()
    key = hashlib.md5(f"{target.resolve()}:{stat.st_mtime_ns}:{stat.st_size}:{look}:{strength:.2f}:{size}".encode()).hexdigest()
    cached = FX_DIR / "styled" / f"{key}.jpg"
    if not cached.exists():
        try:
            with Image.open(target) as img:
                im = ImageOps.exif_transpose(img).convert("RGB")
            im.thumbnail((size, size), Image.Resampling.LANCZOS)
            cached.parent.mkdir(parents=True, exist_ok=True)
            part = cached.with_suffix(f".{uuid.uuid4().hex[:6]}.jpg")
            apply_look(im, look, strength).save(part, quality=90)
            os.replace(part, cached)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Could not recolor this picture: {exc}")
    return FileResponse(cached, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


@router.get("/overlay/{name}")
def overlay_preview(name: Overlay, shape: str = "landscape", still: bool = False):
    """An atmosphere loop on black, blended over the preview by the browser."""
    try:
        file = overlay_still(name) if still else overlay_file(name, shape)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return FileResponse(file, headers={"Cache-Control": "max-age=3600"})
