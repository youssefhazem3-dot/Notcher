import { CheckCircle2, FolderOpen, Loader2, Play, X } from "lucide-react";
import type { RenderStatus, SystemHealth } from "../types";

interface ExportDockProps {
  health: SystemHealth | null;
  canRender: boolean;
  missingReason: string | null;
  renderStatus: RenderStatus | null;
  onStartRender: () => void;
  onCancelRender: () => void;
  onOpenOutputFile: (path: string) => void;
  onOpenOutputFolder: (path: string) => void;
}

export function ExportDock({
  health,
  canRender,
  missingReason,
  renderStatus,
  onStartRender,
  onCancelRender,
  onOpenOutputFile,
  onOpenOutputFolder,
}: ExportDockProps) {
  const isBusy =
    renderStatus !== null &&
    (renderStatus.state === "queued" ||
      renderStatus.state === "tts" ||
      renderStatus.state === "captions" ||
      renderStatus.state === "rendering");

  const isDone = renderStatus?.state === "done" && Boolean(renderStatus.output_path);
  const isError = renderStatus?.state === "error";

  const encoderLabel = health?.encoder?.label || "FFmpeg";

  return (
    <div className="shrink-0 pt-1 flex items-center justify-between gap-4">
      {/* Left status / progress area */}
      <div className="flex-1 min-w-0">
        {isBusy && renderStatus ? (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <span className="text-zinc-200 font-medium truncate flex items-center gap-2">
                <Loader2 className="w-3.5 h-3.5 animate-spin text-amber-400 shrink-0" />
                {renderStatus.stage_label}
              </span>
              <span className="text-amber-400 font-mono tabular-nums ml-2">
                {Math.round(renderStatus.progress)}%
              </span>
            </div>
            <div className="h-1.5 w-full rounded-full bg-zinc-800 overflow-hidden">
              <div
                className="h-full rounded-full bg-amber-500 transition-all duration-200"
                style={{ width: `${Math.max(4, Math.min(100, renderStatus.progress))}%` }}
              />
            </div>
          </div>
        ) : isDone && renderStatus?.output_path ? (
          <div className="flex items-center justify-between gap-2 bg-emerald-500/10 border border-emerald-500/25 rounded-xl px-3 py-2">
            <div className="flex items-center gap-2 min-w-0">
              <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
              <span className="text-xs font-medium text-emerald-200 truncate">
                Saved MP4 successfully
              </span>
            </div>
            <div className="flex items-center gap-1.5 shrink-0">
              <button
                type="button"
                onClick={() => onOpenOutputFile(renderStatus.output_path!)}
                className="px-2.5 py-1 rounded-lg bg-emerald-500/20 hover:bg-emerald-500/30 text-emerald-200 text-xs font-medium inline-flex items-center gap-1 transition-colors cursor-pointer"
              >
                <Play className="w-3 h-3 fill-current" />
                Play
              </button>
              <button
                type="button"
                onClick={() => onOpenOutputFolder(renderStatus.output_path!)}
                className="px-2.5 py-1 rounded-lg bg-zinc-800/90 hover:bg-zinc-700 text-zinc-200 text-xs font-medium inline-flex items-center gap-1 transition-colors cursor-pointer"
              >
                <FolderOpen className="w-3 h-3" />
                Folder
              </button>
            </div>
          </div>
        ) : isError ? (
          <div className="text-xs text-rose-400 truncate" title={renderStatus?.error || ""}>
            Error: {renderStatus?.error || "Render failed"}
          </div>
        ) : (
          <div className="text-[13px] text-zinc-400 text-right pr-1 truncate">
            {missingReason ? (
              <span className="text-zinc-500">{missingReason}</span>
            ) : (
              <span>Ready to export MP4 • {encoderLabel}</span>
            )}
          </div>
        )}
      </div>

      {/* Right CTA / Cancel */}
      {isBusy ? (
        <button
          type="button"
          onClick={onCancelRender}
          className="h-11 px-5 rounded-xl bg-zinc-800 hover:bg-rose-500/20 border border-zinc-700 hover:border-rose-500/50 text-zinc-200 hover:text-rose-200 text-sm font-medium inline-flex items-center gap-2 transition-colors shrink-0 cursor-pointer"
        >
          <X className="w-4 h-4" />
          Cancel
        </button>
      ) : (
        <button
          type="button"
          onClick={onStartRender}
          disabled={!canRender}
          className="h-11 px-6 rounded-xl bg-amber-500 hover:bg-amber-400 active:bg-amber-500 disabled:bg-zinc-800 disabled:text-zinc-500 text-[#0E0E10] text-sm font-semibold tracking-tight shadow-[0_4px_20px_rgba(245,158,11,0.25)] disabled:shadow-none transition-all shrink-0 cursor-pointer disabled:cursor-not-allowed"
        >
          Render Full Video
        </button>
      )}
    </div>
  );
}
