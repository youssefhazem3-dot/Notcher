import { Loader2, Play, RotateCcw, Sparkles, Square, Volume2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { LineEmotion, ScriptLine } from "../types";
import { EMOTIONS, speakerColor, type ColorMap } from "../utils/story";
import { fieldClass, smallButtonClass } from "./ui";

interface ScriptTabProps {
  lines: ScriptLine[];
  speakers: string[];
  colors: ColorMap;
  sfx: { path: string; label: string }[];
  directing: boolean;
  aiReady: boolean;
  note: string;
  activeLineId: string | null;
  audio: { id: string; state: "loading" | "playing" } | null;
  canRetake: (line: ScriptLine) => boolean;
  canSeek: boolean;
  onDirect: (startOver: boolean) => void;
  onStopDirecting: () => void;
  onChangeLine: (id: string, patch: Partial<ScriptLine>) => void;
  onResetLine: (id: string) => void;
  onPlayLine: (line: ScriptLine) => void;
  onSeek: (lineId: string) => void;
}

export function ScriptTab(props: ScriptTabProps) {
  const { lines, colors, directing, activeLineId, audio, onChangeLine } = props;
  const [openId, setOpenId] = useState<string | null>(null);
  const [onlyDialogue, setOnlyDialogue] = useState(false);
  const activeRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    activeRef.current?.scrollIntoView({ block: "nearest" });
  }, [activeLineId]);

  const started = lines.some((l) => l.source === "ai");
  const left = lines.filter((l) => l.source === "auto").length;
  const shown = onlyDialogue ? lines.filter((l) => l.kind === "dialogue") : lines;

  return (
    <div className="flex flex-col gap-2 h-[296px]">
      <div className="flex items-center gap-2 shrink-0">
        <button
          type="button"
          onClick={() => (directing ? props.onStopDirecting() : props.onDirect(left === 0))}
          disabled={!directing && (lines.length === 0 || !props.aiReady)}
          title={
            props.aiReady
              ? "Your Story Brain reads the chapter and sets who speaks, how, and with which sounds"
              : "Choose a Story Brain under AI Studio > AI Models to use this"
          }
          className="shrink-0 whitespace-nowrap h-8 px-3 rounded-lg bg-amber-500 hover:bg-amber-400 disabled:bg-zinc-800 disabled:text-zinc-500 text-[#0E0E10] text-xs font-semibold inline-flex items-center gap-1.5 cursor-pointer disabled:cursor-not-allowed"
        >
          {directing ? <Square className="w-3 h-3 fill-current" /> : <Sparkles className="w-3.5 h-3.5" />}
          {directing ? "Stop" : !started ? "Direct with AI" : left > 0 ? `Continue (${left} left)` : "Direct again"}
        </button>
        {started && left > 0 && !directing && props.aiReady && (
          <button type="button" onClick={() => props.onDirect(true)} className={smallButtonClass}>
            Start over
          </button>
        )}
        <span className="flex-1" />
        <label className="shrink-0 whitespace-nowrap text-[11px] text-zinc-400 inline-flex items-center gap-1.5 cursor-pointer">
          <input
            type="checkbox"
            checked={onlyDialogue}
            onChange={(e) => setOnlyDialogue(e.target.checked)}
            className="accent-amber-500"
          />
          Dialogue only
        </label>
      </div>

      {props.note && (
        <p role="status" className="shrink-0 text-[11px] leading-snug text-zinc-400 inline-flex items-start gap-1.5">
          {directing && <Loader2 className="w-3 h-3 mt-0.5 animate-spin text-amber-400 shrink-0" />}
          {props.note}
        </p>
      )}

      <div className="flex-1 min-h-0 overflow-y-auto rounded-xl border border-zinc-800/90 bg-[#121215] p-1.5 space-y-1">
        {shown.length === 0 && (
          <div className="h-full flex items-center justify-center text-xs text-zinc-500 text-center px-6">
            {lines.length ? "No dialogue in this chapter." : "Paste a chapter to see who says what, and how."}
          </div>
        )}
        {shown.map((line) => {
          const open = openId === line.id;
          const active = activeLineId === line.id;
          const color = line.speaker ? speakerColor(line.speaker, colors) : "#52525B";
          const playState = audio?.id === line.id ? audio.state : null;
          const emotion = EMOTIONS.find((e) => e.id === line.emotion)?.label;
          return (
            <div
              key={line.id}
              ref={active ? activeRef : undefined}
              className={`rounded-lg border ${
                active ? "border-amber-500/70 bg-amber-500/[0.08]" : "border-zinc-800/80 bg-[#18181B]"
              }`}
            >
              <div className="flex items-center gap-2 px-2 py-1">
                <button
                  type="button"
                  onClick={() => props.onPlayLine(line)}
                  disabled={audio?.state === "loading"}
                  title="Hear this line"
                  aria-label="Hear this line"
                  className="w-6 h-6 rounded bg-zinc-800 hover:bg-zinc-700 text-amber-400 flex items-center justify-center shrink-0 cursor-pointer disabled:opacity-50"
                >
                  {playState === "loading" ? (
                    <Loader2 className="w-3 h-3 animate-spin" />
                  ) : playState === "playing" ? (
                    <Square className="w-2.5 h-2.5 fill-current" />
                  ) : (
                    <Play className="w-2.5 h-2.5 fill-current ml-0.5" />
                  )}
                </button>
                <button
                  type="button"
                  onClick={() => setOpenId(open ? null : line.id)}
                  aria-expanded={open}
                  className="flex-1 min-w-0 flex items-center gap-2 text-left cursor-pointer"
                >
                  <span className="w-[76px] shrink-0 truncate text-[11px] font-medium" style={{ color }}>
                    {line.speaker || (line.kind === "dialogue" ? "Unknown" : "Narrator")}
                  </span>
                  <span dir="auto" className="flex-1 min-w-0 truncate text-[11.5px] text-zinc-300">
                    {line.text}
                  </span>
                  {line.sfx && <Volume2 className="w-3 h-3 text-sky-400 shrink-0" />}
                  {line.emotion !== "neutral" && (
                    <span className="px-1.5 rounded bg-zinc-800 text-[10px] text-zinc-300 shrink-0">{emotion}</span>
                  )}
                  {line.source !== "auto" && (
                    <span className="text-[9px] font-semibold uppercase text-amber-400/90 shrink-0">
                      {line.source === "ai" ? "AI" : "You"}
                    </span>
                  )}
                </button>
              </div>

              {open && (
                <div className="px-2 pb-2 pt-1.5 border-t border-zinc-800/80 grid grid-cols-4 gap-1.5 text-[10.5px] text-zinc-400">
                  <label className="flex flex-col gap-0.5">
                    Speaker
                    <input
                      key={line.speaker ?? ""}
                      list="notcher-speakers"
                      defaultValue={line.speaker ?? ""}
                      placeholder="Narrator"
                      onBlur={(e) => {
                        const v = e.target.value.trim();
                        if (v !== (line.speaker ?? "")) {
                          onChangeLine(line.id, { speaker: v || null });
                        }
                      }}
                      onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
                      className={fieldClass}
                    />
                  </label>
                  <label className="flex flex-col gap-0.5">
                    Emotion
                    <select
                      value={line.emotion}
                      onChange={(e) => onChangeLine(line.id, { emotion: e.target.value as LineEmotion })}
                      className={fieldClass}
                    >
                      {EMOTIONS.map((e) => (
                        <option key={e.id} value={e.id}>{e.label}</option>
                      ))}
                    </select>
                  </label>
                  <label className="flex flex-col gap-0.5">
                    Pause after
                    <select
                      value={line.pause_after ?? ""}
                      onChange={(e) =>
                        onChangeLine(line.id, { pause_after: e.target.value === "" ? null : Number(e.target.value) })
                      }
                      className={fieldClass}
                    >
                      <option value="">Automatic</option>
                      {[...new Set([0, 0.3, 0.6, 1, 1.5, 2, 3, ...(line.pause_after != null ? [line.pause_after] : [])])]
                        .sort((a, b) => a - b)
                        .map((s) => (
                          <option key={s} value={s}>{s}s</option>
                        ))}
                    </select>
                  </label>
                  <label className="flex flex-col gap-0.5">
                    Sound effect
                    <select
                      value={line.sfx}
                      onChange={(e) => onChangeLine(line.id, { sfx: e.target.value })}
                      className={fieldClass}
                    >
                      <option value="">None</option>
                      {props.sfx.map((s) => (
                        <option key={s.path} value={s.path}>{s.label}</option>
                      ))}
                    </select>
                  </label>
                  <label className="flex flex-col gap-0.5">
                    <span>Strength {Math.round(line.intensity * 100)}%</span>
                    <input
                      type="range"
                      min={0}
                      max={1}
                      step={0.1}
                      value={line.intensity}
                      onChange={(e) => onChangeLine(line.id, { intensity: Number(e.target.value) })}
                      className="notcher-slider w-full mt-2.5"
                    />
                  </label>
                  <label className="col-span-3 flex flex-col gap-0.5">
                    Acting note (Gemini voices)
                    <input
                      value={line.style}
                      maxLength={200}
                      placeholder="e.g. out of breath, trying not to cry"
                      onChange={(e) => onChangeLine(line.id, { style: e.target.value })}
                      className={fieldClass}
                    />
                  </label>
                  <div className="col-span-4 flex items-center justify-end gap-1.5">
                    {props.canSeek && (
                      <button type="button" onClick={() => props.onSeek(line.id)} className={smallButtonClass}>
                        Play chapter from here
                      </button>
                    )}
                    {props.canRetake(line) && (
                      <button
                        type="button"
                        onClick={() => {
                          onChangeLine(line.id, { take: line.take + 1 });
                          props.onPlayLine({ ...line, take: line.take + 1 });
                        }}
                        className={smallButtonClass}
                      >
                        New take
                      </button>
                    )}
                    {(line.source !== "auto" || line.take > 0) && (
                      <button type="button" onClick={() => props.onResetLine(line.id)} className={smallButtonClass}>
                        <RotateCcw className="w-3 h-3" /> Reset
                      </button>
                    )}
                  </div>
                </div>
              )}
            </div>
          );
        })}
      </div>
      <datalist id="notcher-speakers">
        {props.speakers.map((s) => <option key={s} value={s} />)}
      </datalist>
    </div>
  );
}
