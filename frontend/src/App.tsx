import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
import { AIStudioTab } from "./components/AIStudioTab";
import { BackgroundTab } from "./components/BackgroundTab";
import { CaptionsTab } from "./components/CaptionsTab";
import { ChapterEditor } from "./components/ChapterEditor";
import { ExportDock } from "./components/ExportDock";
import { PreviewStage } from "./components/PreviewStage";
import { TopBar } from "./components/TopBar";
import { VoiceTab } from "./components/VoiceTab";
import { detectLanguage } from "./language";
import type {
  AISettings,
  AspectPreset,
  CaptionSettings,
  DetectedCharacter,
  MediaFitMode,
  MediaTimelineItem,
  MediaTransition,
  OutputQuality,
  RenderStatus,
  ScenePlanItem,
  SystemHealth,
  VideoInfo,
  VoiceInfo,
  VoiceSettings,
} from "./types";

type ControlTab = "voice" | "captions" | "background" | "ai";

const DEFAULT_AI: AISettings = {
  enabled: true,
  text_provider: "builtin",
  text_model: "builtin-novel-director",
  text_base_url: "",
  text_api_key: "",
  image_provider: "auto_free",
  image_model: "flux",
  image_base_url: "",
  image_api_key: "",
  pollinations_api_key: "",
  cf_account_id: "",
  cf_api_token: "",
  cf_model: "@cf/black-forest-labs/flux-1-schnell",
  style_preset: "anime_ln",
  custom_style: "",
};

const DEFAULT_VOICE: VoiceSettings = {
  voice: "en-US-BrianNeural",
  speed: 1.0,
  pitch: 0,
  skip_speaker_tags: true,
  normalize_novel_text: true,
  expressive_prosody: true,
  auto_cast_voices: true,
  character_voices: {},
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
  const [detectedCharacters, setDetectedCharacters] = useState<DetectedCharacter[]>([]);
  const [voiceSettings, setVoiceSettings] = useState<VoiceSettings>(DEFAULT_VOICE);
  const [captionSettings, setCaptionSettings] = useState<CaptionSettings>(DEFAULT_CAPTIONS);
  const [outputQuality, setOutputQuality] = useState<OutputQuality>("auto_1080p");
  const [aspectRatio, setAspectRatio] = useState<AspectPreset>("auto");
  const [mediaFitMode, setMediaFitMode] = useState<MediaFitMode>("loop");
  const [mediaTransition, setMediaTransition] = useState<MediaTransition>("cut");
  const [aiSettings, setAiSettings] = useState<AISettings>(DEFAULT_AI);
  const [aiScenes, setAiScenes] = useState<ScenePlanItem[]>([]);
  const [aiUsedBrain, setAiUsedBrain] = useState("Built-in Offline Director");
  const [aiPlanning, setAiPlanning] = useState(false);
  const [aiGenerating, setAiGenerating] = useState(false);
  const [aiGenProgress, setAiGenProgress] = useState<{ done: number; total: number } | null>(null);
  const [aiBusySceneId, setAiBusySceneId] = useState<string | null>(null);
  const aiCancelRef = useRef(false);
  const aiScenesRef = useRef<ScenePlanItem[]>([]);
  useEffect(() => {
    aiScenesRef.current = aiScenes;
  }, [aiScenes]);

  const detectedLang = useMemo(
    () => detectLanguage(chapterText.trim() ? chapterText : chapterTitle),
    [chapterText, chapterTitle]
  );

  const estimatedAudioSec = useMemo(() => {
    const combined = `${chapterTitle.trim()} ${chapterText.trim()}`.trim();
    if (!combined) return 0;
    const words = combined.split(/\s+/).filter(Boolean).length;
    const wpm = 155 * Math.max(0.75, voiceSettings.speed);
    return Math.max(1, Math.round((words / wpm) * 60));
  }, [chapterTitle, chapterText, voiceSettings.speed]);

  const [mediaItems, setMediaItems] = useState<MediaTimelineItem[]>([]);
  const [selectedMediaId, setSelectedMediaId] = useState<string | null>(null);
  const [pickingMedia, setPickingMedia] = useState(false);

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
        if (cfg.media_fit_mode) {
          setMediaFitMode(cfg.media_fit_mode);
        }
        if (cfg.media_transition) {
          setMediaTransition(cfg.media_transition);
        }
        if (cfg.ai_settings) {
          setAiSettings((prev) => ({ ...prev, ...cfg.ai_settings }));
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

  // Persist voice, caption, quality, aspect & timeline preferences gently
  useEffect(() => {
    if (!configLoadedRef.current) return;
    const t = window.setTimeout(() => {
      api
        .saveConfig({
          voice_settings: voiceSettings,
          caption_settings: captionSettings,
          output_quality: outputQuality,
          aspect_ratio: aspectRatio,
          media_fit_mode: mediaFitMode,
          media_transition: mediaTransition,
          ai_settings: aiSettings,
        })
        .catch(() => {});
    }, 500);
    return () => window.clearTimeout(t);
  }, [voiceSettings, captionSettings, outputQuality, aspectRatio, mediaFitMode, mediaTransition, aiSettings]);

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

  // Automatically detect dialogue characters & auto-cast voices whenever chapter text or narrator voice changes
  useEffect(() => {
    const trimmed = chapterText.trim();
    if (!trimmed) {
      setDetectedCharacters([]);
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      const sourcePref = voiceSettings.voice.startsWith("local:") ? "local" : "online";
      api
        .analyzeCast(trimmed, voiceSettings.voice, sourcePref)
        .then((res) => {
          if (!cancelled) setDetectedCharacters(res.characters || []);
        })
        .catch(() => {});
    }, 350);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [chapterText, voiceSettings.voice, voices.length]);

  const handleToggleVoicePreview = useCallback(
    async (overrideVoice?: string, sampleText?: string) => {
      if (previewVoiceState === "playing" && !overrideVoice) {
        stopVoicePreview();
        return;
      }
      if (previewVoiceState === "playing") {
        stopVoicePreview();
      }
      setToastError(null);
      setPreviewVoiceState("loading");
      try {
        const previewSource = sampleText?.trim() || chapterTitle.trim() || chapterText.slice(0, 600);
        const effVoice = overrideVoice
          ? { ...voiceSettings, voice: overrideVoice }
          : voiceSettings;
        const blob = await api.previewVoice(previewSource, effVoice);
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
    },
    [chapterText, chapterTitle, previewVoiceState, stopVoicePreview, voiceSettings]
  );

  const appendMediaInfos = useCallback((infos: VideoInfo[]) => {
    if (infos.length === 0) return;
    setToastError(null);
    const created: MediaTimelineItem[] = infos.map((info, idx) => {
      const isImg = (info.media_type ?? "video") === "image";
      return {
        id: `${Date.now()}-${idx}-${Math.random().toString(36).slice(2, 7)}`,
        info,
        duration: isImg ? 6.0 : Math.max(0.5, Number((info.duration || 6.0).toFixed(1))),
        trim_start: 0,
        trim_end: null,
        ken_burns: isImg,
      };
    });
    setMediaItems((prev) => {
      const wasEmpty = prev.length === 0;
      if (wasEmpty) {
        const first = infos[0];
        setCaptionSettings((cPrev) =>
          cPrev.preset === "karaoke"
            ? { ...cPrev, words_per_chunk: first.suggested_words_per_chunk }
            : cPrev
        );
      }
      return [...prev, ...created];
    });
    setSelectedMediaId(created[0].id);
  }, []);

  const handlePickMedia = useCallback(async () => {
    setPickingMedia(true);
    setToastError(null);
    try {
      const res = await api.openMediaDialog();
      if (!res.cancelled && res.items?.length) {
        appendMediaInfos(res.items);
      }
    } catch (err) {
      setToastError(err instanceof Error ? err.message : "Could not attach background media");
    } finally {
      setPickingMedia(false);
    }
  }, [appendMediaInfos]);

  const handleDropMedia = useCallback(
    async (files: File[]) => {
      if (files.length === 0) return;
      setPickingMedia(true);
      setToastError(null);
      try {
        const uploaded: VideoInfo[] = [];
        for (const f of files) {
          const info = await api.uploadDroppedVideo(f);
          uploaded.push(info);
        }
        appendMediaInfos(uploaded);
      } catch (err) {
        setToastError(err instanceof Error ? err.message : "Could not read dropped media");
      } finally {
        setPickingMedia(false);
      }
    },
    [appendMediaInfos]
  );

  const handleUpdateMediaItem = useCallback((id: string, patch: Partial<MediaTimelineItem>) => {
    setMediaItems((prev) => prev.map((it) => (it.id === id ? { ...it, ...patch } : it)));
  }, []);

  const handleMoveMediaItem = useCallback((id: string, dir: -1 | 1) => {
    setMediaItems((prev) => {
      const idx = prev.findIndex((it) => it.id === id);
      if (idx < 0) return prev;
      const target = idx + dir;
      if (target < 0 || target >= prev.length) return prev;
      const copy = [...prev];
      const [moved] = copy.splice(idx, 1);
      copy.splice(target, 0, moved);
      return copy;
    });
  }, []);

  const handleRemoveMediaItem = useCallback((id: string) => {
    setMediaItems((prev) => {
      const next = prev.filter((it) => it.id !== id);
      setSelectedMediaId((cur) => (cur === id ? next[0]?.id ?? null : cur));
      return next;
    });
  }, []);

  const handleClearMedia = useCallback(() => {
    setMediaItems([]);
    setSelectedMediaId(null);
  }, []);

  const handleApplyAIScenesToTimeline = useCallback(
    (items: MediaTimelineItem[], mode: "replace" | "append") => {
      if (items.length === 0) return;
      setMediaItems((prev) => (mode === "replace" ? items : [...prev, ...items]));
      setSelectedMediaId((cur) => cur || items[0].id);
      setMediaFitMode("stretch");
      if (items.length > 1) {
        setMediaTransition("crossfade");
      }
    },
    []
  );

  const syncGeneratedScenesToTimeline = useCallback(
    (list: ScenePlanItem[]) => {
      const ready = list.filter((s) => s.image_info);
      if (ready.length === 0) return;
      const timelineItems: MediaTimelineItem[] = ready.map((s) => ({
        id: `ai-${s.id}`,
        info: { ...s.image_info!, filename: `Scene ${s.index} — ${s.summary}` },
        duration: Math.max(1.5, s.duration),
        trim_start: 0,
        trim_end: null,
        ken_burns: true,
      }));
      handleApplyAIScenesToTimeline(timelineItems, "replace");
    },
    [handleApplyAIScenesToTimeline]
  );

  const handlePlanAIScenes = useCallback(async () => {
    if (!chapterText.trim()) {
      setToastError("Paste chapter text first to plan scenes.");
      return;
    }
    setToastError(null);
    setAiPlanning(true);
    try {
      const res = await api.planScenes({
        title: chapterTitle,
        text: chapterText,
        estimated_duration_sec: Math.max(8, estimatedAudioSec || 25),
        aspect_ratio: aspectRatio === "auto" ? "16:9" : aspectRatio,
        ai: aiSettings,
      });
      setAiScenes(res.scenes);
      aiScenesRef.current = res.scenes;
      setAiUsedBrain(res.used_brain);
    } catch (err) {
      setToastError(err instanceof Error ? err.message : "Scene planning failed");
    } finally {
      setAiPlanning(false);
    }
  }, [aiSettings, aspectRatio, chapterText, chapterTitle, estimatedAudioSec]);

  const handleGenerateSingleScene = useCallback(
    async (scene: ScenePlanItem) => {
      setToastError(null);
      setAiBusySceneId(scene.id);
      try {
        const res = await api.generateSceneImage({
          scene_id: scene.id,
          prompt: scene.prompt,
          aspect_ratio: aspectRatio === "auto" ? "16:9" : aspectRatio,
          ai: aiSettings,
        });
        const updated = aiScenesRef.current.map((s) =>
          s.id === scene.id
            ? { ...s, image_path: res.image_info.path, image_info: res.image_info }
            : s
        );
        setAiScenes(updated);
        aiScenesRef.current = updated;
        syncGeneratedScenesToTimeline(updated);
      } catch (err) {
        setToastError(err instanceof Error ? err.message : "Image generation failed");
      } finally {
        setAiBusySceneId(null);
      }
    },
    [aiSettings, aspectRatio, syncGeneratedScenesToTimeline]
  );

  const handleGenerateAllScenes = useCallback(async () => {
    if (aiGenerating) return;
    setToastError(null);

    let working = [...aiScenesRef.current];
    if (working.length === 0) {
      if (!chapterText.trim()) {
        setToastError("Paste chapter text first.");
        return;
      }
      setAiPlanning(true);
      try {
        const planned = await api.planScenes({
          title: chapterTitle,
          text: chapterText,
          estimated_duration_sec: Math.max(8, estimatedAudioSec || 25),
          aspect_ratio: aspectRatio === "auto" ? "16:9" : aspectRatio,
          ai: aiSettings,
        });
        working = planned.scenes;
        setAiScenes(working);
        aiScenesRef.current = working;
        setAiUsedBrain(planned.used_brain);
      } catch (err) {
        setToastError(err instanceof Error ? err.message : "Scene planning failed");
        setAiPlanning(false);
        return;
      } finally {
        setAiPlanning(false);
      }
    }

    // Resume from missing scenes if partially done; only regenerate all if every scene already has an image
    const hasMissing = working.some((s) => !s.image_info);
    if (!hasMissing) {
      working = working.map((s) => ({ ...s, image_path: null, image_info: null }));
      setAiScenes(working);
      aiScenesRef.current = working;
    }

    aiCancelRef.current = false;
    setAiGenerating(true);
    let doneCount = working.filter((s) => Boolean(s.image_info)).length;
    setAiGenProgress({ done: doneCount, total: working.length });

    for (let i = 0; i < working.length; i++) {
      if (aiCancelRef.current) break;
      const latest = aiScenesRef.current.find((x) => x.id === working[i].id);
      if (!latest) continue;
      // Skip scenes that are already generated so we ALWAYS continue cleanly where we left off!
      if (latest.image_info) continue;

      setAiBusySceneId(latest.id);
      try {
        const res = await api.generateSceneImage({
          scene_id: latest.id,
          prompt: latest.prompt,
          aspect_ratio: aspectRatio === "auto" ? "16:9" : aspectRatio,
          ai: aiSettings,
        });
        const nextList = aiScenesRef.current.map((item) =>
          item.id === latest.id
            ? { ...item, image_path: res.image_info.path, image_info: res.image_info }
            : item
        );
        setAiScenes(nextList);
        aiScenesRef.current = nextList;
        doneCount = nextList.filter((s) => Boolean(s.image_info)).length;
        setAiGenProgress({ done: doneCount, total: nextList.length });
        // Update timeline live as each scene completes!
        syncGeneratedScenesToTimeline(nextList);
      } catch (err) {
        setToastError(err instanceof Error ? err.message : `Failed on scene ${latest.index}`);
        break;
      }
    }

    setAiBusySceneId(null);
    setAiGenerating(false);
    setAiGenProgress(null);
  }, [
    aiGenerating,
    aiSettings,
    aspectRatio,
    chapterText,
    chapterTitle,
    estimatedAudioSec,
    syncGeneratedScenesToTimeline,
  ]);

  const handleStopAIGeneration = useCallback(() => {
    aiCancelRef.current = true;
  }, []);

  const handleStartRender = useCallback(async () => {
    if (mediaItems.length === 0 || !chapterText.trim()) return;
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
        video_path: mediaItems[0].info.path,
        media_items: mediaItems.map((it) => ({
          id: it.id,
          path: it.info.path,
          media_type: it.info.media_type ?? "video",
          duration: it.duration,
          trim_start: it.trim_start,
          trim_end: it.trim_end ?? null,
          ken_burns: it.ken_burns,
        })),
        media_fit_mode: mediaFitMode,
        media_transition: mediaTransition,
        transition_duration: 0.4,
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
  }, [
    aspectRatio,
    captionSettings,
    chapterText,
    chapterTitle,
    mediaFitMode,
    mediaItems,
    mediaTransition,
    outputQuality,
    stopVoicePreview,
    voiceSettings,
  ]);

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

  const canRender = Boolean(
    chapterText.trim().length > 0 && mediaItems.length > 0 && health?.ffmpeg_available !== false
  );
  const missingReason = !chapterText.trim()
    ? "Paste chapter text to begin"
    : mediaItems.length === 0
    ? "Attach a background video or image to export"
    : health && !health.ffmpeg_available
    ? "FFmpeg not detected in c:\\Notcher\\bin"
    : null;

  return (
    <div className="h-screen w-screen bg-[#0E0E10] text-zinc-50 flex flex-col overflow-hidden">
      <TopBar />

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
      <main className="flex-1 min-h-0 px-5 pt-3.5 pb-4 grid grid-cols-12 gap-4 overflow-y-auto">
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

          {/* 4-Tab Control Card (Voice | Captions | Background | AI Studio) */}
          <section className="shrink-0 bg-[#18181B] border border-zinc-800/90 rounded-2xl overflow-hidden flex flex-col">
            <div className="grid grid-cols-4 border-b border-zinc-800/90 px-2">
              {(
                [
                  { id: "voice", label: "Voice" },
                  { id: "captions", label: "Captions" },
                  { id: "background", label: "Background" },
                  { id: "ai", label: "AI Studio" },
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
                    <span className="inline-flex items-center gap-1.5">
                      <span>{tab.label}</span>
                      {tab.id === "ai" && aiGenerating && aiGenProgress && (
                        <span className="px-1.5 py-0.2 rounded-full bg-amber-500/20 text-amber-300 text-[10px] font-mono tabular-nums">
                          {aiGenProgress.done}/{aiGenProgress.total}
                        </span>
                      )}
                    </span>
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
                  detectedCharacters={detectedCharacters}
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
                  mediaItems={mediaItems}
                  selectedMediaId={selectedMediaId}
                  mediaFitMode={mediaFitMode}
                  mediaTransition={mediaTransition}
                  outputQuality={outputQuality}
                  aspectRatio={aspectRatio}
                  estimatedAudioSec={estimatedAudioSec}
                  pickingMedia={pickingMedia}
                  onSelectMedia={setSelectedMediaId}
                  onPickMedia={handlePickMedia}
                  onUpdateItem={handleUpdateMediaItem}
                  onMoveItem={handleMoveMediaItem}
                  onRemoveItem={handleRemoveMediaItem}
                  onClearMedia={handleClearMedia}
                  onChangeFitMode={setMediaFitMode}
                  onChangeTransition={setMediaTransition}
                  onChangeQuality={setOutputQuality}
                  onChangeAspect={setAspectRatio}
                />
              )}
              {activeTab === "ai" && (
                <AIStudioTab
                  chapterText={chapterText}
                  aiSettings={aiSettings}
                  scenes={aiScenes}
                  usedBrain={aiUsedBrain}
                  planning={aiPlanning}
                  generatingAll={aiGenerating}
                  genProgress={aiGenProgress}
                  busySceneId={aiBusySceneId}
                  onChangeAI={setAiSettings}
                  onChangeScenes={setAiScenes}
                  onPlanScenes={handlePlanAIScenes}
                  onGenerateOne={handleGenerateSingleScene}
                  onGenerateAll={handleGenerateAllScenes}
                  onStopGeneration={handleStopAIGeneration}
                  onApplyScenesToTimeline={handleApplyAIScenesToTimeline}
                  onError={setToastError}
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
            mediaItems={mediaItems}
            selectedMediaId={selectedMediaId}
            mediaFitMode={mediaFitMode}
            mediaTransition={mediaTransition}
            outputQuality={outputQuality}
            aspectRatio={aspectRatio}
            voiceSettings={voiceSettings}
            voiceShortLabel={voiceShortLabel}
            captions={captionSettings}
            pickingMedia={pickingMedia}
            previewVoiceState={previewVoiceState}
            onSelectMedia={setSelectedMediaId}
            onPickMedia={handlePickMedia}
            onDropMedia={handleDropMedia}
            onToggleVoicePreview={() => handleToggleVoicePreview()}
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
