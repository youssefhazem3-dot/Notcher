import type {
  AspectPreset,
  CaptionSettings,
  OutputQuality,
  RenderStatus,
  SavedConfig,
  SystemHealth,
  VideoInfo,
  VoiceInfo,
  VoiceSettings,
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
  }) =>
    jsonFetch<SavedConfig>("/api/config", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listVoices: () => jsonFetch<VoiceInfo[]>("/api/voices"),

  previewVoice: async (text: string, voice: VoiceSettings): Promise<Blob> => {
    const res = await fetch("/api/voices/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text,
        voice: voice.voice,
        speed: voice.speed,
        pitch: voice.pitch,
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
    video_path: string;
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
};
