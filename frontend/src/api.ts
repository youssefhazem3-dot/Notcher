import type {
  AISettings,
  AnalyzeCastResponse,
  AspectPreset,
  CaptionSettings,
  DiscoverModelsResponse,
  GenerateSceneImageResponse,
  MediaFitMode,
  MediaTimelinePayloadItem,
  MediaTransition,
  OutputQuality,
  PlanScenesResponse,
  RenderStatus,
  SavedConfig,
  SystemHealth,
  VideoInfo,
  VoiceInfo,
  VoiceSettings,
  VoiceSource,
} from "./types";

async function jsonFetch<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (body?.detail) msg = String(body.detail);
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getHealth: () => jsonFetch<SystemHealth>("/api/health"),

  getConfig: () => jsonFetch<SavedConfig>("/api/config"),

  saveConfig: (payload: {
    voice_settings?: VoiceSettings;
    caption_settings?: CaptionSettings;
    output_quality?: OutputQuality;
    aspect_ratio?: AspectPreset;
    media_fit_mode?: MediaFitMode;
    media_transition?: MediaTransition;
    ai_settings?: AISettings;
  }) =>
    jsonFetch<SavedConfig>("/api/config", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listVoices: () => jsonFetch<VoiceInfo[]>("/api/voices"),

  analyzeCast: (
    text: string,
    narratorVoice: string,
    sourcePreference?: VoiceSource
  ) =>
    jsonFetch<AnalyzeCastResponse>("/api/voices/analyze-cast", {
      method: "POST",
      body: JSON.stringify({
        text,
        narrator_voice: narratorVoice,
        source_preference: sourcePreference ?? null,
      }),
    }),

  previewVoice: async (text: string, voice: VoiceSettings): Promise<Blob> => {
    const res = await fetch("/api/voices/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        voice: voice.voice,
        speed: voice.speed,
        pitch: voice.pitch,
        skip_speaker_tags: voice.skip_speaker_tags ?? true,
        normalize_novel_text: voice.normalize_novel_text ?? true,
        expressive_prosody: voice.expressive_prosody ?? true,
      }),
    });
    if (!res.ok) {
      let msg = "Voice preview failed";
      try {
        const b = await res.json();
        if (b?.detail) msg = b.detail;
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    return res.blob();
  },

  openMediaDialog: () =>
    jsonFetch<{ cancelled: boolean; items: VideoInfo[] }>("/api/dialogs/open-media", {
      method: "POST",
    }),

  openVideoDialog: () =>
    jsonFetch<{ cancelled: boolean; video?: VideoInfo }>("/api/dialogs/open-video", {
      method: "POST",
    }),

  saveMp4Dialog: (title: string, chapterText: string) =>
    jsonFetch<{ cancelled: boolean; path?: string }>("/api/dialogs/save-mp4", {
      method: "POST",
      body: JSON.stringify({ title, chapter_text: chapterText }),
    }),

  uploadDroppedVideo: async (file: File): Promise<VideoInfo> => {
    const form = new FormData();
    form.append("file", file);
    const res = await fetch("/api/media/upload", { method: "POST", body: form });
    if (!res.ok) {
      let msg = "Could not load dropped video";
      try {
        const b = await res.json();
        if (b?.detail) msg = b.detail;
      } catch {
        // ignore
      }
      throw new Error(msg);
    }
    return res.json() as Promise<VideoInfo>;
  },

  streamUrl: (videoPath: string) => `/api/media/stream?path=${encodeURIComponent(videoPath)}`,

  thumbnailUrl: (videoPath: string) => `/api/media/thumbnail?path=${encodeURIComponent(videoPath)}`,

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
  }) =>
    jsonFetch<RenderStatus>("/api/render/start", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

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

  pingLifecycle: () => {
    fetch("/api/lifecycle/ping", { method: "POST" }).catch(() => {});
  },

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
  }) =>
    jsonFetch<GenerateSceneImageResponse>("/api/ai/generate-image", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
