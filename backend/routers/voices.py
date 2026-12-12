from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response

from backend.models import (
    AnalyzeCastRequest,
    AnalyzeCastResponse,
    VoiceInfo,
    VoicePreviewRequest,
    VoiceSettings,
)
from backend.services.novel_parser import analyze_chapter_characters
from backend.services.tts import tts_provider

router = APIRouter(prefix="/voices", tags=["voices"])


@router.get("", response_model=list[VoiceInfo])
async def list_voices() -> list[VoiceInfo]:
    try:
        return await tts_provider.list_voices()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Could not fetch Edge TTS voices: {exc}")


@router.post("/analyze-cast", response_model=AnalyzeCastResponse)
async def analyze_cast(req: AnalyzeCastRequest) -> AnalyzeCastResponse:
    try:
        voices = await tts_provider.list_voices()
    except Exception:
        voices = []

    if req.source_preference:
        filtered = [v for v in voices if v.source == req.source_preference]
        if filtered:
            voices = filtered

    chars, dialogue_lines, total_paras = analyze_chapter_characters(
        text=req.text,
        narrator_voice=req.narrator_voice,
        available_voices=voices,
    )
    return AnalyzeCastResponse(
        characters=chars,
        dialogue_lines=dialogue_lines,
        total_paragraphs=total_paras,
    )


@router.post("/preview")
async def preview_voice(req: VoicePreviewRequest) -> Response:
    try:
        settings = VoiceSettings(
            voice=req.voice,
            speed=req.speed,
            pitch=req.pitch,
            skip_speaker_tags=req.skip_speaker_tags,
            normalize_novel_text=req.normalize_novel_text,
            expressive_prosody=req.expressive_prosody,
        )
        audio_bytes = await tts_provider.synthesize_preview(req.text, settings)
        return Response(content=audio_bytes, media_type="audio/mpeg")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Voice preview failed: {exc}")
