export type CaptionPreset = "karaoke" | "clean_batch" | "reading_block";
export type Orientation = "portrait" | "square" | "landscape";
export type OutputQuality = "auto_1080p" | "original" | "720p" | "1080p" | "1440p";
export type AspectPreset = "auto" | "16:9" | "9:16" | "1:1" | "4:5";
export type MediaKind = "video" | "image";
export type MediaFitMode = "loop" | "stretch" | "hold_last";
export type MediaTransition =
  | "cut" | "crossfade" | "dip_black" | "flash" | "dissolve" | "blur" | "zoom" | "slide" | "rise" | "wipe" | "circle"
  | "clock" | "pixels" | "mix";
export type Motion =
  | "none" | "director" | "zoom_in" | "zoom_out" | "pan_left" | "pan_right" | "pan_up" | "pan_down" | "drift" | "orbit"
  | "spiral" | "tilt3d" | "handheld" | "dutch" | "heartbeat" | "punch" | "quake";
export type Look =
  | "none" | "cinematic" | "vivid" | "golden" | "dream" | "memory" | "vintage" | "noir" | "moonlight" | "frost" | "neon"
  | "horror" | "blood";
export type Overlay =
  | "none" | "dust" | "embers" | "magic" | "fireflies" | "sparkles" | "bokeh" | "snow" | "rain" | "storm" | "fog"
  | "sakura" | "leaves" | "light_rays" | "light_leak" | "speed_lines" | "film";

/** What happens to a picture or clip while it is on screen. */
export interface PictureEffects {
  motion: Motion;
  motion_strength: number;
  look: Look;
  overlay: Overlay;
  fx_strength: number;
}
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

export type VoiceSource = "online" | "local" | "expressive";
export type CaptionAnimation = "none" | "fade" | "pop" | "slide_up" | "bounce" | "reveal";
export type MusicMood = "any" | "calm" | "happy" | "sad" | "tense" | "action" | "mystery";
export type LineEmotion =
  | "neutral" | "happy" | "excited" | "tender" | "teasing" | "sarcastic" | "serious" | "questioning"
  | "sad" | "somber" | "fearful" | "angry" | "shouting" | "whispering";

export interface ScriptLine {
  id: string;
  paragraph: number;
  text: string;
  kind: "narration" | "dialogue";
  speaker?: string | null;
  emotion: LineEmotion;
  intensity: number;
  style: string;
  pause_after?: number | null;
  sfx: string;
  take: number;
  source: "auto" | "ai" | "user";
}

export interface CharacterProfile {
  name: string;
  gender: "male" | "female" | "unknown";
  look: string;
  color: string;
  reference_image?: string | null;
}

export interface MusicTrack {
  path: string;
  label: string;
  mood: MusicMood;
}

export interface MusicSettings {
  enabled: boolean;
  tracks: MusicTrack[];
  volume: number;
  ducking: boolean;
  match_mood: boolean;
  sfx_enabled: boolean;
  sfx_volume: number;
}

export interface NarrationWord {
  text: string;
  start: number;
  end: number;
  paragraph: number;
  silent: boolean;
  speaker?: string | null;
  emotion: string;
}

export interface NarrationStatus {
  job_id: string;
  state: "working" | "done" | "cancelled" | "error";
  stage_label: string;
  progress: number;
  error?: string | null;
  audio_path?: string | null;
  duration: number;
  title_duration: number;
  words: NarrationWord[];
  lines: { line_id: string; paragraph: number; start: number; end: number }[];
}

export interface TTSEngineSettings {
  gemini_api_key: string;
  gemini_model: string;
  chatterbox_url: string;
}

export interface CaptionPresetEntry {
  name: string;
  settings: CaptionSettings;
}

export interface ExportOptions {
  burn_captions: boolean;
  export_subtitles: boolean;
  normalize_loudness: boolean;
}

export interface Chapter {
  id: string;
  title: string;
  text: string;
  script: ScriptLine[];
  scenes: ScenePlanItem[];
  media_items: MediaTimelineItem[];
}

export interface ProjectData {
  chapters: Chapter[];
  current_chapter: string;
  voice: VoiceSettings;
  auto_cast: Record<string, string>;
  captions: CaptionSettings;
  music: MusicSettings;
  profiles: CharacterProfile[];
  aspect_ratio: AspectPreset;
  media_fit_mode: MediaFitMode;
  media_transition: MediaTransition;
  transition_duration: number;
  sync_scenes: boolean;
  seed: number;
}

export interface Project extends Partial<ProjectData> {
  id: string;
  name: string;
  updated: number;
}

export interface ProjectSummary {
  id: string;
  name: string;
  updated: number;
  chapters: number;
}

export interface BuildScriptResponse {
  lines: ScriptLine[];
  characters: DetectedCharacter[];
  used_brain: string;
  problem: "" | "busy" | "blocked" | "fatal";
  problem_reason: string;
  retry_after?: number | null;
}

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

export interface PictureStory {
  id: string;
  name: string;
  text: string;
  emotions: string;
  is_image: boolean;
}

export type EffectPick = PictureEffects & { id: string };

export interface MediaTimelineItem extends PictureEffects {
  id: string;
  info: VideoInfo;
  duration: number;
  trim_start: number;
  trim_end?: number | null;
  paragraph_start?: number | null;
  paragraph_end?: number | null;
}

export interface MediaTimelinePayloadItem extends PictureEffects {
  id: string;
  path: string;
  media_type: MediaKind;
  duration: number;
  trim_start: number;
  trim_end?: number | null;
  paragraph_start?: number | null;
  paragraph_end?: number | null;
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
  emotion_strength?: number;
  pronunciations?: Record<string, string>;
}

export interface DetectedCharacter {
  name: string;
  gender: "male" | "female" | "unknown";
  line_count: number;
  suggested_voice: string;
  sample_line: string;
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
  animation: CaptionAnimation;
  speaker_colors: boolean;
  speaker_color_map: Record<string, string>;
  emotion_styles: boolean;
}

export interface RenderStatus {
  job_id: string;
  title: string;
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
  characters?: string[];
  image_path?: string | null;
  image_info?: VideoInfo | null;
}

export interface PlanScenesResponse {
  character_sheet: string;
  scenes: ScenePlanItem[];
  used_brain: string;
  character_looks: Record<string, string>;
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
  tts_engines?: Partial<TTSEngineSettings>;
  caption_presets?: CaptionPresetEntry[];
  export_options?: Partial<ExportOptions>;
  last_project_id?: string;
}
