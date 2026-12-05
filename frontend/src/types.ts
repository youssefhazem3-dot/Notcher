export type CaptionPreset = "karaoke" | "clean_batch" | "reading_block";
export type Orientation = "portrait" | "square" | "landscape";
export type OutputQuality = "auto_1080p" | "original" | "720p" | "1080p" | "1440p";
export type AspectPreset = "auto" | "16:9" | "9:16" | "1:1" | "4:5";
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

export interface SavedConfig {
  last_save_dir?: string;
  last_video_dir?: string;
  output_quality?: OutputQuality;
  aspect_ratio?: AspectPreset;
  voice_settings?: Partial<VoiceSettings>;
  caption_settings?: Partial<CaptionSettings>;
}
