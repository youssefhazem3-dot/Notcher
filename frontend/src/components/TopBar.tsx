import { FolderOpen } from "lucide-react";
import type { AspectPreset, OutputQuality, SystemHealth, VideoInfo } from "../types";
import { computeOutputSpec } from "./BackgroundTab";

interface TopBarProps {
  health: SystemHealth | null;
  video: VideoInfo | null;
  aspectRatio: AspectPreset;
  outputQuality: OutputQuality;
  isLocalVoice: boolean;
  onOpenFolder: () => void;
}

export function TopBar({
  health,
  video,
  aspectRatio,
  outputQuality,
  isLocalVoice,
  onOpenFolder,
}: TopBarProps) {
  const spec = computeOutputSpec(video, outputQuality, aspectRatio);
  return (
    <header className="h-12 shrink-0 px-5 border-b border-zinc-800/90 bg-[#0E0E10] flex items-center justify-between select-none">
      {/* Brand mark */}
      <div className="flex items-center gap-3">
        <div className="w-8 h-8 rounded-lg bg-amber-500 flex items-center justify-center shadow-[0_0_20px_rgba(245,158,11,0.22)]">
          <svg viewBox="0 0 24 24" className="w-5 h-5" fill="none">
            <path
              d="M5 3.5A1.5 1.5 0 0 1 6.5 2h11A1.5 1.5 0 0 1 19 3.5v18.1a.4.4 0 0 1-.62.33L12 17.7l-6.38 4.23a.4.4 0 0 1-.62-.33V3.5Z"
              fill="#0E0E10"
            />
            <path
              d="M7.5 10h2l1.2-3 1.7 6 1.2-3h2.9"
              stroke="#F59E0B"
              strokeWidth="1.9"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </div>
        <span className="text-[19px] font-semibold tracking-tight text-zinc-50">
          Notcher
        </span>
      </div>

      {/* Right status pills */}
      <div className="flex items-center gap-2.5">
        <div
          className={`px-3 py-1.5 rounded-lg border text-xs font-medium transition-colors ${
            video || aspectRatio !== "auto"
              ? "bg-amber-500/10 border-amber-500/30 text-amber-300"
              : "bg-[#18181B] border-zinc-800 text-zinc-300"
          }`}
        >
          {aspectRatio !== "auto"
            ? `Aspect: ${spec.aspectLabel} (${spec.w}×${spec.h})`
            : video
            ? `Auto-Aspect: ${spec.aspectLabel} (${spec.w}×${spec.h})`
            : "Auto-Aspect Active"}
        </div>

        <div className="px-3 py-1.5 rounded-lg bg-[#18181B] border border-zinc-800 text-xs font-medium text-zinc-300 flex items-center gap-2">
          <span
            className={`w-1.5 h-1.5 rounded-full ${
              health?.ffmpeg_available ? "bg-emerald-400" : "bg-amber-400"
            }`}
          />
          <span>{isLocalVoice ? "Local TTS • Offline" : "Edge TTS • Online"}</span>
        </div>

        <button
          type="button"
          onClick={onOpenFolder}
          title="Open last export folder"
          className="w-9 h-8 rounded-lg bg-[#18181B] border border-zinc-800 hover:border-zinc-700 hover:bg-zinc-800/80 text-zinc-300 hover:text-zinc-100 flex items-center justify-center transition-colors cursor-pointer"
        >
          <FolderOpen className="w-4 h-4" />
        </button>
      </div>
    </header>
  );
}
