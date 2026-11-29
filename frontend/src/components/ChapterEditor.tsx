import { X } from "lucide-react";
import { useLayoutEffect, useRef } from "react";
import type { DetectedLanguage } from "../language";

interface ChapterEditorProps {
  text: string;
  speed: number;
  detectedLang: DetectedLanguage;
  onChange: (value: string) => void;
}

function formatEstDuration(wordCount: number, speed: number): string {
  if (wordCount <= 0) return "0s";
  const wordsPerMin = 158 * Math.max(0.5, speed);
  const totalSec = Math.max(1, Math.round((wordCount / wordsPerMin) * 60));
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  if (mins === 0) return `~${secs}s`;
  return `~${mins}m ${secs.toString().padStart(2, "0")}s`;
}

export function ChapterEditor({
  text,
  speed,
  detectedLang,
  onChange,
}: ChapterEditorProps) {
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const words = text.trim() ? text.trim().split(/\s+/).length : 0;
  const est = formatEstDuration(words, speed);

  // Auto-grow inner textarea so the outer container owns the scrollbar.
  // That guarantees the mouse cursor cleanly switches from I-beam to arrow pointer over the scrollbar!
  useLayoutEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.max(el.scrollHeight, 110)}px`;
  }, [text]);

  return (
    <section className="flex-1 min-h-[140px] bg-[#18181B] border border-zinc-800/90 rounded-2xl p-3.5 flex flex-col">
      <div className="flex items-center justify-between mb-2">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold text-zinc-100 tracking-tight">
            Chapter Text
          </h2>
          {text.trim().length > 0 && (
            <span className="px-2 py-0.5 rounded-md bg-zinc-800/90 border border-zinc-700/70 text-[10.5px] font-medium text-amber-300">
              {detectedLang.label}
              {detectedLang.rtl ? " • RTL" : ""}
            </span>
          )}
        </div>
        {text.trim().length > 0 && (
          <button
            type="button"
            onClick={() => onChange("")}
            className="inline-flex items-center gap-1 text-xs text-zinc-400 hover:text-zinc-200 px-2 py-0.5 rounded-md hover:bg-zinc-800/70 transition-colors cursor-pointer"
          >
            <X className="w-3.5 h-3.5" />
            Clear
          </button>
        )}
      </div>

      {/* Scrollable outer wrapper owns the scrollbar with standard arrow cursor */}
      <div
        onClick={(e) => {
          if (e.target === e.currentTarget) {
            textareaRef.current?.focus();
          }
        }}
        className="flex-1 min-h-0 overflow-y-auto cursor-default pr-2"
      >
        <textarea
          ref={textareaRef}
          value={text}
          onChange={(e) => onChange(e.target.value)}
          dir={detectedLang.rtl ? "rtl" : "ltr"}
          placeholder="Paste your novel chapter here in any language...&#10;&#10;Notcher auto-detects RTL scripts (Arabic, Hebrew, Persian, Urdu), syncs timed captions, and loops your muted background video."
          spellCheck={false}
          autoComplete="off"
          autoCorrect="off"
          autoCapitalize="off"
          data-ms-editor="false"
          style={
            detectedLang.script === "arabic"
              ? { fontFamily: '"Cairo", "Segoe UI", sans-serif' }
              : undefined
          }
          className="block w-full resize-none overflow-hidden bg-transparent text-[14.5px] leading-[1.68] text-zinc-100 placeholder:text-zinc-500 focus:outline-none cursor-text"
        />
      </div>

      <div className="pt-2 mt-1 border-t border-zinc-800/70 flex items-center justify-between text-xs text-zinc-400">
        <span className="text-zinc-500">
          {words === 0
            ? "Paste any chapter length"
            : detectedLang.rtl
            ? "Right-to-Left captions enabled automatically"
            : "Auto-chunked for seamless narration"}
        </span>
        <span className="tabular-nums font-medium text-zinc-400">
          {words.toLocaleString()} {words === 1 ? "word" : "words"} • {est}
        </span>
      </div>
    </section>
  );
}
