from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response

from backend.models import VoiceInfo, VoicePreviewRequest, VoiceSettings
from backend.services.tts import tts_provider

router = APIRouter(prefix="/voices", tags=["voices"])


@router.get("", response_model=list[VoiceInfo])
async def list_voices() -> list[VoiceInfo]:
    try:
        return await tts_provider.list_voices()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not fetch Edge TTS voices: {exc}")


@router.post("/preview")
async def preview_voice(req: VoicePreviewRequest) -> Response:
    try:
        settings = VoiceSettings(voice=req.voice, speed=req.speed, pitch=req.pitch)
        audio_bytes = await tts_provider.synthesize_preview(req.text, settings)
        return Response(content=audio_bytes, media_type="audio/mpeg")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Voice preview failed: {exc}")
