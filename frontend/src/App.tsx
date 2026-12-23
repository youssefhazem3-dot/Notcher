import { useCallback, useEffect, useMemo, useRef, useState, type SetStateAction } from "react";
import { api } from "./api";
import { AIStudioTab } from "./components/AIStudioTab";
import { BackgroundTab } from "./components/BackgroundTab";
import { CaptionsTab } from "./components/CaptionsTab";
import { CastTab } from "./components/CastTab";
import { ChapterEditor } from "./components/ChapterEditor";
import { ExportDock } from "./components/ExportDock";
import { MusicTab } from "./components/MusicTab";
import { PreviewStage } from "./components/PreviewStage";
import { ProjectMenu, type SaveState } from "./components/ProjectMenu";
import { ScriptTab } from "./components/ScriptTab";
import { TopBar } from "./components/TopBar";
import { VoiceTab } from "./components/VoiceTab";
import { detectLanguage } from "./language";
import {
  DEFAULT_CAPTIONS,
  DEFAULT_EXPORT,
  DEFAULT_MUSIC,
  DEFAULT_VOICE,
  completeProject,
  extendAutoCast,
  newChapter,
  withCast,
} from "./project";
import { useRenderQueue } from "./useRenderQueue";
import { defaultEffects, effectsOf, matchStory, pictureStories, surprise } from "./utils/effects";
import { runInSections } from "./utils/sections";
import { estimateNarrationSeconds, scenesToTimelineItems } from "./utils/media";
import { castColors, isExpressiveVoice, paragraphMapper, profilesInScene, voiceSourceOf } from "./utils/story";
import type {
  AISettings,
  AspectPreset,
  CaptionPresetEntry,
  CaptionSettings,
  Chapter,
  CharacterProfile,
  DetectedCharacter,
  ExportOptions,
  MediaFitMode,
  MediaTimelineItem,
  MediaTransition,
  MusicSettings,
  MusicTrack,
  NarrationStatus,
  PictureEffects,
  OutputQuality,
  Project,
  ProjectData,
  ProjectSummary,
  ScenePlanItem,
  ScriptLine,
  SystemHealth,
  TTSEngineSettings,
  VideoInfo,
  VisualStylePreset,
  VoiceInfo,
  VoiceSettings,
} from "./types";

type ControlTab = "script" | "voice" | "cast" | "captions" | "background" | "music" | "ai";

const TABS: { id: ControlTab; label: string }[] = [
  { id: "script", label: "Script" },
  { id: "voice", label: "Voice" },
  { id: "cast", label: "Cast" },
  { id: "captions", label: "Captions" },
  { id: "background", label: "Visuals" },
  { id: "music", label: "Music" },
  { id: "ai", label: "AI Studio" },
];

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

const DEFAULT_ENGINES: TTSEngineSettings = {
  gemini_api_key: "",
  gemini_model: "gemini-3.8-flash-tts",
  chatterbox_url: "",
};

const PORTRAIT_STYLE: Record<VisualStylePreset, string> = {
  anime_ln: "anime light novel illustration, clean line art",
  dark_fantasy: "dark fantasy painting, dramatic light",
  cinematic: "cinematic film still, natural light",
  manga_ink: "black and white manga ink drawing",
  watercolor: "soft watercolor illustration",
  custom: "",
};

const message = (err: unknown, fallback: string) => (err instanceof Error ? err.message : fallback);
const sleep = (ms: number) => new Promise((r) => window.setTimeout(r, ms));

export default function App() {
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [toastError, setToastError] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<ControlTab>("script");

  // ---- Everything saved with the novel
  const [project, setProject] = useState<{ id: string; name: string } | null>(null);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [saveState, setSaveState] = useState<SaveState>("saved");
  const [projectBusy, setProjectBusy] = useState(true);
  const [chapters, setChapters] = useState<Chapter[]>(() => [newChapter()]);
  const [chapterId, setChapterId] = useState(() => chapters[0].id);
  const [voiceSettings, setVoiceSettings] = useState<VoiceSettings>(DEFAULT_VOICE);
  const [autoCast, setAutoCast] = useState<Record<string, string>>({});
  const [captionSettings, setCaptionSettings] = useState<CaptionSettings>(DEFAULT_CAPTIONS);
  const [music, setMusic] = useState<MusicSettings>(DEFAULT_MUSIC);
  const [profiles, setProfiles] = useState<CharacterProfile[]>([]);
  const [aspectRatio, setAspectRatio] = useState<AspectPreset>("auto");
  const [mediaFitMode, setMediaFitMode] = useState<MediaFitMode>("loop");
  const [mediaTransition, setMediaTransition] = useState<MediaTransition>("cut");
  const [transitionSec, setTransitionSec] = useState(0.6);
  const [syncScenes, setSyncScenes] = useState(true);
  const [seed, setSeed] = useState(1);

  // ---- Settings shared by every novel
  const [outputQuality, setOutputQuality] = useState<OutputQuality>("auto_1080p");
  const [aiSettings, setAiSettings] = useState<AISettings>(DEFAULT_AI);
  const [engines, setEngines] = useState<TTSEngineSettings>(DEFAULT_ENGINES);
  const [captionStyles, setCaptionStyles] = useState<CaptionPresetEntry[]>([]);
  const [exportOptions, setExportOptions] = useState<ExportOptions>(DEFAULT_EXPORT);

  // ---- The open chapter
  const chapter = chapters.find((c) => c.id === chapterId) ?? chapters[0];
  const { title: chapterTitle, text: chapterText, script, scenes: aiScenes, media_items: mediaItems } = chapter;
  const chapterRef = useRef(chapter);
  chapterRef.current = chapter;

  const chapterSetter = useCallback(
    <K extends "title" | "text" | "script" | "scenes" | "media_items">(key: K) =>
      (value: SetStateAction<Chapter[K]>) => {
        const id = chapterRef.current.id;
        setChapters((prev) =>
          prev.map((c) =>
            c.id !== id
              ? c
              : { ...c, [key]: typeof value === "function" ? (value as (p: Chapter[K]) => Chapter[K])(c[key]) : value }
          )
        );
      },
    []
  );
  const setChapterTitle = useMemo(() => chapterSetter("title"), [chapterSetter]);
  const setChapterText = useMemo(() => chapterSetter("text"), [chapterSetter]);
  const setScript = useMemo(() => chapterSetter("script"), [chapterSetter]);
  const setAiScenes = useMemo(() => chapterSetter("scenes"), [chapterSetter]);
  const setMediaItems = useMemo(() => chapterSetter("media_items"), [chapterSetter]);

  // ---- Voices, script and cast
  const [voices, setVoices] = useState<VoiceInfo[]>([]);
  const [loadingVoices, setLoadingVoices] = useState(true);
  const [characters, setCharacters] = useState<DetectedCharacter[]>([]);
  const [directing, setDirecting] = useState(false);
  const [pickingEffects, setPickingEffects] = useState(false);
  const [effectsNote, setEffectsNote] = useState("");
  // What every picture had before the last change to all of them
  const [effectsBefore, setEffectsBefore] = useState<Map<string, PictureEffects> | null>(null);
  const [scriptNote, setScriptNote] = useState("");
  const [scriptNonce, setScriptNonce] = useState(0);
  const [sounds, setSounds] = useState<{ music: MusicTrack[]; sfx: { path: string; label: string }[] }>({ music: [], sfx: [] });

  // ---- AI pictures
  const [aiUsedBrain, setAiUsedBrain] = useState("Built-in Offline Director");
  const [aiPlanning, setAiPlanning] = useState(false);
  const [aiGenerating, setAiGenerating] = useState(false);
  const [aiGenProgress, setAiGenProgress] = useState<{ done: number; total: number } | null>(null);
  const [aiBusySceneId, setAiBusySceneId] = useState<string | null>(null);
  const [portraitBusy, setPortraitBusy] = useState<string | null>(null);
  const aiCancelRef = useRef(false);
  const aiScenesRef = useRef<ScenePlanItem[]>([]);
  aiScenesRef.current = aiScenes;

  const [selectedMediaId, setSelectedMediaId] = useState<string | null>(null);
  const [pickingMedia, setPickingMedia] = useState(false);

  // ---- Sound previews and full narration
  const [lineAudio, setLineAudio] = useState<{ id: string; state: "loading" | "playing" } | null>(null);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const audioUrlRef = useRef<string | null>(null);
  const audioTokenRef = useRef(0);
  const [narration, setNarration] = useState<{ key: string; status: NarrationStatus } | null>(null);
  const [activeLineId, setActiveLineId] = useState<string | null>(null);
  const [seekRequest, setSeekRequest] = useState<{ lineId: string } | null>(null);

  const queue = useRenderQueue();
  const [preparingBatch, setPreparingBatch] = useState(false);

  // Work that writes into the open chapter; switching away meanwhile would lose it
  const aiReady = aiSettings.enabled && aiSettings.text_provider !== "builtin";
  const locked = directing || pickingEffects || aiPlanning || aiGenerating || aiBusySceneId !== null || pickingMedia || portraitBusy !== null;

  const effectiveVoice = useMemo(() => withCast(voiceSettings, autoCast), [voiceSettings, autoCast]);
  const colorsFor = useCallback(
    (cast: Record<string, string>) =>
      castColors([...Object.keys(cast), ...characters.map((c) => c.name), ...profiles.map((p) => p.name)], profiles),
    [characters, profiles]
  );
  const colors = useMemo(() => colorsFor(autoCast), [colorsFor, autoCast]);
  const detectedLang = useMemo(
    () => detectLanguage(chapterText.trim() ? chapterText : chapterTitle),
    [chapterText, chapterTitle]
  );

  const narrationKey = useMemo(
    () => JSON.stringify([chapterTitle, chapterText, effectiveVoice, script.map(({ id: _id, source: _s, sfx: _x, ...rest }) => rest)]),
    [chapterTitle, chapterText, effectiveVoice, script]
  );
  const narrationStale = narration?.status.state === "done" && narration.key !== narrationKey;
  const estimatedAudioSec = useMemo(
    () =>
      narration?.status.state === "done" && !narrationStale
        ? Math.round(narration.status.duration)
        : estimateNarrationSeconds(chapterTitle, chapterText, voiceSettings.speed),
    [narration, narrationStale, chapterTitle, chapterText, voiceSettings.speed]
  );

  // ------------------------------------------------------------ lifecycle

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
      setVoices(await api.listVoices());
    } catch (err) {
      setToastError(message(err, "Could not load voices"));
    } finally {
      setLoadingVoices(false);
    }
  }, []);

  // Automatically reload Online Edge TTS voices if internet reconnects while Notcher is open
  useEffect(() => {
    window.addEventListener("online", refreshVoices);
    return () => window.removeEventListener("online", refreshVoices);
  }, [refreshVoices]);

  // ------------------------------------------------------------- projects

  const data: ProjectData = {
    chapters,
    current_chapter: chapter.id,
    voice: voiceSettings,
    auto_cast: autoCast,
    captions: captionSettings,
    music,
    profiles,
    aspect_ratio: aspectRatio,
    media_fit_mode: mediaFitMode,
    media_transition: mediaTransition,
    transition_duration: transitionSec,
    sync_scenes: syncScenes,
    seed,
  };
  const liveRef = useRef<{ project: typeof project; data: ProjectData }>({ project, data });
  liveRef.current = { project, data };
  const savedRef = useRef<{ id: string; body: string } | null>(null);
  const saveChainRef = useRef<Promise<boolean>>(Promise.resolve(true));

  const serialize = () => {
    const live = liveRef.current;
    return live.project ? { id: live.project.id, body: JSON.stringify({ name: live.project.name, ...live.data }) } : null;
  };

  /** Save now if anything changed. Resolves to false when the save failed. */
  const flushSave = useCallback((): Promise<boolean> => {
    const next = serialize();
    if (!next || (savedRef.current?.id === next.id && savedRef.current.body === next.body)) return saveChainRef.current;
    setSaveState("saving");
    saveChainRef.current = saveChainRef.current
      .then(() => api.saveProject(next.id, next.body))
      .then(() => {
        savedRef.current = next;
        setSaveState("saved");
        return true;
      })
      .catch(() => {
        setSaveState("error");
        return false;
      });
    return saveChainRef.current;
  }, []);

  const openProject = useCallback((p: Project, fallback: Partial<ProjectData> = {}) => {
    const d = completeProject(p, fallback);
    setProject({ id: p.id, name: p.name });
    setChapters(d.chapters);
    setChapterId(d.current_chapter);
    setVoiceSettings(d.voice);
    setAutoCast(d.auto_cast);
    setCaptionSettings(d.captions);
    setMusic(d.music);
    setProfiles(d.profiles);
    setAspectRatio(d.aspect_ratio);
    setMediaFitMode(d.media_fit_mode);
    setMediaTransition(d.media_transition);
    setTransitionSec(d.transition_duration);
    setSyncScenes(d.sync_scenes);
    setSeed(d.seed);
    setCharacters([]);
    setNarration(null);
    setScriptNote("");
    setSelectedMediaId(d.chapters.find((c) => c.id === d.current_chapter)?.media_items[0]?.id ?? null);
    api.saveConfig({ last_project_id: p.id }).catch(() => {});
  }, []);

  // A freshly opened project counts as saved until something changes
  useEffect(() => {
    if (project && savedRef.current?.id !== project.id) {
      savedRef.current = serialize();
      setSaveState("saved");
    }
  }, [project]);

  useEffect(() => {
    if (!project) return;
    const t = window.setTimeout(flushSave, 600);
    return () => window.clearTimeout(t);
  }, [
    project, chapters, chapterId, voiceSettings, autoCast, captionSettings, music, profiles, aspectRatio, mediaFitMode,
    mediaTransition, transitionSec, syncScenes, seed, flushSave,
  ]);
  useEffect(() => {
    window.addEventListener("pagehide", flushSave);
    return () => window.removeEventListener("pagehide", flushSave);
  }, [flushSave]);

  const refreshProjects = useCallback(() => api.listProjects().then(setProjects).catch(() => {}), []);

  // Startup: shared settings, then the novel that was open last
  const startedRef = useRef(false);
  useEffect(() => {
    if (startedRef.current) return;
    startedRef.current = true;
    api.getHealth().then(setHealth).catch(() => {});
    api.listSounds().then(setSounds).catch(() => {});
    refreshVoices();
    (async () => {
      try {
        const cfg = await api.getConfig();
        if (cfg.output_quality) setOutputQuality(cfg.output_quality);
        if (cfg.ai_settings) setAiSettings((prev) => ({ ...prev, ...cfg.ai_settings }));
        if (cfg.tts_engines) setEngines((prev) => ({ ...prev, ...cfg.tts_engines }));
        if (cfg.caption_presets) setCaptionStyles(cfg.caption_presets);
        if (cfg.export_options) setExportOptions((prev) => ({ ...prev, ...cfg.export_options }));

        const list = await api.listProjects();
        setProjects(list);
        const wanted = list.find((p) => p.id === cfg.last_project_id) ?? list[0];
        if (wanted) {
          openProject(await api.loadProject(wanted.id));
        } else {
          // First run with projects: carry over the settings used so far, character voices included
          const first = completeProject({}, {
            voice: { ...DEFAULT_VOICE, ...cfg.voice_settings },
            captions: { ...DEFAULT_CAPTIONS, ...cfg.caption_settings },
            aspect_ratio: cfg.aspect_ratio,
            media_fit_mode: cfg.media_fit_mode,
            media_transition: cfg.media_transition,
          });
          openProject(await api.createProject("My novel", first));
          refreshProjects();
        }
      } catch (err) {
        setToastError(`Your novels could not be loaded, so changes will not be saved: ${message(err, "unknown error")}`);
      } finally {
        setProjectBusy(false);
      }
    })();
  }, [openProject, refreshProjects, refreshVoices]);

  // Shared settings; character voices and pronunciations belong to each novel instead
  useEffect(() => {
    if (!project) return;
    const t = window.setTimeout(() => {
      const { character_voices: _c, pronunciations: _p, ...voiceDefaults } = voiceSettings;
      api
        .saveConfig({
          voice_settings: voiceDefaults,
          caption_settings: captionSettings,
          output_quality: outputQuality,
          aspect_ratio: aspectRatio,
          media_fit_mode: mediaFitMode,
          media_transition: mediaTransition,
          ai_settings: aiSettings,
          caption_presets: captionStyles,
          export_options: exportOptions,
        })
        .catch(() => {});
    }, 500);
    return () => window.clearTimeout(t);
  }, [
    project, voiceSettings, captionSettings, outputQuality, aspectRatio, mediaFitMode, mediaTransition, aiSettings,
    captionStyles, exportOptions,
  ]);

  /** Runs a project change once the open novel is safely saved. */
  const switchProject = useCallback(
    async (action: () => Promise<void>) => {
      setToastError(null);
      setProjectBusy(true);
      try {
        if (!(await flushSave())) throw new Error("The open novel could not be saved, so it was left open.");
        await action();
        await refreshProjects();
      } catch (err) {
        setToastError(message(err, "Could not change novels"));
      } finally {
        setProjectBusy(false);
      }
    },
    [flushSave, refreshProjects]
  );

  /** A new novel starts with the current look and narrator, but none of the characters. */
  const createProject = useCallback(
    async (name: string, newChapters: Chapter[]) => {
      const d = liveRef.current.data;
      openProject(
        await api.createProject(
          name,
          completeProject({ chapters: newChapters }, {
            ...d,
            voice: { ...d.voice, character_voices: {}, pronunciations: {} },
            captions: { ...d.captions, speaker_color_map: {} },
          })
        )
      );
    },
    [openProject]
  );

  const handleImportBook = (file: File) =>
    switchProject(async () => {
      const book = await api.importBook(file);
      const imported = book.chapters.map((c) => newChapter(c.title, c.text));
      const empty = liveRef.current.data.chapters.every((c) => !c.text.trim() && c.media_items.length === 0);
      if (empty && liveRef.current.project) {
        setProject({ ...liveRef.current.project, name: book.title });
        setChapters(imported);
        setChapterId(imported[0].id);
      } else {
        await createProject(book.title, imported);
      }
    });

  const handleDeleteProject = (target: ProjectSummary) => {
    if (!window.confirm(`Delete "${target.name}"? It moves to the projects\\.trash folder.`)) return;
    switchProject(async () => {
      await api.deleteProject(target.id);
      if (target.id !== liveRef.current.project?.id) return;
      const rest = (await api.listProjects())[0];
      if (rest) openProject(await api.loadProject(rest.id));
      else await createProject("My novel", [newChapter()]);
    });
  };

  // ------------------------------------------------------------- chapters

  const selectChapter = useCallback((id: string) => {
    setChapterId(id);
    setCharacters([]);
    setNarration(null);
    setScriptNote("");
    setSelectedMediaId(liveRef.current.data.chapters.find((c) => c.id === id)?.media_items[0]?.id ?? null);
  }, []);

  const handleAddChapter = () => {
    const created = newChapter();
    setChapters((prev) => {
      const at = prev.findIndex((c) => c.id === chapterRef.current.id) + 1;
      return [...prev.slice(0, at), created, ...prev.slice(at)];
    });
    selectChapter(created.id);
  };

  const handleDeleteChapter = () => {
    const c = chapterRef.current;
    if (c.text.trim() && !window.confirm(`Delete "${c.title || "Untitled chapter"}" from this novel? This cannot be undone.`)) return;
    const at = chapters.findIndex((x) => x.id === c.id);
    selectChapter((chapters[at + 1] ?? chapters[at - 1]).id);
    setChapters((prev) => prev.filter((x) => x.id !== c.id));
  };

  // --------------------------------------------------------- script & cast

  // Rebuild the script whenever the words change; hand-made and AI choices are kept
  useEffect(() => {
    if (!chapterText.trim()) {
      setCharacters([]);
      return;
    }
    if (directing) return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      const sent = chapterRef.current.script;
      api
        .buildScript({
          text: chapterText,
          narrator_voice: voiceSettings.voice,
          source_preference: voiceSourceOf(voiceSettings.voice),
          previous: sent,
        })
        .then((res) => {
          if (cancelled) return;
          if (chapterRef.current.script !== sent) {
            setScriptNonce((n) => n + 1); // edited meanwhile: ask again with the edits
            return;
          }
          const moved = paragraphMapper(sent, res.lines);
          if (moved) {
            const shift = <T extends { paragraph_start?: number | null; paragraph_end?: number | null }>(x: T): T =>
              x.paragraph_start == null
                ? x
                : { ...x, paragraph_start: moved(x.paragraph_start), paragraph_end: moved(x.paragraph_end ?? x.paragraph_start) };
            setAiScenes((prev) => prev.map(shift));
            setMediaItems((prev) => prev.map(shift));
          }
          setScript(res.lines);
          setCharacters(res.characters);
        })
        .catch(() => {});
    }, 350);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [chapterId, chapterText, voiceSettings.voice, voices.length, scriptNonce, directing, setAiScenes, setMediaItems, setScript]);

  useEffect(() => {
    if (characters.length === 0 || voices.length === 0) return;
    setAutoCast((prev) => extendAutoCast(prev, characters, voices, voiceSettings.voice));
  }, [characters, voices, voiceSettings.voice]);

  const directRunRef = useRef(0);
  const stopDirecting = () => {
    directRunRef.current += 1;
    setDirecting(false);
    setScriptNote("Stopped. Finished lines are kept.");
  };

  /** Directs line by line in small sections, keeping each one as soon as it is done. */
  const handleDirectScript = async (startOver: boolean) => {
    const run = ++directRunRef.current;
    const stopped = () => run !== directRunRef.current;
    const waiting = chapterRef.current.script.filter((l) => l.source === "auto" || (startOver && l.source === "ai"));
    if (waiting.length === 0) return;
    const total = waiting.length;

    setToastError(null);
    setDirecting(true);
    const result = await runInSections({
      ids: waiting.map((l) => l.id), size: 45, smallest: 6, noun: "line", stopped, onNote: setScriptNote,
      send: async (ids, whole) => {
        const res = await api.buildScript({
          text: chapterText,
          narrator_voice: voiceSettings.voice,
          source_preference: voiceSourceOf(voiceSettings.voice),
          previous: chapterRef.current.script,
          use_ai: true,
          direct_ids: ids,
          direct_context: whole,
          known_characters: profiles.map((p) => p.name),
          ai: aiSettings,
        });
        if (stopped() || res.problem) return { reply: res, missed: 0 };
        if (chapterRef.current.text !== chapterText) return "Stopped because the chapter text changed.";
        const directed = new Map(res.lines.filter((l) => ids.includes(l.id)).map((l) => [l.id, l]));
        setScript((prev) =>
          prev.map((l) => {
            const next = directed.get(l.id);
            return next && next.text === l.text && l.source !== "user" ? { ...next, take: l.take } : l;
          })
        );
        setCharacters(res.characters);
        return { reply: res, missed: [...directed.values()].filter((l) => l.source === "auto").length };
      },
    });
    if (!result) return;
    setDirecting(false);
    setScriptNote(
      result.ended ||
        (result.skipped
          ? `Done. The AI skipped ${result.skipped} of ${total} lines, which keep the built-in detection. ${result.reason}`
          : `Directed by ${aiSettings.text_model}`)
    );
  };

  const updateLine = useCallback(
    (id: string, patch: Partial<ScriptLine>) =>
      setScript((prev) =>
        prev.map((l) => (l.id === id ? { ...l, ...patch, source: "take" in patch ? l.source : "user" } : l))
      ),
    [setScript]
  );

  const resetLine = (id: string) => {
    setScript((prev) => prev.map((l) => (l.id === id ? { ...l, source: "auto", take: 0 } : l)));
    setScriptNonce((n) => n + 1);
  };

  const voiceForLine = useCallback(
    (line: ScriptLine) => {
      const wanted = line.speaker?.toLowerCase();
      const hit = wanted && Object.entries(effectiveVoice.character_voices ?? {}).find(([n]) => n.toLowerCase() === wanted);
      return (hit && hit[1]) || effectiveVoice.voice;
    },
    [effectiveVoice]
  );

  const updateProfile = useCallback(
    (name: string, patch: Partial<CharacterProfile>) =>
      setProfiles((prev) =>
        prev.some((p) => p.name === name)
          ? prev.map((p) => (p.name === name ? { ...p, ...patch } : p))
          : [
              ...prev,
              { name, gender: characters.find((c) => c.name === name)?.gender ?? "unknown", look: "", color: "", ...patch },
            ]
      ),
    [characters]
  );

  // -------------------------------------------------------- sound previews

  const stopAudio = useCallback(() => {
    audioTokenRef.current += 1;
    audioRef.current?.pause();
    audioRef.current = null;
    if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
    audioUrlRef.current = null;
    setLineAudio(null);
  }, []);

  /** Play a short clip under an id; asking for the same id again stops it. */
  const playClip = useCallback(
    async (id: string, fetchClip: () => Promise<Blob>, restart = false) => {
      const same = lineAudio?.id === id;
      stopAudio();
      if (same && !restart) return;
      const token = audioTokenRef.current;
      setToastError(null);
      setLineAudio({ id, state: "loading" });
      try {
        const blob = await fetchClip();
        if (token !== audioTokenRef.current) return;
        const url = URL.createObjectURL(blob);
        audioUrlRef.current = url;
        const audio = new Audio(url);
        audioRef.current = audio;
        audio.onended = stopAudio;
        audio.onerror = stopAudio;
        setLineAudio({ id, state: "playing" });
        await audio.play();
      } catch (err) {
        if (token !== audioTokenRef.current) return;
        stopAudio();
        setToastError(message(err, "Voice preview failed"));
      }
    },
    [lineAudio, stopAudio]
  );

  const previewVoice = (voice?: string, sample?: string) =>
    playClip(
      "voice",
      () =>
        api.previewVoice(
          sample?.trim() || chapterTitle.trim() || chapterText.slice(0, 600),
          voice ? { ...voiceSettings, voice } : voiceSettings
        ),
      Boolean(voice)
    );
  const previewVoiceState = lineAudio?.id === "voice" ? lineAudio.state : "idle";

  // ------------------------------------------------------- full narration

  const narrationJobRef = useRef<string | null>(null);
  const handleNarrate = async () => {
    stopAudio();
    setToastError(null);
    const key = narrationKey;
    try {
      let status = await api.startNarration({ title: chapterTitle, text: chapterText, voice: effectiveVoice, script });
      narrationJobRef.current = status.job_id;
      setNarration({ key, status });
      while (status.state === "working") {
        await sleep(400);
        if (narrationJobRef.current !== status.job_id) return;
        status = await api.getNarration(status.job_id);
        if (narrationJobRef.current !== status.job_id) return;
        setNarration({ key, status });
      }
      if (status.state !== "done") setNarration(null);
      if (status.state === "error") setToastError(status.error || "Narration failed");
    } catch (err) {
      narrationJobRef.current = null;
      setNarration(null);
      setToastError(message(err, "Narration failed"));
    }
  };

  const handleCancelNarration = useCallback(() => {
    const id = narrationJobRef.current;
    narrationJobRef.current = null;
    setNarration(null);
    if (id) api.cancelNarration(id).catch(() => {});
  }, []);

  // Leaving a chapter ends its narration
  useEffect(() => handleCancelNarration, [chapterId, project?.id, handleCancelNarration]);

  // --------------------------------------------------------------- visuals

  const appendMediaInfos = useCallback(
    (infos: VideoInfo[]) => {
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
          ...defaultEffects(isImg),
        };
      });
      if (chapterRef.current.media_items.length === 0) {
        setCaptionSettings((prev) =>
          prev.preset === "karaoke" ? { ...prev, words_per_chunk: infos[0].suggested_words_per_chunk } : prev
        );
      }
      setMediaItems((prev) => [...prev, ...created]);
      setSelectedMediaId(created[0].id);
    },
    [setMediaItems]
  );

  const handlePickMedia = useCallback(async () => {
    setPickingMedia(true);
    setToastError(null);
    try {
      const res = await api.openMediaDialog();
      if (!res.cancelled && res.items?.length) {
        appendMediaInfos(res.items);
      }
    } catch (err) {
      setToastError(message(err, "Could not attach background media"));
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
          uploaded.push(await api.uploadDroppedVideo(f, liveRef.current.project?.id ?? ""));
        }
        appendMediaInfos(uploaded);
      } catch (err) {
        setToastError(message(err, "Could not read dropped media"));
      } finally {
        setPickingMedia(false);
      }
    },
    [appendMediaInfos]
  );

  const handleUpdateMediaItem = useCallback(
    (id: string, patch: Partial<MediaTimelineItem>) =>
      setMediaItems((prev) => prev.map((it) => (it.id === id ? { ...it, ...patch } : it))),
    [setMediaItems]
  );

  /** Changes the effects of all pictures at once, remembering the old ones for Undo. */
  const changeAllEffects = (change: (items: MediaTimelineItem[]) => MediaTimelineItem[], note: string) => {
    setEffectsBefore(new Map(chapterRef.current.media_items.map((it) => [it.id, effectsOf(it)])));
    setMediaItems(change);
    setEffectsNote(note);
  };

  const undoAllEffects = () => {
    setMediaItems((prev) => prev.map((it) => ({ ...it, ...effectsBefore?.get(it.id) })));
    setEffectsBefore(null);
    setEffectsNote("Back to the effects you had before.");
  };

  useEffect(() => {
    setEffectsBefore(null);
    setEffectsNote("");
  }, [chapterId, project?.id]);

  const effectsRunRef = useRef(0);
  const stopPickingEffects = () => {
    effectsRunRef.current += 1;
    setPickingEffects(false);
    setEffectsNote("Stopped. Pictures already done keep their new effects.");
  };

  /** The Story Brain reads what is told during each picture and chooses its effects. */
  const handlePickEffects = async () => {
    const run = ++effectsRunRef.current;
    const stopped = () => run !== effectsRunRef.current;
    const items = chapterRef.current.media_items;
    const story = new Map(pictureStories(items, shownScript).map((p) => [p.id, p]));
    // Whatever the AI skips still gets something fitting
    const spare = new Map(matchStory(items, shownScript).map((it) => [it.id, effectsOf(it)]));
    const done = new Map<string, PictureEffects>();
    const apply = (picked: Map<string, PictureEffects>) =>
      setMediaItems((prev) => prev.map((it) => ({ ...it, ...picked.get(it.id) })));

    setPickingEffects(true);
    setEffectsBefore(new Map(items.map((it) => [it.id, effectsOf(it)])));
    const result = await runInSections({
      ids: items.map((it) => it.id), size: 10, smallest: 1, noun: "picture", stopped, onNote: setEffectsNote,
      send: async (ids) => {
        const res = await api.pickEffects({
          pictures: ids.map((id) => story.get(id)!),
          before: [...done].slice(-3).map(([id, effects]) => ({ id, ...effects })),
          ai: aiSettings,
        });
        if (stopped() || res.problem) return { reply: res, missed: 0 };
        const picked = new Map(res.picks.map(({ id, ...effects }) => [id, effects]));
        picked.forEach((effects, id) => done.set(id, effects));
        apply(picked);
        return { reply: res, missed: ids.length - picked.size };
      },
    });
    if (!result) return;
    setPickingEffects(false);
    if (result.ended) {
      setEffectsNote(result.ended);
      return;
    }
    apply(new Map([...spare].filter(([id]) => !done.has(id))));
    setEffectsNote(
      result.skipped
        ? `Done. The AI skipped ${result.skipped} of ${items.length} pictures and keywords were used there instead. ${result.reason}`
        : `Chosen by ${aiSettings.text_model} for all ${items.length} pictures.`
    );
  };

  const handleMoveMediaItem = useCallback(
    (id: string, dir: -1 | 1) =>
      setMediaItems((prev) => {
        const idx = prev.findIndex((it) => it.id === id);
        const target = idx + dir;
        if (idx < 0 || target < 0 || target >= prev.length) return prev;
        // The two pictures trade places in the story too, not just in the list
        const place = (it: MediaTimelineItem, at: MediaTimelineItem) => ({
          ...it, paragraph_start: at.paragraph_start, paragraph_end: at.paragraph_end,
        });
        const copy = [...prev];
        copy[idx] = place(prev[target], prev[idx]);
        copy[target] = place(prev[idx], prev[target]);
        return copy;
      }),
    [setMediaItems]
  );

  const handleRemoveMediaItem = useCallback(
    (id: string) => {
      setMediaItems((prev) => prev.filter((it) => it.id !== id));
      setSelectedMediaId((cur) =>
        cur === id ? chapterRef.current.media_items.find((it) => it.id !== id)?.id ?? null : cur
      );
    },
    [setMediaItems]
  );

  const handleClearMedia = useCallback(() => {
    setMediaItems([]);
    setSelectedMediaId(null);
  }, [setMediaItems]);

  const handleApplyAIScenesToTimeline = useCallback(
    (items: MediaTimelineItem[], mode: "replace" | "append") => {
      if (items.length === 0) return;
      setMediaItems((prev) => {
        if (mode === "append") return [...prev, ...items];
        // A redrawn picture keeps the effects chosen for it
        return items.map((it) => {
          const old = prev.find((p) => p.id === it.id);
          if (!old) return it;
          return { ...it, ...effectsOf(old) };
        });
      });
      setSelectedMediaId((cur) => cur || items[0].id);
      setMediaFitMode("stretch");
      if (items.length > 1) {
        setMediaTransition((cur) => (cur === "cut" ? "crossfade" : cur));
      }
    },
    [setMediaItems]
  );

  const commitScenes = useCallback(
    (list: ScenePlanItem[]) => {
      aiScenesRef.current = list;
      setAiScenes(list);
    },
    [setAiScenes]
  );

  const handlePlanAIScenes = useCallback(async (): Promise<ScenePlanItem[] | null> => {
    if (!chapterText.trim()) {
      setToastError("Paste chapter text first to plan scenes.");
      return null;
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
        characters: profiles,
        script,
      });
      // Remember how the AI pictured everyone, so later chapters draw them the same way
      for (const [name, look] of Object.entries(res.character_looks)) {
        const known = profiles.find((p) => p.name.toLowerCase() === name.toLowerCase());
        if (!known?.look.trim()) updateProfile(known?.name ?? name, { look: look.slice(0, 600) });
      }
      commitScenes(res.scenes);
      setAiUsedBrain(res.used_brain);
      return res.scenes;
    } catch (err) {
      setToastError(message(err, "Scene planning failed"));
      return null;
    } finally {
      setAiPlanning(false);
    }
  }, [aiSettings, aspectRatio, chapterText, chapterTitle, commitScenes, estimatedAudioSec, profiles, script, updateProfile]);

  const generateAndApplyScene = useCallback(
    async (scene: ScenePlanItem): Promise<ScenePlanItem[]> => {
      const live = liveRef.current;
      const res = await api.generateSceneImage({
        scene_id: scene.id,
        prompt: scene.prompt,
        aspect_ratio: aspectRatio === "auto" ? "16:9" : aspectRatio,
        ai: aiSettings,
        characters: profilesInScene(scene, live.data.profiles),
        // Repeatable for a first picture; asking again should give a different one
        seed: scene.image_info ? undefined : ((seed + scene.index) % 999_998) + 1,
        project_id: live.project?.id ?? "",
      });
      const updated = aiScenesRef.current.map((s) =>
        s.id === scene.id ? { ...s, image_path: res.image_info.path, image_info: res.image_info } : s
      );
      commitScenes(updated);
      handleApplyAIScenesToTimeline(scenesToTimelineItems(updated), "replace");
      return updated;
    },
    [aiSettings, aspectRatio, commitScenes, handleApplyAIScenesToTimeline, seed]
  );

  const handleGenerateSingleScene = useCallback(
    async (scene: ScenePlanItem) => {
      setToastError(null);
      setAiBusySceneId(scene.id);
      try {
        await generateAndApplyScene(scene);
      } catch (err) {
        setToastError(message(err, "Image generation failed"));
      } finally {
        setAiBusySceneId(null);
      }
    },
    [generateAndApplyScene]
  );

  const handleGenerateAllScenes = useCallback(async () => {
    if (aiGenerating) return;
    setToastError(null);

    let working = [...aiScenesRef.current];
    if (working.length === 0) {
      const planned = await handlePlanAIScenes();
      if (!planned || planned.length === 0) return;
      working = planned;
    }

    // Resume from missing scenes if partially done; only regenerate all if every scene already has an image
    const hasMissing = working.some((s) => !s.image_info);
    const redo = new Set(hasMissing ? [] : working.map((s) => s.id));

    aiCancelRef.current = false;
    setAiGenerating(true);
    let doneCount = working.filter((s) => s.image_info && !redo.has(s.id)).length;
    setAiGenProgress({ done: doneCount, total: working.length });

    for (const planned of working) {
      if (aiCancelRef.current) break;
      const latest = aiScenesRef.current.find((x) => x.id === planned.id);
      if (!latest || (latest.image_info && !redo.has(latest.id))) continue;

      setAiBusySceneId(latest.id);
      try {
        await generateAndApplyScene(latest);
        doneCount += 1;
        setAiGenProgress({ done: doneCount, total: working.length });
      } catch (err) {
        setToastError(message(err, `Failed on scene ${latest.index}`));
        break;
      }
    }

    setAiBusySceneId(null);
    setAiGenerating(false);
    setAiGenProgress(null);
  }, [aiGenerating, generateAndApplyScene, handlePlanAIScenes]);

  const handleMakePortrait = async (name: string) => {
    const profile = profiles.find((p) => p.name === name);
    if (!profile) return;
    setToastError(null);
    setPortraitBusy(name);
    try {
      const style = aiSettings.style_preset === "custom" ? aiSettings.custom_style : PORTRAIT_STYLE[aiSettings.style_preset];
      const res = await api.generateSceneImage({
        scene_id: "portrait",
        prompt: `Character portrait of one person: ${profile.look.trim()}. Upper body, facing the viewer, plain background. ${style}`,
        aspect_ratio: "1:1",
        ai: aiSettings,
        characters: [],
        project_id: project?.id ?? "",
      });
      updateProfile(name, { reference_image: res.image_info.path });
    } catch (err) {
      setToastError(message(err, "Portrait failed"));
    } finally {
      setPortraitBusy(null);
    }
  };

  const handlePickPortrait = async (name: string) => {
    try {
      const res = await api.openMediaDialog();
      const image = res.items?.find((i) => i.media_type === "image");
      if (image) updateProfile(name, { reference_image: image.path });
      else if (!res.cancelled) setToastError("Choose an image file for a character picture.");
    } catch (err) {
      setToastError(message(err, "Could not open the picture"));
    }
  };

  // ---------------------------------------------------------------- render

  const renderPayload = (c: Chapter, outputPath: string, cast: Record<string, string>) => ({
    title: c.title,
    text: c.text,
    video_path: c.media_items[0].info.path,
    media_items: c.media_items.map((it) => ({
      id: it.id,
      path: it.info.path,
      media_type: it.info.media_type ?? "video",
      duration: it.duration,
      trim_start: it.trim_start,
      trim_end: it.trim_end ?? null,
      motion: it.motion,
      motion_strength: it.motion_strength,
      look: it.look,
      overlay: it.overlay,
      fx_strength: it.fx_strength,
      paragraph_start: it.paragraph_start ?? null,
      paragraph_end: it.paragraph_end ?? null,
    })),
    media_fit_mode: mediaFitMode,
    media_transition: mediaTransition,
    transition_duration: transitionSec,
    output_path: outputPath,
    output_quality: outputQuality,
    aspect_ratio: aspectRatio,
    voice: withCast(voiceSettings, cast),
    captions: { ...captionSettings, speaker_color_map: colorsFor(cast) },
    script: c.script,
    sync_scenes: syncScenes,
    music,
    ...exportOptions,
  });

  const handleStartRender = async () => {
    if (mediaItems.length === 0 || !chapterText.trim()) return;
    setToastError(null);
    stopAudio();
    try {
      // Prompt native Windows Save As dialog on every render (using title for filename when present)
      const saveChoice = await api.saveMp4Dialog(chapterTitle, chapterText);
      if (saveChoice.cancelled || !saveChoice.path) return;
      await api.startRender(renderPayload(chapter, saveChoice.path, autoCast));
      queue.refresh();
    } catch (err) {
      setToastError(message(err, "Could not start render"));
    }
  };

  const handleRenderChapters = async (ids: string[]) => {
    setToastError(null);
    setPreparingBatch(true);
    try {
      const folder = await api.pickFolderDialog();
      if (folder.cancelled || !folder.path) return;
      let cast = autoCast;
      for (const id of ids) {
        const index = chapters.findIndex((c) => c.id === id);
        const c = chapters[index];
        // Settle the cast in reading order, so nobody changes voice between chapters
        const res = await api.buildScript({
          text: c.text,
          narrator_voice: voiceSettings.voice,
          source_preference: voiceSourceOf(voiceSettings.voice),
          previous: c.script,
        });
        cast = extendAutoCast(cast, res.characters, voices, voiceSettings.voice);
        const name = (c.title.trim() || "Chapter").replace(/[<>:"/\\|?*\u0000-\u001f]/g, " ").replace(/\s+/g, " ").slice(0, 80);
        const file = `${folder.path.replace(/[\\/]+$/, "")}\\${String(index + 1).padStart(2, "0")} - ${name.replace(/[. ]+$/, "")}.mp4`;
        await api.startRender({ ...renderPayload({ ...c, script: res.lines }, file, cast), avoid_overwrite: true });
        queue.refresh();
      }
      setAutoCast(cast);
    } catch (err) {
      setToastError(message(err, "Could not queue the chapters"));
    } finally {
      setPreparingBatch(false);
    }
  };

  const voiceShortLabel = useMemo(() => {
    const found = voices.find((v) => v.short_name === voiceSettings.voice);
    if (found) {
      const base = found.display_name.split("—")[0].trim();
      return found.source === "local" ? `${base} (Local)` : found.source === "expressive" ? base : `${base} Neural`;
    }
    if (voiceSourceOf(voiceSettings.voice) !== "online") {
      return voiceSettings.voice.split(":").pop() || "Voice";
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

  const speakers = [...new Set([...characters.map((c) => c.name), ...profiles.map((p) => p.name)])];
  const narrationDone = narration?.status.state === "done";
  const shownScript = chapterText.trim() ? script : [];

  return (
    <div className="h-screen w-screen bg-[#0E0E10] text-zinc-50 flex flex-col overflow-hidden">
      <TopBar>
        <ProjectMenu
          current={project}
          projects={projects}
          saveState={saveState}
          busy={projectBusy || locked || preparingBatch}
          onOpen={(id) => switchProject(async () => openProject(await api.loadProject(id)))}
          onCreate={() => switchProject(() => createProject("Untitled novel", [newChapter()]))}
          onRename={(name) => project && setProject({ ...project, name })}
          onDelete={handleDeleteProject}
          onImport={handleImportBook}
        />
      </TopBar>

      {toastError && (
        <div role="alert" className="mx-6 mt-3 px-3.5 py-2 rounded-xl bg-rose-500/12 border border-rose-500/30 text-xs text-rose-200 flex items-center justify-between shrink-0">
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
            chapters={chapters}
            chapterId={chapter.id}
            locked={locked || projectBusy}
            onSelectChapter={selectChapter}
            onAddChapter={handleAddChapter}
            onDeleteChapter={handleDeleteChapter}
            title={chapterTitle}
            text={chapterText}
            speed={voiceSettings.speed}
            detectedLang={detectedLang}
            onChangeTitle={setChapterTitle}
            onChange={setChapterText}
          />

          {/* Control Card */}
          <section className="shrink-0 bg-[#18181B] border border-zinc-800/90 rounded-2xl overflow-hidden flex flex-col">
            <div className="flex border-b border-zinc-800/90 px-1.5">
              {TABS.map((tab) => {
                const active = activeTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setActiveTab(tab.id)}
                    className={`relative flex-auto px-1 py-2.5 text-[12.5px] font-medium whitespace-nowrap transition-colors cursor-pointer ${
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
                    {active && <span className="absolute left-2 right-2 bottom-0 h-[2px] rounded-full bg-amber-500" />}
                  </button>
                );
              })}
            </div>

            <div className="p-3.5">
              {activeTab === "script" && (
                <ScriptTab
                  lines={shownScript}
                  speakers={speakers}
                  colors={colors}
                  sfx={sounds.sfx}
                  directing={directing}
                  aiReady={aiReady}
                  note={scriptNote}
                  activeLineId={activeLineId}
                  audio={lineAudio}
                  canRetake={(line) => isExpressiveVoice(voiceForLine(line))}
                  canSeek={narrationDone && !narrationStale}
                  onDirect={handleDirectScript}
                  onStopDirecting={stopDirecting}
                  onChangeLine={updateLine}
                  onResetLine={resetLine}
                  onPlayLine={(line) =>
                    playClip(line.id, () => api.previewLine(line, effectiveVoice, voiceForLine(line)))
                  }
                  onSeek={(lineId) => {
                    stopAudio();
                    setSeekRequest({ lineId });
                  }}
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
                  engines={engines}
                  onSaveEngines={async (next) => {
                    try {
                      await api.saveConfig({ tts_engines: next });
                      setEngines(next);
                      await refreshVoices();
                    } catch (err) {
                      setToastError(message(err, "Could not save the voice connection"));
                    }
                  }}
                  onChange={setVoiceSettings}
                  onTogglePreview={previewVoice}
                  onRefreshVoices={refreshVoices}
                />
              )}
              {activeTab === "cast" && (
                <CastTab
                  characters={characters}
                  profiles={profiles}
                  colors={colors}
                  voices={voices}
                  settings={voiceSettings}
                  castVoices={effectiveVoice.character_voices ?? {}}
                  previewLoading={lineAudio?.state === "loading"}
                  portraitBusy={portraitBusy}
                  aiEnabled={aiSettings.enabled}
                  onChangeSettings={setVoiceSettings}
                  onChangeProfile={updateProfile}
                  onRemoveProfile={(name) => setProfiles((prev) => prev.filter((p) => p.name !== name))}
                  onRecast={() => setAutoCast(extendAutoCast({}, characters, voices, voiceSettings.voice))}
                  onPreview={previewVoice}
                  onMakePortrait={handleMakePortrait}
                  onPickPortrait={handlePickPortrait}
                />
              )}
              {activeTab === "captions" && (
                <CaptionsTab
                  settings={captionSettings}
                  detectedLang={detectedLang}
                  onChange={setCaptionSettings}
                  savedStyles={captionStyles}
                  onChangeSavedStyles={setCaptionStyles}
                  exportOptions={exportOptions}
                  onChangeExport={setExportOptions}
                />
              )}
              {activeTab === "background" && (
                <BackgroundTab
                  mediaItems={mediaItems}
                  selectedMediaId={selectedMediaId}
                  mediaFitMode={mediaFitMode}
                  mediaTransition={mediaTransition}
                  transitionSec={transitionSec}
                  onChangeTransitionSec={setTransitionSec}
                  aiReady={aiReady}
                  pickingEffects={pickingEffects}
                  effectsNote={effectsNote}
                  onPickEffects={handlePickEffects}
                  onStopPicking={stopPickingEffects}
                  onMatchStory={() =>
                    changeAllEffects((items) => matchStory(items, shownScript), "Matched to the words and emotions of the story.")
                  }
                  onRandomEffects={() => changeAllEffects(surprise, "Random effects on every picture. Click again for another mix.")}
                  onCopyEffects={(from) =>
                    changeAllEffects((items) => items.map((it) => ({ ...it, ...effectsOf(from) })), "Every picture now has the same effects.")
                  }
                  onUndoEffects={effectsBefore && !pickingEffects ? undoAllEffects : undefined}
                  outputQuality={outputQuality}
                  aspectRatio={aspectRatio}
                  estimatedAudioSec={estimatedAudioSec}
                  syncScenes={syncScenes}
                  onChangeSync={setSyncScenes}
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
              {activeTab === "music" && (
                <MusicTab
                  music={music}
                  builtin={sounds.music}
                  sfxCount={shownScript.filter((l) => l.sfx).length}
                  exportOptions={exportOptions}
                  onChange={setMusic}
                  onChangeExport={setExportOptions}
                  onError={setToastError}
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
                  onStopGeneration={() => {
                    aiCancelRef.current = true;
                  }}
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
            transitionSec={transitionSec}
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
            onToggleVoicePreview={() => previewVoice()}
            script={shownScript}
            colors={colors}
            syncScenes={syncScenes}
            showCaptions={exportOptions.burn_captions}
            narration={narration?.status ?? null}
            narrationStale={narrationStale}
            seekRequest={seekRequest}
            onNarrate={handleNarrate}
            onCancelNarration={handleCancelNarration}
            onActiveLine={setActiveLineId}
          />

          <ExportDock
            health={health}
            canRender={canRender}
            missingReason={missingReason}
            jobs={queue.jobs}
            chapters={chapters}
            preparingBatch={preparingBatch}
            onStartRender={handleStartRender}
            onRenderChapters={handleRenderChapters}
            onCancelRender={queue.cancel}
            onClearFinished={queue.clearFinished}
            onOpenOutputFile={(p) => api.openFile(p)}
            onOpenOutputFolder={(p) => api.openFolder(p)}
          />
        </div>
      </main>
    </div>
  );
}
