import { Film, Loader2, Pause, Play, Square, Upload } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import type { DetectedLanguage } from "../language";
import type { AspectPreset, CaptionSettings, OutputQuality, VideoInfo, VoiceSettings } from "../types";
import { computeOutputSpec } from "./BackgroundTab";

interface PreviewStageProps {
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

function buildPreviewBatches(text: string, wordsPerChunk: number): string[][] {
  const source = text.trim() || SAMPLE_TEXT;
  const words = source.split(/\s+/).filter(Boolean).slice(0, 64);
  if (words.length === 0) return [["Notcher"]];

  const target = Math.max(1, wordsPerChunk);
  const batches: string[][] = [];
  let buf: string[] = [];

  for (const w of words) {
    buf.push(w);
    const endsSentence = /[.!?…؟。！？]["']?$/.test(w);
    if (buf.length >= target || (endsSentence && buf.length >= Math.max(2, Math.floor(target / 2)))) {
      batches.push(buf);
      buf = [];
    }
  }
  if (buf.length > 0) batches.push(buf);
  return batches;
}

export function PreviewStage({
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
  const [tick, setTick] = useState(0);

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

  const batches = useMemo(
    () => buildPreviewBatches(chapterText, captions.words_per_chunk),
    [chapterText, captions.words_per_chunk]
  );

  const totalWordSteps = useMemo(
    () => batches.reduce((acc, b) => acc + b.length, 0),
    [batches]
  );

  useEffect(() => {
    setTick(0);
  }, [batches]);

  useEffect(() => {
    if (!animateCaptions || totalWordSteps <= 1) return;
    const msPerWord = Math.max(180, Math.round(370 / Math.max(0.75, voiceSettings.speed)));
    const id = window.setInterval(() => {
      setTick((prev) => (prev + 1) % totalWordSteps);
    }, msPerWord);
    return () => window.clearInterval(id);
  }, [animateCaptions, totalWordSteps, voiceSettings.speed]);

  const { activeBatch, activeWordIdx } = useMemo(() => {
    let cursor = 0;
    for (const batch of batches) {
      if (tick < cursor + batch.length) {
        return { activeBatch: batch, activeWordIdx: tick - cursor };
      }
      cursor += batch.length;
    }
    return { activeBatch: batches[0] || [], activeWordIdx: 0 };
  }, [batches, tick]);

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

          {/* Live Caption Preview Overlay (Auto-RTL aware!) */}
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
              {activeBatch.map((word, idx) => {
                const isActive =
                  captions.preset !== "clean_batch" && idx === activeWordIdx;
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
