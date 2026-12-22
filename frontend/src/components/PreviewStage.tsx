import { Film, Image as ImageIcon, Loader2, Pause, Play, Square, Upload } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { detectLanguage, type DetectedLanguage } from "../language";
import type {
  AspectPreset,
  CaptionSettings,
  MediaFitMode,
  MediaTimelineItem,
  MediaTransition,
  NarrationStatus,
  NarrationWord,
  OutputQuality,
  ScriptLine,
  VoiceSettings,
} from "../types";
import { EMOTION_LOOK, batchWords, canSync, speakerColor, syncedSpans, type ColorMap } from "../utils/story";
import {
  CAPTION_FONT_SCALE,
  computeOutputSpec,
  computeTimelineSpans,
  fitModeLabel,
  formatTimecode,
  splitParagraphs,
} from "../utils/media";

interface PreviewStageProps {
  chapterTitle: string;
  chapterText: string;
  detectedLang: DetectedLanguage;
  mediaItems: MediaTimelineItem[];
  selectedMediaId: string | null;
  mediaFitMode: MediaFitMode;
  mediaTransition: MediaTransition;
  outputQuality: OutputQuality;
  aspectRatio: AspectPreset;
  voiceSettings: VoiceSettings;
  voiceShortLabel: string;
  captions: CaptionSettings;
  pickingMedia: boolean;
  previewVoiceState: "idle" | "loading" | "playing";
  onSelectMedia: (id: string) => void;
  onPickMedia: () => void;
  onDropMedia: (files: File[]) => void;
  onToggleVoicePreview: () => void;
  script: ScriptLine[];
  colors: ColorMap;
  syncScenes: boolean;
  showCaptions: boolean;
  narration: NarrationStatus | null;
  narrationStale: boolean;
  seekRequest: { lineId: string } | null;
  onNarrate: () => void;
  onCancelNarration: () => void;
  onActiveLine: (lineId: string | null) => void;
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
  batch: number; // -1 means clean pause frame (no captions shown!)
  activeIdx: number;
}

const PREVIEW_WORDS = 64;
const SPEAKER_TAG_RE = /^[A-Z\u00C0-\u024F\u0600-\u06FF\u3040-\u9FFF][^:：]{0,20}[:：]$/;

/** The opening of the chapter as untimed words, for the looping caption sample. */
function sampleWords(text: string, script: ScriptLine[], skipSpeakerTags: boolean): NarrationWord[] {
  const pieces: Pick<ScriptLine, "text" | "paragraph" | "speaker" | "emotion">[] =
    text.trim() && script.length > 0
      ? script.slice(0, PREVIEW_WORDS)
      : splitParagraphs(text.trim() || SAMPLE_TEXT).map((p, i) => ({ text: p, paragraph: i, emotion: "neutral" }));
  const words: NarrationWord[] = [];
  for (const piece of pieces) {
    const tokens = tokenizePreservingPunctuation(piece.text);
    const tagged = skipSpeakerTags && tokens.length >= 2 && SPEAKER_TAG_RE.test(tokens[0]);
    tokens.forEach((t, i) =>
      words.push({
        text: t, start: 0, end: 0, paragraph: piece.paragraph, silent: i === 0 && tagged,
        speaker: piece.speaker, emotion: piece.emotion,
      })
    );
    if (words.length >= PREVIEW_WORDS) break;
  }
  return words.slice(0, PREVIEW_WORDS);
}

export function PreviewStage({
  chapterTitle,
  chapterText,
  detectedLang,
  mediaItems,
  selectedMediaId,
  mediaFitMode,
  mediaTransition,
  outputQuality,
  aspectRatio,
  voiceSettings,
  voiceShortLabel,
  captions,
  pickingMedia,
  previewVoiceState,
  onSelectMedia,
  onPickMedia,
  onDropMedia,
  onToggleVoicePreview,
  script,
  colors,
  syncScenes,
  showCaptions,
  narration,
  narrationStale,
  seekRequest,
  onNarrate,
  onCancelNarration,
  onActiveLine,
}: PreviewStageProps) {
  const stageRef = useRef<HTMLDivElement | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [stageSize, setStageSize] = useState({ w: 600, h: 360 });
  const [dragOver, setDragOver] = useState(false);
  const [animateCaptions, setAnimateCaptions] = useState(true);
  const [previewMode, setPreviewMode] = useState<"captions" | "title">("captions");
  const [tick, setTick] = useState(0);
  const [timelineTime, setTimelineTime] = useState(0);

  const hasTitle = chapterTitle.trim().length > 0;
  const titleLang = useMemo(() => detectLanguage(chapterTitle), [chapterTitle]);


  // ---- Narration playback: the real reading drives pictures and captions
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [follow, setFollow] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [audioTime, setAudioTime] = useState(0);
  const ready = narration?.state === "done" && narration.audio_path ? narration : null;
  const working = narration?.state === "working" ? narration : null;
  const following = follow && ready !== null;

  // A finished narration starts by itself; a new one always starts from the top
  useEffect(() => {
    setAudioTime(0);
    setPlaying(false);
    setFollow(Boolean(ready));
    if (ready) audioRef.current?.play().catch(() => {});
  }, [ready?.job_id]);

  useEffect(() => {
    if (!playing) return;
    const id = window.setInterval(() => setAudioTime(audioRef.current?.currentTime ?? 0), 50);
    return () => window.clearInterval(id);
  }, [playing]);

  const seek = (time: number, play = playing) => {
    const el = audioRef.current;
    if (!el) return;
    el.currentTime = time;
    setAudioTime(time);
    setFollow(true);
    if (play) el.play().catch(() => {});
  };

  useEffect(() => {
    const line = seekRequest && ready?.lines.find((l) => l.line_id === seekRequest.lineId);
    if (line) seek(line.start + 0.01, true);
  }, [seekRequest]);

  const { spans, totalDuration } = useMemo(() => {
    const plain = computeTimelineSpans(mediaItems, mediaTransition);
    if (!following || !ready) return plain;
    if (syncScenes && canSync(mediaItems)) {
      return { spans: syncedSpans(mediaItems, ready), totalDuration: ready.duration };
    }
    if (mediaFitMode === "stretch" && plain.totalDuration > 0) {
      const k = ready.duration / plain.totalDuration;
      return {
        spans: plain.spans.map((s) => ({ ...s, start: s.start * k, end: s.end * k })),
        totalDuration: ready.duration,
      };
    }
    return plain;
  }, [following, ready, mediaItems, mediaTransition, mediaFitMode, syncScenes]);
  const clock = !following
    ? timelineTime
    : totalDuration <= 0
    ? 0
    : mediaFitMode === "loop"
    ? audioTime % totalDuration
    : Math.min(audioTime, totalDuration - 0.01);
  const moving = following ? playing : animateCaptions;

  const activeLineId = useMemo(() => {
    if (!following || !ready) return null;
    let found: string | null = null;
    for (const l of ready.lines) {
      if (l.start > audioTime + 0.05) break;
      found = l.line_id;
    }
    return found;
  }, [following, ready, audioTime]);
  useEffect(() => onActiveLine(activeLineId), [activeLineId, onActiveLine]);

  // Jump preview clock cleanly when user clicks an item in the Mini Timeline
  const lastSelectedRef = useRef<string | null>(null);
  useEffect(() => {
    if (selectedMediaId && selectedMediaId !== lastSelectedRef.current) {
      lastSelectedRef.current = selectedMediaId;
      const found = spans.find((s) => s.item.id === selectedMediaId);
      if (found) {
        setTimelineTime(found.start + 0.01);
        if (following) seek(found.start + 0.01);
      }
    } else if (!selectedMediaId) {
      lastSelectedRef.current = null;
    }
  }, [selectedMediaId, spans]);

  // Clamp timelineTime if items shrink or get cleared
  useEffect(() => {
    if (totalDuration <= 0) {
      setTimelineTime(0);
    } else if (timelineTime >= totalDuration) {
      setTimelineTime(0);
    }
  }, [totalDuration, timelineTime]);

  // Smooth preview clock for multi-item timeline playback
  useEffect(() => {
    if (following || !animateCaptions || spans.length === 0 || totalDuration <= 0) return;
    const intervalMs = 100;
    const id = window.setInterval(() => {
      setTimelineTime((prev) => {
        const next = prev + intervalMs / 1000;
        if (next >= totalDuration) {
          return next % totalDuration;
        }
        return next;
      });
    }, intervalMs);
    return () => window.clearInterval(id);
  }, [following, animateCaptions, spans.length, totalDuration]);

  // Find active visual item at timelineTime
  const activeSpanInfo = useMemo(() => {
    if (spans.length === 0) return null;
    for (let i = spans.length - 1; i >= 0; i--) {
      if (clock >= spans[i].start) {
        return { span: spans[i], index: i };
      }
    }
    return { span: spans[0], index: 0 };
  }, [spans, clock]);

  const activeItem = activeSpanInfo?.span.item ?? null;
  const activeIndex = activeSpanInfo?.index ?? 0;
  const localOffset = activeSpanInfo
    ? Math.max(0, clock - activeSpanInfo.span.start)
    : 0;
  const localProgress = activeItem
    ? Math.min(1, localOffset / Math.max(0.5, activeSpanInfo!.span.end - activeSpanInfo!.span.start))
    : 0;
  const activeIsImage = activeItem ? (activeItem.info.media_type ?? "video") === "image" : false;

  // Sync HTML5 video play/pause & trim_start whenever active video changes
  useEffect(() => {
    const vid = videoRef.current;
    if (!vid || !activeItem || activeIsImage) return;
    const targetStart = activeItem.trim_start || 0;
    const applyStart = () => {
      if (Math.abs(vid.currentTime - targetStart) > 0.6) {
        try {
          vid.currentTime = targetStart;
        } catch {
          // ignore if metadata not yet loaded
        }
      }
      if (moving) {
        vid.play().catch(() => {});
      } else {
        vid.pause();
      }
    };
    applyStart();
  }, [moving, activeItem?.id, activeItem?.info.path, activeItem?.trim_start, activeIsImage]);

  // If title gets cleared while viewing Title Card, switch back to Captions automatically
  useEffect(() => {
    if (!hasTitle && previewMode === "title") {
      setPreviewMode("captions");
    }
  }, [hasTitle, previewMode]);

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

  const liveBatches = useMemo(
    () => batchWords(sampleWords(chapterText, script, voiceSettings.skip_speaker_tags ?? true), captions),
    [chapterText, script, captions, voiceSettings.skip_speaker_tags]
  );
  const steps = useMemo(() => {
    const out: PreviewStep[] = [];
    liveBatches.forEach((b, i) => {
      // Blank frames between paragraphs, like the narrator's pause in the export
      if (i > 0 && b.words[0].paragraph !== liveBatches[i - 1].words[0].paragraph) {
        out.push({ batch: -1, activeIdx: -1 }, { batch: -1, activeIdx: -1 });
      }
      b.words.forEach((w, k) => {
        if (!w.silent) out.push({ batch: i, activeIdx: k });
      });
    });
    return out;
  }, [liveBatches]);

  const spokenBatches = useMemo(() => (ready ? batchWords(ready.words, captions) : []), [ready, captions]);

  useEffect(() => {
    setTick(0);
  }, [steps.length]);

  useEffect(() => {
    if (following || !animateCaptions || steps.length <= 1) return;
    const msPerWord = Math.max(180, Math.round(370 / Math.max(0.75, voiceSettings.speed)));
    const id = window.setInterval(() => {
      setTick((prev) => (prev + 1) % steps.length);
    }, msPerWord);
    return () => window.clearInterval(id);
  }, [following, animateCaptions, steps.length, voiceSettings.speed]);

  const currentStep: PreviewStep = useMemo(() => {
    if (!following) return steps[tick % Math.max(1, steps.length)] ?? { batch: -1, activeIdx: -1 };
    const batch = spokenBatches.findIndex((b) => audioTime >= b.start && audioTime < b.end + 0.05);
    if (batch < 0) return { batch: -1, activeIdx: -1 };
    const words = spokenBatches[batch].words;
    let activeIdx = 0;
    words.forEach((w, i) => {
      if (!w.silent && w.start <= audioTime) activeIdx = i;
    });
    return { batch, activeIdx };
  }, [following, steps, tick, spokenBatches, audioTime]);
  const shownWords = (following ? spokenBatches : liveBatches)[currentStep.batch]?.words ?? [];
  const lead = shownWords.find((w) => !w.silent) ?? shownWords[0];
  const look = captions.emotion_styles && lead ? EMOTION_LOOK[lead.emotion] : undefined;
  const baseColor =
    captions.speaker_colors && lead?.speaker ? speakerColor(lead.speaker, colors) : captions.text_color;
  const showTitle = hasTitle && (following ? audioTime < (ready?.title_duration ?? 0) : previewMode === "title");

  const primaryMedia = mediaItems[0]?.info ?? null;
  const spec = computeOutputSpec(primaryMedia, outputQuality, aspectRatio);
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
  const fontFactor = CAPTION_FONT_SCALE[activeFont] ?? 1.0;
  const previewFontPx = Math.max(
    11,
    refDim * baseRatio * (captions.font_size / 100) * presetFactor * fontFactor
  ) * (look?.scale ?? 1);
  const marginPct =
    spec.orientation === "portrait" ? 8 : spec.orientation === "landscape" ? 11 : 9;

  const outlinePx = Math.max(0.5, (captions.outline_width / 3) * 1.5);
  const textOutlineShadow =
    captions.outline_width <= 0
      ? "0 2px 6px rgba(0,0,0,0.85)"
      : `0 2px 6px rgba(0,0,0,0.9), -${outlinePx}px -${outlinePx}px 0 #09090B, ${outlinePx}px -${outlinePx}px 0 #09090B, -${outlinePx}px ${outlinePx}px 0 #09090B, ${outlinePx}px ${outlinePx}px 0 #09090B`;

  const applyUpper =
    (captions.uppercase || (captions.emotion_styles && lead?.emotion === "shouting")) &&
    !detectedLang.rtl &&
    detectedLang.script === "latin";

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
    const files = Array.from(e.dataTransfer.files || []);
    if (files.length > 0) onDropMedia(files);
  };

  // Summary counts for bottom media strip
  const mediaSummary = useMemo(() => {
    if (mediaItems.length === 0) return null;
    const fitLabel = fitModeLabel(mediaFitMode);
    if (mediaItems.length === 1) {
      return {
        title: mediaItems[0].info.filename,
        subtitle: `${spec.w}×${spec.h} • ${spec.aspectLabel}${spec.cropped ? " (Crop)" : ""} • ${formatTimecode(totalDuration)} • ${fitLabel}`,
      };
    }
    const imgs = mediaItems.filter((i) => (i.info.media_type ?? "video") === "image").length;
    const vids = mediaItems.length - imgs;
    const parts: string[] = [];
    if (imgs > 0) parts.push(`${imgs} ${imgs === 1 ? "image" : "images"}`);
    if (vids > 0) parts.push(`${vids} ${vids === 1 ? "video" : "videos"}`);
    return {
      title: `${mediaItems.length} visuals (${parts.join(", ")})`,
      subtitle: `${spec.w}×${spec.h} • ${formatTimecode(totalDuration)} sequence • ${fitLabel} • ${mediaTransition === "crossfade" ? "Fade" : "Cut"}`,
    };
  }, [mediaItems, mediaFitMode, mediaTransition, spec, totalDuration]);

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
          {activeItem ? (
            <div className="relative w-full h-full overflow-hidden">
              {activeIsImage ? (
                <img
                  key={activeItem.id}
                  src={api.streamUrl(activeItem.info.path)}
                  alt={activeItem.info.filename}
                  style={{
                    transform: activeItem.ken_burns
                      ? `scale(${(1 + 0.07 * localProgress).toFixed(4)})`
                      : "scale(1)",
                    transition: "transform 120ms linear",
                  }}
                  className="w-full h-full object-cover select-none pointer-events-none"
                />
              ) : (
                <video
                  ref={videoRef}
                  key={`${activeItem.id}-${activeItem.info.path}`}
                  src={api.streamUrl(activeItem.info.path)}
                  autoPlay={moving}
                  loop
                  muted
                  playsInline
                  onLoadedData={(e) => {
                    if (activeItem.trim_start > 0) {
                      try {
                        e.currentTarget.currentTime = activeItem.trim_start;
                      } catch {
                        // ignore
                      }
                    }
                    if (!moving) e.currentTarget.pause();
                  }}
                  disablePictureInPicture
                  disableRemotePlayback
                  controlsList="nodownload noplaybackrate noremoteplayback"
                  className="w-full h-full object-cover select-none pointer-events-none"
                />
              )}
              {/* Transparent shield stops browser hover overlays */}
              <div className="absolute inset-0" />
            </div>
          ) : (
            <button
              type="button"
              onClick={onPickMedia}
              disabled={pickingMedia}
              className="w-full h-full flex flex-col items-center justify-center gap-2.5 bg-[radial-gradient(ellipse_at_top,_rgba(245,158,11,0.08),_rgba(14,14,16,0.95)_65%)] hover:bg-[radial-gradient(ellipse_at_top,_rgba(245,158,11,0.13),_rgba(14,14,16,0.95)_65%)] transition-colors cursor-pointer group"
            >
              <div className="w-11 h-11 rounded-full bg-zinc-800/90 border border-zinc-700/80 group-hover:border-amber-500/60 flex items-center justify-center text-amber-400 transition-colors">
                <Upload className="w-5 h-5" />
              </div>
              <div className="text-sm font-medium text-zinc-200">
                Attach Background Video or Images
              </div>
              <div className="text-xs text-zinc-500">
                Click to browse or drag &amp; drop videos &amp; images
              </div>
            </button>
          )}

          {/* Overlay: either Live Reddit Title Card OR Live Captions */}
          {showTitle ? (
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
            showCaptions && shownWords.length > 0 && (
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
                  key={`${following ? "n" : "s"}${currentStep.batch}`}
                  dir={detectedLang.rtl ? "rtl" : "ltr"}
                  style={{
                    animation: ["none", "reveal"].includes(captions.animation)
                      ? undefined
                      : `cap-${captions.animation} ${captions.animation === "bounce" ? 220 : 140}ms ease-out`,
                    fontStyle: look?.italic ? "italic" : undefined,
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
                  className="max-w-full break-words"
                >
                  {shownWords.map(({ text: word }, idx) => {
                    const isActive =
                      captions.preset !== "clean_batch" && idx === currentStep.activeIdx;
                    const displayWord = applyUpper ? word.toUpperCase() : word;
                    return (
                      <span
                        key={`${idx}-${word}`}
                        style={{
                          color: isActive ? captions.highlight_color : baseColor,
                          opacity: captions.animation === "reveal" && idx > currentStep.activeIdx ? 0 : 1,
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
          {hasTitle && !following && (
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

          {/* Subtle live preview play/pause pill (pauses both media timeline & captions) */}
          <button
            type="button"
            onClick={() => {
              if (!following) setAnimateCaptions((v) => !v);
              else if (playing) audioRef.current?.pause();
              else audioRef.current?.play().catch(() => {});
            }}
            title={moving ? "Pause preview" : "Resume preview"}
            className="absolute top-2.5 right-2.5 px-2.5 py-1 rounded-full bg-black/55 hover:bg-black/75 border border-white/10 text-[11px] text-zinc-200 inline-flex items-center gap-1.5 backdrop-blur-sm transition-colors cursor-pointer"
          >
            {moving ? (
              <>
                <Pause className="w-3 h-3 text-amber-400" />
                <span>
                  {mediaItems.length > 1
                    ? `${activeIndex + 1}/${mediaItems.length} • ${formatTimecode(clock)}`
                    : "Live Preview"}
                </span>
              </>
            ) : (
              <>
                <Play className="w-3 h-3 text-amber-400" />
                <span>Paused</span>
              </>
            )}
          </button>

          {/* Clickable Segmented Timeline Bar for multi-item sequences */}
          {spans.length > 1 && totalDuration > 0 && (
            <div className="absolute left-2 right-2 bottom-2 flex items-center gap-1 h-1.5">
              {spans.map((sp, i) => {
                const widthPct = Math.max(4, ((sp.end - sp.start) / totalDuration) * 100);
                const isPast = i < activeIndex;
                const isCurrent = i === activeIndex;
                return (
                  <button
                    key={sp.item.id}
                    type="button"
                    title={`${i + 1}. ${sp.item.info.filename} (${formatTimecode(sp.start)} – ${formatTimecode(sp.end)})`}
                    onClick={() => {
                      setTimelineTime(sp.start + 0.01);
                      if (following) seek(sp.start + 0.01);
                      onSelectMedia(sp.item.id);
                    }}
                    style={{ width: `${widthPct}%` }}
                    className="h-full rounded-full bg-white/25 hover:bg-white/40 overflow-hidden cursor-pointer relative"
                  >
                    <div
                      className="h-full bg-amber-400 transition-all duration-100"
                      style={{
                        width: isPast ? "100%" : isCurrent ? `${Math.round(localProgress * 100)}%` : "0%",
                      }}
                    />
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {/* Full narration preview */}
      <div className="shrink-0 bg-[#18181B] border border-zinc-800/90 rounded-2xl px-3 py-2 flex items-center gap-3">
        {ready && (
          <audio
            ref={audioRef}
            key={ready.job_id}
            src={api.streamUrl(ready.audio_path!)}
            preload="auto"
            onPlay={() => {
              setPlaying(true);
              setFollow(true);
            }}
            onPause={() => setPlaying(false)}
            onEnded={() => {
              setPlaying(false);
              setFollow(false);
            }}
          />
        )}
        {working ? (
          <>
            <Loader2 className="w-4 h-4 animate-spin text-amber-400 shrink-0" />
            <span className="text-xs text-zinc-300 w-48 truncate">{working.stage_label}</span>
            <div className="flex-1 h-1.5 rounded-full bg-zinc-800 overflow-hidden">
              <div className="h-full bg-amber-500 transition-all" style={{ width: `${Math.max(3, working.progress)}%` }} />
            </div>
            <button type="button" onClick={onCancelNarration} className="text-xs text-zinc-400 hover:text-zinc-200 cursor-pointer">
              Cancel
            </button>
          </>
        ) : (
          <>
            {ready && (
              <button
                type="button"
                onClick={() => (playing ? audioRef.current?.pause() : audioRef.current?.play().catch(() => {}))}
                aria-label={playing ? "Pause narration" : "Play narration"}
                className="w-8 h-8 rounded-full bg-amber-500 hover:bg-amber-400 text-[#0E0E10] flex items-center justify-center shrink-0 cursor-pointer"
              >
                {playing ? <Pause className="w-3.5 h-3.5 fill-current" /> : <Play className="w-3.5 h-3.5 fill-current ml-0.5" />}
              </button>
            )}
            {ready ? (
              <>
                <input
                  type="range"
                  min={0}
                  max={ready.duration}
                  step={0.05}
                  value={Math.min(audioTime, ready.duration)}
                  onChange={(e) => seek(Number(e.target.value))}
                  aria-label="Narration position"
                  className="notcher-slider flex-1"
                />
                <span className="text-[11px] font-mono text-zinc-400 tabular-nums shrink-0">
                  {formatTimecode(audioTime)} / {formatTimecode(ready.duration)}
                </span>
              </>
            ) : (
              <span className="flex-1 min-w-0 truncate text-xs text-zinc-400">
                Hear the whole chapter with its voices, pictures and captions before you render.
              </span>
            )}
            {(!ready || narrationStale) && (
              <button
                type="button"
                onClick={onNarrate}
                disabled={!chapterText.trim()}
                className="px-3 py-1.5 rounded-lg bg-zinc-800/90 hover:bg-zinc-700/90 border border-zinc-700/70 text-xs font-medium text-zinc-100 shrink-0 cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
              >
                {ready ? "Update narration" : "Narrate chapter"}
              </button>
            )}
          </>
        )}
      </div>

      {/* Media & Voice Quick-Summary Strip */}
      <div className="grid grid-cols-12 gap-3 shrink-0">
        {/* Attached Media Card */}
        <div className="col-span-8 bg-[#18181B] border border-zinc-800/90 rounded-2xl p-2.5 flex items-center gap-3 min-w-0">
          <div className="w-16 h-11 rounded-lg bg-[#111114] border border-zinc-800 overflow-hidden shrink-0 flex items-center justify-center relative">
            {activeItem ? (
              <>
                <img
                  src={api.thumbnailUrl(activeItem.info.path)}
                  alt={activeItem.info.filename}
                  className="w-full h-full object-cover"
                />
                {mediaItems.length > 1 && (
                  <span className="absolute bottom-0.5 right-0.5 px-1 rounded bg-black/75 text-[9px] font-mono text-amber-300">
                    {mediaItems.length}
                  </span>
                )}
              </>
            ) : (
              <div className="flex items-center gap-1 text-zinc-600">
                <Film className="w-3.5 h-3.5" />
                <ImageIcon className="w-3.5 h-3.5" />
              </div>
            )}
          </div>

          <div className="flex-1 min-w-0">
            <div className="text-[13px] font-medium text-zinc-100 truncate">
              {mediaSummary ? mediaSummary.title : "No background media attached"}
            </div>
            <div className="text-[11.5px] text-zinc-400 truncate mt-0.5">
              {mediaSummary
                ? mediaSummary.subtitle
                : `Output canvas: ${spec.aspectLabel} (${spec.w}×${spec.h})`}
            </div>
          </div>

          <button
            type="button"
            onClick={onPickMedia}
            disabled={pickingMedia}
            className="px-3 py-1.5 rounded-lg bg-zinc-800/90 hover:bg-zinc-700/90 border border-zinc-700/70 text-xs font-medium text-zinc-100 transition-colors shrink-0 cursor-pointer disabled:opacity-50"
          >
            {mediaItems.length > 0 ? "+ Add" : "Attach"}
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
