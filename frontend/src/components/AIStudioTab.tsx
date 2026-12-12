import {
  Brain,
  Check,
  Cpu,
  Image as ImageIcon,
  Layers,
  Loader2,
  RefreshCw,
  SlidersHorizontal,
  Sparkles,
  Square,
  Trash2,
  Wand2,
} from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api";
import type {
  AISettings,
  DiscoveredModel,
  ImageProviderKind,
  MediaTimelineItem,
  ScenePlanItem,
  TextProviderKind,
  VisualStylePreset,
} from "../types";

interface AIStudioTabProps {
  chapterText: string;
  aiSettings: AISettings;
  scenes: ScenePlanItem[];
  usedBrain: string;
  planning: boolean;
  generatingAll: boolean;
  genProgress: { done: number; total: number } | null;
  busySceneId: string | null;
  onChangeAI: (next: AISettings) => void;
  onChangeScenes: (next: ScenePlanItem[]) => void;
  onPlanScenes: () => void;
  onGenerateOne: (scene: ScenePlanItem) => void;
  onGenerateAll: () => void;
  onStopGeneration: () => void;
  onApplyScenesToTimeline: (items: MediaTimelineItem[], mode: "replace" | "append") => void;
  onError: (msg: string) => void;
}

const STYLE_PRESETS: { id: VisualStylePreset; label: string }[] = [
  { id: "anime_ln", label: "Anime LN" },
  { id: "dark_fantasy", label: "Dark Fantasy" },
  { id: "cinematic", label: "Cinematic" },
  { id: "manga_ink", label: "Manga Ink" },
  { id: "watercolor", label: "Watercolor" },
  { id: "custom", label: "Custom Only" },
];

const TEXT_PROVIDER_DEFAULTS: Record<TextProviderKind, { model: string; url: string }> = {
  builtin: { model: "builtin-novel-director", url: "" },
  ollama: { model: "qwen2.5:3b", url: "http://127.0.0.1:11434" },
  gemini: { model: "gemini-3.5-flash-lite", url: "" },
  openai_compat: { model: "gpt-4o-mini", url: "http://127.0.0.1:1234/v1" },
};

const IMAGE_PROVIDER_DEFAULTS: Record<ImageProviderKind, { model: string; url: string }> = {
  auto_free: { model: "flux", url: "" },
  pollinations: { model: "flux", url: "" },
  cloudflare: { model: "@cf/black-forest-labs/flux-1-schnell", url: "" },
  gemini_image: { model: "imagen-3.0-generate-002", url: "" },
  openai_image: { model: "gpt-image-1", url: "https://api.openai.com/v1" },
  huggingface: { model: "black-forest-labs/FLUX.1-schnell", url: "" },
  a1111: { model: "", url: "http://127.0.0.1:7860" },
};

const CF_IMAGE_MODELS = [
  { id: "@cf/black-forest-labs/flux-1-schnell", label: "CF FLUX.1 Schnell (Free Daily)" },
  { id: "@cf/bytedance/stable-diffusion-xl-lightning", label: "CF SDXL Lightning (Ultra Fast)" },
  { id: "@cf/stabilityai/stable-diffusion-xl-base-1.0", label: "CF SDXL Base 1.0" },
];

const BEAT_BADGE_STYLE: Record<string, string> = {
  dialogue: "bg-sky-500/20 text-sky-300 border-sky-500/30",
  action: "bg-rose-500/20 text-rose-300 border-rose-500/30",
  dramatic: "bg-purple-500/20 text-purple-300 border-purple-500/30",
  establishing: "bg-amber-500/20 text-amber-300 border-amber-500/30",
};

export function AIStudioTab({
  chapterText,
  aiSettings,
  scenes,
  usedBrain,
  planning,
  generatingAll,
  genProgress,
  busySceneId,
  onChangeAI,
  onChangeScenes,
  onPlanScenes,
  onGenerateOne,
  onGenerateAll,
  onStopGeneration,
  onApplyScenesToTimeline,
  onError,
}: AIStudioTabProps) {
  const [subView, setSubView] = useState<"scenes" | "models">("scenes");
  const [expandedSceneId, setExpandedSceneId] = useState<string | null>(null);
  const [appliedToast, setAppliedToast] = useState(false);

  // Model discovery state (strictly separated by role)
  const [textModels, setTextModels] = useState<DiscoveredModel[]>([]);
  const [textNote, setTextNote] = useState("");
  const [detectingText, setDetectingText] = useState(false);

  const [imageModels, setImageModels] = useState<DiscoveredModel[]>([]);
  const [imageNote, setImageNote] = useState("");
  const [detectingImage, setDetectingImage] = useState(false);

  const updateAI = (patch: Partial<AISettings>) => onChangeAI({ ...aiSettings, ...patch });

  // Auto-load compatible text models whenever provider or saved API key is ready (debounced while typing)
  useEffect(() => {
    if (!(aiSettings.enabled ?? true)) return;
    if (aiSettings.text_provider !== "builtin" && aiSettings.text_provider !== "gemini") return;
    let cancelled = false;
    const timer = window.setTimeout(() => {
      api
        .discoverAIModels({
          role: "text",
          provider: aiSettings.text_provider,
          base_url: aiSettings.text_base_url,
          api_key: aiSettings.text_api_key,
        })
        .then((res) => {
          if (cancelled) return;
          setTextModels(res.models);
          setTextNote(res.note);
        })
        .catch(() => {
          // If live key lookup fails (e.g. offline), still populate curated Gemini list so dropdown stays usable
          if (!cancelled && aiSettings.text_provider === "gemini" && aiSettings.text_api_key) {
            api
              .discoverAIModels({ role: "text", provider: "gemini", api_key: "" })
              .then((fallback) => {
                if (!cancelled) setTextModels(fallback.models);
              })
              .catch(() => {});
          }
        });
    }, aiSettings.text_api_key ? 400 : 0);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [aiSettings.enabled, aiSettings.text_provider, aiSettings.text_api_key, aiSettings.text_base_url]);

  // Auto-load compatible image models whenever provider or saved API key is ready
  useEffect(() => {
    if (!(aiSettings.enabled ?? true)) return;
    if (
      aiSettings.image_provider !== "auto_free" &&
      aiSettings.image_provider !== "pollinations" &&
      aiSettings.image_provider !== "cloudflare" &&
      aiSettings.image_provider !== "huggingface" &&
      aiSettings.image_provider !== "gemini_image" &&
      aiSettings.image_provider !== "openai_image"
    ) {
      return;
    }
    let cancelled = false;
    const timer = window.setTimeout(() => {
      api
        .discoverAIModels({
          role: "image",
          provider: aiSettings.image_provider,
          base_url: aiSettings.image_base_url,
          api_key: aiSettings.image_api_key,
        })
        .then((res) => {
          if (cancelled) return;
          setImageModels(res.models);
          setImageNote(res.note);
        })
        .catch(() => {
          if (!cancelled && (aiSettings.image_provider === "gemini_image" || aiSettings.image_provider === "openai_image") && aiSettings.image_api_key) {
            api
              .discoverAIModels({ role: "image", provider: aiSettings.image_provider, api_key: "" })
              .then((fallback) => {
                if (!cancelled) setImageModels(fallback.models);
              })
              .catch(() => {});
          }
        });
    }, aiSettings.image_api_key ? 400 : 0);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [aiSettings.enabled, aiSettings.image_provider, aiSettings.image_api_key, aiSettings.image_base_url]);

  const handleDetectModels = async (role: "text" | "image") => {
    if (role === "text") {
      setDetectingText(true);
      setTextNote("");
      try {
        const res = await api.discoverAIModels({
          role: "text",
          provider: aiSettings.text_provider,
          base_url: aiSettings.text_base_url,
          api_key: aiSettings.text_api_key,
        });
        setTextModels(res.models);
        setTextNote(res.note);
        if (res.models.length > 0 && !res.models.some((m) => m.id === aiSettings.text_model)) {
          updateAI({ text_model: res.models[0].id });
        }
      } catch (err) {
        onError(err instanceof Error ? err.message : "Could not detect text models");
      } finally {
        setDetectingText(false);
      }
    } else {
      setDetectingImage(true);
      setImageNote("");
      try {
        const res = await api.discoverAIModels({
          role: "image",
          provider: aiSettings.image_provider,
          base_url: aiSettings.image_base_url,
          api_key: aiSettings.image_api_key,
        });
        setImageModels(res.models);
        setImageNote(res.note);
        if (res.models.length > 0 && !res.models.some((m) => m.id === aiSettings.image_model)) {
          updateAI({ image_model: res.models[0].id });
        }
      } catch (err) {
        onError(err instanceof Error ? err.message : "Could not detect image models");
      } finally {
        setDetectingImage(false);
      }
    }
  };

  const pushGeneratedToTimeline = (list: ScenePlanItem[], mode: "replace" | "append") => {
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
    onApplyScenesToTimeline(timelineItems, mode);
    setAppliedToast(true);
    window.setTimeout(() => setAppliedToast(false), 2200);
  };

  const generatedCount = scenes.filter((s) => Boolean(s.image_info)).length;
  const remainingCount = scenes.length - generatedCount;
  const aiEnabled = aiSettings.enabled ?? true;

  const handleToggleEnabled = () => {
    if (aiEnabled) {
      onStopGeneration();
    }
    updateAI({ enabled: !aiEnabled });
  };

  return (
    <div className="flex flex-col gap-2 max-h-[296px] overflow-y-auto pr-1">
      {/* Master Enable / Disable AI Features Header */}
      <div className="flex items-center justify-between px-2.5 py-1.5 rounded-xl border border-zinc-800 bg-[#121215] shrink-0">
        <div className="flex items-center gap-2 min-w-0">
          <Sparkles className={`w-3.5 h-3.5 shrink-0 ${aiEnabled ? "text-amber-400" : "text-zinc-500"}`} />
          <span className="text-xs font-medium text-zinc-200 truncate">AI Features</span>
        </div>
        <button
          type="button"
          role="switch"
          aria-checked={aiEnabled}
          onClick={handleToggleEnabled}
          className={`relative w-9 h-5 rounded-full transition-colors cursor-pointer shrink-0 ${
            aiEnabled ? "bg-amber-500" : "bg-zinc-700"
          }`}
        >
          <span
            className={`absolute top-0.5 left-0.5 w-4 h-4 rounded-full bg-white transition-transform ${
              aiEnabled ? "translate-x-4" : "translate-x-0"
            }`}
          />
        </button>
      </div>

      {!aiEnabled ? (
        <div className="rounded-xl border border-zinc-800/80 bg-[#121215]/70 px-3.5 py-4 text-center space-y-1.5">
          <div className="text-xs font-medium text-zinc-300">AI features are turned off</div>
          <div className="text-[11px] text-zinc-500 leading-relaxed">
            Notcher works directly with your Voice, Captions, and Background tabs without calling any AI models.
          </div>
        </div>
      ) : (
        <>
          {/* Sub-view Switcher: Scene Generator | AI Models */}
          <div className="grid grid-cols-2 gap-2 shrink-0">
        <button
          type="button"
          onClick={() => setSubView("scenes")}
          className={`h-8 px-3 rounded-xl border text-xs font-medium inline-flex items-center justify-center gap-1.5 transition-all cursor-pointer ${
            subView === "scenes"
              ? "border-amber-500/80 bg-amber-500/12 text-amber-300"
              : "border-zinc-800 bg-[#121215] text-zinc-400 hover:text-zinc-200"
          }`}
        >
          <Wand2 className="w-3.5 h-3.5" />
          <span>Scene Generator</span>
        </button>

        <button
          type="button"
          onClick={() => setSubView("models")}
          className={`h-8 px-3 rounded-xl border text-xs font-medium inline-flex items-center justify-center gap-1.5 transition-all cursor-pointer ${
            subView === "models"
              ? "border-amber-500/80 bg-amber-500/12 text-amber-300"
              : "border-zinc-800 bg-[#121215] text-zinc-400 hover:text-zinc-200"
          }`}
        >
          <SlidersHorizontal className="w-3.5 h-3.5" />
          <span>AI Models</span>
        </button>
      </div>

      {subView === "scenes" ? (
        <div className="flex flex-col gap-2">
          {/* Style Presets + Custom Style */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-[11px]">
              <span className="text-zinc-300 font-medium">Art Style</span>
              <span className="text-zinc-500 truncate max-w-[180px]" title={usedBrain}>
                {aiSettings.image_provider === "auto_free"
                  ? aiSettings.cf_account_id && aiSettings.cf_api_token
                    ? "Smart: Pollinations + CF"
                    : `Free Pollinations (${aiSettings.image_model})`
                  : aiSettings.image_provider === "cloudflare"
                  ? "Cloudflare Workers AI"
                  : aiSettings.image_provider === "pollinations"
                  ? `Free ${aiSettings.image_model}`
                  : aiSettings.image_model || aiSettings.image_provider}
              </span>
            </div>
            <div className="grid grid-cols-3 gap-1">
              {STYLE_PRESETS.map((st) => {
                const active = aiSettings.style_preset === st.id;
                return (
                  <button
                    key={st.id}
                    type="button"
                    onClick={() => updateAI({ style_preset: st.id })}
                    className={`h-7 rounded-lg border text-[10.5px] font-medium transition-colors cursor-pointer ${
                      active
                        ? "border-amber-500 bg-amber-500/15 text-amber-300"
                        : "border-zinc-800 bg-[#121215] text-zinc-400 hover:text-zinc-200"
                    }`}
                  >
                    {st.label}
                  </button>
                );
              })}
            </div>
            <input
              type="text"
              value={aiSettings.custom_style}
              onChange={(e) => updateAI({ custom_style: e.target.value })}
              placeholder={
                aiSettings.style_preset === "custom"
                  ? "Describe your custom art style (e.g. Ghibli watercolor, neon cyberpunk)..."
                  : "Optional custom style note (blended with preset)..."
              }
              className="w-full h-7.5 px-2.5 rounded-lg bg-[#121215] border border-zinc-800 text-[11px] text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:border-amber-500/60"
            />
          </div>

          {/* Action Buttons */}
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={onPlanScenes}
              disabled={planning || generatingAll || !chapterText.trim()}
              className="h-8 px-3 rounded-lg border border-zinc-700 bg-[#121215] hover:border-amber-500/60 text-xs font-medium text-zinc-200 inline-flex items-center gap-1.5 transition-colors cursor-pointer disabled:opacity-45"
            >
              {planning ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin text-amber-400" />
              ) : (
                <Sparkles className="w-3.5 h-3.5 text-amber-400" />
              )}
              <span>{scenes.length > 0 ? "Re-Plan" : "Plan Scenes"}</span>
            </button>

            {generatingAll ? (
              <button
                type="button"
                onClick={onStopGeneration}
                className="flex-1 h-8 px-3 rounded-lg bg-rose-500/15 border border-rose-500/40 text-rose-200 text-xs font-medium inline-flex items-center justify-center gap-1.5 cursor-pointer"
              >
                <Square className="w-3 h-3 fill-current" />
                <span>
                  Stop ({genProgress?.done ?? 0}/{genProgress?.total ?? 0})
                </span>
              </button>
            ) : (
              <button
                type="button"
                onClick={onGenerateAll}
                disabled={planning || !chapterText.trim()}
                className="flex-1 h-8 px-3 rounded-lg bg-amber-500 hover:bg-amber-400 disabled:bg-zinc-800 disabled:text-zinc-500 text-[#0E0E10] text-xs font-semibold inline-flex items-center justify-center gap-1.5 transition-colors cursor-pointer disabled:cursor-not-allowed"
              >
                <Wand2 className="w-3.5 h-3.5" />
                <span>
                  {generatedCount > 0 && remainingCount > 0
                    ? `Continue (${remainingCount} left)`
                    : generatedCount > 0 && remainingCount === 0
                    ? "Regenerate All"
                    : "Generate & Send to Timeline"}
                </span>
              </button>
            )}
          </div>

          {/* Planned Storyboard Cards */}
          {scenes.length > 0 && (
            <div className="rounded-xl border border-zinc-800 bg-[#121215] p-2 space-y-1.5">
              <div className="flex items-center justify-between text-[11px]">
                <span className="text-zinc-300 font-medium">
                  Storyboard ({scenes.length} {scenes.length === 1 ? "scene" : "scenes"})
                </span>
                {generatedCount > 0 && (
                  <button
                    type="button"
                    onClick={() => pushGeneratedToTimeline(scenes, "replace")}
                    className="px-2 py-0.5 rounded-md bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/40 text-amber-300 text-[10.5px] font-medium inline-flex items-center gap-1 cursor-pointer"
                  >
                    {appliedToast ? (
                      <>
                        <Check className="w-3 h-3" />
                        <span>Sent!</span>
                      </>
                    ) : (
                      <>
                        <Layers className="w-3 h-3" />
                        <span>Apply ({generatedCount}) to Timeline</span>
                      </>
                    )}
                  </button>
                )}
              </div>

              <div className="space-y-1.5 max-h-[128px] overflow-y-auto pr-0.5">
                {scenes.map((sc) => {
                  const isExp = expandedSceneId === sc.id;
                  const isBusy = busySceneId === sc.id;
                  return (
                    <div
                      key={sc.id}
                      className="rounded-lg border border-zinc-800/90 bg-[#18181B] overflow-hidden"
                    >
                      <div
                        onClick={() => setExpandedSceneId(isExp ? null : sc.id)}
                        className="p-1.5 flex items-center gap-2 cursor-pointer hover:bg-zinc-800/30"
                      >
                        <div className="w-11 h-7 rounded bg-[#0E0E10] border border-zinc-800 overflow-hidden shrink-0 flex items-center justify-center">
                          {isBusy ? (
                            <Loader2 className="w-3.5 h-3.5 animate-spin text-amber-400" />
                          ) : sc.image_info ? (
                            <img
                              src={api.thumbnailUrl(sc.image_info.path)}
                              alt={sc.summary}
                              className="w-full h-full object-cover"
                            />
                          ) : (
                            <ImageIcon className="w-3.5 h-3.5 text-zinc-600" />
                          )}
                        </div>

                        <div className="flex-1 min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span
                              className={`px-1.5 py-0.2 rounded border text-[9px] font-semibold uppercase ${
                                BEAT_BADGE_STYLE[sc.beat_type] || BEAT_BADGE_STYLE.establishing
                              }`}
                            >
                              {sc.beat_type}
                            </span>
                            <span className="text-[11px] font-medium text-zinc-100 truncate">
                              {sc.summary}
                            </span>
                          </div>
                          <div className="text-[10px] text-zinc-400 font-mono">
                            #{sc.index} • {sc.duration.toFixed(1)}s
                          </div>
                        </div>

                        <div
                          className="flex items-center gap-0.5 shrink-0"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <button
                            type="button"
                            disabled={isBusy || generatingAll}
                            onClick={() => onGenerateOne(sc)}
                            title={sc.image_info ? "Regenerate this scene image" : "Generate this scene image"}
                            className="p-1 rounded text-zinc-400 hover:text-amber-300 hover:bg-zinc-800 disabled:opacity-35 cursor-pointer"
                          >
                            <RefreshCw className={`w-3 h-3 ${isBusy ? "animate-spin" : ""}`} />
                          </button>
                          <button
                            type="button"
                            disabled={generatingAll}
                            onClick={() => onChangeScenes(scenes.filter((x) => x.id !== sc.id))}
                            title="Remove scene"
                            className="p-1 rounded text-zinc-500 hover:text-rose-400 hover:bg-rose-500/10 disabled:opacity-35 cursor-pointer"
                          >
                            <Trash2 className="w-3 h-3" />
                          </button>
                        </div>
                      </div>

                      {isExp && (
                        <div className="px-2 pb-2 pt-1 border-t border-zinc-800/80 space-y-1.5">
                          <textarea
                            rows={2}
                            value={sc.prompt}
                            onChange={(e) =>
                              onChangeScenes(
                                scenes.map((x) =>
                                  x.id === sc.id ? { ...x, prompt: e.target.value } : x
                                )
                              )
                            }
                            className="w-full p-1.5 rounded bg-[#0E0E10] border border-zinc-700 text-[10.5px] text-zinc-200 leading-snug focus:outline-none focus:border-amber-500 resize-none"
                          />
                          <div className="flex items-center justify-between text-[10.5px] text-zinc-400">
                            <label className="inline-flex items-center gap-1.5">
                              <span>Duration:</span>
                              <input
                                type="number"
                                min={1}
                                max={600}
                                step={0.5}
                                value={Number(sc.duration.toFixed(1))}
                                onChange={(e) => {
                                  const v = parseFloat(e.target.value);
                                  if (!Number.isNaN(v)) {
                                    onChangeScenes(
                                      scenes.map((x) =>
                                        x.id === sc.id
                                          ? { ...x, duration: Math.max(1, v) }
                                          : x
                                      )
                                    );
                                  }
                                }}
                                className="w-16 h-6 px-1.5 rounded bg-[#0E0E10] border border-zinc-700 text-zinc-100 font-mono text-[10.5px]"
                              />
                              <span>s</span>
                            </label>
                            <span className="text-[10px] text-zinc-500">
                              ¶{sc.paragraph_start + 1}–{sc.paragraph_end + 1}
                            </span>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      ) : (
        /* AI Models View — Strictly Capability-Locked Slots */
        <div className="space-y-2.5">
          {/* Slot 1: Story Brain (Text / Reasoning ONLY) */}
          <div className="rounded-xl border border-zinc-800 bg-[#121215] p-2.5 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-zinc-100 inline-flex items-center gap-1.5">
                <Brain className="w-3.5 h-3.5 text-amber-400" />
                Story Brain
              </span>
              <span className="px-1.5 py-0.5 rounded bg-sky-500/15 border border-sky-500/30 text-[9.5px] font-medium text-sky-300">
                Text / Reasoning only
              </span>
            </div>

            <div className="grid grid-cols-12 gap-1.5">
              <select
                value={aiSettings.text_provider}
                onChange={(e) => {
                  const prov = e.target.value as TextProviderKind;
                  const def = TEXT_PROVIDER_DEFAULTS[prov];
                  updateAI({
                    text_provider: prov,
                    text_model: def.model,
                    text_base_url: def.url,
                  });
                }}
                className="col-span-7 h-7.5 px-2 rounded-lg bg-[#0E0E10] border border-zinc-700 text-[11px] text-zinc-100 focus:outline-none focus:border-amber-500 cursor-pointer"
              >
                <option value="builtin">Built-in Offline Director (Free)</option>
                <option value="ollama">Ollama (Local RAM)</option>
                <option value="gemini">Google Gemini (API)</option>
                <option value="openai_compat">OpenAI / LM Studio / Groq</option>
              </select>

              <button
                type="button"
                disabled={detectingText || aiSettings.text_provider === "builtin"}
                onClick={() => handleDetectModels("text")}
                className="col-span-5 h-7.5 px-2 rounded-lg bg-zinc-800 hover:bg-zinc-700 disabled:opacity-45 text-[11px] text-zinc-200 font-medium inline-flex items-center justify-center gap-1 cursor-pointer"
              >
                {detectingText ? (
                  <Loader2 className="w-3 h-3 animate-spin text-amber-400" />
                ) : (
                  <Cpu className="w-3 h-3 text-amber-400" />
                )}
                <span>Detect Models</span>
              </button>
            </div>

            {(aiSettings.text_provider === "ollama" || aiSettings.text_provider === "openai_compat") && (
              <input
                type="text"
                value={aiSettings.text_base_url}
                onChange={(e) => updateAI({ text_base_url: e.target.value })}
                placeholder={
                  aiSettings.text_provider === "ollama"
                    ? "http://127.0.0.1:11434"
                    : "https://api.openai.com/v1 or http://127.0.0.1:1234/v1"
                }
                className="w-full h-7 px-2 rounded-lg bg-[#0E0E10] border border-zinc-800 text-[11px] text-zinc-200 placeholder:text-zinc-500 focus:outline-none focus:border-amber-500"
              />
            )}

            {(aiSettings.text_provider === "gemini" || aiSettings.text_provider === "openai_compat") && (
              <input
                type="password"
                value={aiSettings.text_api_key}
                onChange={(e) => updateAI({ text_api_key: e.target.value })}
                placeholder="API Key (stored locally in Notcher config)"
                className="w-full h-7 px-2 rounded-lg bg-[#0E0E10] border border-zinc-800 text-[11px] text-zinc-200 placeholder:text-zinc-500 focus:outline-none focus:border-amber-500"
              />
            )}

            {aiSettings.text_provider !== "builtin" && (
              <div className="space-y-1">
                {textModels.length > 0 ? (
                  <select
                    value={aiSettings.text_model}
                    onChange={(e) => updateAI({ text_model: e.target.value })}
                    className="w-full h-7 px-2 rounded-lg bg-[#0E0E10] border border-zinc-700 text-[11px] text-zinc-100 focus:outline-none focus:border-amber-500 cursor-pointer"
                  >
                    {!textModels.some((m) => m.id === aiSettings.text_model) && aiSettings.text_model && (
                      <option value={aiSettings.text_model}>{aiSettings.text_model}</option>
                    )}
                    {textModels.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.label}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    type="text"
                    value={aiSettings.text_model}
                    onChange={(e) => updateAI({ text_model: e.target.value })}
                    placeholder="Text model ID (e.g. qwen2.5:3b, gemini-2.5-flash)"
                    className="w-full h-7 px-2 rounded-lg bg-[#0E0E10] border border-zinc-800 text-[11px] text-zinc-200"
                  />
                )}
              </div>
            )}

            {textNote && <div className="text-[10px] text-zinc-500">{textNote}</div>}
          </div>

          {/* Slot 2: Scene Illustrator (Image Generation ONLY) */}
          <div className="rounded-xl border border-zinc-800 bg-[#121215] p-2.5 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-zinc-100 inline-flex items-center gap-1.5">
                <ImageIcon className="w-3.5 h-3.5 text-amber-400" />
                Scene Illustrator
              </span>
              <span className="px-1.5 py-0.5 rounded bg-amber-500/15 border border-amber-500/30 text-[9.5px] font-medium text-amber-300">
                Image models only
              </span>
            </div>

            <div className="grid grid-cols-12 gap-1.5">
              <select
                value={aiSettings.image_provider}
                onChange={(e) => {
                  const prov = e.target.value as ImageProviderKind;
                  const def = IMAGE_PROVIDER_DEFAULTS[prov];
                  updateAI({
                    image_provider: prov,
                    image_model: def.model,
                    image_base_url: def.url,
                  });
                }}
                className="col-span-7 h-7.5 px-2 rounded-lg bg-[#0E0E10] border border-zinc-700 text-[11px] text-zinc-100 focus:outline-none focus:border-amber-500 cursor-pointer"
              >
                <option value="auto_free">Smart Free (Pollinations + Cloudflare)</option>
                <option value="pollinations">Pollinations (Free + Auto-Cooldown)</option>
                <option value="cloudflare">Cloudflare Workers AI (Free Daily)</option>
                <option value="gemini_image">Google Gemini / Imagen (API)</option>
                <option value="openai_image">OpenAI / Compatible Image</option>
                <option value="huggingface">HuggingFace Image (API)</option>
                <option value="a1111">Local WebUI (A1111 / Forge)</option>
              </select>

              <button
                type="button"
                disabled={detectingImage}
                onClick={() => handleDetectModels("image")}
                className="col-span-5 h-7.5 px-2 rounded-lg bg-zinc-800 hover:bg-zinc-700 disabled:opacity-45 text-[11px] text-zinc-200 font-medium inline-flex items-center justify-center gap-1 cursor-pointer"
              >
                {detectingImage ? (
                  <Loader2 className="w-3 h-3 animate-spin text-amber-400" />
                ) : (
                  <Cpu className="w-3 h-3 text-amber-400" />
                )}
                <span>Detect Models</span>
              </button>
            </div>

            {(aiSettings.image_provider === "auto_free" || aiSettings.image_provider === "cloudflare") && (
              <div className="space-y-1.5 rounded-lg border border-zinc-800/80 bg-[#0E0E10]/70 p-2">
                <div className="text-[10px] font-medium text-zinc-400">
                  Cloudflare Workers AI {aiSettings.image_provider === "auto_free" ? "(optional — runs while Pollinations cools down)" : "(10k free Neurons/day)"}
                </div>
                <div className="grid grid-cols-2 gap-1.5">
                  <input
                    type="text"
                    value={aiSettings.cf_account_id || ""}
                    onChange={(e) => updateAI({ cf_account_id: e.target.value })}
                    placeholder="Cloudflare Account ID"
                    className="w-full h-7 px-2 rounded-md bg-[#0E0E10] border border-zinc-800 text-[10.5px] text-zinc-200 placeholder:text-zinc-500 focus:outline-none focus:border-amber-500"
                  />
                  <input
                    type="password"
                    value={aiSettings.cf_api_token || ""}
                    onChange={(e) => updateAI({ cf_api_token: e.target.value })}
                    placeholder="Workers AI API Token"
                    className="w-full h-7 px-2 rounded-md bg-[#0E0E10] border border-zinc-800 text-[10.5px] text-zinc-200 placeholder:text-zinc-500 focus:outline-none focus:border-amber-500"
                  />
                </div>
                {aiSettings.image_provider === "auto_free" && (
                  <select
                    value={aiSettings.cf_model || "@cf/black-forest-labs/flux-1-schnell"}
                    onChange={(e) => updateAI({ cf_model: e.target.value })}
                    className="w-full h-6.5 px-2 rounded-md bg-[#0E0E10] border border-zinc-800 text-[10.5px] text-zinc-300 focus:outline-none focus:border-amber-500 cursor-pointer"
                  >
                    {CF_IMAGE_MODELS.map((m) => (
                      <option key={m.id} value={m.id}>
                        {m.label}
                      </option>
                    ))}
                  </select>
                )}
              </div>
            )}

            {(aiSettings.image_provider === "auto_free" || aiSettings.image_provider === "pollinations") && (
              <input
                type="password"
                value={aiSettings.pollinations_api_key || ""}
                onChange={(e) => updateAI({ pollinations_api_key: e.target.value })}
                placeholder="Optional Pollinations API Key (leave blank for free auto-cooldown)"
                className="w-full h-7 px-2 rounded-lg bg-[#0E0E10] border border-zinc-800 text-[10.5px] text-zinc-200 placeholder:text-zinc-500 focus:outline-none focus:border-amber-500"
              />
            )}

            {(aiSettings.image_provider === "a1111" || aiSettings.image_provider === "openai_image") && (
              <input
                type="text"
                value={aiSettings.image_base_url}
                onChange={(e) => updateAI({ image_base_url: e.target.value })}
                placeholder={
                  aiSettings.image_provider === "a1111"
                    ? "http://127.0.0.1:7860"
                    : "https://api.openai.com/v1"
                }
                className="w-full h-7 px-2 rounded-lg bg-[#0E0E10] border border-zinc-800 text-[11px] text-zinc-200 placeholder:text-zinc-500 focus:outline-none focus:border-amber-500"
              />
            )}

            {(aiSettings.image_provider === "gemini_image" ||
              aiSettings.image_provider === "openai_image" ||
              aiSettings.image_provider === "huggingface") && (
              <input
                type="password"
                value={aiSettings.image_api_key}
                onChange={(e) => updateAI({ image_api_key: e.target.value })}
                placeholder="Image API Key / Token (stored locally)"
                className="w-full h-7 px-2 rounded-lg bg-[#0E0E10] border border-zinc-800 text-[11px] text-zinc-200 placeholder:text-zinc-500 focus:outline-none focus:border-amber-500"
              />
            )}

            {imageModels.length > 0 ? (
              <select
                value={aiSettings.image_model}
                onChange={(e) => updateAI({ image_model: e.target.value })}
                className="w-full h-7 px-2 rounded-lg bg-[#0E0E10] border border-zinc-700 text-[11px] text-zinc-100 focus:outline-none focus:border-amber-500 cursor-pointer"
              >
                {!imageModels.some((m) => m.id === aiSettings.image_model) && aiSettings.image_model && (
                  <option value={aiSettings.image_model}>{aiSettings.image_model}</option>
                )}
                {imageModels.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.label}
                  </option>
                ))}
              </select>
            ) : (
              <input
                type="text"
                value={aiSettings.image_model}
                onChange={(e) => updateAI({ image_model: e.target.value })}
                placeholder="Image model ID (e.g. flux, imagen-3.0-generate-002)"
                className="w-full h-7 px-2 rounded-lg bg-[#0E0E10] border border-zinc-800 text-[11px] text-zinc-200"
              />
            )}

            {imageNote && <div className="text-[10px] text-zinc-500">{imageNote}</div>}
          </div>
        </div>
      )}
        </>
      )}
    </div>
  );
}
