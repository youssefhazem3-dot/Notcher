import { Film, Loader2, Pause, Play, Square, Upload } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { detectLanguage, type DetectedLanguage } from "../language";
import type { AspectPreset, CaptionSettings, OutputQuality, VideoInfo, VoiceSettings } from "../types";
import { computeOutputSpec } from "./BackgroundTab";

interface PreviewStageProps {
  chapterTitle: string;
  chapterText: string;
  detectedLang: DetectedLanguage;
  video: VideoInfo | null;
  outputQuality: OutputQuality;
  aspectRatio: AspectPreset;
  voiceSettings: VoiceSettings;
  voiceShortLabel: string;
  captions: CaptionSettings;
  pickingVideo: boolean;
  previewVoiceState: "idle" | "loading" | "playing";
  onPickVideo: () => void;
  onDropVideo: (file: File) => void;
  onToggleVoicePreview: () => void;
}

const SAMPLE_TEXT =
  "He stepped into the silent hall, where pale moonlight filtered through shattered stained glass and pooled across the obsidian floor.";

const WORD_CORE_RE = /[\p{L}\p{N}]/u;

function tokenizePreservingPunctuation(paragraph: string): string[] {
  const raw = paragraph.trim().split(/\s+/).filter(Boolean);
  const merged: string[] = [];
  let pendingPrefix = "";
  for (const tok of raw) {
    if (!WORD_CORE_RE.test(tok)) {
      if (merged.length > 0) {
        merged[merged.length - 1] = `${merged[merged.length - 1]} ${tok}`;
      } else {
        pendingPrefix = pendingPrefix ? `${pendingPrefix} ${tok}` : tok;
      }
    } else if (pendingPrefix) {
      merged.push(`${pendingPrefix} ${tok}`);
      pendingPrefix = "";
    } else {
      merged.push(tok);
    }
  }
  if (pendingPrefix) {
    if (merged.length > 0) merged[merged.length - 1] = `${merged[merged.length - 1]} ${pendingPrefix}`;
    else merged.push(pendingPrefix);
  }
  return merged;
}

interface PreviewStep {
  batch: string[];
  activeIdx: number; // -1 means clean pause frame (no captions shown!)
}

function buildPreviewSteps(text: string, wordsPerChunk: number): PreviewStep[] {
  const source = text.trim() || SAMPLE_TEXT;
  const paragraphs = source
    .replace(/\r\n/g, "\n")
    .split(/\n[ \t]*\n+/)
    .map((p) => p.replace(/\s*\n\s*/g, " ").trim())
    .filter(Boolean);

  const target = Math.max(1, wordsPerChunk);
  const steps: PreviewStep[] = [];
  let totalWordsUsed = 0;

  for (let pIdx = 0; pIdx < paragraphs.length && totalWordsUsed < 64; pIdx++) {
    const tokens = tokenizePreservingPunctuation(paragraphs[pIdx]).slice(0, 64 - totalWordsUsed);
    totalWordsUsed += tokens.length;

    const paraBatches: string[][] = [];
    let buf: string[] = [];
    for (const w of tokens) {
      buf.push(w);
      const endsSentence = /[.!?…؟。！？]["'”\])]*$/.test(w);
      if (buf.length >= target || (endsSentence && buf.length >= Math.max(2, Math.floor(target / 2)))) {
        paraBatches.push(buf);
        buf = [];
      }
    }
    if (buf.length > 0) paraBatches.push(buf);

    for (const b of paraBatches) {
      for (let i = 0; i < b.length; i++) {
        steps.push({ batch: b, activeIdx: i });
      }
    }

    // Show clean blank pause frames between paragraphs (matching exported narrator pause!)
    if (pIdx < paragraphs.length - 1 && totalWordsUsed < 64) {
      steps.push({ batch: [], activeIdx: -1 });
      steps.push({ batch: [], activeIdx: -1 });
    }
  }

  return steps.length > 0 ? steps : [{ batch: ["Notcher"], activeIdx: 0 }];
}

export function PreviewStage({
  chapterTitle,
  chapterText,
  detectedLang,
  video,
  outputQuality,
  aspectRatio,
  voiceSettings,
  voiceShortLabel,
  captions,
  pickingVideo,
  previewVoiceState,
  onPickVideo,
  onDropVideo,
  onToggleVoicePreview,
}: PreviewStageProps) {
  const stageRef = useRef<HTMLDivElement | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [stageSize, setStageSize] = useState({ w: 600, h: 360 });
  const [dragOver, setDragOver] = useState(false);
  const [animateCaptions, setAnimateCaptions] = useState(true);
  const [previewMode, setPreviewMode] = useState<"captions" | "title">("captions");
  const [tick, setTick] = useState(0);

  const hasTitle = chapterTitle.trim().length > 0;
  const titleLang = useMemo(() => detectLanguage(chapterTitle), [chapterTitle]);

  // If title gets cleared while viewing Title Card, switch back to Captions automatically
  useEffect(() => {
    if (!hasTitle && previewMode === "title") {
      setPreviewMode("captions");
    }
  }, [hasTitle, previewMode]);

  useEffect(() => {
    const vid = videoRef.current;
    if (!vid) return;
    if (animateCaptions) {
      vid.play().catch(() => {});
    } else {
      vid.pause();
    }
  }, [animateCaptions, video?.path]);

  useEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const { width, height } = entry.contentRect;
        setStageSize({ w: width, h: height });
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const steps = useMemo(
    () => buildPreviewSteps(chapterText, captions.words_per_chunk),
    [chapterText, captions.words_per_chunk]
  );

  useEffect(() => {
    setTick(0);
  }, [steps]);

  useEffect(() => {
    if (!animateCaptions || steps.length <= 1) return;
    const msPerWord = Math.max(180, Math.round(370 / Math.max(0.75, voiceSettings.speed)));
    const id = window.setInterval(() => {
      setTick((prev) => (prev + 1) % steps.length);
    }, msPerWord);
    return () => window.clearInterval(id);
  }, [animateCaptions, steps.length, voiceSettings.speed]);

  const currentStep = steps[tick % steps.length] || { batch: [], activeIdx: -1 };

  const spec = computeOutputSpec(video, outputQuality, aspectRatio);
  const maxW = Math.max(180, stageSize.w - 28);
  const maxH = Math.max(160, stageSize.h - 28);

  let frameW = maxW;
  let frameH = frameW / spec.ratio;
  if (frameH > maxH) {
    frameH = maxH;
    frameW = frameH * spec.ratio;
  }

  // Mirror backend captions.py font scaling proportionally to preview frame pixels
  const activeFont =
    detectedLang.script === "arabic" ? "Cairo" : captions.font_family;
  const refDim = Math.min(frameW, frameH);
  const baseRatio = spec.orientation === "square" ? 0.052 : 0.056;
  const presetFactor = captions.preset === "reading_block" ? 0.8 : 1.0;
  const fontScaleMap: Record<string, number> = {
    "Montserrat ExtraBold": 1.0,
    Poppins: 1.0,
    "Bebas Neue": 1.22,
    "Playfair Display": 1.04,
    Cinzel: 0.96,
    Inter: 0.98,
    Cairo: 1.04,
  };
  const fontFactor = fontScaleMap[activeFont] ?? 1.0;
  const previewFontPx = Math.max(
    11,
    refDim * baseRatio * (captions.font_size / 100) * presetFactor * fontFactor
  );
  const marginPct =
    spec.orientation === "portrait" ? 8 : spec.orientation === "landscape" ? 11 : 9;

  const outlinePx = Math.max(0.5, (captions.outline_width / 3) * 1.5);
  const textOutlineShadow =
    captions.outline_width <= 0
      ? "0 2px 6px rgba(0,0,0,0.85)"
      : `0 2px 6px rgba(0,0,0,0.9), -${outlinePx}px -${outlinePx}px 0 #09090B, ${outlinePx}px -${outlinePx}px 0 #09090B, -${outlinePx}px ${outlinePx}px 0 #09090B, ${outlinePx}px ${outlinePx}px 0 #09090B`;

  const applyUpper =
    captions.uppercase && !detectedLang.rtl && detectedLang.script === "latin";

  // Reddit card proportional width matching backend title_card.py
  const cardWidthPct =
    spec.orientation === "portrait" ? 86 : spec.orientation === "landscape" ? 56 : 76;
  const cardWidthPx = frameW * (cardWidthPct / 100);
  const cardTitlePx = Math.max(
    10,
    cardWidthPx *
      0.052 *
      (chapterTitle.length > 95 ? 0.82 : chapterTitle.length > 55 ? 0.9 : 1.0)
  );

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragOver(false);
    const file = e.dataTransfer.files?.[0];
    if (file) onDropVideo(file);
  };

  return (
    <div className="flex-1 min-h-0 flex flex-col gap-3.5">
      {/* Main Live Preview Stage */}
      <div
        ref={stageRef}
        onDragOver={(e) => {
          e.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={handleDrop}
        className={`relative flex-1 min-h-[200px] rounded-2xl border bg-[#141417] flex items-center justify-center overflow-hidden transition-colors ${
          dragOver ? "border-amber-500 bg-amber-500/5" : "border-zinc-800/90"
        }`}
      >
        {/* Fitted Adaptive Frame */}
        <div
          style={{ width: `${Math.round(frameW)}px`, height: `${Math.round(frameH)}px` }}
          className="relative rounded-xl overflow-hidden bg-[#0B0B0D] shadow-[0_12px_40px_rgba(0,0,0,0.65)] ring-1 ring-white/8 transition-all duration-150"
        >
          {video ? (
            <div className="relative w-full h-full">
              <video
                ref={videoRef}
                key={video.path}
                src={api.streamUrl(video.path)}
                autoPlay={animateCaptions}
                loop
                muted
                playsInline
                onLoadedData={(e) => {
                  if (!animateCaptions) e.currentTarget.pause();
                }}
                disablePictureInPicture
                disableRemotePlayback
                controlsList="nodownload noplaybackrate noremoteplayback"
                className="w-full h-full object-cover select-none pointer-events-none"
              />
              {/* Transparent shield stops Edge from injecting Enhance/PiP hover overlays */}
              <div className="absolute inset-0" />
            </div>
          ) : (
            <button
              type="button"
              onClick={onPickVideo}
              disabled={pickingVideo}
              className="w-full h-full flex flex-col items-center justify-center gap-2.5 bg-[radial-gradient(ellipse_at_top,_rgba(245,158,11,0.08),_rgba(14,14,16,0.95)_65%)] hover:bg-[radial-gradient(ellipse_at_top,_rgba(245,158,11,0.13),_rgba(14,14,16,0.95)_65%)] transition-colors cursor-pointer group"
            >
              <div className="w-11 h-11 rounded-full bg-zinc-800/90 border border-zinc-700/80 group-hover:border-amber-500/60 flex items-center justify-center text-amber-400 transition-colors">
                <Upload className="w-5 h-5" />
              </div>
              <div className="text-sm font-medium text-zinc-200">
                Attach Background Video
              </div>
              <div className="text-xs text-zinc-500">
                Click to browse or drag &amp; drop an .mp4 / .mov / .mkv
              </div>
            </button>
          )}

          {/* Overlay: either Live Reddit Title Card OR Live Captions */}
          {previewMode === "title" && hasTitle ? (
            <div className="absolute inset-0 pointer-events-none flex items-center justify-center">
              <div
                dir={titleLang.rtl ? "rtl" : "ltr"}
                style={{
                  width: `${cardWidthPct}%`,
                  padding: `${Math.max(8, cardWidthPx * 0.048)}px ${Math.max(10, cardWidthPx * 0.055)}px`,
                  borderRadius: `${Math.max(8, cardWidthPx * 0.042)}px`,
                }}
                className="bg-white/98 text-slate-900 shadow-[0_14px_38px_rgba(0,0,0,0.55)] border border-zinc-200"
              >
                {/* Reddit Card Header */}
                <div className="flex items-center gap-2 mb-2">
                  <div
                    style={{
                      width: `${Math.max(20, cardWidthPx * 0.095)}px`,
                      height: `${Math.max(20, cardWidthPx * 0.095)}px`,
                    }}
                    className="rounded-full bg-[#FF4500] shrink-0 flex items-center justify-center"
                  >
                    <svg viewBox="0 0 24 24" className="w-[62%] h-[62%]" fill="white">
                      <circle cx="12" cy="14" r="6" />
                      <circle cx="6.2" cy="12.5" r="1.8" />
                      <circle cx="17.8" cy="12.5" r="1.8" />
                      <line x1="12" y1="8" x2="14.5" y2="4.5" stroke="white" strokeWidth="1.6" />
                      <circle cx="15" cy="4.2" r="1.5" />
                      <circle cx="9.8" cy="13.8" r="1.15" fill="#FF4500" />
                      <circle cx="14.2" cy="13.8" r="1.15" fill="#FF4500" />
                    </svg>
                  </div>
                  <div className="min-w-0">
                    <div
                      style={{ fontSize: `${Math.max(9, cardWidthPx * 0.036)}px` }}
                      className="font-bold text-slate-900 leading-tight flex items-center gap-1"
                    >
                      <span>Notcher</span>
                      <span className="inline-flex items-center justify-center w-3 h-3 rounded-full bg-sky-500 text-white text-[8px]">
                        ✓
                      </span>
                    </div>
                    <div className="flex items-center gap-1 mt-0.5">
                      {["#F59E0B", "#38BDF8", "#F43F5E", "#10B981", "#A855F7"].map((c) => (
                        <span
                          key={c}
                          className="rounded-full inline-block"
                          style={{
                            backgroundColor: c,
                            width: `${Math.max(5, cardWidthPx * 0.022)}px`,
                            height: `${Math.max(5, cardWidthPx * 0.022)}px`,
                          }}
                        />
                      ))}
                    </div>
                  </div>
                </div>

                {/* Bold Title */}
                <div
                  style={{
                    fontFamily:
                      titleLang.script === "arabic"
                        ? '"Cairo", sans-serif'
                        : '"Inter", sans-serif',
                    fontSize: `${cardTitlePx}px`,
                    lineHeight: titleLang.script === "arabic" ? 1.42 : 1.3,
                  }}
                  className="font-bold text-slate-900 break-words my-1.5"
                >
                  {chapterTitle.trim()}
                </div>

                {/* Engagement Footer */}
                <div
                  style={{ fontSize: `${Math.max(8, cardWidthPx * 0.031)}px` }}
                  className="mt-2 flex items-center justify-between text-slate-500 font-semibold"
                >
                  <div className="flex items-center gap-3">
                    <span>▲ 99+</span>
                    <span>💬 99+</span>
                  </div>
                  <span>Share</span>
                </div>
              </div>
            </div>
          ) : (
            currentStep.batch.length > 0 && (
              <div
                dir={detectedLang.rtl ? "rtl" : "ltr"}
                style={{
                  top: `${captions.vertical_position}%`,
                  left: `${marginPct}%`,
                  right: `${marginPct}%`,
                  transform: "translateY(-50%)",
                }}
                className="absolute pointer-events-none flex justify-center text-center"
              >
                <div
                  dir={detectedLang.rtl ? "rtl" : "ltr"}
                  style={{
                    fontFamily: `"${activeFont}", "Montserrat ExtraBold", sans-serif`,
                    fontWeight: activeFont === "Bebas Neue" ? 400 : 700,
                    fontSize: `${previewFontPx}px`,
                    lineHeight: detectedLang.script === "arabic" ? 1.38 : 1.24,
                    padding: captions.backdrop
                      ? `${Math.max(4, previewFontPx * 0.28)}px ${Math.max(8, previewFontPx * 0.48)}px`
                      : "0px",
                    backgroundColor: captions.backdrop ? "rgba(16, 16, 18, 0.64)" : "transparent",
                    borderRadius: captions.backdrop ? `${Math.max(6, previewFontPx * 0.28)}px` : "0px",
                    border: captions.backdrop ? "1px solid rgba(255,255,255,0.08)" : "none",
                    backdropFilter: captions.backdrop ? "blur(4px)" : "none",
                    textShadow: captions.backdrop
                      ? "0 1px 4px rgba(0,0,0,0.65)"
                      : textOutlineShadow,
                  }}
                  className="max-w-full break-words transition-all duration-100"
                >
                  {currentStep.batch.map((word, idx) => {
                    const isActive =
                      captions.preset !== "clean_batch" && idx === currentStep.activeIdx;
                    const displayWord = applyUpper ? word.toUpperCase() : word;
                    return (
                      <span
                        key={`${idx}-${word}`}
                        style={{
                          color: isActive ? captions.highlight_color : captions.text_color,
                          display: "inline-block",
                          transform:
                            isActive &&
                            captions.preset === "karaoke" &&
                            !captions.backdrop &&
                            !detectedLang.rtl
                              ? "scale(1.06)"
                              : "scale(1)",
                          transition: "color 80ms ease, transform 80ms ease",
                        }}
                        className="mx-[0.14em]"
                      >
                        {displayWord}
                      </span>
                    );
                  })}
                </div>
              </div>
            )
          )}

          {/* Top-left Title Card / Captions preview toggle when title is entered */}
          {hasTitle && (
            <div className="absolute top-2.5 left-2.5 p-0.5 rounded-full bg-black/60 border border-white/10 backdrop-blur-sm inline-flex items-center text-[11px]">
              <button
                type="button"
                onClick={() => setPreviewMode("title")}
                className={`px-2.5 py-0.5 rounded-full font-medium transition-colors cursor-pointer ${
                  previewMode === "title"
                    ? "bg-amber-500 text-[#0E0E10]"
                    : "text-zinc-300 hover:text-white"
                }`}
              >
                Title Card
              </button>
              <button
                type="button"
                onClick={() => setPreviewMode("captions")}
                className={`px-2.5 py-0.5 rounded-full font-medium transition-colors cursor-pointer ${
                  previewMode === "captions"
                    ? "bg-amber-500 text-[#0E0E10]"
                    : "text-zinc-300 hover:text-white"
                }`}
              >
                Captions
              </button>
            </div>
          )}

          {/* Subtle live preview play/pause pill (pauses both video & captions) */}
          <button
            type="button"
            onClick={() => setAnimateCaptions((v) => !v)}
            title={animateCaptions ? "Pause video & caption preview" : "Resume video & caption preview"}
            className="absolute top-2.5 right-2.5 px-2.5 py-1 rounded-full bg-black/55 hover:bg-black/75 border border-white/10 text-[11px] text-zinc-200 inline-flex items-center gap-1.5 backdrop-blur-sm transition-colors cursor-pointer"
          >
            {animateCaptions ? (
              <>
                <Pause className="w-3 h-3 text-amber-400" />
                <span>Live Preview</span>
              </>
            ) : (
              <>
                <Play className="w-3 h-3 text-amber-400" />
                <span>Paused</span>
              </>
            )}
          </button>
        </div>
      </div>

      {/* Media & Voice Quick-Summary Strip */}
      <div className="grid grid-cols-12 gap-3 shrink-0">
        {/* Attached Video Card */}
        <div className="col-span-8 bg-[#18181B] border border-zinc-800/90 rounded-2xl p-2.5 flex items-center gap-3 min-w-0">
          <div className="w-16 h-11 rounded-lg bg-[#111114] border border-zinc-800 overflow-hidden shrink-0 flex items-center justify-center">
            {video ? (
              <img
                src={api.thumbnailUrl(video.path)}
                alt={video.filename}
                className="w-full h-full object-cover"
              />
            ) : (
              <Film className="w-4 h-4 text-zinc-600" />
            )}
          </div>

          <div className="flex-1 min-w-0">
            <div className="text-[13px] font-medium text-zinc-100 truncate">
              {video ? video.filename : "No video attached"}
            </div>
            <div className="text-[11.5px] text-zinc-400 truncate mt-0.5">
              {video
                ? `${spec.w}×${spec.h} • ${spec.aspectLabel}${spec.cropped ? " (Crop)" : ""} • Muted • Loop`
                : `Output canvas: ${spec.aspectLabel} (${spec.w}×${spec.h})`}
            </div>
          </div>

          <button
            type="button"
            onClick={onPickVideo}
            disabled={pickingVideo}
            className="px-3 py-1.5 rounded-lg bg-zinc-800/90 hover:bg-zinc-700/90 border border-zinc-700/70 text-xs font-medium text-zinc-100 transition-colors shrink-0 cursor-pointer disabled:opacity-50"
          >
            {video ? "Replace" : "Attach"}
          </button>
        </div>

        {/* Voice Quick-Summary Card */}
        <div className="col-span-4 bg-[#18181B] border border-zinc-800/90 rounded-2xl p-2.5 pl-3.5 flex items-center justify-between gap-2 min-w-0">
          <div className="min-w-0">
            <div className="text-[10.5px] text-zinc-400 truncate">
              Voice quick-summary
            </div>
            <div className="text-[13px] font-medium text-zinc-100 truncate mt-0.5">
              {voiceShortLabel} • {voiceSettings.speed.toFixed(1)}x
            </div>
          </div>

          <button
            type="button"
            onClick={onToggleVoicePreview}
            disabled={previewVoiceState === "loading"}
            title={previewVoiceState === "playing" ? "Stop voice sample" : "Play voice sample"}
            className="w-9 h-9 rounded-full bg-zinc-800/90 hover:bg-zinc-700/90 border border-zinc-700/70 hover:border-amber-500/50 text-zinc-100 flex items-center justify-center shrink-0 transition-colors cursor-pointer disabled:opacity-60"
          >
            {previewVoiceState === "loading" ? (
              <Loader2 className="w-4 h-4 animate-spin text-amber-400" />
            ) : previewVoiceState === "playing" ? (
              <Square className="w-3.5 h-3.5 fill-amber-400 text-amber-400" />
            ) : (
              <Play className="w-3.5 h-3.5 fill-current ml-0.5" />
            )}
          </button>
        </div>
      </div>
    </div>
  );
}
