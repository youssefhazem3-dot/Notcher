from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


CaptionPreset = Literal["karaoke", "clean_batch", "reading_block"]
Orientation = Literal["portrait", "square", "landscape"]
OutputQuality = Literal["auto_1080p", "original", "720p", "1080p", "1440p"]
AspectPreset = Literal["auto", "16:9", "9:16", "1:1", "4:5"]
RenderState = Literal["queued", "tts", "captions", "rendering", "done", "cancelled", "error"]


class EncoderInfo(BaseModel):
    codec: str
    label: str
    hardware: bool


VoiceSource = Literal["online", "local"]


class SystemHealth(BaseModel):
    status: str = "ok"
    ffmpeg_available: bool
    ffmpeg_path: Optional[str] = None
    ffprobe_path: Optional[str] = None
    encoder: EncoderInfo
    edge_tts_ready: bool = True
    local_tts_ready: bool = False
    last_save_dir: Optional[str] = None


class VideoInfo(BaseModel):
    path: str
    filename: str
    width: int
    height: int
    aspect_ratio: float
    aspect_label: str
    orientation: Orientation
    duration: float
    fps: float
    suggested_words_per_chunk: int
    suggested_font_size: int = 100


class VoiceInfo(BaseModel):
    short_name: str
    display_name: str
    locale: str
    language_code: str = "en"
    language_name: str = "English"
    gender: str
    curated: bool = False
    source: VoiceSource = "online"


class VoiceSettings(BaseModel):
    voice: str = "en-US-BrianNeural"
    speed: float = Field(default=1.0, ge=0.75, le=1.5)
    pitch: int = Field(default=0, ge=-15, le=15)


class CaptionSettings(BaseModel):
    preset: CaptionPreset = "karaoke"
    font_family: str = "Montserrat ExtraBold"
    words_per_chunk: int = Field(default=4, ge=1, le=28)
    font_size: int = Field(default=100, ge=55, le=175)
    highlight_color: str = Field(default="#F59E0B", pattern=r"^#[0-9A-Fa-f]{6}$")
    text_color: str = Field(default="#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    vertical_position: int = Field(default=78, ge=12, le=88)
    backdrop: bool = True
    uppercase: bool = False
    outline_width: int = Field(default=3, ge=0, le=8)


class VoicePreviewRequest(BaseModel):
    text: str = ""
    voice: str = "en-US-BrianNeural"
    speed: float = Field(default=1.0, ge=0.75, le=1.5)
    pitch: int = Field(default=0, ge=-15, le=15)


class RenderRequest(BaseModel):
    title: str = ""
    text: str = Field(min_length=1)
    video_path: str = Field(min_length=1)
    output_path: str = Field(min_length=1)
    output_quality: OutputQuality = "auto_1080p"
    aspect_ratio: AspectPreset = "auto"
    voice: VoiceSettings = Field(default_factory=VoiceSettings)
    captions: CaptionSettings = Field(default_factory=CaptionSettings)


class RenderStatus(BaseModel):
    job_id: str
    state: RenderState
    stage_label: str
    progress: float = Field(default=0.0, ge=0.0, le=100.0)
    output_path: Optional[str] = None
    error: Optional[str] = None
    duration_seconds: Optional[float] = None


class DialogPathResponse(BaseModel):
    cancelled: bool = False
    path: Optional[str] = None
