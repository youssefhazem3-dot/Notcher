export type CaptionPreset = "karaoke" | "clean_batch" | "reading_block";
export type Orientation = "portrait" | "square" | "landscape";
export type OutputQuality = "auto_1080p" | "original" | "720p" | "1080p" | "1440p";
export type AspectPreset = "auto" | "16:9" | "9:16" | "1:1" | "4:5";
export type MediaKind = "video" | "image";
export type MediaFitMode = "loop" | "stretch" | "hold_last";
export type MediaTransition = "cut" | "crossfade";
export type TextProviderKind = "builtin" | "ollama" | "gemini" | "openai_compat";
export type ImageProviderKind =
  | "auto_free"
  | "pollinations"
  | "cloudflare"
  | "gemini_image"
  | "openai_image"
  | "huggingface"
  | "a1111";
export type VisualStylePreset = "anime_ln" | "dark_fantasy" | "cinematic" | "manga_ink" | "watercolor" | "custom";
export type SceneBeatKind = "establishing" | "dialogue" | "action" | "dramatic";
export type RenderState =
  | "queued"
  | "tts"
  | "captions"
  | "rendering"
  | "done"
  | "cancelled"
  | "error";

export interface EncoderInfo {
  codec: string;
  label: string;
  hardware: boolean;
}

export type VoiceSource = "online" | "local";

export interface SystemHealth {
  status: string;
  ffmpeg_available: boolean;
  ffmpeg_path?: string | null;
  ffprobe_path?: string | null;
  encoder: EncoderInfo;
  edge_tts_ready: boolean;
  local_tts_ready?: boolean;
  last_save_dir?: string | null;
}

export interface VideoInfo {
  path: string;
  filename: string;
  media_type?: MediaKind;
  width: number;
  height: number;
  aspect_ratio: number;
  aspect_label: string;
  orientation: Orientation;
  duration: number;
  fps: number;
  suggested_words_per_chunk: number;
  suggested_font_size: number;
}

export interface MediaTimelineItem {
  id: string;
  info: VideoInfo;
  duration: number;
  trim_start: number;
  trim_end?: number | null;
  ken_burns: boolean;
}

export interface MediaTimelinePayloadItem {
  id: string;
  path: string;
  media_type: MediaKind;
  duration: number;
  trim_start: number;
  trim_end?: number | null;
  ken_burns: boolean;
}

export interface VoiceInfo {
  short_name: string;
  display_name: string;
  locale: string;
  language_code: string;
  language_name: string;
  gender: string;
  curated: boolean;
  source: VoiceSource;
}

export interface VoiceSettings {
  voice: string;
  speed: number;
  pitch: number;
  skip_speaker_tags?: boolean;
  normalize_novel_text?: boolean;
  expressive_prosody?: boolean;
  auto_cast_voices?: boolean;
  character_voices?: Record<string, string>;
}

export interface DetectedCharacter {
  name: string;
  gender: "male" | "female" | "unknown";
  line_count: number;
  suggested_voice: string;
  sample_line: string;
}

export interface AnalyzeCastResponse {
  characters: DetectedCharacter[];
  dialogue_lines: number;
  total_paragraphs: number;
}

export interface CaptionSettings {
  preset: CaptionPreset;
  font_family: string;
  words_per_chunk: number;
  font_size: number;
  highlight_color: string;
  text_color: string;
  vertical_position: number;
  backdrop: boolean;
  uppercase: boolean;
  outline_width: number;
}

export interface RenderStatus {
  job_id: string;
  state: RenderState;
  stage_label: string;
  progress: number;
  output_path?: string | null;
  error?: string | null;
  duration_seconds?: number | null;
}

export interface AISettings {
  enabled: boolean;
  text_provider: TextProviderKind;
  text_model: string;
  text_base_url: string;
  text_api_key: string;
  image_provider: ImageProviderKind;
  image_model: string;
  image_base_url: string;
  image_api_key: string;
  pollinations_api_key?: string;
  cf_account_id?: string;
  cf_api_token?: string;
  cf_model?: string;
  style_preset: VisualStylePreset;
  custom_style: string;
}

export interface DiscoveredModel {
  id: string;
  label: string;
  role: "text" | "image";
  provider: string;
}

export interface DiscoverModelsResponse {
  models: DiscoveredModel[];
  filtered_out_count: number;
  note: string;
}

export interface ScenePlanItem {
  id: string;
  index: number;
  beat_type: SceneBeatKind;
  summary: string;
  prompt: string;
  paragraph_start: number;
  paragraph_end: number;
  duration: number;
  image_path?: string | null;
  image_info?: VideoInfo | null;
}

export interface PlanScenesResponse {
  character_sheet: string;
  scenes: ScenePlanItem[];
  used_brain: string;
}

export interface GenerateSceneImageResponse {
  scene_id: string;
  image_info: VideoInfo;
  provider_used: string;
}

export interface SavedConfig {
  last_save_dir?: string;
  last_video_dir?: string;
  output_quality?: OutputQuality;
  aspect_ratio?: AspectPreset;
  media_fit_mode?: MediaFitMode;
  media_transition?: MediaTransition;
  voice_settings?: Partial<VoiceSettings>;
  caption_settings?: Partial<CaptionSettings>;
  ai_settings?: Partial<AISettings>;
}
