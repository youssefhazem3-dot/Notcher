import type {
  AISettings,
  BuildScriptResponse,
  CharacterProfile,
  AspectPreset,
  CaptionSettings,
  DiscoverModelsResponse,
  GenerateSceneImageResponse,
  MediaFitMode,
  MediaTimelinePayloadItem,
  MediaTransition,
  OutputQuality,
  MusicSettings,
  MusicTrack,
  NarrationStatus,
  PlanScenesResponse,
  Project,
  ProjectData,
  ProjectSummary,
  EffectPick,
  PictureStory,
  ScriptLine,
  RenderStatus,
  SavedConfig,
  SystemHealth,
  VideoInfo,
  VoiceInfo,
  VoiceSettings,
  VoiceSource,
} from "./types";
import type { SectionReply } from "./utils/sections";

async function readErrorDetail(res: Response, fallback: string): Promise<string> {
  try {
    const body = await res.json();
    if (body?.detail) return String(body.detail);
  } catch {
    // ignore non-JSON error bodies
  }
  return fallback;
}

async function jsonFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    throw new Error(await readErrorDetail(res, `Request failed (${res.status})`));
  }
  return res.json() as Promise<T>;
}

const post = <T>(url: string, payload?: unknown) =>
  jsonFetch<T>(url, { method: "POST", body: payload === undefined ? undefined : JSON.stringify(payload) });

async function postForBlob(url: string, payload: unknown, fallback: string): Promise<Blob> {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(await readErrorDetail(res, fallback));
  return res.blob();
}

export const api = {
  getHealth: () => jsonFetch<SystemHealth>("/api/health"),

  getConfig: () => jsonFetch<SavedConfig>("/api/config"),

  saveConfig: (payload: SavedConfig) => post<SavedConfig>("/api/config", payload),

  listVoices: () => jsonFetch<VoiceInfo[]>("/api/voices"),

  buildScript: (payload: {
    text: string;
    narrator_voice: string;
    source_preference: VoiceSource;
    previous: ScriptLine[];
    use_ai?: boolean;
    direct_ids?: string[];
    direct_context?: boolean;
    known_characters?: string[];
    ai?: AISettings;
  }) => post<BuildScriptResponse>("/api/narration/script", payload),

  previewLine: (line: ScriptLine, voice: VoiceSettings, voiceId: string) =>
    postForBlob("/api/narration/line", { line, voice, voice_id: voiceId }, "Could not read this line"),

  startNarration: (payload: { title: string; text: string; voice: VoiceSettings; script: ScriptLine[] }) =>
    post<NarrationStatus>("/api/narration/start", payload),
  getNarration: (id: string) => jsonFetch<NarrationStatus>(`/api/narration/${id}`),
  cancelNarration: (id: string) => post<{ cancelled: boolean }>(`/api/narration/${id}/cancel`),

  listSounds: () =>
    jsonFetch<{ music: MusicTrack[]; sfx: { path: string; label: string }[] }>("/api/narration/sounds"),
  soundUrl: (path: string) =>
    path.startsWith("builtin:")
      ? `/api/narration/sound?name=${encodeURIComponent(path.slice(8))}`
      : api.streamUrl(path),
  openAudioDialog: () => post<{ paths: string[] }>("/api/dialogs/open-audio"),
  pickFolderDialog: () => post<{ cancelled: boolean; path?: string }>("/api/dialogs/pick-folder"),

  listProjects: () => jsonFetch<ProjectSummary[]>("/api/projects"),
  createProject: (name: string, data: ProjectData) => post<Project>("/api/projects", { name, data }),
  loadProject: (id: string) => jsonFetch<Project>(`/api/projects/${id}`),
  saveProject: (id: string, body: string) =>
    jsonFetch<{ id: string; updated: number }>(`/api/projects/${id}`, { method: "PUT", body }),
  deleteProject: (id: string) => jsonFetch<{ ok: boolean }>(`/api/projects/${id}`, { method: "DELETE" }),

  importBook: async (file: File): Promise<{ title: string; chapters: { title: string; text: string }[] }> => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch("/api/import/book", { method: "POST", body: form });
    if (!res.ok) throw new Error(await readErrorDetail(res, "Could not import this book"));
    return res.json();
  },

  previewVoice: (text: string, voice: VoiceSettings) =>
    postForBlob(
      "/api/voices/preview",
      {
        text,
        voice: voice.voice,
        speed: voice.speed,
        pitch: voice.pitch,
        skip_speaker_tags: voice.skip_speaker_tags ?? true,
        normalize_novel_text: voice.normalize_novel_text ?? true,
        expressive_prosody: voice.expressive_prosody ?? true,
      },
      "Voice preview failed"
    ),

  openMediaDialog: () =>
    jsonFetch<{ cancelled: boolean; items: VideoInfo[] }>("/api/dialogs/open-media", {
      method: "POST",
    }),

  saveMp4Dialog: (title: string, chapterText: string) =>
    jsonFetch<{ cancelled: boolean; path?: string }>("/api/dialogs/save-mp4", {
      method: "POST",
      body: JSON.stringify({ title, chapter_text: chapterText }),
    }),

  uploadDroppedVideo: async (file: File, projectId: string): Promise<VideoInfo> => {
    const form = new FormData();
    form.append("file", file);
    form.append("project_id", projectId);
    const res = await fetch("/api/media/upload", { method: "POST", body: form });
    if (!res.ok) {
      throw new Error(await readErrorDetail(res, "Could not load dropped media"));
    }
    return res.json() as Promise<VideoInfo>;
  },

  streamUrl: (videoPath: string) => `/api/media/stream?path=${encodeURIComponent(videoPath)}`,

  thumbnailUrl: (videoPath: string) => `/api/media/thumbnail?path=${encodeURIComponent(videoPath)}`,

  pickEffects: (payload: { pictures: PictureStory[]; before: EffectPick[]; ai: AISettings }) =>
    post<SectionReply & { picks: EffectPick[] }>("/api/ai/pick-effects", payload),

  mediaFocus: (path: string) => jsonFetch<[number, number][]>(`/api/media/focus?path=${encodeURIComponent(path)}`),
  /** A picture with a color look applied, exactly as exported. */
  styledUrl: (path: string, look: string, strength: number, size = 1600) =>
    `/api/media/styled?path=${encodeURIComponent(path)}&look=${look}&strength=${strength.toFixed(2)}&size=${size}`,
  overlayUrl: (name: string, shape: string, still = false) =>
    `/api/media/overlay/${name}?shape=${shape}${still ? "&still=true" : ""}`,

  startRender: (payload: {
    title: string;
    text: string;
    video_path?: string | null;
    media_items: MediaTimelinePayloadItem[];
    media_fit_mode: MediaFitMode;
    media_transition: MediaTransition;
    transition_duration?: number;
    output_path: string;
    output_quality: OutputQuality;
    aspect_ratio: AspectPreset;
    voice: VoiceSettings;
    captions: CaptionSettings;
    script: ScriptLine[];
    sync_scenes: boolean;
    music: MusicSettings;
    normalize_loudness: boolean;
    burn_captions: boolean;
    export_subtitles: boolean;
    avoid_overwrite?: boolean;
  }) =>
    jsonFetch<RenderStatus>("/api/render/start", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listRenders: () => jsonFetch<RenderStatus[]>("/api/render"),
  clearFinishedRenders: () => post<{ ok: boolean }>("/api/render/clear-finished"),

  cancelRender: (jobId: string) =>
    jsonFetch<{ cancelled: boolean }>(`/api/render/${encodeURIComponent(jobId)}/cancel`, {
      method: "POST",
    }),

  openFolder: (path?: string | null) =>
    jsonFetch<{ ok: boolean }>("/api/system/open-folder", {
      method: "POST",
      body: JSON.stringify({ path: path || null }),
    }),

  openFile: (path: string) =>
    jsonFetch<{ ok: boolean }>("/api/system/open-file", {
      method: "POST",
      body: JSON.stringify({ path }),
    }),

  discoverAIModels: (payload: {
    role: "text" | "image";
    provider: string;
    base_url?: string;
    api_key?: string;
  }) =>
    jsonFetch<DiscoverModelsResponse>("/api/ai/discover-models", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  planScenes: (payload: {
    title: string;
    text: string;
    estimated_duration_sec: number;
    aspect_ratio: AspectPreset;
    ai: AISettings;
    characters: CharacterProfile[];
    script: ScriptLine[];
  }) =>
    jsonFetch<PlanScenesResponse>("/api/ai/plan-scenes", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  generateSceneImage: (payload: {
    scene_id: string;
    prompt: string;
    aspect_ratio: AspectPreset;
    ai: AISettings;
    characters: CharacterProfile[];
    seed?: number;
    project_id: string;
  }) =>
    jsonFetch<GenerateSceneImageResponse>("/api/ai/generate-image", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
