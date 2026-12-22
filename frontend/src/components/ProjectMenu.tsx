import { BookOpen, ChevronDown, FilePlus2, Loader2, Trash2, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { ProjectSummary } from "../types";
import { smallButtonClass } from "./ui";

export type SaveState = "saved" | "saving" | "error";

export function ProjectMenu({ current, projects, saveState, busy, onOpen, onCreate, onRename, onDelete, onImport }: {
  current: { id: string; name: string } | null;
  projects: ProjectSummary[];
  saveState: SaveState;
  busy: boolean;
  onOpen: (id: string) => void;
  onCreate: () => void;
  onRename: (name: string) => void;
  onDelete: (project: ProjectSummary) => void;
  onImport: (file: File) => void;
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const fileRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      if (!rootRef.current?.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, [open]);

  return (
    <div ref={rootRef} data-nodrag className="relative flex items-center gap-2.5">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="h-8 px-3 rounded-lg border border-zinc-800 bg-[#18181B] hover:border-zinc-700 text-[13px] font-medium text-zinc-200 inline-flex items-center gap-2 cursor-pointer"
      >
        {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin text-amber-400" /> : <BookOpen className="w-3.5 h-3.5 text-amber-400" />}
        <span className="max-w-[260px] truncate">{current?.name ?? "No project"}</span>
        <ChevronDown className="w-3.5 h-3.5 text-zinc-500" />
      </button>
      {current && (
        <span className={`text-[11px] ${saveState === "error" ? "text-rose-300" : "text-zinc-500"}`}>
          {saveState === "saving" ? "Saving..." : saveState === "error" ? "Not saved" : "Saved"}
        </span>
      )}

      {open && (
        <div className="absolute top-10 left-0 z-50 w-[340px] rounded-xl border border-zinc-700 bg-[#18181B] shadow-[0_18px_50px_rgba(0,0,0,0.6)] p-2.5 space-y-2">
          {current && (
            <label className="block text-[11px] text-zinc-400">
              Novel name
              <input
                key={current.id}
                defaultValue={current.name}
                maxLength={120}
                onBlur={(e) => {
                  const v = e.target.value.trim();
                  if (v && v !== current.name) onRename(v);
                }}
                onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
                className="mt-1 w-full h-8 px-2.5 rounded-lg bg-[#0E0E10] border border-zinc-700/80 text-xs text-zinc-100 focus:outline-none focus:border-amber-500"
              />
            </label>
          )}
          <div className="flex gap-1.5">
            <button type="button" disabled={busy} onClick={() => { setOpen(false); onCreate(); }} className={`${smallButtonClass} flex-1`}>
              <FilePlus2 className="w-3 h-3" /> New novel
            </button>
            <button type="button" disabled={busy} onClick={() => fileRef.current?.click()} className={`${smallButtonClass} flex-1`}>
              <Upload className="w-3 h-3" /> Import EPUB or TXT
            </button>
            <input
              ref={fileRef}
              type="file"
              accept=".epub,.txt,.md"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) {
                  setOpen(false);
                  onImport(file);
                }
              }}
            />
          </div>
          <div className="max-h-[260px] overflow-y-auto space-y-0.5">
            {projects.map((p) => (
              <div
                key={p.id}
                className={`flex items-center rounded-lg ${p.id === current?.id ? "bg-amber-500/12" : "hover:bg-zinc-800/70"}`}
              >
                <button
                  type="button"
                  disabled={busy || p.id === current?.id}
                  onClick={() => { setOpen(false); onOpen(p.id); }}
                  className="flex-1 min-w-0 px-2.5 py-1.5 text-left cursor-pointer disabled:cursor-default"
                >
                  <span className="block truncate text-xs text-zinc-100">{p.id === current?.id ? current.name : p.name}</span>
                  <span className="block text-[10.5px] text-zinc-500">
                    {p.chapters} {p.chapters === 1 ? "chapter" : "chapters"} • {new Date(p.updated * 1000).toLocaleDateString()}
                  </span>
                </button>
                <button
                  type="button"
                  disabled={busy}
                  aria-label={`Delete ${p.name}`}
                  title="Delete"
                  onClick={() => onDelete(p)}
                  className="p-2 text-zinc-500 hover:text-rose-300 cursor-pointer disabled:opacity-40"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                </button>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
