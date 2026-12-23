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
MediaTransition = Literal[
    "cut", "crossfade", "dip_black", "flash", "dissolve", "blur", "zoom", "slide", "rise", "wipe", "circle", "clock",
    "pixels", "mix",
]
Motion = Literal[
    "none", "director", "zoom_in", "zoom_out", "pan_left", "pan_right", "pan_up", "pan_down", "drift", "orbit",
    "spiral", "tilt3d", "handheld", "dutch", "heartbeat", "punch", "quake",
]
Look = Literal[
    "none", "cinematic", "vivid", "golden", "dream", "memory", "vintage", "noir", "moonlight", "frost", "neon",
    "horror", "blood",
]
Overlay = Literal[
    "none", "dust", "embers", "magic", "fireflies", "sparkles", "bokeh", "snow", "rain", "storm", "fog", "sakura",
    "leaves", "light_rays", "light_leak", "speed_lines", "film",
]
TextProviderKind = Literal["builtin", "ollama", "gemini", "openai_compat"]
ImageProviderKind = Literal["auto_free", "pollinations", "cloudflare", "gemini_image", "openai_image", "huggingface", "a1111"]
VisualStylePreset = Literal["anime_ln", "dark_fantasy", "cinematic", "manga_ink", "watercolor", "custom"]
SceneBeatKind = Literal["establishing", "dialogue", "action", "dramatic"]
CaptionAnimation = Literal["none", "fade", "pop", "slide_up", "bounce", "reveal"]
LineKind = Literal["narration", "dialogue"]
LineSource = Literal["auto", "ai", "user"]
LineEmotion = Literal[
    "neutral", "happy", "excited", "tender", "teasing", "sarcastic", "serious", "questioning",
    "sad", "somber", "fearful", "angry", "shouting", "whispering",
]
MusicMood = Literal["any", "calm", "happy", "sad", "tense", "action", "mystery"]


class EncoderInfo(BaseModel):
    codec: str
    label: str
    hardware: bool


VoiceSource = Literal["online", "local", "expressive"]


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
    # None picks for the caller: a moving camera for pictures, none for clips that already move
    motion: Optional[Motion] = None
    motion_strength: float = Field(default=1.0, ge=0.25, le=2.0)
    look: Look = "none"
    overlay: Overlay = "none"
    fx_strength: float = Field(default=1.0, ge=0.25, le=1.5)
    # Set on AI scenes: which narrated paragraphs this visual belongs to
    paragraph_start: Optional[int] = Field(default=None, ge=0)
    paragraph_end: Optional[int] = Field(default=None, ge=0)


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
    # Per-segment loudness change in percent (set by the emotion engine)
    volume: int = Field(default=0, ge=-60, le=60)
    # 0 = flat reading, 1 = natural, 2 = theatrical
    emotion_strength: float = Field(default=1.0, ge=0.0, le=2.0)
    # Written word -> how it should be spoken (captions keep the written word)
    pronunciations: dict[str, str] = Field(default_factory=dict)


class ScriptLine(BaseModel):
    """One spoken piece of a chapter: a stretch of narration or a single quote."""

    id: str = ""
    paragraph: int = 0
    text: str
    kind: LineKind = "narration"
    speaker: Optional[str] = None
    emotion: LineEmotion = "neutral"
    intensity: float = Field(default=0.6, ge=0.0, le=1.0)
    style: str = Field(default="", max_length=200)
    pause_after: Optional[float] = Field(default=None, ge=0.0, le=6.0)
    sfx: str = ""
    # Bumped when the user asks for another take of the same line
    take: int = Field(default=0, ge=0)
    source: LineSource = "auto"


class CharacterProfile(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    gender: Literal["male", "female", "unknown"] = "unknown"
    look: str = Field(default="", max_length=600)
    color: str = ""
    reference_image: Optional[str] = None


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
    animation: CaptionAnimation = "none"
    speaker_colors: bool = False
    speaker_color_map: dict[str, str] = Field(default_factory=dict)
    emotion_styles: bool = False


class MusicTrack(BaseModel):
    path: str = Field(min_length=1)  # file path or "builtin:<name>"
    label: str = ""
    mood: MusicMood = "any"


class MusicSettings(BaseModel):
    enabled: bool = False
    tracks: list[MusicTrack] = Field(default_factory=list)
    volume: int = Field(default=22, ge=0, le=100)
    ducking: bool = True
    match_mood: bool = True
    sfx_enabled: bool = True
    sfx_volume: int = Field(default=55, ge=0, le=100)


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
    script: list[ScriptLine] = Field(default_factory=list)
    sync_scenes: bool = True
    music: MusicSettings = Field(default_factory=MusicSettings)
    normalize_loudness: bool = True
    burn_captions: bool = True
    export_subtitles: bool = False
    # Batch renders pick a free file name instead of asking about replacing a file
    avoid_overwrite: bool = False


class RenderStatus(BaseModel):
    job_id: str
    title: str = ""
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
    characters: list[str] = Field(default_factory=list)


class PlanScenesRequest(BaseModel):
    title: str = ""
    text: str = Field(min_length=1)
    estimated_duration_sec: float = Field(default=30.0, gt=1.0, le=14400.0)
    aspect_ratio: AspectPreset = "16:9"
    ai: AISettings = Field(default_factory=AISettings)
    characters: list[CharacterProfile] = Field(default_factory=list)
    script: list[ScriptLine] = Field(default_factory=list)


class PlanScenesResponse(BaseModel):
    character_looks: dict[str, str] = Field(default_factory=dict)
    character_sheet: str = ""
    scenes: list[ScenePlanItem] = Field(default_factory=list)
    used_brain: str = "Built-in Offline Director"


class GenerateSceneImageRequest(BaseModel):
    scene_id: str
    prompt: str = Field(min_length=3)
    aspect_ratio: AspectPreset = "16:9"
    ai: AISettings = Field(default_factory=AISettings)
    # Profiles of the characters visible in this image
    characters: list[CharacterProfile] = Field(default_factory=list)
    seed: Optional[int] = Field(default=None, ge=1, le=999_999)
    project_id: str = ""


class GenerateSceneImageResponse(BaseModel):
    scene_id: str
    image_info: VideoInfo
    provider_used: str


class BuildScriptRequest(BaseModel):
    text: str = ""
    narrator_voice: str = "en-US-BrianNeural"
    source_preference: Optional[VoiceSource] = None
    previous: list[ScriptLine] = Field(default_factory=list)
    use_ai: bool = False
    # Direct only these lines (one section); empty means from the start
    direct_ids: Optional[list[str]] = None
    direct_context: bool = True
    known_characters: list[str] = Field(default_factory=list)
    ai: AISettings = Field(default_factory=AISettings)


class BuildScriptResponse(BaseModel):
    lines: list[ScriptLine] = Field(default_factory=list)
    characters: list[DetectedCharacter] = Field(default_factory=list)
    used_brain: str = "Built-in"
    # Why AI direction of this section failed, if it did
    problem: Literal["", "busy", "blocked", "fatal"] = ""
    problem_reason: str = ""
    retry_after: Optional[float] = None


class PictureStory(BaseModel):
    """A picture and what is read while it shows."""

    id: str
    name: str = ""
    text: str = ""
    emotions: str = ""
    is_image: bool = True


class EffectPick(BaseModel):
    id: str = ""
    motion: Motion = "none"
    motion_strength: float = 1.0
    overlay: Overlay = "none"
    look: Look = "none"
    fx_strength: float = 1.0


class PickEffectsRequest(BaseModel):
    pictures: list[PictureStory] = Field(min_length=1)
    before: list[EffectPick] = Field(default_factory=list)
    ai: AISettings = Field(default_factory=AISettings)


class PickEffectsResponse(BaseModel):
    picks: list[EffectPick] = Field(default_factory=list)
    problem: Literal["", "busy", "blocked", "fatal"] = ""
    problem_reason: str = ""
    retry_after: Optional[float] = None


class NarrationRequest(BaseModel):
    title: str = ""
    text: str = Field(min_length=1)
    voice: VoiceSettings = Field(default_factory=VoiceSettings)
    script: list[ScriptLine] = Field(default_factory=list)


class LinePreviewRequest(BaseModel):
    line: ScriptLine
    voice: VoiceSettings = Field(default_factory=VoiceSettings)
    voice_id: str = ""


class NarrationWord(BaseModel):
    text: str
    start: float
    end: float
    paragraph: int
    silent: bool = False
    speaker: Optional[str] = None
    emotion: str = "neutral"


class NarrationLineTiming(BaseModel):
    line_id: str
    paragraph: int
    start: float
    end: float


class NarrationStatus(BaseModel):
    job_id: str
    state: Literal["working", "done", "cancelled", "error"] = "working"
    stage_label: str = ""
    progress: float = 0.0
    error: Optional[str] = None
    audio_path: Optional[str] = None
    duration: float = 0.0
    title_duration: float = 0.0
    words: list[NarrationWord] = Field(default_factory=list)
    lines: list[NarrationLineTiming] = Field(default_factory=list)


class TTSEngineSettings(BaseModel):
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash-tts"
    chatterbox_url: str = ""
