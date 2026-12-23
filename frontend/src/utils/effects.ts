import type { Look, MediaTimelineItem, MediaTransition, Motion, Overlay, PictureEffects, PictureStory, ScriptLine } from "../types";

type Option<T> = { id: T; label: string; hint: string };

export const MOTIONS: Option<Motion>[] = [
  { id: "director", label: "Director", hint: "Travels between the wide view and close-ups for as long as the picture stays" },
  { id: "zoom_in", label: "Push in", hint: "Moves toward the subject, then eases back" },
  { id: "zoom_out", label: "Pull back", hint: "Starts close and reveals the scene" },
  { id: "pan_left", label: "Pan left", hint: "Sweeps from right to left" },
  { id: "pan_right", label: "Pan right", hint: "Sweeps from left to right" },
  { id: "pan_up", label: "Rise", hint: "Climbs from the bottom to the top" },
  { id: "pan_down", label: "Descend", hint: "Sinks from the top to the bottom" },
  { id: "drift", label: "Drift", hint: "Floats across the picture in slow diagonals" },
  { id: "orbit", label: "Orbit", hint: "Circles gently around the middle" },
  { id: "tilt3d", label: "3D sway", hint: "Turns the picture in space" },
  { id: "spiral", label: "Spiral", hint: "Rolls while pushing in" },
  { id: "dutch", label: "Dutch tilt", hint: "Uneasy, leaning camera" },
  { id: "handheld", label: "Handheld", hint: "As if someone is holding the camera" },
  { id: "punch", label: "Punch zoom", hint: "Sudden snaps to a close-up and back" },
  { id: "heartbeat", label: "Heartbeat", hint: "Pulses like a racing heart" },
  { id: "quake", label: "Quake", hint: "Hits that shake the frame" },
  { id: "none", label: "Still", hint: "No movement" },
];

export const OVERLAYS: Option<Overlay>[] = [
  { id: "none", label: "None", hint: "Nothing over the picture" },
  { id: "dust", label: "Dust", hint: "Specks floating in the light" },
  { id: "light_rays", label: "Sunbeams", hint: "Warm rays from above" },
  { id: "light_leak", label: "Light leak", hint: "Glowing color washing over the lens" },
  { id: "bokeh", label: "Bokeh", hint: "Soft out-of-focus lights" },
  { id: "sparkles", label: "Sparkles", hint: "Twinkling stars" },
  { id: "fireflies", label: "Fireflies", hint: "Wandering, blinking lights" },
  { id: "magic", label: "Magic", hint: "Rising violet and blue motes" },
  { id: "embers", label: "Embers", hint: "Sparks from a fire" },
  { id: "sakura", label: "Sakura", hint: "Falling cherry petals" },
  { id: "leaves", label: "Leaves", hint: "Falling autumn leaves" },
  { id: "snow", label: "Snow", hint: "Drifting snowfall" },
  { id: "rain", label: "Rain", hint: "Steady rain" },
  { id: "storm", label: "Storm", hint: "Heavy rain with lightning" },
  { id: "fog", label: "Fog", hint: "Rolling mist" },
  { id: "speed_lines", label: "Speed lines", hint: "Anime action lines" },
  { id: "film", label: "Old film", hint: "Grain, dust and scratches" },
];

export const LOOKS: Option<Look>[] = [
  { id: "none", label: "Original", hint: "Colors as they are" },
  { id: "cinematic", label: "Cinematic", hint: "Teal shadows, warm light" },
  { id: "vivid", label: "Vivid", hint: "Punchy, saturated color" },
  { id: "golden", label: "Golden hour", hint: "Warm evening sun" },
  { id: "dream", label: "Dream", hint: "Soft glow" },
  { id: "memory", label: "Memory", hint: "Sepia flashback" },
  { id: "vintage", label: "Vintage", hint: "Faded film" },
  { id: "noir", label: "Noir", hint: "Hard black and white" },
  { id: "moonlight", label: "Moonlight", hint: "Turns day into night" },
  { id: "frost", label: "Frost", hint: "Pale and cold" },
  { id: "neon", label: "Neon", hint: "Violet city glow" },
  { id: "horror", label: "Horror", hint: "Drained, sickly green" },
  { id: "blood", label: "Blood", hint: "Deep red" },
];

export const TRANSITIONS: Option<MediaTransition>[] = [
  { id: "cut", label: "Cut", hint: "Switch at once" },
  { id: "mix", label: "Mix (varied)", hint: "A different change each time" },
  { id: "crossfade", label: "Fade", hint: "" },
  { id: "dip_black", label: "Dip to black", hint: "" },
  { id: "flash", label: "White flash", hint: "" },
  { id: "dissolve", label: "Dissolve", hint: "" },
  { id: "blur", label: "Blur", hint: "" },
  { id: "zoom", label: "Zoom through", hint: "" },
  { id: "slide", label: "Slide", hint: "" },
  { id: "rise", label: "Slide up", hint: "" },
  { id: "wipe", label: "Soft wipe", hint: "" },
  { id: "circle", label: "Circle", hint: "" },
  { id: "clock", label: "Clock sweep", hint: "" },
  { id: "pixels", label: "Pixelate", hint: "" },
];

export const defaultEffects = (isImage: boolean): PictureEffects => ({
  motion: isImage ? "director" : "none",
  motion_strength: 1,
  look: "none",
  overlay: "none",
  fx_strength: 1,
});

export const effectsOf = ({ motion, motion_strength, look, overlay, fx_strength }: PictureEffects): PictureEffects => ({
  motion, motion_strength, look, overlay, fx_strength,
});

/** Items saved before effects existed had only an on/off "slow zoom". */
export function withEffects(item: MediaTimelineItem & { ken_burns?: boolean }): MediaTimelineItem {
  const { ken_burns, ...rest } = item;
  const base = defaultEffects((item.info.media_type ?? "video") === "image");
  return { ...base, ...(ken_burns === false ? { motion: "none" as const } : {}), ...rest };
}

// ------------------------------------------------------------------ camera
// The same maths as backend/services/visual_effects.py, so the preview shows what gets exported.

export type Point = [number, number];
type Key = [t: number, x: number, y: number, z: number, r: number];
type Pose = [x: number, y: number, z: number, r: number];
type Channel = "x" | "y" | "z" | "r" | "h" | "v";

export interface CameraPlan {
  keys: Key[];
  waves: [Channel, number, number, number][];
  pulse: number;
  impact: boolean;
}

export const CENTER: Point[] = [[0.5, 0.5], [0.35, 0.45], [0.65, 0.45]];

const LEG: Partial<Record<Motion, number>> = {
  director: 9, zoom_in: 12, zoom_out: 12, pan_left: 12, pan_right: 12, pan_up: 12, pan_down: 12, drift: 11,
  spiral: 12, dutch: 10,
};

export function cameraPlan(motion: Motion, duration: number, focus: Point[], s: number, seed: number): CameraPlan {
  const [f0, f1, f2] = [...focus, ...CENTER];
  const plan = (keys: Key[], waves: CameraPlan["waves"] = [], more: Partial<CameraPlan> = {}): CameraPlan => ({
    keys, waves, pulse: 0, impact: false, ...more,
  });
  const legs = (poses: Pose[], shift = 0) => {
    const n = Math.max(1, Math.floor(duration / LEG[motion]! + 0.5));
    return plan(Array.from({ length: n + 1 }, (_, i): Key => [(i * duration) / n, ...poses[(i + shift) % poses.length]]));
  };
  const still = (z: number, waves: CameraPlan["waves"] = [], more: Partial<CameraPlan> = {}) =>
    plan([[0, 0.5, 0.5, z, 0]], waves, more);

  switch (motion) {
    case "director":
      return legs(
        [
          [0.5, 0.5, 1.05, 0],
          [...f0, 1 + 0.42 * s, 0.7 * s],
          [...f1, 1 + 0.28 * s, -0.6 * s],
          [0.5, 0.42, 1 + 0.12 * s, 0],
          [...f2, 1 + 0.36 * s, -0.8 * s],
          [...f0, 1 + 0.55 * s, 0.4 * s],
        ],
        (seed * 2) % 6
      );
    case "zoom_in":
      return legs([[0.5, 0.5, 1.02, 0], [...f0, 1.02 + 0.33 * s, 0]]);
    case "zoom_out":
      return legs([[...f0, 1.04 + 0.36 * s, 0], [0.5, 0.5, 1.02, 0]]);
    case "pan_left":
      return legs([[1, 0.5, 1 + 0.26 * s, 0], [0, 0.5, 1 + 0.26 * s, 0]]);
    case "pan_right":
      return legs([[0, 0.5, 1 + 0.26 * s, 0], [1, 0.5, 1 + 0.26 * s, 0]]);
    case "pan_up":
      return legs([[0.5, 1, 1 + 0.26 * s, 0], [0.5, 0, 1 + 0.26 * s, 0]]);
    case "pan_down":
      return legs([[0.5, 0, 1 + 0.26 * s, 0], [0.5, 1, 1 + 0.26 * s, 0]]);
    case "drift": {
      const z = 1 + 0.2 * s;
      return legs([
        [0.2, 0.25, z, -0.8 * s], [0.8, 0.7, z + 0.1 * s, 0.8 * s], [0.75, 0.25, z, 0.5 * s], [0.25, 0.75, z + 0.1 * s, -0.5 * s],
      ]);
    }
    case "spiral":
      return legs([[0.5, 0.5, 1.04, -4 * s], [...f0, 1.1 + 0.42 * s, 5 * s]]);
    case "dutch": {
      const z = 1 + 0.12 * s;
      return legs([[0.42, 0.5, z, -4.5 * s], [0.58, 0.5, z + 0.08 * s, 4.5 * s]]);
    }
    case "punch": {
      const spot = (close: boolean): [number, number, number] => (close ? [...f0, 1 + 0.4 * s] : [0.5, 0.5, 1.03]);
      const keys: Key[] = [[0, 0.5, 0.5, 1.03, 0]];
      let close = false;
      for (let t = 0; t < duration; ) {
        const hold = close ? 3.2 : 3.8;
        const [x, y, z] = spot(close);
        keys.push([t + hold, x, y, z + 0.05 * s, 0]);
        close = !close;
        keys.push([t + hold + 0.22, ...spot(close), 0]);
        t += hold + 0.22;
      }
      return plan(keys);
    }
    case "orbit":
      return still(1 + 0.18 * s, [["x", 0.075 * s, 0.09, 0], ["y", 0.065 * s, 0.09, Math.PI / 2], ["r", 0.9 * s, 0.09, 1], ["z", 0.04 * s, 0.045, 0]]);
    case "tilt3d":
      return still(1.1 + 0.08 * s, [["h", 0.085 * s, 0.1, 0], ["v", 0.045 * s, 0.07, 1.3], ["x", 0.035 * s, 0.1, Math.PI], ["z", 0.03 * s, 0.05, 0.5]]);
    case "handheld":
      return still(1.05 + 0.05 * s, [
        ["x", 0.012 * s, 0.31, 0], ["x", 0.006 * s, 0.83, 2], ["x", 0.002 * s, 2.3, 1],
        ["y", 0.012 * s, 0.27, 1], ["y", 0.007 * s, 0.71, 0.3], ["y", 0.002 * s, 2.7, 4],
        ["r", 0.5 * s, 0.23, 0.7], ["r", 0.22 * s, 0.67, 2.2], ["z", 0.012 * s, 0.13, 0],
      ]);
    case "heartbeat":
      return plan([[0, ...f0, 1.05, 0]], [["z", 0.02 * s, 0.08, 0]], { pulse: 0.075 * s });
    case "quake":
      return still(1 + 0.12 * s, [
        ["x", 0.03 * s, 7.1, 0], ["x", 0.018 * s, 11.3, 1], ["y", 0.032 * s, 8.3, 2],
        ["y", 0.016 * s, 12.7, 0.4], ["r", 1.3 * s, 6.1, 0.8],
      ], { impact: true });
    default:
      return still(1);
  }
}

/** The part of a w x h picture on screen: top-left, top-right, bottom-left, bottom-right corners. */
export function cameraCorners(plan: CameraPlan, t: number, w: number, h: number): Point[] {
  const { keys } = plan;
  let a = keys[keys.length - 1];
  let b = a;
  for (let i = 0; i < keys.length - 1; i++) {
    if (t < keys[i + 1][0]) {
      [a, b] = [keys[i], keys[i + 1]];
      break;
    }
  }
  let u = b[0] > a[0] ? Math.min(1, Math.max(0, (t - a[0]) / (b[0] - a[0]))) : 0;
  u = u * u * (3 - 2 * u);
  const at = (i: number) => a[i] + (b[i] - a[i]) * u;
  const p: Record<Channel, number> = { x: at(1), y: at(2), z: at(3), r: at(4), h: 0, v: 0 };
  const env = plan.impact ? 0.1 + Math.exp(-2.4 * (t % 4)) : 1;
  for (const [channel, size, hz, phase] of plan.waves) p[channel] += env * size * Math.sin(2 * Math.PI * hz * t + phase);
  if (plan.pulse) {
    const beat = t % 1.3;
    p.z += plan.pulse * (Math.exp(-(((beat - 0.12) / 0.07) ** 2)) + 0.6 * Math.exp(-(((beat - 0.42) / 0.08) ** 2)));
  }
  const cos = Math.cos((p.r * Math.PI) / 180);
  const sin = Math.sin((p.r * Math.PI) / 180);
  const reach = Math.abs(sin);
  const m = 1 + Math.max(Math.abs(p.h), Math.abs(p.v));
  const z = Math.max(p.z, m * (cos + reach * Math.max(w / h, h / w)));
  const hx = ((0.5 * m) / z) * (cos + (reach * h) / w);
  const hy = ((0.5 * m) / z) * (cos + (reach * w) / h);
  const cx = Math.min(Math.max(p.x, hx), 1 - hx) * w;
  const cy = Math.min(Math.max(p.y, hy), 1 - hy) * h;
  return ([[-1, -1], [1, -1], [-1, 1], [1, 1]] as Point[]).map(([sx, sy]) => {
    const dx = ((sx * 0.5 * w) / z) * (1 - p.v * sy);
    const dy = ((sy * 0.5 * h) / z) * (1 - p.h * sx);
    return [cx + dx * cos - dy * sin, cy + dx * sin + dy * cos];
  });
}

/** CSS transform that stretches those corners over the whole frame (transform-origin must be 0 0). */
export function cameraTransform(plan: CameraPlan, t: number, w: number, h: number): string {
  const [[x0, y0], [x1, y1], [x3, y3], [x2, y2]] = cameraCorners(plan, t, w, h);
  // Projective map from the unit square to the corners, then inverted
  const sx = x0 - x1 + x2 - x3;
  const sy = y0 - y1 + y2 - y3;
  const [dx1, dx2, dy1, dy2] = [x1 - x2, x3 - x2, y1 - y2, y3 - y2];
  const den = dx1 * dy2 - dx2 * dy1;
  const g = (sx * dy2 - dx2 * sy) / den / w;
  const k = (dx1 * sy - sx * dy1) / den / h;
  const [a, b, c] = [(x1 - x0) / w + g * x1, (x3 - x0) / h + k * x3, x0];
  const [d, e, f] = [(y1 - y0) / w + g * y1, (y3 - y0) / h + k * y3, y0];
  const inv = [
    e - f * k, c * k - b, b * f - c * e,
    f * g - d, a - c * g, c * d - a * f,
    d * k - e * g, b * g - a * k, a * e - b * d,
  ].map((v) => v / (a * e - b * d));
  const [i0, i1, i2, i3, i4, i5, i6, i7, i8] = inv;
  return `matrix3d(${[i0, i3, 0, i6, i1, i4, 0, i7, 0, 0, 1, 0, i2, i5, 0, i8].map((v) => v.toFixed(8)).join(",")})`;
}

// ------------------------------------------------------------------ looks and transitions

/** Darkened edges per look; the same numbers as VIGNETTE in visual_effects.py. */
const VIGNETTE: Partial<Record<Look, number>> = {
  cinematic: 0.45, noir: 0.65, memory: 0.5, horror: 0.8, golden: 0.3, moonlight: 0.55, blood: 0.7, vintage: 0.45,
  frost: 0.2, neon: 0.45,
};

export function vignetteCss(look: Look, strength: number): string | undefined {
  const dark = Math.min(0.95, (VIGNETTE[look] ?? 0) * strength);
  return dark > 0 ? `radial-gradient(ellipse farthest-corner at center, transparent 45%, rgba(0,0,0,${dark}) 100%)` : undefined;
}

/** Close stand-ins for video clips; pictures show the real recoloring. */
export const CLIP_LOOK: Record<Look, string> = {
  none: "", cinematic: "contrast(1.14) saturate(.95) sepia(.08)", vivid: "saturate(1.42) contrast(1.14)",
  golden: "sepia(.35) saturate(1.3)", dream: "brightness(1.12) contrast(.9)", memory: "sepia(.9) contrast(.95)",
  vintage: "sepia(.25) saturate(.75) contrast(.88) brightness(1.05)", noir: "grayscale(1) contrast(1.4)",
  moonlight: "saturate(.5) brightness(.75) sepia(.3) hue-rotate(170deg) saturate(1.8)",
  frost: "saturate(.55) brightness(1.08) hue-rotate(8deg)", neon: "saturate(1.4) contrast(1.15) hue-rotate(12deg)",
  horror: "saturate(.4) contrast(1.22) brightness(.8) hue-rotate(20deg)",
  blood: "grayscale(1) sepia(1) hue-rotate(-50deg) saturate(5) brightness(.65)",
};

/** Same order as MIX_ORDER in media_timeline.py. */
const MIX_ORDER: MediaTransition[] = ["crossfade", "zoom", "blur", "wipe", "dip_black", "circle", "crossfade", "slide", "flash"];

/** The change into item `index` (1 or more). */
export const transitionInto = (kind: MediaTransition, index: number) =>
  kind === "mix" ? MIX_ORDER[(index - 1) % MIX_ORDER.length] : kind;

interface LayerStyle {
  opacity?: number;
  transform?: string;
  filter?: string;
  clipPath?: string;
  maskImage?: string;
}

/** How the arriving and leaving pictures look at progress p (0-1), plus a white flash amount. */
export function transitionStyles(kind: MediaTransition, p: number): { enter: LayerStyle; leave: LayerStyle; white: number } {
  const pct = (v: number) => `${(v * 100).toFixed(2)}%`;
  const late = Math.min(1, Math.max(0, p * 2 - 1));
  const blur = `blur(${(Math.sin(Math.PI * p) * 14).toFixed(1)}px)`;
  switch (kind) {
    case "dip_black":
      return { enter: { opacity: late }, leave: { opacity: Math.max(0, 1 - p * 2) }, white: 0 };
    case "flash":
      return { enter: { opacity: p > 0.5 ? 1 : 0 }, leave: {}, white: 1 - Math.abs(2 * p - 1) };
    case "blur":
    case "pixels":
      return { enter: { opacity: p, filter: blur }, leave: { filter: blur }, white: 0 };
    case "zoom":
      return { enter: { opacity: late }, leave: { transform: `scale(${1 + p * p * 5})` }, white: 0 };
    case "slide":
      return { enter: { transform: `translateX(${pct(1 - p)})` }, leave: { transform: `translateX(${pct(-p)})` }, white: 0 };
    case "rise":
      return { enter: { transform: `translateY(${pct(1 - p)})` }, leave: { transform: `translateY(${pct(-p)})` }, white: 0 };
    case "wipe":
      return { enter: { maskImage: `linear-gradient(to left, #000 ${pct(p * 1.4 - 0.4)}, transparent ${pct(p * 1.4)})` }, leave: {}, white: 0 };
    case "circle":
      return { enter: { clipPath: `circle(${pct(p * 0.72)} at center)` }, leave: {}, white: 0 };
    case "clock":
      return { enter: { maskImage: `conic-gradient(#000 ${pct(p)}, transparent ${pct(p + 0.01)})` }, leave: {}, white: 0 };
    default:
      return { enter: { opacity: p }, leave: {}, white: 0 };
  }
}

// ------------------------------------------------------------------ choosing effects for the story

type Pick = Partial<PictureEffects>;

// The first match wins, so the more specific ones come first
const WORDS: [RegExp, Pick][] = [
  [/\b(thunder|lightning|tempest|storm)\w*|رعد|برق|عاصفة/i, { overlay: "storm", look: "moonlight" }],
  [/\b(rain|raining|drizzle|downpour)\w*|مطر/i, { overlay: "rain", look: "moonlight" }],
  [/\b(snow|blizzard|frost|icy|frozen)\w*|ثلج|جليد/i, { overlay: "snow", look: "frost" }],
  [/\b(flames?|fire|burning|burned|blaze|ember|ashes|torch|inferno)\w*|نار|لهب|حريق/i, { overlay: "embers", look: "golden" }],
  [/\b(magic|spell|mana|enchant|sorcer|witch|rune|summon)\w*|سحر|تعويذة/i, { overlay: "magic", look: "neon" }],
  [/\b(sakura|cherry blossom|petals?|blossom)\w*/i, { overlay: "sakura", look: "dream" }],
  [/\b(fog|mist|misty|haze|smoke)\w*|ضباب|دخان/i, { overlay: "fog", look: "horror" }],
  [/\b(blood|corpse|slaughter|gore|murder)\w*|دماء|دم\b|جثة/i, { overlay: "film", look: "blood" }],
  [/\b(remembered|memory|memories|flashback|years ago|childhood)\b|ذكرى|ذكريات/i, { overlay: "film", look: "memory" }],
  [/\b(autumn|fallen leaves)\b|خريف/i, { overlay: "leaves", look: "golden" }],
  [/\b(night|midnight|moon|moonlight|stars)\b|ليل|قمر/i, { overlay: "fireflies", look: "moonlight" }],
  [/\b(sunset|sunrise|dawn|dusk)\b|غروب|شروق/i, { overlay: "light_rays", look: "golden" }],
  [/\b(forest|garden|meadow|woods)\b|غابة|حديقة/i, { overlay: "light_rays", look: "vivid" }],
];

const FEELINGS: Record<string, { motions: Motion[]; pick: Pick }> = {
  action: { motions: ["punch", "quake", "handheld"], pick: { overlay: "speed_lines", look: "cinematic" } },
  fear: { motions: ["heartbeat", "dutch", "zoom_in"], pick: { overlay: "fog", look: "horror" } },
  sad: { motions: ["zoom_out", "pan_down", "drift"], pick: { overlay: "dust", look: "frost" } },
  love: { motions: ["orbit", "zoom_in", "drift"], pick: { overlay: "bokeh", look: "dream" } },
  joy: { motions: ["director", "tilt3d", "pan_up"], pick: { overlay: "light_rays", look: "vivid" } },
  calm: { motions: ["director", "tilt3d", "drift", "pan_right"], pick: { overlay: "dust", look: "cinematic" } },
};

const FEELING_OF: Partial<Record<ScriptLine["emotion"], keyof typeof FEELINGS>> = {
  shouting: "action", angry: "action", fearful: "fear", sad: "sad", somber: "sad", tender: "love",
  happy: "joy", excited: "joy", teasing: "joy",
};

/** The lines read while each picture shows. */
function linesPerItem(items: MediaTimelineItem[], script: ScriptLine[]): ScriptLine[][] {
  if (items.every((it) => it.paragraph_start != null)) {
    return items.map((it) =>
      script.filter((l) => l.paragraph >= it.paragraph_start! && l.paragraph <= Math.max(it.paragraph_start!, it.paragraph_end ?? 0))
    );
  }
  // Pictures the user added are not tied to paragraphs: share the story out by how long each one shows
  const time = items.reduce((sum, it) => sum + it.duration, 0);
  const length = script.reduce((sum, l) => sum + l.text.length, 0);
  let from = 0;
  return items.map((it) => {
    const to = from + it.duration / time;
    let at = 0;
    const lines = script.filter((l) => {
      const middle = (at + l.text.length / 2) / length;
      at += l.text.length;
      return middle >= from && middle < to;
    });
    from = to;
    return lines;
  });
}

/** What the AI is told about each picture. */
export function pictureStories(items: MediaTimelineItem[], script: ScriptLine[]): PictureStory[] {
  const lines = linesPerItem(items, script);
  return items.map((it, i) => {
    const counts = new Map<string, number>();
    for (const l of lines[i]) if (l.emotion !== "neutral") counts.set(l.emotion, (counts.get(l.emotion) ?? 0) + 1);
    return {
      id: it.id,
      name: it.info.filename,
      text: lines[i].map((l) => l.text).join(" "),
      emotions: [...counts].sort((a, b) => b[1] - a[1]).slice(0, 5).map(([e, n]) => `${e} x${n}`).join(", "),
      is_image: (it.info.media_type ?? "video") === "image",
    };
  });
}

/** Camera, atmosphere and colors for each picture, from the words and emotions read while it shows. */
export function matchStory(items: MediaTimelineItem[], script: ScriptLine[]): MediaTimelineItem[] {
  const told = linesPerItem(items, script);
  return items.map((item, i) => {
    const lines = told[i];
    const totals = new Map<string, number>();
    for (const l of lines) {
      const f = FEELING_OF[l.emotion];
      if (f) totals.set(f, (totals.get(f) ?? 0) + Math.max(0.3, l.intensity));
    }
    const [top, weight] = [...totals].sort((a, b) => b[1] - a[1])[0] ?? ["calm", 0];
    // One raised voice in a long quiet scene should not make the whole scene shake
    const feeling = FEELINGS[weight >= Math.max(0.5, lines.length * 0.12) ? top : "calm"];
    const text = lines.map((l) => l.text).join(" ");
    const setting = WORDS.find(([re]) => re.test(text))?.[1];
    const isImage = (item.info.media_type ?? "video") === "image";
    return {
      ...item, ...feeling.pick, ...setting,
      motion: isImage ? feeling.motions[i % feeling.motions.length] : "none",
      motion_strength: 1, fx_strength: 1,
    };
  });
}

const any = <T,>(list: { id: T }[]) => list[Math.floor(Math.random() * list.length)].id;

export const surprise = (items: MediaTimelineItem[]): MediaTimelineItem[] =>
  items.map((item) => ({
    ...item,
    motion: (item.info.media_type ?? "video") === "image" ? any(MOTIONS.filter((m) => m.id !== "none")) : "none",
    overlay: any(OVERLAYS),
    look: any(LOOKS),
  }));
