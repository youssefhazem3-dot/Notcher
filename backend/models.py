from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


CaptionPreset = Literal["karaoke", "clean_batch", "reading_block"]
Orientation = Literal["portrait", "square", "landscape"]
OutputQuality = Literal["auto_1080p", "original", "720p", "1080p", "1440p"]
AspectPreset = Literal["auto", "16:9", "9:16", "1:1", "4:5"]
RenderState = Literal["queued", "tts", "captions", "rendering", "done", "cancelled", "error"]
MediaKind = Literal["video", "image"]
MediaFitMode = Literal["loop", "stretch", "hold_last"]
MediaTransition = Literal["cut", "crossfade"]
TextProviderKind = Literal["builtin", "ollama", "gemini", "openai_compat"]
ImageProviderKind = Literal["auto_free", "pollinations", "cloudflare", "gemini_image", "openai_image", "huggingface", "a1111"]
VisualStylePreset = Literal["anime_ln", "dark_fantasy", "cinematic", "manga_ink", "watercolor", "custom"]
SceneBeatKind = Literal["establishing", "dialogue", "action", "dramatic"]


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
    media_type: MediaKind = "video"
    width: int
    height: int
    aspect_ratio: float
    aspect_label: str
    orientation: Orientation
    duration: float
    fps: float
    suggested_words_per_chunk: int
    suggested_font_size: int = 100


class MediaTimelineItem(BaseModel):
    id: str = ""
    path: str = Field(min_length=1)
    media_type: MediaKind = "video"
    duration: float = Field(default=6.0, gt=0.2, le=7200.0)
    trim_start: float = Field(default=0.0, ge=0.0)
    trim_end: Optional[float] = Field(default=None, ge=0.0)
    ken_burns: bool = True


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
    skip_speaker_tags: bool = True
    normalize_novel_text: bool = True
    expressive_prosody: bool = True
    auto_cast_voices: bool = True
    character_voices: dict[str, str] = Field(default_factory=dict)


class DetectedCharacter(BaseModel):
    name: str
    gender: Literal["male", "female", "unknown"] = "unknown"
    line_count: int = 1
    suggested_voice: str = ""
    sample_line: str = ""


class AnalyzeCastRequest(BaseModel):
    text: str = ""
    narrator_voice: str = "en-US-BrianNeural"
    source_preference: Optional[VoiceSource] = None


class AnalyzeCastResponse(BaseModel):
    characters: list[DetectedCharacter] = Field(default_factory=list)
    dialogue_lines: int = 0
    total_paragraphs: int = 0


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
    skip_speaker_tags: bool = True
    normalize_novel_text: bool = True
    expressive_prosody: bool = True


class RenderRequest(BaseModel):
    title: str = ""
    text: str = Field(min_length=1)
    video_path: Optional[str] = None
    media_items: list[MediaTimelineItem] = Field(default_factory=list)
    media_fit_mode: MediaFitMode = "loop"
    media_transition: MediaTransition = "cut"
    transition_duration: float = Field(default=0.4, ge=0.0, le=2.0)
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


class AISettings(BaseModel):
    enabled: bool = True
    text_provider: TextProviderKind = "builtin"
    text_model: str = "builtin-novel-director"
    text_base_url: str = ""
    text_api_key: str = ""

    image_provider: ImageProviderKind = "auto_free"
    image_model: str = "flux"
    image_base_url: str = ""
    image_api_key: str = ""

    # Dual free-tier credentials (kept separate so Pollinations + Cloudflare can alternate & auto-failover)
    pollinations_api_key: str = ""
    cf_account_id: str = ""
    cf_api_token: str = ""
    cf_model: str = "@cf/black-forest-labs/flux-1-schnell"

    style_preset: VisualStylePreset = "anime_ln"
    custom_style: str = ""


class DiscoveredModel(BaseModel):
    id: str
    label: str
    role: Literal["text", "image"]
    provider: str


class DiscoverModelsRequest(BaseModel):
    role: Literal["text", "image"]
    provider: str
    base_url: str = ""
    api_key: str = ""


class DiscoverModelsResponse(BaseModel):
    models: list[DiscoveredModel] = Field(default_factory=list)
    filtered_out_count: int = 0
    note: str = ""


class ScenePlanItem(BaseModel):
    id: str
    index: int
    beat_type: SceneBeatKind = "establishing"
    summary: str
    prompt: str
    paragraph_start: int = 0
    paragraph_end: int = 0
    duration: float = Field(default=6.0, gt=0.5, le=3600.0)
    image_path: Optional[str] = None
    image_info: Optional[VideoInfo] = None


class PlanScenesRequest(BaseModel):
    title: str = ""
    text: str = Field(min_length=1)
    estimated_duration_sec: float = Field(default=30.0, gt=1.0, le=14400.0)
    aspect_ratio: AspectPreset = "16:9"
    ai: AISettings = Field(default_factory=AISettings)


class PlanScenesResponse(BaseModel):
    character_sheet: str = ""
    scenes: list[ScenePlanItem] = Field(default_factory=list)
    used_brain: str = "Built-in Offline Director"


class GenerateSceneImageRequest(BaseModel):
    scene_id: str
    prompt: str = Field(min_length=3)
    aspect_ratio: AspectPreset = "16:9"
    ai: AISettings = Field(default_factory=AISettings)


class GenerateSceneImageResponse(BaseModel):
    scene_id: str
    image_info: VideoInfo
    provider_used: str
