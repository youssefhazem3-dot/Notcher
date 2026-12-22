import { CheckCircle2, FolderOpen, ListVideo, Loader2, Play, X } from "lucide-react";
import { useState } from "react";
import type { Chapter, RenderStatus, SystemHealth } from "../types";
import { smallButtonClass } from "./ui";

interface ExportDockProps {
  health: SystemHealth | null;
  canRender: boolean;
  missingReason: string | null;
  jobs: RenderStatus[];
  chapters: Chapter[];
  preparingBatch: boolean;
  onStartRender: () => void;
  onRenderChapters: (ids: string[]) => void;
  onCancelRender: (jobId: string) => void;
  onClearFinished: () => void;
  onOpenOutputFile: (path: string) => void;
  onOpenOutputFolder: (path: string) => void;
}

export const isRenderBusy = (s: RenderStatus) => ["queued", "tts", "captions", "rendering"].includes(s.state);

export function ExportDock(props: ExportDockProps) {
  const { health, canRender, missingReason, jobs, chapters } = props;
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState<string[] | null>(null);

  const busy = jobs.filter(isRenderBusy);
  const current = busy.find((j) => j.state !== "queued") ?? busy[0];
  const last = current ? null : jobs[jobs.length - 1];
  const ready = chapters.filter((c) => c.text.trim() && c.media_items.length > 0);
  const selection = (picked ?? ready.map((c) => c.id)).filter((id) => ready.some((c) => c.id === id));
  const showPanel = open && (chapters.length > 1 || jobs.length > 0);

  return (
    <div className="relative shrink-0 pt-1 flex items-center justify-between gap-3">
      {showPanel && (
        <div className="absolute bottom-14 right-0 z-40 w-[440px] max-h-[380px] overflow-y-auto rounded-xl border border-zinc-700 bg-[#18181B] shadow-[0_18px_50px_rgba(0,0,0,0.6)] p-3 space-y-3">
          {chapters.length > 1 && (
            <div className="space-y-1.5">
              <div className="text-xs font-medium text-zinc-200">Render several chapters</div>
              <div className="max-h-[150px] overflow-y-auto space-y-0.5">
                {chapters.map((c, i) => {
                  const ok = ready.includes(c);
                  return (
                    <label key={c.id} className={`flex items-center gap-2 text-[11.5px] ${ok ? "text-zinc-200 cursor-pointer" : "text-zinc-500"}`}>
                      <input
                        type="checkbox"
                        disabled={!ok}
                        checked={selection.includes(c.id)}
                        onChange={(e) => setPicked(e.target.checked ? [...selection, c.id] : selection.filter((x) => x !== c.id))}
                        className="accent-amber-500"
                      />
                      <span className="flex-1 truncate">{i + 1}. {c.title || "Untitled chapter"}</span>
                      {!ok && <span className="text-[10.5px]">{c.text.trim() ? "needs pictures" : "empty"}</span>}
                    </label>
                  );
                })}
              </div>
              <button
                type="button"
                disabled={selection.length === 0 || props.preparingBatch}
                onClick={() => props.onRenderChapters(chapters.filter((c) => selection.includes(c.id)).map((c) => c.id))}
                className={`${smallButtonClass} w-full`}
              >
                {props.preparingBatch ? <Loader2 className="w-3 h-3 animate-spin" /> : <ListVideo className="w-3 h-3" />}
                Choose folder and render {selection.length}
              </button>
            </div>
          )}
          {jobs.length > 0 && (
            <div className="space-y-1">
              <div className="flex items-center justify-between text-xs font-medium text-zinc-200">
                Renders
                {jobs.some((j) => !isRenderBusy(j)) && (
                  <button type="button" onClick={props.onClearFinished} className="text-[11px] text-zinc-400 hover:text-zinc-200 cursor-pointer">
                    Clear finished
                  </button>
                )}
              </div>
              {jobs.map((j) => (
                <div key={j.job_id} className="flex items-center gap-2 rounded-lg bg-[#121215] border border-zinc-800 px-2 py-1.5">
                  <div className="flex-1 min-w-0">
                    <div className="truncate text-[11.5px] text-zinc-200">{j.title}</div>
                    <div className={`truncate text-[10.5px] ${j.state === "error" ? "text-rose-400" : "text-zinc-500"}`} title={j.error ?? ""}>
                      {j.state === "error" ? j.error : j.state === "done" ? "Saved" : j.stage_label}
                      {isRenderBusy(j) && j.state !== "queued" ? ` ${Math.round(j.progress)}%` : ""}
                    </div>
                  </div>
                  {isRenderBusy(j) ? (
                    <button type="button" onClick={() => props.onCancelRender(j.job_id)} className={smallButtonClass}>Cancel</button>
                  ) : j.state === "done" && j.output_path ? (
                    <button type="button" onClick={() => props.onOpenOutputFile(j.output_path!)} className={smallButtonClass}>Play</button>
                  ) : null}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <div className="flex-1 min-w-0">
        {current ? (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <span className="text-zinc-200 font-medium truncate flex items-center gap-2">
                <Loader2 className="w-3.5 h-3.5 animate-spin text-amber-400 shrink-0" />
                <span className="truncate">{current.title ? `${current.title}: ` : ""}{current.stage_label}</span>
                {busy.length > 1 && <span className="text-zinc-500 shrink-0">+{busy.length - 1} waiting</span>}
              </span>
              <span className="text-amber-400 font-mono tabular-nums ml-2">{Math.round(current.progress)}%</span>
            </div>
            <div className="h-1.5 w-full rounded-full bg-zinc-800 overflow-hidden">
              <div
                className="h-full rounded-full bg-amber-500 transition-all duration-200"
                style={{ width: `${Math.max(4, Math.min(100, current.progress))}%` }}
              />
            </div>
          </div>
        ) : last?.state === "done" && last.output_path ? (
          <div className="flex items-center justify-between gap-2 bg-emerald-500/10 border border-emerald-500/25 rounded-xl px-3 py-2">
            <div className="flex items-center gap-2 min-w-0">
              <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
              <span className="text-xs font-medium text-emerald-200 truncate">Saved {last.output_path.split(/[\\/]/).pop()}</span>
            </div>
            <div className="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                onClick={() => props.onOpenOutputFile(last.output_path!)}
                className="px-2.5 py-1 rounded-lg bg-emerald-500/20 hover:bg-emerald-500/30 text-emerald-200 text-xs font-medium inline-flex items-center gap-1 transition-colors cursor-pointer"
              >
                <Play className="w-3 h-3 fill-current" />
                Play
              </button>
              <button
                type="button"
                onClick={() => props.onOpenOutputFolder(last.output_path!)}
                className="px-2.5 py-1 rounded-lg bg-zinc-800/90 hover:bg-zinc-700 text-zinc-200 text-xs font-medium inline-flex items-center gap-1 transition-colors cursor-pointer"
              >
                <FolderOpen className="w-3 h-3" />
                Folder
              </button>
            </div>
          </div>
        ) : last?.state === "error" ? (
          <div className="text-xs text-rose-400 truncate" title={last.error || ""}>
            Error: {last.error || "Render failed"}
          </div>
        ) : (
          <div className="text-[13px] text-zinc-400 text-right pr-1 truncate">
            {missingReason ? (
              <span className="text-zinc-500">{missingReason}</span>
            ) : (
              <span>Ready to export MP4 • {health?.encoder?.label || "FFmpeg"}</span>
            )}
          </div>
        )}
      </div>

      {(chapters.length > 1 || jobs.length > 0) && (
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          title="Render queue"
          aria-label="Render queue"
          className="w-11 h-11 rounded-xl border border-zinc-700 bg-zinc-800 hover:bg-zinc-700 text-zinc-200 flex items-center justify-center shrink-0 cursor-pointer"
        >
          <ListVideo className="w-4 h-4" />
        </button>
      )}
      {current && (
        <button
          type="button"
          onClick={() => props.onCancelRender(current.job_id)}
          className="h-11 px-4 rounded-xl bg-zinc-800 hover:bg-rose-500/20 border border-zinc-700 hover:border-rose-500/50 text-zinc-200 hover:text-rose-200 text-sm font-medium inline-flex items-center gap-2 transition-colors shrink-0 cursor-pointer"
        >
          <X className="w-4 h-4" />
          Cancel
        </button>
      )}
      <button
        type="button"
        onClick={props.onStartRender}
        disabled={!canRender}
        className="h-11 px-6 rounded-xl bg-amber-500 hover:bg-amber-400 active:bg-amber-500 disabled:bg-zinc-800 disabled:text-zinc-500 text-[#0E0E10] text-sm font-semibold tracking-tight shadow-[0_4px_20px_rgba(245,158,11,0.25)] disabled:shadow-none transition-all shrink-0 cursor-pointer disabled:cursor-not-allowed"
      >
        {current ? "Add to Queue" : "Render Full Video"}
      </button>
    </div>
  );
}
