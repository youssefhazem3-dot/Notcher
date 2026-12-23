import type {
  CaptionSettings,
  Chapter,
  DetectedCharacter,
  ExportOptions,
  MusicSettings,
  Project,
  ProjectData,
  VoiceInfo,
  VoiceSettings,
} from "./types";
import { withEffects } from "./utils/effects";
import { voiceSourceOf } from "./utils/story";

export const DEFAULT_VOICE: VoiceSettings = {
  voice: "en-US-BrianNeural",
  speed: 1.0,
  pitch: 0,
  skip_speaker_tags: true,
  normalize_novel_text: true,
  expressive_prosody: true,
  auto_cast_voices: true,
  character_voices: {},
  emotion_strength: 1,
  pronunciations: {},
};

export const DEFAULT_CAPTIONS: CaptionSettings = {
  preset: "karaoke",
  font_family: "Montserrat ExtraBold",
  words_per_chunk: 4,
  font_size: 100,
  highlight_color: "#F59E0B",
  text_color: "#FFFFFF",
  vertical_position: 78,
  backdrop: true,
  uppercase: false,
  outline_width: 3,
  animation: "none",
  speaker_colors: false,
  speaker_color_map: {},
  emotion_styles: false,
};

export const DEFAULT_MUSIC: MusicSettings = {
  enabled: false,
  tracks: [],
  volume: 22,
  ducking: true,
  match_mood: true,
  sfx_enabled: true,
  sfx_volume: 55,
};

export const DEFAULT_EXPORT: ExportOptions = {
  burn_captions: true,
  export_subtitles: false,
  normalize_loudness: true,
};

const randomId = () => Math.random().toString(36).slice(2, 10);

export const newChapter = (title = "", text = ""): Chapter => ({
  id: `c${randomId()}`,
  title,
  text,
  script: [],
  scenes: [],
  media_items: [],
});

/** Fills anything an older or partial save is missing. */
export function completeProject(p: Partial<Project>, fallback: Partial<ProjectData> = {}): ProjectData {
  const chapters = (p.chapters?.length ? p.chapters : [newChapter()]).map((c) => ({
    ...newChapter(), ...c, media_items: (c.media_items ?? []).map(withEffects),
  }));
  return {
    chapters,
    current_chapter: chapters.some((c) => c.id === p.current_chapter) ? p.current_chapter! : chapters[0].id,
    voice: { ...DEFAULT_VOICE, ...fallback.voice, ...p.voice },
    auto_cast: p.auto_cast ?? {},
    captions: { ...DEFAULT_CAPTIONS, ...fallback.captions, ...p.captions },
    music: { ...DEFAULT_MUSIC, ...fallback.music, ...p.music },
    profiles: p.profiles ?? [],
    aspect_ratio: p.aspect_ratio ?? fallback.aspect_ratio ?? "auto",
    media_fit_mode: p.media_fit_mode ?? fallback.media_fit_mode ?? "loop",
    media_transition: p.media_transition ?? fallback.media_transition ?? "cut",
    transition_duration: p.transition_duration ?? fallback.transition_duration ?? 0.6,
    sync_scenes: p.sync_scenes ?? true,
    seed: p.seed ?? 1 + Math.floor(Math.random() * 900_000),
  };
}

/**
 * Keeps each character's automatic voice the same in every chapter. Voices are only re-picked
 * for new characters, or when the narrator moved to another kind of voice.
 */
export function extendAutoCast(
  cast: Record<string, string>,
  characters: DetectedCharacter[],
  voices: VoiceInfo[],
  narrator: string
): Record<string, string> {
  const source = voiceSourceOf(narrator);
  const next = { ...cast };
  for (const ch of characters) {
    if (!ch.suggested_voice || (next[ch.name] && voiceSourceOf(next[ch.name]) === source)) continue;
    delete next[ch.name];
    let pick = ch.suggested_voice;
    const used = new Set([narrator, ...Object.values(next)]);
    if (used.has(pick)) {
      const like = voices.find((v) => v.short_name === pick);
      pick =
        voices.find(
          (v) =>
            v.source === like?.source && v.language_code === like.language_code && v.gender === like.gender && !used.has(v.short_name)
        )?.short_name ?? pick;
    }
    next[ch.name] = pick;
  }
  const same = Object.keys(next).length === Object.keys(cast).length && Object.entries(next).every(([k, v]) => cast[k] === v);
  return same ? cast : next;
}

/** The voices to really use: hand-picked ones first, then the project's automatic cast. */
export function withCast(voice: VoiceSettings, autoCast: Record<string, string>): VoiceSettings {
  const manual = voice.character_voices ?? {};
  return { ...voice, character_voices: voice.auto_cast_voices ?? true ? { ...autoCast, ...manual } : manual };
}
