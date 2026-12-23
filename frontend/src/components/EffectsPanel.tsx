import { Copy, Dices, Sparkles, Square, Undo2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { MediaTimelineItem, Motion, PictureEffects } from "../types";
import { CLIP_LOOK, LOOKS, MOTIONS, OVERLAYS, cameraPlan, cameraTransform, type Point } from "../utils/effects";
import { useFocus } from "./SceneStage";
import { Chip, SliderRow, smallButtonClass } from "./ui";

const TILE_W = 96;
const TILE_H = 54;

/** The picture itself, moving the way this camera would move it. */
function MotionThumb({ path, motion, focus, strength }: { path: string; motion: Motion; focus: Point[]; strength: number }) {
  const ref = useRef<HTMLImageElement | null>(null);
  useEffect(() => {
    const plan = cameraPlan(motion, 36, focus, strength, 0);
    let frame = 0;
    const draw = (now: number) => {
      // Slow moves run faster here, to show their shape at a glance
      const speed = ["handheld", "heartbeat", "quake", "punch"].includes(motion) ? 1 : 2.5;
      if (ref.current) ref.current.style.transform = cameraTransform(plan, ((now / 1000) * speed) % 36, TILE_W, TILE_H);
      frame = requestAnimationFrame(draw);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [motion, focus, strength]);
  return (
    <img
      ref={ref}
      src={api.thumbnailUrl(path)}
      alt=""
      style={{ width: TILE_W, height: TILE_H, transformOrigin: "0 0" }}
      className="object-cover max-w-none"
    />
  );
}

interface EffectsPanelProps {
  item: MediaTimelineItem;
  position: number;
  count: number;
  onChange: (patch: Partial<PictureEffects>) => void;
  onCopyToAll: () => void;
}

export function EffectsPanel({ item, position, count, onChange, onCopyToAll }: EffectsPanelProps) {
  const [tab, setTab] = useState<"motion" | "overlay" | "look">("motion");
  const focus = useFocus(item);
  const isImage = (item.info.media_type ?? "video") === "image";
  const options = tab === "motion" ? MOTIONS : tab === "overlay" ? OVERLAYS : LOOKS;
  const path = item.info.path;

  return (
    <div className="shrink-0 rounded-xl border border-zinc-800 bg-[#121215] p-2.5 space-y-2">
      <div className="flex items-center gap-1.5 flex-wrap">
        <span className="text-[11px] font-medium text-zinc-200 mr-auto">
          {count > 1 ? `Only picture ${position}` : "Effects"}
        </span>
        {count > 1 && (
          <button type="button" onClick={onCopyToAll} title="Give every picture the effects of this one" className={smallButtonClass}>
            <Copy className="w-3 h-3 text-amber-400" />
            Copy to all pictures
          </button>
        )}
      </div>

      <div className="grid grid-cols-3 gap-1.5">
        <Chip on={tab === "motion"} onClick={() => setTab("motion")}>Camera</Chip>
        <Chip on={tab === "overlay"} onClick={() => setTab("overlay")}>Atmosphere</Chip>
        <Chip on={tab === "look"} onClick={() => setTab("look")}>Colors</Chip>
      </div>

      <div className="grid grid-cols-[repeat(auto-fill,96px)] justify-between gap-y-2">
        {options.map((opt) => {
          const on = item[tab] === opt.id;
          return (
            <button
              key={opt.id}
              type="button"
              title={opt.hint}
              aria-pressed={on}
              onClick={() => onChange({ [tab]: opt.id })}
              className="group w-24 cursor-pointer text-center"
            >
              <span
                style={{ width: TILE_W, height: TILE_H }}
                className={`relative block overflow-hidden rounded-lg bg-black ring-2 transition-shadow ${
                  on ? "ring-amber-500" : "ring-transparent group-hover:ring-zinc-600"
                }`}
              >
                {tab === "motion" ? (
                  <MotionThumb path={path} motion={opt.id as Motion} focus={focus} strength={item.motion_strength} />
                ) : (
                  <img
                    src={tab === "look" && isImage && opt.id !== "none" ? api.styledUrl(path, opt.id, 1, 200) : api.thumbnailUrl(path)}
                    alt=""
                    style={{ filter: tab === "look" && !isImage ? CLIP_LOOK[opt.id as keyof typeof CLIP_LOOK] : undefined }}
                    className="w-full h-full object-cover"
                  />
                )}
                {tab === "overlay" && opt.id !== "none" && (
                  <img src={api.overlayUrl(opt.id, "landscape", true)} alt="" className="absolute inset-0 w-full h-full object-cover mix-blend-screen" />
                )}
              </span>
              <span className={`block mt-1 text-[10.5px] truncate ${on ? "text-amber-300 font-medium" : "text-zinc-400"}`}>{opt.label}</span>
            </button>
          );
        })}
      </div>

      {tab === "motion" ? (
        item.motion !== "none" && (
          <SliderRow
            label="Movement" value={item.motion_strength} display={`${Math.round(item.motion_strength * 100)}%`}
            min={0.25} max={2} step={0.05} onChange={(v) => onChange({ motion_strength: v })}
          />
        )
      ) : (
        (item.look !== "none" || item.overlay !== "none") && (
          <SliderRow
            label="Strength of atmosphere and colors" value={item.fx_strength} display={`${Math.round(item.fx_strength * 100)}%`}
            min={0.25} max={1.5} step={0.05} onChange={(v) => onChange({ fx_strength: v })}
          />
        )
      )}
    </div>
  );
}

interface AllEffectsProps {
  aiReady: boolean;
  picking: boolean;
  note: string;
  onPick: () => void;
  onStop: () => void;
  onMatchStory: () => void;
  onRandom: () => void;
  onUndo?: () => void;
}

/** One click for every picture in the chapter. */
export function AllEffects({ aiReady, picking, note, onPick, onStop, onMatchStory, onRandom, onUndo }: AllEffectsProps) {
  return (
    <div className="shrink-0 rounded-xl border border-amber-500/30 bg-amber-500/[0.04] p-2.5 space-y-2">
      <div className="flex items-center justify-between gap-2 h-6">
        <span className="text-[11.5px] font-medium text-zinc-100">Effects for all pictures</span>
        {onUndo && (
          <button type="button" onClick={onUndo} title="Bring back the effects from before the last change to all pictures" className={smallButtonClass}>
            <Undo2 className="w-3 h-3" />
            Undo
          </button>
        )}
      </div>
      <div className="grid grid-cols-3 gap-1.5">
        <button
          type="button"
          onClick={picking ? onStop : onPick}
          disabled={!picking && !aiReady}
          title={aiReady ? "Your AI reads what happens during each picture and chooses its effects" : "Choose a Story Brain under AI Studio > AI Models to use this"}
          className="h-8 px-2 rounded-lg bg-amber-500 hover:bg-amber-400 disabled:bg-zinc-800 disabled:text-zinc-500 text-[#0E0E10] text-[11.5px] font-semibold inline-flex items-center justify-center gap-1.5 whitespace-nowrap cursor-pointer disabled:cursor-not-allowed"
        >
          {picking ? <Square className="w-3 h-3 fill-current" /> : <Sparkles className="w-3.5 h-3.5" />}
          {picking ? "Stop" : "AI picks"}
        </button>
        <button type="button" onClick={onMatchStory} disabled={picking} title="Instant, without AI: goes by keywords and the emotions in the Script tab" className={`${smallButtonClass} !h-8`}>
          Match story
        </button>
        <button type="button" onClick={onRandom} disabled={picking} title="Different random effects on every picture" className={`${smallButtonClass} !h-8`}>
          <Dices className="w-3.5 h-3.5 text-amber-400" />
          Random
        </button>
      </div>
      <p role="status" className="text-[10.5px] leading-snug text-zinc-400">
        {note ||
          (aiReady
            ? "AI picks reads the story for each picture. Match story is instant and goes by keywords."
            : "To let AI choose, pick a Story Brain in AI Studio > AI Models.")}
      </p>
    </div>
  );
}
