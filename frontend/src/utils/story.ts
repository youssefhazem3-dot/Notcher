import type {
  CaptionSettings,
  CharacterProfile,
  LineEmotion,
  MediaTimelineItem,
  NarrationStatus,
  NarrationWord,
  ScenePlanItem,
  ScriptLine,
} from "../types";
import type { TimelineSpan } from "./media";

export const EMOTIONS: { id: LineEmotion; label: string }[] = [
  { id: "neutral", label: "Neutral" },
  { id: "happy", label: "Happy" },
  { id: "excited", label: "Excited" },
  { id: "tender", label: "Tender" },
  { id: "teasing", label: "Teasing" },
  { id: "sarcastic", label: "Sarcastic" },
  { id: "serious", label: "Serious" },
  { id: "questioning", label: "Questioning" },
  { id: "sad", label: "Sad" },
  { id: "somber", label: "Somber" },
  { id: "fearful", label: "Fearful" },
  { id: "angry", label: "Angry" },
  { id: "shouting", label: "Shouting" },
  { id: "whispering", label: "Whispering" },
];

export const isExpressiveVoice = (id: string) => /^(gemini|chatterbox):/.test(id);

export const voiceSourceOf = (id: string) =>
  id.startsWith("local:") ? "local" : isExpressiveVoice(id) ? "expressive" : "online";

const PALETTE = ["#7DD3FC", "#FDA4AF", "#86EFAC", "#D8B4FE", "#FDBA74", "#5EEAD4", "#F0ABFC", "#BEF264"];

export type ColorMap = Record<string, string>;

/**
 * One caption color per character. Names come in the order the novel met them, so nobody's
 * color changes when a new character appears, and colors repeat only once all are taken.
 */
export function castColors(names: string[], profiles: CharacterProfile[]): ColorMap {
  const colors: ColorMap = {};
  for (const p of profiles) if (p.color) colors[p.name.trim().toLowerCase()] = p.color;
  let next = 0;
  for (const name of names) {
    const key = name.trim().toLowerCase();
    if (key && !colors[key]) colors[key] = PALETTE[next++ % PALETTE.length];
  }
  return colors;
}

export const speakerColor = (name: string, colors: ColorMap) => colors[name.trim().toLowerCase()] ?? PALETTE[0];

/** Profiles of the people a scene shows, matching "Sarah" with "Sarah Whitlock". */
export function profilesInScene(scene: ScenePlanItem, profiles: CharacterProfile[]): CharacterProfile[] {
  return (scene.characters ?? []).flatMap((name) => {
    const words = name.toLowerCase().split(/\s+/);
    const hit =
      profiles.find((p) => p.name.toLowerCase() === name.toLowerCase()) ??
      profiles.find((p) => p.name.toLowerCase().split(/\s+/).some((w) => w.length > 2 && words.includes(w)));
    return hit ? [hit] : [];
  });
}

/** Where each old paragraph went after an edit, so pictures stay with their text. */
export function paragraphMapper(before: ScriptLine[], after: ScriptLine[]): ((p: number) => number) | null {
  const group = (lines: ScriptLine[]) => {
    const out: string[] = [];
    for (const l of lines) out[l.paragraph] = `${out[l.paragraph] ?? ""} ${l.text}`;
    return out;
  };
  const oldParas = group(before);
  const newParas = group(after);
  if (oldParas.length === 0 || newParas.length === 0) return null;
  const map: number[] = [];
  let from = 0;
  oldParas.forEach((text, i) => {
    const found = newParas.indexOf(text, from);
    if (found >= 0) from = found + 1;
    map[i] = found >= 0 ? found : Math.min(newParas.length - 1, i === 0 ? 0 : map[i - 1] + 1);
  });
  if (map.every((v, i) => v === i)) return null;
  return (p) => map[Math.min(p, map.length - 1)] ?? p;
}

export const canSync = (items: MediaTimelineItem[]) =>
  items.length > 1 && items.every((it) => it.paragraph_start != null);

/** When each picture appears during the previewed narration (mirrors media_timeline.py). */
export function syncedSpans(items: MediaTimelineItem[], narration: NarrationStatus, overlap: number): TimelineSpan[] {
  const starts = new Map<number, number>();
  for (const l of narration.lines) if (!starts.has(l.paragraph)) starts.set(l.paragraph, l.start);
  const last = Math.max(0, ...starts.keys());
  const ordered = [...items].sort((a, b) => (a.paragraph_start ?? 0) - (b.paragraph_start ?? 0));
  const begin: number[] = [];
  ordered.forEach((it, i) => {
    let p = Math.min(it.paragraph_start ?? 0, last);
    while (!starts.has(p) && p < last) p += 1;
    begin.push(i === 0 ? 0 : Math.max(starts.get(p) ?? 0, begin[i - 1] + 1.2));
  });
  return ordered.map((item, i) => ({
    item, start: begin[i], end: i + 1 < begin.length ? begin[i + 1] + overlap : Math.max(narration.duration, begin[i] + 1.2),
  }));
}

export interface CaptionBatch {
  words: NarrationWord[];
  start: number;
  end: number;
}

/** Groups words into on-screen chunks the way the exported captions do. */
export function batchWords(words: NarrationWord[], captions: CaptionSettings): CaptionBatch[] {
  const target = Math.max(1, captions.words_per_chunk);
  const split = captions.speaker_colors || captions.emotion_styles;
  const batches: CaptionBatch[] = [];
  let buf: NarrationWord[] = [];
  const flush = () => {
    if (buf.length) batches.push({ words: buf, start: buf[0].start, end: buf[buf.length - 1].end });
    buf = [];
  };
  for (const w of words) {
    const prev = buf[buf.length - 1];
    if (prev && (w.paragraph !== prev.paragraph || (split && (w.speaker !== prev.speaker || w.emotion !== prev.emotion)))) {
      flush();
    }
    buf.push(w);
    const spoken = buf.filter((x) => !x.silent).length;
    const endsSentence = /[.!?…؟。！？]["'”’\])」』»]*$/.test(w.text);
    if (spoken >= target || (endsSentence && spoken >= Math.max(2, Math.floor(target / 2)))) flush();
  }
  flush();
  return batches;
}

/** Same sizes and slants as the exported captions. */
export const EMOTION_LOOK: Record<string, { scale: number; italic: boolean }> = {
  shouting: { scale: 1.22, italic: false },
  angry: { scale: 1.12, italic: false },
  excited: { scale: 1.08, italic: false },
  fearful: { scale: 1.04, italic: true },
  whispering: { scale: 0.84, italic: true },
  sad: { scale: 0.94, italic: true },
  somber: { scale: 0.94, italic: true },
  tender: { scale: 0.96, italic: true },
};
