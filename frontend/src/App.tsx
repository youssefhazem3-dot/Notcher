import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
import { BackgroundTab } from "./components/BackgroundTab";
import { CaptionsTab } from "./components/CaptionsTab";
import { ChapterEditor } from "./components/ChapterEditor";
import { ExportDock } from "./components/ExportDock";
import { PreviewStage } from "./components/PreviewStage";
import { TopBar } from "./components/TopBar";
import { VoiceTab } from "./components/VoiceTab";
import { detectLanguage } from "./language";
import type {
  AspectPreset,
  CaptionSettings,
  OutputQuality,
  RenderStatus,
  SystemHealth,
  VideoInfo,
  VoiceInfo,
  VoiceSettings,
} from "./types";

type ControlTab = "voice" | "captions" | "background";

const DEFAULT_VOICE: VoiceSettings = {
  voice: "en-US-BrianNeural",
  speed: 1.0,
  pitch: 0,
};

const DEFAULT_CAPTIONS: CaptionSettings = {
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
};

export default function App() {
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [chapterTitle, setChapterTitle] = useState("");
  const [chapterText, setChapterText] = useState("");
  const [activeTab, setActiveTab] = useState<ControlTab>("captions");

  const [voices, setVoices] = useState<VoiceInfo[]>([]);
  const [loadingVoices, setLoadingVoices] = useState(true);
  const [voiceSettings, setVoiceSettings] = useState<VoiceSettings>(DEFAULT_VOICE);
  const [captionSettings, setCaptionSettings] = useState<CaptionSettings>(DEFAULT_CAPTIONS);
  const [outputQuality, setOutputQuality] = useState<OutputQuality>("auto_1080p");
  const [aspectRatio, setAspectRatio] = useState<AspectPreset>("auto");

  const detectedLang = useMemo(
    () => detectLanguage(chapterText.trim() ? chapterText : chapterTitle),
    [chapterText, chapterTitle]
  );

  const [video, setVideo] = useState<VideoInfo | null>(null);
  const [pickingVideo, setPickingVideo] = useState(false);

  const [previewVoiceState, setPreviewVoiceState] = useState<"idle" | "loading" | "playing">("idle");
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlRef = useRef<string | null>(null);

  const [renderStatus, setRenderStatus] = useState<RenderStatus | null>(null);
  const eventSourceRef = useRef<EventSource | null>(null);
  const [toastError, setToastError] = useState<string | null>(null);
  const configLoadedRef = useRef(false);

  // Persistent WebSocket lifecycle connection (immune to background tab timer throttling)
  useEffect(() => {
    let closedByUnmount = false;
    let ws: WebSocket | null = null;
    let reconnectTimer: number | null = null;

    const connect = () => {
      if (closedByUnmount) return;
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      ws = new WebSocket(`${proto}//${window.location.host}/api/lifecycle/ws`);
      ws.onclose = () => {
        if (!closedByUnmount) {
          reconnectTimer = window.setTimeout(connect, 1500);
        }
      };
      ws.onerror = () => {
        ws?.close();
      };
    };

    connect();
    return () => {
      closedByUnmount = true;
      if (reconnectTimer !== null) window.clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, []);

  const refreshVoices = useCallback(async () => {
    setLoadingVoices(true);
    try {
      const list = await api.listVoices();
      setVoices(list);
    } catch (err) {
      setToastError(err instanceof Error ? err.message : "Could not load voices");
    } finally {
      setLoadingVoices(false);
    }
  }, []);

  // Initial load: health, saved preferences, voices
  useEffect(() => {
    api.getHealth().then(setHealth).catch(() => {});

    api
      .getConfig()
      .then((cfg) => {
        if (cfg.voice_settings) {
          setVoiceSettings((prev) => ({ ...prev, ...cfg.voice_settings }));
        }
        if (cfg.caption_settings) {
          setCaptionSettings((prev) => ({ ...prev, ...cfg.caption_settings }));
        }
        if (cfg.output_quality) {
          setOutputQuality(cfg.output_quality);
        }
        if (cfg.aspect_ratio) {
          setAspectRatio(cfg.aspect_ratio);
        }
      })
      .catch(() => {})
      .finally(() => {
        configLoadedRef.current = true;
      });

    refreshVoices();
  }, [refreshVoices]);

  // Automatically reload Online Edge TTS voices if internet reconnects while Notcher is open
  useEffect(() => {
    const handleOnline = () => {
      refreshVoices();
    };
    window.addEventListener("online", handleOnline);
    return () => window.removeEventListener("online", handleOnline);
  }, [refreshVoices]);

  // Persist voice, caption, quality & aspect preferences gently
  useEffect(() => {
    if (!configLoadedRef.current) return;
    const t = window.setTimeout(() => {
      api
        .saveConfig({
          voice_settings: voiceSettings,
          caption_settings: captionSettings,
          output_quality: outputQuality,
          aspect_ratio: aspectRatio,
        })
        .catch(() => {});
    }, 500);
    return () => window.clearTimeout(t);
  }, [voiceSettings, captionSettings, outputQuality, aspectRatio]);

  const stopVoicePreview = useCallback(() => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current = null;
    }
    if (audioUrlRef.current) {
      URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = null;
    }
    setPreviewVoiceState("idle");
  }, []);

  const handleToggleVoicePreview = useCallback(async () => {
    if (previewVoiceState === "playing") {
      stopVoicePreview();
      return;
    }
    setToastError(null);
    setPreviewVoiceState("loading");
    try {
      const previewSource = chapterTitle.trim() || chapterText.slice(0, 600);
      const blob = await api.previewVoice(previewSource, voiceSettings);
      const url = URL.createObjectURL(blob);
      audioUrlRef.current = url;
      const audio = new Audio(url);
      audioRef.current = audio;
      audio.onended = () => stopVoicePreview();
      audio.onerror = () => stopVoicePreview();
      setPreviewVoiceState("playing");
      await audio.play();
    } catch (err) {
      stopVoicePreview();
      setToastError(err instanceof Error ? err.message : "Voice preview failed");
    }
  }, [chapterText, chapterTitle, previewVoiceState, stopVoicePreview, voiceSettings]);

  const applyAttachedVideo = useCallback((info: VideoInfo) => {
    setVideo(info);
    setToastError(null);
    // Automatically tune default chunk size gently for the attached video's orientation if in karaoke
    setCaptionSettings((prev) =>
      prev.preset === "karaoke"
        ? { ...prev, words_per_chunk: info.suggested_words_per_chunk }
        : prev
    );
  }, []);

  const handlePickVideo = useCallback(async () => {
    setPickingVideo(true);
    setToastError(null);
    try {
      const res = await api.openVideoDialog();
      if (!res.cancelled && res.video) {
        applyAttachedVideo(res.video);
      }
    } catch (err) {
      setToastError(err instanceof Error ? err.message : "Could not attach video");
    } finally {
      setPickingVideo(false);
    }
  }, [applyAttachedVideo]);

  const handleDropVideo = useCallback(
    async (file: File) => {
      setPickingVideo(true);
      setToastError(null);
      try {
        const info = await api.uploadDroppedVideo(file);
        applyAttachedVideo(info);
      } catch (err) {
        setToastError(err instanceof Error ? err.message : "Could not read dropped video");
      } finally {
        setPickingVideo(false);
      }
    },
    [applyAttachedVideo]
  );

  const handleStartRender = useCallback(async () => {
    if (!video || !chapterText.trim()) return;
    setToastError(null);
    stopVoicePreview();

    try {
      // Prompt native Windows Save As dialog on every render (using title for filename when present)
      const saveChoice = await api.saveMp4Dialog(chapterTitle, chapterText);
      if (saveChoice.cancelled || !saveChoice.path) {
        return;
      }

      const initialStatus = await api.startRender({
        title: chapterTitle,
        text: chapterText,
        video_path: video.path,
        output_path: saveChoice.path,
        output_quality: outputQuality,
        aspect_ratio: aspectRatio,
        voice: voiceSettings,
        captions: captionSettings,
      });
      setRenderStatus(initialStatus);

      if (eventSourceRef.current) {
        eventSourceRef.current.close();
      }
      const es = new EventSource(`/api/render/${encodeURIComponent(initialStatus.job_id)}/events`);
      eventSourceRef.current = es;

      es.onmessage = (evt) => {
        try {
          const next = JSON.parse(evt.data) as RenderStatus;
          setRenderStatus(next);
          if (next.state === "done" || next.state === "cancelled" || next.state === "error") {
            es.close();
            eventSourceRef.current = null;
          }
        } catch {
          // ignore parse glitches
        }
      };

      es.onerror = () => {
        es.close();
        eventSourceRef.current = null;
      };
    } catch (err) {
      setToastError(err instanceof Error ? err.message : "Could not start render");
    }
  }, [aspectRatio, captionSettings, chapterText, chapterTitle, outputQuality, stopVoicePreview, video, voiceSettings]);

  const handleCancelRender = useCallback(async () => {
    if (!renderStatus?.job_id) return;
    try {
      await api.cancelRender(renderStatus.job_id);
    } catch {
      // ignore
    }
  }, [renderStatus?.job_id]);

  const voiceShortLabel = useMemo(() => {
    const found = voices.find((v) => v.short_name === voiceSettings.voice);
    if (found) {
      const base = found.display_name.split("—")[0].trim();
      return found.source === "local" ? `${base} (Local)` : `${base} Neural`;
    }
    if (voiceSettings.voice.startsWith("local:")) {
      const slug = voiceSettings.voice.split(":").pop() || "Local";
      return `${slug} (Local)`;
    }
    const fallback = voiceSettings.voice.split("-").pop()?.replace("Neural", "") || "Brian";
    return `${fallback} Neural`;
  }, [voices, voiceSettings.voice]);

  const canRender = Boolean(chapterText.trim().length > 0 && video && health?.ffmpeg_available !== false);
  const missingReason = !chapterText.trim()
    ? "Paste chapter text to begin"
    : !video
    ? "Attach a background video to export"
    : health && !health.ffmpeg_available
    ? "FFmpeg not detected in c:\\Notcher\\bin"
    : null;

  return (
    <div className="h-screen w-screen bg-[#0E0E10] text-zinc-50 flex flex-col overflow-hidden">
      <TopBar
        video={video}
        aspectRatio={aspectRatio}
        outputQuality={outputQuality}
        onOpenFolder={() => api.openFolder(renderStatus?.output_path || health?.last_save_dir)}
      />

      {toastError && (
        <div className="mx-6 mt-3 px-3.5 py-2 rounded-xl bg-rose-500/12 border border-rose-500/30 text-xs text-rose-200 flex items-center justify-between shrink-0">
          <span>{toastError}</span>
          <button
            type="button"
            onClick={() => setToastError(null)}
            className="text-rose-300 hover:text-rose-100 ml-4 cursor-pointer"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Main 2-Column Concept B Studio Workspace */}
      <main className="flex-1 min-h-0 px-5 py-3.5 grid grid-cols-12 gap-4 overflow-y-auto">
        {/* Left Column */}
        <div className="col-span-5 min-h-0 flex flex-col gap-3">
          <ChapterEditor
            title={chapterTitle}
            text={chapterText}
            speed={voiceSettings.speed}
            detectedLang={detectedLang}
            onChangeTitle={setChapterTitle}
            onChange={setChapterText}
          />

          {/* 3-Tab Control Card (Voice | Captions | Background) */}
          <section className="shrink-0 bg-[#18181B] border border-zinc-800/90 rounded-2xl overflow-hidden flex flex-col">
            <div className="grid grid-cols-3 border-b border-zinc-800/90 px-2">
              {(
                [
                  { id: "voice", label: "Voice" },
                  { id: "captions", label: "Captions" },
                  { id: "background", label: "Background" },
                ] as { id: ControlTab; label: string }[]
              ).map((tab) => {
                const active = activeTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setActiveTab(tab.id)}
                    className={`relative py-2.5 text-[13px] font-medium transition-colors cursor-pointer ${
                      active ? "text-amber-400" : "text-zinc-400 hover:text-zinc-200"
                    }`}
                  >
                    {tab.label}
                    {active && (
                      <span className="absolute left-3 right-3 bottom-0 h-[2px] rounded-full bg-amber-500" />
                    )}
                  </button>
                );
              })}
            </div>

            <div className="p-3.5">
              {activeTab === "captions" && (
                <CaptionsTab
                  settings={captionSettings}
                  detectedLang={detectedLang}
                  onChange={setCaptionSettings}
                />
              )}
              {activeTab === "voice" && (
                <VoiceTab
                  voices={voices}
                  loadingVoices={loadingVoices}
                  detectedLang={detectedLang}
                  hasText={chapterText.trim().length > 0}
                  settings={voiceSettings}
                  previewState={previewVoiceState}
                  onChange={setVoiceSettings}
                  onTogglePreview={handleToggleVoicePreview}
                  onRefreshVoices={refreshVoices}
                />
              )}
              {activeTab === "background" && (
                <BackgroundTab
                  video={video}
                  outputQuality={outputQuality}
                  aspectRatio={aspectRatio}
                  pickingVideo={pickingVideo}
                  onChangeQuality={setOutputQuality}
                  onChangeAspect={setAspectRatio}
                  onPickVideo={handlePickVideo}
                />
              )}
            </div>
          </section>
        </div>

        {/* Right Column (~52% -> 7 cols) */}
        <div className="col-span-7 min-h-0 flex flex-col gap-3.5">
          <PreviewStage
            chapterTitle={chapterTitle}
            chapterText={chapterText}
            detectedLang={detectedLang}
            video={video}
            outputQuality={outputQuality}
            aspectRatio={aspectRatio}
            voiceSettings={voiceSettings}
            voiceShortLabel={voiceShortLabel}
            captions={captionSettings}
            pickingVideo={pickingVideo}
            previewVoiceState={previewVoiceState}
            onPickVideo={handlePickVideo}
            onDropVideo={handleDropVideo}
            onToggleVoicePreview={handleToggleVoicePreview}
          />

          <ExportDock
            health={health}
            canRender={canRender}
            missingReason={missingReason}
            renderStatus={renderStatus}
            onStartRender={handleStartRender}
            onCancelRender={handleCancelRender}
            onOpenOutputFile={(p) => api.openFile(p)}
            onOpenOutputFolder={(p) => api.openFolder(p)}
          />
        </div>
      </main>
    </div>
  );
}
