import { defaultEffects } from "./effects";
import type {
  AspectPreset,
  MediaFitMode,
  MediaTimelineItem,
  MediaTransition,
  Orientation,
  OutputQuality,
  ScenePlanItem,
  VideoInfo,
} from "../types";

export const CAPTION_FONTS: { id: string; label: string; tag: string; scale: number }[] = [
  { id: "Montserrat ExtraBold", label: "Montserrat", tag: "Bold Classic", scale: 1.0 },
  { id: "Poppins", label: "Poppins", tag: "Modern Rounded", scale: 1.0 },
  { id: "Bebas Neue", label: "Bebas Neue", tag: "Cinematic Tall", scale: 1.22 },
  { id: "Playfair Display", label: "Playfair Display", tag: "Literary Serif", scale: 1.04 },
  { id: "Cinzel", label: "Cinzel", tag: "Fantasy Carved", scale: 0.96 },
  { id: "Inter", label: "Inter", tag: "Clean Minimal", scale: 0.98 },
  { id: "Cairo", label: "Cairo", tag: "Arabic & Modern", scale: 1.04 },
];

export const CAPTION_FONT_SCALE: Record<string, number> = Object.fromEntries(
  CAPTION_FONTS.map((f) => [f.id, f.scale])
);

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

/** How long two neighbours share the screen while one changes into the other. */
export const sharedSeconds = (transition: MediaTransition, wanted: number, before: number, after: number) =>
  transition === "cut" ? 0 : Math.min(wanted, before * 0.35, after * 0.35);

export function computeTimelineSpans(
  items: MediaTimelineItem[],
  transition: MediaTransition,
  transitionDur: number
): { spans: TimelineSpan[]; totalDuration: number } {
  const spans: TimelineSpan[] = [];
  let cursor = 0;
  for (let i = 0; i < items.length; i++) {
    const item = items[i];
    const dur = Math.max(0.5, item.duration);
    const overlap = i > 0 ? sharedSeconds(transition, transitionDur, items[i - 1].duration, dur) : 0;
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

export function fitModeLabel(mode: MediaFitMode): string {
  if (mode === "stretch") return "Auto-Fit";
  if (mode === "hold_last") return "Hold Last";
  return "Loop";
}

export function splitParagraphs(text: string): string[] {
  return text
    .replace(/\r\n/g, "\n")
    .split(/\n[ \t]*\n+/)
    .map((p) => p.trim())
    .filter(Boolean);
}

export function estimateNarrationSeconds(
  title: string,
  text: string,
  speed: number
): number {
  const titleWords = title.trim() ? title.trim().split(/\s+/).length : 0;
  const bodyWords = text.trim() ? text.trim().split(/\s+/).length : 0;
  const totalWords = titleWords + bodyWords;
  if (totalWords <= 0) return 0;

  const paragraphCount = splitParagraphs(text).length;
  const pauseCount = Math.max(0, paragraphCount - 1) + (title.trim() ? 1 : 0);
  const wordsPerMin = 158 * Math.max(0.5, speed);
  return Math.max(1, Math.round((totalWords / wordsPerMin) * 60 + pauseCount * 0.65));
}

export function formatEstDuration(totalSec: number): string {
  if (totalSec <= 0) return "0s";
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  if (mins === 0) return `~${secs}s`;
  return `~${mins}m ${secs.toString().padStart(2, "0")}s`;
}

export function scenesToTimelineItems(scenes: ScenePlanItem[]): MediaTimelineItem[] {
  return scenes
    .filter((s) => Boolean(s.image_info))
    .map((s) => ({
      id: `ai-${s.id}`,
      info: { ...s.image_info!, filename: `Scene ${s.index} — ${s.summary}` },
      duration: Math.max(1.5, s.duration),
      trim_start: 0,
      trim_end: null,
      ...defaultEffects(true),
      paragraph_start: s.paragraph_start,
      paragraph_end: s.paragraph_end,
    }));
}
