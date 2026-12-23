import { useEffect, useMemo, useRef, useState, type RefObject } from "react";
import { api } from "../api";
import type { MediaTimelineItem, MediaTransition } from "../types";
import {
  CENTER, CLIP_LOOK, cameraPlan, cameraTransform, transitionInto, transitionStyles, vignetteCss, type Point,
} from "../utils/effects";
import { sharedSeconds, type TimelineSpan } from "../utils/media";

const focusCache = new Map<string, Promise<Point[]>>();

/** The spots of a picture its camera visits. */
export function useFocus(item: MediaTimelineItem | null): Point[] {
  const [focus, setFocus] = useState<Point[]>(CENTER);
  const path = item && (item.info.media_type ?? "video") === "image" ? item.info.path : "";
  useEffect(() => {
    setFocus(CENTER);
    if (!path) return;
    let live = true;
    if (!focusCache.has(path)) focusCache.set(path, api.mediaFocus(path));
    focusCache.get(path)!
      .then((f) => live && f.length === 3 && setFocus(f))
      .catch(() => focusCache.delete(path));
    return () => {
      live = false;
    };
  }, [path]);
  return focus;
}

interface LayerProps {
  item: MediaTimelineItem;
  seed: number;
  start: number;
  duration: number;
  clock: RefObject<number>;
  moving: boolean;
  w: number;
  h: number;
}

function SceneLayer({ item, seed, start, duration, clock, moving, w, h }: LayerProps) {
  const isImage = (item.info.media_type ?? "video") === "image";
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const overlayRef = useRef<HTMLVideoElement | null>(null);
  const cameraRef = useRef<HTMLDivElement | null>(null);
  const [overlayReady, setOverlayReady] = useState(false);
  const focus = useFocus(item);
  const plan = useMemo(
    () => cameraPlan(item.motion, Math.max(0.5, duration), focus, item.motion_strength, seed),
    [item.motion, item.motion_strength, duration, focus, seed]
  );

  // Drawn on every screen refresh, so the camera glides like in the export
  useEffect(() => {
    let frame = 0;
    const draw = () => {
      if (cameraRef.current) {
        cameraRef.current.style.transform =
          item.motion === "none" ? "" : cameraTransform(plan, Math.max(0, clock.current - start), w, h);
      }
      frame = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(frame);
  }, [plan, item.motion, start, w, h, clock]);

  // Clip play/pause and start offset
  useEffect(() => {
    const vid = videoRef.current;
    if (!vid) return;
    if (Math.abs(vid.currentTime - item.trim_start) > 0.6) vid.currentTime = item.trim_start;
    if (moving) vid.play().catch(() => {});
    else vid.pause();
  }, [moving, item.info.path, item.trim_start]);

  const shape = w > h * 1.15 ? "landscape" : h > w * 1.15 ? "portrait" : "square";
  useEffect(() => setOverlayReady(false), [item.overlay, shape]);
  useEffect(() => {
    if (moving) overlayRef.current?.play().catch(() => {});
    else overlayRef.current?.pause();
  }, [moving, overlayReady]);

  return (
    <>
      <div ref={cameraRef} style={{ transformOrigin: "0 0" }} className="absolute inset-0 will-change-transform">
        {isImage ? (
          <img
            src={item.look === "none" ? api.streamUrl(item.info.path) : api.styledUrl(item.info.path, item.look, item.fx_strength)}
            alt={item.info.filename}
            className="w-full h-full object-cover select-none pointer-events-none"
          />
        ) : (
          <video
            ref={videoRef}
            key={item.info.path}
            src={api.streamUrl(item.info.path)}
            autoPlay={moving}
            loop
            muted
            playsInline
            onLoadedData={(e) => {
              if (item.trim_start > 0) e.currentTarget.currentTime = item.trim_start;
              if (!moving) e.currentTarget.pause();
            }}
            disablePictureInPicture
            disableRemotePlayback
            controlsList="nodownload noplaybackrate noremoteplayback"
            style={{ filter: CLIP_LOOK[item.look] || undefined }}
            className="w-full h-full object-cover select-none pointer-events-none"
          />
        )}
      </div>
      {vignetteCss(item.look, item.fx_strength) && (
        <div className="absolute inset-0" style={{ background: vignetteCss(item.look, item.fx_strength) }} />
      )}
      {item.overlay !== "none" && (
        <>
          <video
            ref={overlayRef}
            key={`${item.overlay}-${shape}`}
            src={api.overlayUrl(item.overlay, shape)}
            autoPlay={moving}
            loop
            muted
            playsInline
            onLoadedData={() => setOverlayReady(true)}
            style={{
              mixBlendMode: "screen",
              opacity: Math.min(1, item.fx_strength),
              filter: item.fx_strength > 1 ? `brightness(${item.fx_strength})` : undefined,
            }}
            className="absolute inset-0 w-full h-full object-cover pointer-events-none"
          />
          {!overlayReady && (
            <span className="absolute left-1/2 top-3 -translate-x-1/2 px-2.5 py-1 rounded-full bg-black/60 text-[10.5px] text-zinc-200">
              Making this effect for the first time...
            </span>
          )}
        </>
      )}
    </>
  );
}

interface SceneStageProps {
  spans: TimelineSpan[];
  index: number;
  time: number;
  moving: boolean;
  transition: MediaTransition;
  transitionSec: number;
  w: number;
  h: number;
}

/** The current picture or clip with its camera, look, atmosphere, and the change from the one before. */
export function SceneStage({ spans, index, time, moving, transition, transitionSec, w, h }: SceneStageProps) {
  const span = spans[index];
  const before = index > 0 ? spans[index - 1] : null;
  const shared = before ? sharedSeconds(transition, transitionSec, before.end - before.start, span.end - span.start) : 0;
  const changing = before !== null && time - span.start < shared;
  const enterRef = useRef<HTMLDivElement | null>(null);
  const leaveRef = useRef<HTMLDivElement | null>(null);
  const whiteRef = useRef<HTMLDivElement | null>(null);

  // The parent's clock ticks only a few times a second; run smoothly between its ticks
  const clock = useRef(time);
  const target = useRef({ time, at: performance.now() });
  target.current = target.current.time === time ? target.current : { time, at: performance.now() };
  useEffect(() => {
    let frame = 0;
    let last = performance.now();
    const step = (now: number) => {
      const expected = target.current.time + (moving ? Math.min(0.25, (now - target.current.at) / 1000) : 0);
      const next = clock.current + (moving ? (now - last) / 1000 : 0);
      clock.current = Math.abs(expected - next) > 0.2 || !moving ? expected : next + (expected - next) * 0.08;
      last = now;
      const p = changing ? Math.min(1, Math.max(0, (clock.current - span.start) / shared)) : 1;
      const styles = transitionStyles(transitionInto(transition, index), p);
      const reset = { opacity: "", transform: "", filter: "", clipPath: "", maskImage: "" };
      if (enterRef.current) Object.assign(enterRef.current.style, reset, p < 1 ? styles.enter : {});
      if (leaveRef.current) Object.assign(leaveRef.current.style, reset, styles.leave);
      if (whiteRef.current) whiteRef.current.style.opacity = String(p < 1 ? styles.white : 0);
      frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [moving, changing, span.start, shared, transition, index]);

  // Have the next picture ready before it is needed
  const upcoming = spans[index + 1]?.item;
  useEffect(() => {
    if (!upcoming || (upcoming.info.media_type ?? "video") !== "image") return;
    new Image().src =
      upcoming.look === "none" ? api.streamUrl(upcoming.info.path) : api.styledUrl(upcoming.info.path, upcoming.look, upcoming.fx_strength);
  }, [upcoming]);

  // Keyed by item, so an arriving picture simply keeps playing once it becomes the leaving one
  const layers = changing ? [index - 1, index] : [index];
  return (
    <div className="relative w-full h-full overflow-hidden bg-black">
      {layers.map((i) => (
        <div key={spans[i].item.id} ref={i === index ? enterRef : leaveRef} className="absolute inset-0 overflow-hidden isolate">
          <SceneLayer
            item={spans[i].item}
            seed={i}
            start={spans[i].start}
            duration={spans[i].end - spans[i].start}
            clock={clock}
            moving={moving}
            w={w}
            h={h}
          />
        </div>
      ))}
      <div ref={whiteRef} className="absolute inset-0 bg-white pointer-events-none" style={{ opacity: 0 }} />
      {/* Transparent shield stops browser hover overlays */}
      <div className="absolute inset-0" />
    </div>
  );
}
