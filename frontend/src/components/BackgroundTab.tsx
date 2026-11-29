import { Film, Repeat, Sparkles, Upload, VolumeX } from "lucide-react";
import type { AspectPreset, Orientation, OutputQuality, VideoInfo } from "../types";

interface BackgroundTabProps {
  video: VideoInfo | null;
  outputQuality: OutputQuality;
  aspectRatio: AspectPreset;
  pickingVideo: boolean;
  onChangeQuality: (q: OutputQuality) => void;
  onChangeAspect: (a: AspectPreset) => void;
  onPickVideo: () => void;
}

const ASPECT_OPTIONS: { id: AspectPreset; label: string; hint: string }[] = [
  { id: "auto", label: "Auto", hint: "Match video" },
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

const ASPECT_RATIOS: Record<Exclude<AspectPreset, "auto">, [number, number]> = {
  "16:9": [16, 9],
  "9:16": [9, 16],
  "1:1": [1, 1],
  "4:5": [4, 5],
};

export function computeOutputSpec(
  video: VideoInfo | null,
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
  const srcW = video ? video.width : 1920;
  const srcH = video ? video.height : 1080;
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
    aspectLabel = video ? video.aspect_label : "16:9";
  }

  const ratio = outW / outH;
  const orientation: Orientation =
    ratio < 0.85 ? "portrait" : ratio > 1.25 ? "landscape" : "square";
  const srcRatio = srcW / srcH;
  const cropped = Boolean(video && Math.abs(ratio - srcRatio) > 0.03);
  const upscaled = Boolean(video && desiredShort > shortSide);

  return { w: outW, h: outH, ratio, aspectLabel, orientation, upscaled, cropped };
}

function formatDuration(sec: number): string {
  const s = Math.max(0, Math.round(sec));
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return m > 0 ? `${m}m ${rem.toString().padStart(2, "0")}s` : `${rem}s`;
}

export function BackgroundTab({
  video,
  outputQuality,
  aspectRatio,
  pickingVideo,
  onChangeQuality,
  onChangeAspect,
  onPickVideo,
}: BackgroundTabProps) {
  const spec = computeOutputSpec(video, outputQuality, aspectRatio);

  return (
    <div className="flex flex-col gap-2.5 max-h-[268px] overflow-y-auto pr-1">
      <button
        type="button"
        onClick={onPickVideo}
        disabled={pickingVideo}
        className="w-full py-3 px-4 rounded-xl border border-dashed border-zinc-700 hover:border-amber-500/70 bg-[#121215] hover:bg-amber-500/5 transition-all flex items-center justify-center gap-3 cursor-pointer disabled:opacity-60"
      >
        <div className="w-8 h-8 rounded-full bg-zinc-800/90 flex items-center justify-center text-amber-400 shrink-0">
          <Upload className="w-4 h-4" />
        </div>
        <div className="text-left">
          <div className="text-xs font-medium text-zinc-200">
            {video ? "Choose a different background video" : "Attach background video (.mp4, .mov, .mkv)"}
          </div>
          <div className="text-[11px] text-zinc-500">
            Or drag &amp; drop onto the preview stage
          </div>
        </div>
      </button>

      {/* Common Aspect Ratios ONLY */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between text-xs">
          <span className="text-zinc-200 font-medium">Aspect Ratio</span>
          <span className="text-[11px] text-zinc-400">
            {aspectRatio === "auto" ? "Matches source video" : `Center-cropped to ${aspectRatio}`}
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

      {video && (
        <div className="rounded-xl border border-zinc-800 bg-[#121215] p-2.5 space-y-1.5 text-xs">
          <div className="flex items-center gap-2 text-zinc-100 font-medium truncate">
            <Film className="w-3.5 h-3.5 text-amber-400 shrink-0" />
            <span className="truncate">{video.filename}</span>
          </div>
          <div className="flex items-center justify-between text-[11.5px] text-zinc-400">
            <span>
              Source: <span className="text-zinc-200">{video.width}×{video.height}</span> ({video.aspect_label})
            </span>
            <span>
              {formatDuration(video.duration)} • {video.fps} fps
            </span>
          </div>
          {spec.upscaled && (
            <div className="flex items-center gap-1.5 text-[11px] text-amber-300/90 bg-amber-500/10 border border-amber-500/20 rounded-lg px-2 py-1">
              <Sparkles className="w-3 h-3 shrink-0" />
              <span>
                Upscaling {Math.min(video.width, video.height)}p → {spec.w}×{spec.h} for crisp HD captions.
              </span>
            </div>
          )}
          <div className="pt-0.5 flex items-center gap-2">
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-zinc-800/90 text-zinc-300 text-[10.5px]">
              <VolumeX className="w-3 h-3 text-amber-400" />
              Muted
            </span>
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md bg-zinc-800/90 text-zinc-300 text-[10.5px]">
              <Repeat className="w-3 h-3 text-amber-400" />
              Auto-Loop
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
