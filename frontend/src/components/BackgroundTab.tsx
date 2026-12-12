import {
  ArrowDown,
  ArrowUp,
  Film,
  Image as ImageIcon,
  Plus,
  Repeat,
  Scissors,
  Sparkles,
  Trash2,
  VolumeX,
} from "lucide-react";
import { useMemo } from "react";
import { api } from "../api";
import type {
  AspectPreset,
  MediaFitMode,
  MediaTimelineItem,
  MediaTransition,
  Orientation,
  OutputQuality,
  VideoInfo,
} from "../types";

interface BackgroundTabProps {
  mediaItems: MediaTimelineItem[];
  selectedMediaId: string | null;
  mediaFitMode: MediaFitMode;
  mediaTransition: MediaTransition;
  outputQuality: OutputQuality;
  aspectRatio: AspectPreset;
  estimatedAudioSec: number;
  pickingMedia: boolean;
  onSelectMedia: (id: string) => void;
  onPickMedia: () => void;
  onUpdateItem: (id: string, patch: Partial<MediaTimelineItem>) => void;
  onMoveItem: (id: string, dir: -1 | 1) => void;
  onRemoveItem: (id: string) => void;
  onClearMedia: () => void;
  onChangeFitMode: (m: MediaFitMode) => void;
  onChangeTransition: (t: MediaTransition) => void;
  onChangeQuality: (q: OutputQuality) => void;
  onChangeAspect: (a: AspectPreset) => void;
}

const ASPECT_OPTIONS: { id: AspectPreset; label: string; hint: string }[] = [
  { id: "auto", label: "Auto", hint: "Match primary media" },
  { id: "16:9", label: "16:9", hint: "YouTube" },
  { id: "9:16", label: "9:16", hint: "TikTok / Reels" },
  { id: "1:1", label: "1:1", hint: "Square" },
  { id: "4:5", label: "4:5", hint: "Instagram" },
];

const QUALITY_OPTIONS: { id: OutputQuality; label: string }[] = [
  { id: "auto_1080p", label: "Auto 1080p+" },
  { id: "original", label: "Original" },
  { id: "720p", label: "720p" },
  { id: "1080p", label: "1080p" },
  { id: "1440p", label: "1440p" },
];

const FIT_OPTIONS: { id: MediaFitMode; label: string; hint: string }[] = [
  { id: "loop", label: "Loop", hint: "Repeat sequence if narration is longer" },
  { id: "stretch", label: "Auto-Fit", hint: "Stretch image durations to cover narration" },
  { id: "hold_last", label: "Hold Last", hint: "Hold the final frame if narration is longer" },
];

const ASPECT_RATIOS: Record<Exclude<AspectPreset, "auto">, [number, number]> = {
  "16:9": [16, 9],
  "9:16": [9, 16],
  "1:1": [1, 1],
  "4:5": [4, 5],
};

export function computeOutputSpec(
  primaryMedia: VideoInfo | null,
  quality: OutputQuality,
  aspectPreset: AspectPreset
): {
  w: number;
  h: number;
  ratio: number;
  aspectLabel: string;
  orientation: Orientation;
  upscaled: boolean;
  cropped: boolean;
} {
  const srcW = primaryMedia ? primaryMedia.width : 1920;
  const srcH = primaryMedia ? primaryMedia.height : 1080;
  const shortSide = Math.min(srcW, srcH);

  const targets: Record<OutputQuality, number> = {
    auto_1080p: Math.max(shortSide, 1080),
    original: shortSide,
    "720p": 720,
    "1080p": 1080,
    "1440p": 1440,
  };
  const desiredShort = targets[quality];

  let outW: number;
  let outH: number;
  let aspectLabel: string;

  if (aspectPreset !== "auto") {
    const [rw, rh] = ASPECT_RATIOS[aspectPreset];
    if (rw >= rh) {
      outH = Math.max(2, Math.round(desiredShort / 2) * 2);
      outW = Math.max(2, Math.round((outH * rw) / rh / 2) * 2);
    } else {
      outW = Math.max(2, Math.round(desiredShort / 2) * 2);
      outH = Math.max(2, Math.round((outW * rh) / rw / 2) * 2);
    }
    aspectLabel = aspectPreset;
  } else {
    if (desiredShort === shortSide) {
      outW = Math.max(2, Math.floor(srcW / 2) * 2);
      outH = Math.max(2, Math.floor(srcH / 2) * 2);
    } else {
      const scale = desiredShort / Math.max(shortSide, 1);
      outW = Math.max(2, Math.round((srcW * scale) / 2) * 2);
      outH = Math.max(2, Math.round((srcH * scale) / 2) * 2);
    }
    aspectLabel = primaryMedia ? primaryMedia.aspect_label : "16:9";
  }

  const ratio = outW / outH;
  const orientation: Orientation =
    ratio < 0.85 ? "portrait" : ratio > 1.25 ? "landscape" : "square";
  const srcRatio = srcW / srcH;
  const cropped = Boolean(primaryMedia && Math.abs(ratio - srcRatio) > 0.03);
  const upscaled = Boolean(primaryMedia && desiredShort > shortSide);

  return { w: outW, h: outH, ratio, aspectLabel, orientation, upscaled, cropped };
}

export interface TimelineSpan {
  item: MediaTimelineItem;
  start: number;
  end: number;
}

export function computeTimelineSpans(
  items: MediaTimelineItem[],
  transition: MediaTransition,
  transitionDur = 0.4
): { spans: TimelineSpan[]; totalDuration: number } {
  const spans: TimelineSpan[] = [];
  let cursor = 0;
  for (let i = 0; i < items.length; i++) {
    const item = items[i];
    const dur = Math.max(0.5, item.duration);
    let overlap = 0;
    if (i > 0 && transition === "crossfade") {
      overlap = Math.min(transitionDur, items[i - 1].duration * 0.35, dur * 0.35);
    }
    const start = Math.max(0, cursor - overlap);
    const end = start + dur;
    spans.push({ item, start, end });
    cursor = end;
  }
  return { spans, totalDuration: cursor };
}

export function formatTimecode(sec: number): string {
  const clamped = Math.max(0, sec);
  const mins = Math.floor(clamped / 60);
  const rem = clamped - mins * 60;
  const whole = Math.floor(rem);
  const tenths = Math.floor((rem - whole) * 10);
  if (mins > 0) {
    return `${mins}:${whole.toString().padStart(2, "0")}`;
  }
  return tenths > 0 ? `${whole}.${tenths}s` : `${whole}s`;
}

export function BackgroundTab({
  mediaItems,
  selectedMediaId,
  mediaFitMode,
  mediaTransition,
  outputQuality,
  aspectRatio,
  estimatedAudioSec,
  pickingMedia,
  onSelectMedia,
  onPickMedia,
  onUpdateItem,
  onMoveItem,
  onRemoveItem,
  onClearMedia,
  onChangeFitMode,
  onChangeTransition,
  onChangeQuality,
  onChangeAspect,
}: BackgroundTabProps) {
  const primaryMedia = mediaItems[0]?.info ?? null;
  const spec = computeOutputSpec(primaryMedia, outputQuality, aspectRatio);
  const { spans, totalDuration } = useMemo(
    () => computeTimelineSpans(mediaItems, mediaTransition),
    [mediaItems, mediaTransition]
  );

  const syncHint = useMemo(() => {
    if (mediaItems.length === 0 || estimatedAudioSec <= 0) return null;
    if (totalDuration > estimatedAudioSec + 0.5) {
      return "Cuts cleanly when narration ends";
    }
    if (mediaFitMode === "stretch") return "Stretches images to match narration";
    if (mediaFitMode === "hold_last") return "Holds final visual until narration ends";
    return "Loops sequence to match narration";
  }, [mediaItems.length, estimatedAudioSec, totalDuration, mediaFitMode]);

  return (
    <div className="flex flex-col gap-2.5 max-h-[296px] overflow-y-auto pr-1">
      {/* Add Media Action Bar */}
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={onPickMedia}
          disabled={pickingMedia}
          className="flex-1 py-2.5 px-3.5 rounded-xl border border-dashed border-zinc-700 hover:border-amber-500/70 bg-[#121215] hover:bg-amber-500/5 transition-all flex items-center justify-center gap-2.5 cursor-pointer disabled:opacity-60"
        >
          <div className="w-7 h-7 rounded-full bg-zinc-800/90 flex items-center justify-center text-amber-400 shrink-0">
            <Plus className="w-4 h-4" />
          </div>
          <div className="text-left min-w-0">
            <div className="text-xs font-medium text-zinc-200 truncate">
              {mediaItems.length > 0
                ? "Add videos or images to sequence"
                : "Attach videos or images (.mp4, .png, .jpg...)"}
            </div>
            <div className="text-[10.5px] text-zinc-500 truncate">
              Select multiple files or drag &amp; drop onto preview
            </div>
          </div>
        </button>

        {mediaItems.length > 0 && (
          <button
            type="button"
            onClick={onClearMedia}
            title="Clear all background media"
            className="h-12 px-2.5 rounded-xl border border-zinc-800 bg-[#121215] hover:border-rose-500/50 hover:text-rose-300 text-zinc-400 text-xs transition-colors cursor-pointer shrink-0"
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        )}
      </div>

      {/* Mini Timeline Sequence Editor */}
      {mediaItems.length > 0 && (
        <div className="rounded-xl border border-zinc-800 bg-[#121215] p-2.5 space-y-2">
          <div className="flex items-center justify-between gap-2 text-[11px]">
            <span className="text-zinc-200 font-medium">
              Timeline ({mediaItems.length} {mediaItems.length === 1 ? "item" : "items"} •{" "}
              <span className="text-amber-400 font-mono">{formatTimecode(totalDuration)}</span>)
            </span>
            {estimatedAudioSec > 0 && (
              <span className="text-zinc-400 font-mono truncate">
                Audio ~{formatTimecode(estimatedAudioSec)}
              </span>
            )}
          </div>

          <div className="space-y-1.5 max-h-[156px] overflow-y-auto pr-0.5">
            {spans.map(({ item, start, end }, idx) => {
              const isSelected = item.id === selectedMediaId;
              const isImage = (item.info.media_type ?? "video") === "image";
              const srcDur = Math.max(0.5, item.info.duration || 6);
              const availSrc = Math.max(0.5, srcDur - item.trim_start);
              const loopsClip = !isImage && item.duration > availSrc + 0.1;

              return (
                <div
                  key={item.id}
                  className={`rounded-lg border transition-colors ${
                    isSelected
                      ? "border-amber-500/70 bg-amber-500/[0.06]"
                      : "border-zinc-800/90 bg-[#18181B] hover:border-zinc-700"
                  }`}
                >
                  {/* Compact Header Row */}
                  <div
                    onClick={() => onSelectMedia(item.id)}
                    className="p-1.5 flex items-center gap-2 cursor-pointer"
                  >
                    <div className="relative w-11 h-7 rounded bg-[#0E0E10] border border-zinc-800 overflow-hidden shrink-0">
                      <img
                        src={api.thumbnailUrl(item.info.path)}
                        alt={item.info.filename}
                        className="w-full h-full object-cover"
                      />
                      <span
                        className={`absolute bottom-0.5 left-0.5 px-1 rounded text-[8px] font-bold uppercase leading-tight ${
                          isImage
                            ? "bg-amber-500/90 text-[#0E0E10]"
                            : "bg-sky-400/90 text-[#0E0E10]"
                        }`}
                      >
                        {isImage ? "IMG" : "VID"}
                      </span>
                    </div>

                    <div className="flex-1 min-w-0">
                      <div className="text-[11.5px] font-medium text-zinc-100 truncate">
                        {item.info.filename}
                      </div>
                      <div className="text-[10px] text-zinc-400 font-mono flex items-center gap-1.5">
                        <span>
                          {formatTimecode(start)} – {formatTimecode(end)}
                        </span>
                        <span className="text-zinc-600">•</span>
                        <span className="text-amber-300/90">{item.duration.toFixed(1)}s</span>
                      </div>
                    </div>

                    <div
                      className="flex items-center gap-0.5 shrink-0"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <button
                        type="button"
                        disabled={idx === 0}
                        onClick={() => onMoveItem(item.id, -1)}
                        title="Move earlier"
                        className="p-1 rounded text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800 disabled:opacity-30 cursor-pointer disabled:cursor-default"
                      >
                        <ArrowUp className="w-3 h-3" />
                      </button>
                      <button
                        type="button"
                        disabled={idx === spans.length - 1}
                        onClick={() => onMoveItem(item.id, 1)}
                        title="Move later"
                        className="p-1 rounded text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800 disabled:opacity-30 cursor-pointer disabled:cursor-default"
                      >
                        <ArrowDown className="w-3 h-3" />
                      </button>
                      <button
                        type="button"
                        onClick={() => onRemoveItem(item.id)}
                        title="Remove from timeline"
                        className="p-1 rounded text-zinc-500 hover:text-rose-400 hover:bg-rose-500/10 cursor-pointer"
                      >
                        <Trash2 className="w-3 h-3" />
                      </button>
                    </div>
                  </div>

                  {/* Inline Tiny Editor when Selected */}
                  {isSelected && (
                    <div className="px-2 pb-2 pt-1 border-t border-zinc-800/80 space-y-1.5 text-[11px]">
                      <div className="grid grid-cols-2 gap-2">
                        <label className="flex flex-col gap-0.5">
                          <span className="text-[10px] text-zinc-400">Duration (sec)</span>
                          <div className="flex items-center gap-1">
                            <input
                              type="number"
                              min={0.5}
                              max={3600}
                              step={0.5}
                              value={Number(item.duration.toFixed(1))}
                              onChange={(e) => {
                                const val = parseFloat(e.target.value);
                                if (!Number.isNaN(val)) {
                                  onUpdateItem(item.id, {
                                    duration: Math.max(0.5, Math.min(3600, val)),
                                  });
                                }
                              }}
                              className="w-full h-7 px-2 rounded-md bg-[#0E0E10] border border-zinc-700 text-zinc-100 font-mono text-[11px] focus:outline-none focus:border-amber-500"
                            />
                          </div>
                        </label>

                        <label className="flex flex-col gap-0.5">
                          <span className="text-[10px] text-zinc-400">Ends at (sec)</span>
                          <input
                            type="number"
                            min={Number((start + 0.5).toFixed(1))}
                            max={7200}
                            step={0.5}
                            value={Number(end.toFixed(1))}
                            onChange={(e) => {
                              const newEnd = parseFloat(e.target.value);
                              if (!Number.isNaN(newEnd)) {
                                const newDur = Math.max(0.5, newEnd - start);
                                onUpdateItem(item.id, { duration: Number(newDur.toFixed(1)) });
                              }
                            }}
                            className="w-full h-7 px-2 rounded-md bg-[#0E0E10] border border-zinc-700 text-zinc-100 font-mono text-[11px] focus:outline-none focus:border-amber-500"
                          />
                        </label>
                      </div>

                      {isImage ? (
                        <div className="flex items-center justify-between pt-0.5">
                          <span className="inline-flex items-center gap-1 text-[10.5px] text-zinc-400">
                            <ImageIcon className="w-3 h-3 text-amber-400" />
                            {item.info.width}×{item.info.height}
                          </span>
                          <button
                            type="button"
                            onClick={() => onUpdateItem(item.id, { ken_burns: !item.ken_burns })}
                            className={`px-2 py-0.5 rounded-md border text-[10.5px] font-medium transition-colors cursor-pointer ${
                              item.ken_burns
                                ? "border-amber-500/70 bg-amber-500/15 text-amber-300"
                                : "border-zinc-700 bg-[#0E0E10] text-zinc-400"
                            }`}
                          >
                            Slow Zoom: {item.ken_burns ? "On" : "Off"}
                          </button>
                        </div>
                      ) : (
                        <div className="flex items-center justify-between gap-2 pt-0.5">
                          <label className="flex items-center gap-1.5 text-[10.5px] text-zinc-400">
                            <Scissors className="w-3 h-3 text-sky-400" />
                            <span>Start In</span>
                            <input
                              type="number"
                              min={0}
                              max={Math.max(0, Number((srcDur - 0.5).toFixed(1)))}
                              step={0.5}
                              value={Number(item.trim_start.toFixed(1))}
                              onChange={(e) => {
                                const val = parseFloat(e.target.value);
                                if (!Number.isNaN(val)) {
                                  const clamped = Math.max(0, Math.min(srcDur - 0.5, val));
                                  onUpdateItem(item.id, { trim_start: clamped });
                                }
                              }}
                              className="w-16 h-6 px-1.5 rounded bg-[#0E0E10] border border-zinc-700 text-zinc-100 font-mono text-[11px] focus:outline-none focus:border-amber-500"
                            />
                            <span>s</span>
                          </label>
                          <div className="flex items-center gap-1.5 text-[10px] text-zinc-400">
                            <span>{loopsClip ? "Loops clip" : `Src ${srcDur.toFixed(1)}s`}</span>
                            <button
                              type="button"
                              onClick={() =>
                                onUpdateItem(item.id, {
                                  trim_start: 0,
                                  duration: Number(srcDur.toFixed(1)),
                                })
                              }
                              className="px-1.5 py-0.5 rounded bg-zinc-800 hover:bg-zinc-700 text-zinc-300 cursor-pointer"
                            >
                              Full
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          {/* Length Sync + Transition Controls */}
          <div className="pt-1 border-t border-zinc-800/80 grid grid-cols-12 gap-2 items-center">
            <div className={mediaItems.length > 1 ? "col-span-7 space-y-1" : "col-span-12 space-y-1"}>
              <div className="text-[10px] text-zinc-400">If shorter than narration</div>
              <div className="grid grid-cols-3 gap-1">
                {FIT_OPTIONS.map((opt) => {
                  const active = mediaFitMode === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      title={opt.hint}
                      onClick={() => onChangeFitMode(opt.id)}
                      className={`h-7 rounded-md border text-[10.5px] font-medium transition-colors cursor-pointer ${
                        active
                          ? "border-amber-500 bg-amber-500/15 text-amber-300"
                          : "border-zinc-800 bg-[#18181B] text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      {opt.label}
                    </button>
                  );
                })}
              </div>
            </div>

            {mediaItems.length > 1 && (
              <div className="col-span-5 space-y-1">
                <div className="text-[10px] text-zinc-400">Transition</div>
                <div className="grid grid-cols-2 gap-1">
                  {(
                    [
                      { id: "cut", label: "Cut" },
                      { id: "crossfade", label: "Fade" },
                    ] as { id: MediaTransition; label: string }[]
                  ).map((opt) => {
                    const active = mediaTransition === opt.id;
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => onChangeTransition(opt.id)}
                        className={`h-7 rounded-md border text-[10.5px] font-medium transition-colors cursor-pointer ${
                          active
                            ? "border-amber-500 bg-amber-500/15 text-amber-300"
                            : "border-zinc-800 bg-[#18181B] text-zinc-400 hover:text-zinc-200"
                        }`}
                      >
                        {opt.label}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>

          {syncHint && (
            <div className="flex items-center justify-between text-[10.5px] text-zinc-400 pt-0.5">
              <span className="inline-flex items-center gap-1">
                <Repeat className="w-3 h-3 text-amber-400" />
                {syncHint}
              </span>
              <span className="inline-flex items-center gap-1 text-zinc-500">
                <VolumeX className="w-3 h-3 text-amber-400/80" />
                Muted
              </span>
            </div>
          )}
        </div>
      )}

      {/* Common Aspect Ratios ONLY */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between text-xs">
          <span className="text-zinc-200 font-medium">Aspect Ratio</span>
          <span className="text-[11px] text-zinc-400">
            {aspectRatio === "auto" ? "Matches first item" : `Center-cropped to ${aspectRatio}`}
          </span>
        </div>
        <div className="grid grid-cols-5 gap-1.5">
          {ASPECT_OPTIONS.map((opt) => {
            const active = aspectRatio === opt.id;
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => onChangeAspect(opt.id)}
                title={opt.hint}
                className={`h-8 rounded-lg border text-[11.5px] font-medium transition-colors cursor-pointer ${
                  active
                    ? "border-amber-500 bg-amber-500/15 text-amber-300"
                    : "border-zinc-800 bg-[#121215] text-zinc-400 hover:text-zinc-200 hover:border-zinc-700"
                }`}
              >
                {opt.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Output Resolution Selector */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between text-xs">
          <span className="text-zinc-200 font-medium">Export Resolution</span>
          <span className="text-[11px] text-amber-400 font-mono">
            {spec.w}×{spec.h}
          </span>
        </div>
        <div className="grid grid-cols-5 gap-1.5">
          {QUALITY_OPTIONS.map((opt) => {
            const active = outputQuality === opt.id;
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => onChangeQuality(opt.id)}
                className={`h-8 rounded-lg border text-[11px] font-medium transition-colors cursor-pointer ${
                  active
                    ? "border-amber-500 bg-amber-500/15 text-amber-300"
                    : "border-zinc-800 bg-[#121215] text-zinc-400 hover:text-zinc-200 hover:border-zinc-700"
                }`}
              >
                {opt.label}
              </button>
            );
          })}
        </div>
      </div>

      {primaryMedia && spec.upscaled && (
        <div className="flex items-center gap-1.5 text-[11px] text-amber-300/90 bg-amber-500/10 border border-amber-500/20 rounded-lg px-2.5 py-1.5">
          <Sparkles className="w-3 h-3 shrink-0" />
          <span>
            Upscaling {Math.min(primaryMedia.width, primaryMedia.height)}p → {spec.w}×{spec.h} for crisp HD captions.
          </span>
        </div>
      )}

      {mediaItems.length === 0 && (
        <div className="flex items-center gap-2 text-[11px] text-zinc-500 pt-0.5">
          <Film className="w-3.5 h-3.5 text-zinc-600" />
          <span>Mix videos &amp; images freely; background audio is always muted.</span>
        </div>
      )}
    </div>
  );
}
