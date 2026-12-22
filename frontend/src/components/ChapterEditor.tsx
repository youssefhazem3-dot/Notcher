import { Plus, Trash2, X } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { detectLanguage, type DetectedLanguage } from "../language";
import {
  estimateNarrationSeconds,
  formatEstDuration,
  splitParagraphs,
} from "../utils/media";

interface ChapterEditorProps {
  chapters: { id: string; title: string }[];
  chapterId: string;
  locked: boolean;
  onSelectChapter: (id: string) => void;
  onAddChapter: () => void;
  onDeleteChapter: () => void;
  title: string;
  text: string;
  speed: number;
  detectedLang: DetectedLanguage;
  onChangeTitle: (value: string) => void;
  onChange: (value: string) => void;
}

export function ChapterEditor({
  chapters,
  chapterId,
  locked,
  onSelectChapter,
  onAddChapter,
  onDeleteChapter,
  title,
  text,
  speed,
  detectedLang,
  onChangeTitle,
  onChange,
}: ChapterEditorProps) {
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const [overScrollbar, setOverScrollbar] = useState(false);

  const titleLang = useMemo(() => detectLanguage(title), [title]);
  const paragraphs = useMemo(() => splitParagraphs(text), [text]);

  const titleWords = title.trim() ? title.trim().split(/\s+/).length : 0;
  const bodyWords = text.trim() ? text.trim().split(/\s+/).length : 0;
  const totalWords = titleWords + bodyWords;
  const est = formatEstDuration(estimateNarrationSeconds(title, text, speed));

  const handleMouseMove = (e: React.MouseEvent<HTMLTextAreaElement>) => {
    const el = e.currentTarget;
    const scrollbarW = el.offsetWidth - el.clientWidth;
    if (scrollbarW <= 0) {
      if (overScrollbar) setOverScrollbar(false);
      return;
    }
    const rect = el.getBoundingClientRect();
    const x = e.clientX - rect.left;
    // Detect exact scrollbar gutter (right edge for LTR, left edge for RTL)
    const isOver = detectedLang.rtl
      ? x <= scrollbarW + 2
      : x >= el.clientWidth - 2;
    if (isOver !== overScrollbar) {
      setOverScrollbar(isOver);
    }
  };

  const handlePaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const raw = e.clipboardData?.getData("text/plain");
    if (raw == null) return;
    e.preventDefault();
    // Strip any stray NUL bytes from web-copied chapters so paste never truncates mid-chapter
    const clean = raw.replace(/\u0000/g, "");
    const el = e.currentTarget;
    const start = el.selectionStart ?? text.length;
    const end = el.selectionEnd ?? text.length;
    const next = text.slice(0, start) + clean + text.slice(end);
    onChange(next);
    const caretPos = start + clean.length;
    window.requestAnimationFrame(() => {
      if (textareaRef.current) {
        textareaRef.current.selectionStart = caretPos;
        textareaRef.current.selectionEnd = caretPos;
      }
    });
  };

  return (
    <section className="flex-1 min-h-[160px] bg-[#18181B] border border-zinc-800/90 rounded-2xl p-3.5 flex flex-col">
      <div className="flex items-center justify-between mb-2">
        <div className="flex items-center gap-1.5 min-w-0">
          <select
            value={chapterId}
            disabled={locked}
            aria-label="Chapter"
            onChange={(e) => onSelectChapter(e.target.value)}
            className="h-7 min-w-0 max-w-[210px] px-2 rounded-lg bg-[#121215] border border-zinc-800 hover:border-zinc-700 text-xs font-semibold text-zinc-100 focus:outline-none focus:border-amber-500/60 cursor-pointer disabled:opacity-60"
          >
            {chapters.map((c, i) => (
              <option key={c.id} value={c.id}>
                {i + 1}. {c.title.trim() || "Untitled chapter"}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={onAddChapter}
            disabled={locked}
            title="Add a chapter"
            aria-label="Add a chapter"
            className="w-7 h-7 rounded-lg border border-zinc-800 bg-[#121215] hover:border-zinc-700 text-zinc-300 flex items-center justify-center cursor-pointer disabled:opacity-50"
          >
            <Plus className="w-3.5 h-3.5" />
          </button>
          {chapters.length > 1 && (
            <button
              type="button"
              onClick={onDeleteChapter}
              disabled={locked}
              title="Delete this chapter"
              aria-label="Delete this chapter"
              className="w-7 h-7 rounded-lg text-zinc-500 hover:text-rose-300 flex items-center justify-center cursor-pointer disabled:opacity-50"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          )}
          {(text.trim().length > 0 || title.trim().length > 0) && (
            <span className="shrink-0 px-2 py-0.5 rounded-md bg-zinc-800/90 border border-zinc-700/70 text-[10.5px] font-medium text-amber-300">
              {detectedLang.label}
              {detectedLang.rtl ? " • RTL" : ""}
            </span>
          )}
        </div>
        {(text.trim().length > 0 || title.trim().length > 0) && (
          <button
            type="button"
            onClick={() => {
              onChangeTitle("");
              onChange("");
            }}
            className="inline-flex items-center gap-1 text-xs text-zinc-400 hover:text-zinc-200 px-2 py-0.5 rounded-md hover:bg-zinc-800/70 transition-colors cursor-pointer"
          >
            <X className="w-3.5 h-3.5" />
            Clear
          </button>
        )}
      </div>

      {/* Optional Reddit-Style Intro Title Field */}
      <div className="mb-2.5 relative">
        <input
          type="text"
          value={title}
          onChange={(e) => onChangeTitle(e.target.value)}
          dir={titleLang.rtl ? "rtl" : "ltr"}
          placeholder="Title (optional — read first with Reddit story intro card)"
          spellCheck={false}
          autoComplete="off"
          autoCorrect="off"
          autoCapitalize="off"
          data-ms-editor="false"
          style={
            titleLang.script === "arabic"
              ? { fontFamily: '"Cairo", "Segoe UI", sans-serif' }
              : undefined
          }
          className="w-full h-9 px-3 pr-8 rounded-xl bg-[#121215] border border-zinc-800 hover:border-zinc-700 focus:border-amber-500/60 text-[13px] font-medium text-zinc-100 placeholder:text-zinc-500 focus:outline-none transition-colors"
        />
        {title.trim().length > 0 && (
          <button
            type="button"
            onClick={() => onChangeTitle("")}
            title="Clear title"
            className="absolute right-2 top-1/2 -translate-y-1/2 text-zinc-500 hover:text-zinc-200 p-0.5 cursor-pointer"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        )}
      </div>

      {/* Native full-height scrollable textarea (no Chromium 32k px ceiling, instant arrow cursor on scrollbar) */}
      <textarea
        ref={textareaRef}
        value={text}
        onChange={(e) => onChange(e.target.value)}
        onPaste={handlePaste}
        onMouseMove={handleMouseMove}
        onMouseLeave={() => {
          if (overScrollbar) setOverScrollbar(false);
        }}
        dir={detectedLang.rtl ? "rtl" : "ltr"}
        placeholder="Paste your novel chapter here...&#10;&#10;Leave a blank line between paragraphs to add a natural narrator pause (captions hide cleanly during pauses)."
        spellCheck={false}
        autoComplete="off"
        autoCorrect="off"
        autoCapitalize="off"
        data-ms-editor="false"
        style={{
          cursor: overScrollbar ? "default" : "text",
          ...(detectedLang.script === "arabic"
            ? { fontFamily: '"Cairo", "Segoe UI", sans-serif' }
            : {}),
        }}
        className="flex-1 min-h-0 w-full resize-none overflow-y-auto bg-transparent text-[14px] leading-[1.65] text-zinc-100 placeholder:text-zinc-500 focus:outline-none pr-2"
      />

      <div className="pt-2 mt-1 border-t border-zinc-800/70 flex items-center justify-between text-xs text-zinc-400">
        <span className="text-zinc-500 truncate">
          {paragraphs.length > 1
            ? `${paragraphs.length} paragraphs • Auto-pause on gaps`
            : title.trim()
            ? "Intro title card enabled"
            : "Exact punctuation preserved"}
        </span>
        <span className="tabular-nums font-medium text-zinc-400 shrink-0 ml-2">
          {totalWords.toLocaleString()} {totalWords === 1 ? "word" : "words"} • {est}
        </span>
      </div>
    </section>
  );
}
