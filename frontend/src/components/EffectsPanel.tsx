import { Copy, Dices, Sparkles } from "lucide-react";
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
  onUseOnAll: () => void;
  onMatchStory: () => void;
  onSurprise: () => void;
}

export function EffectsPanel({ item, position, count, onChange, onUseOnAll, onMatchStory, onSurprise }: EffectsPanelProps) {
  const [tab, setTab] = useState<"motion" | "overlay" | "look">("motion");
  const focus = useFocus(item);
  const isImage = (item.info.media_type ?? "video") === "image";
  const options = tab === "motion" ? MOTIONS : tab === "overlay" ? OVERLAYS : LOOKS;
  const path = item.info.path;

  return (
    <div className="shrink-0 rounded-xl border border-zinc-800 bg-[#121215] p-2.5 space-y-2">
      <div className="flex items-center gap-1.5 flex-wrap">
        <span className="text-[11px] font-medium text-zinc-200 mr-auto">
          {count > 1 ? `Effects for picture ${position}` : "Effects"}
        </span>
        <button type="button" onClick={onMatchStory} title="Pick effects for every picture from what is being read" className={smallButtonClass}>
          <Sparkles className="w-3 h-3 text-amber-400" />
          Match story
        </button>
        <button type="button" onClick={onSurprise} title="Random effects on every picture" className={smallButtonClass}>
          <Dices className="w-3 h-3 text-amber-400" />
          Surprise me
        </button>
        {count > 1 && (
          <button type="button" onClick={onUseOnAll} title="Give every picture the effects of this one" className={smallButtonClass}>
            <Copy className="w-3 h-3 text-amber-400" />
            Use on all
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
