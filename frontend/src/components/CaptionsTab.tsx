import { Minus, Plus } from "lucide-react";
import type { DetectedLanguage } from "../language";
import type { CaptionPreset, CaptionSettings } from "../types";

interface CaptionsTabProps {
  settings: CaptionSettings;
  detectedLang: DetectedLanguage;
  onChange: (next: CaptionSettings) => void;
}

const PRESETS: { id: CaptionPreset; label: string; defaultWords: number }[] = [
  { id: "karaoke", label: "Karaoke", defaultWords: 4 },
  { id: "clean_batch", label: "Clean Batch", defaultWords: 5 },
  { id: "reading_block", label: "Reading Block", defaultWords: 12 },
];

const FONT_OPTIONS: { id: string; label: string; tag: string }[] = [
  { id: "Montserrat ExtraBold", label: "Montserrat", tag: "Bold Classic" },
  { id: "Poppins", label: "Poppins", tag: "Modern Rounded" },
  { id: "Bebas Neue", label: "Bebas Neue", tag: "Cinematic Tall" },
  { id: "Playfair Display", label: "Playfair Display", tag: "Literary Serif" },
  { id: "Cinzel", label: "Cinzel", tag: "Fantasy Carved" },
  { id: "Inter", label: "Inter", tag: "Clean Minimal" },
  { id: "Cairo", label: "Cairo", tag: "Arabic & Modern" },
];

const HIGHLIGHT_SWATCHES = [
  "#F59E0B",
  "#FACC15",
  "#38BDF8",
  "#FB7185",
  "#34D399",
  "#C084FC",
];

const TEXT_SWATCHES = ["#FFFFFF", "#FEF3C7", "#E4E4E7", "#0E0E10"];

function isLightHex(hex: string): boolean {
  const c = hex.replace("#", "");
  if (c.length !== 6) return false;
  const r = parseInt(c.slice(0, 2), 16);
  const g = parseInt(c.slice(2, 4), 16);
  const b = parseInt(c.slice(4, 6), 16);
  return 0.299 * r + 0.587 * g + 0.114 * b > 160;
}

export function CaptionsTab({ settings, detectedLang, onChange }: CaptionsTabProps) {
  const update = (patch: Partial<CaptionSettings>) =>
    onChange({ ...settings, ...patch });

  const selectPreset = (preset: CaptionPreset, defaultWords: number) => {
    onChange({
      ...settings,
      preset,
      words_per_chunk: defaultWords,
    });
  };

  return (
    <div className="flex flex-col gap-2.5 max-h-[268px] overflow-y-auto pr-1">
      {/* 3 Preset Tiles */}
      <div className="grid grid-cols-3 gap-2 shrink-0">
        {PRESETS.map((p) => {
          const active = settings.preset === p.id;
          return (
            <button
              key={p.id}
              type="button"
              onClick={() => selectPreset(p.id, p.defaultWords)}
              className={`h-9 rounded-xl border text-[12.5px] font-medium transition-all cursor-pointer ${
                active
                  ? "border-amber-500 bg-amber-500/12 text-amber-400 shadow-[0_0_16px_rgba(245,158,11,0.16)]"
                  : "border-zinc-800 bg-[#141417] text-zinc-300 hover:border-zinc-700 hover:text-zinc-100"
              }`}
            >
              {p.label}
            </button>
          );
        })}
      </div>

      {/* Control Rows */}
      <div className="divide-y divide-zinc-800/80 text-[13px]">
        {/* Font Family + Case */}
        <div className="py-2 flex flex-col gap-1">
          <div className="flex items-center justify-between gap-2">
            <span className="text-zinc-200 shrink-0">Font</span>
            <div className="flex items-center gap-2 min-w-0">
              <select
                value={detectedLang.script === "arabic" ? "Cairo" : settings.font_family}
                onChange={(e) => update({ font_family: e.target.value })}
                style={{
                  fontFamily: `"${
                    detectedLang.script === "arabic" ? "Cairo" : settings.font_family
                  }", Inter, sans-serif`,
                }}
                className="h-8 px-2.5 rounded-lg bg-[#121215] border border-zinc-800 hover:border-zinc-700 text-xs text-zinc-100 focus:outline-none focus:border-amber-500/60 cursor-pointer"
              >
                {FONT_OPTIONS.map((f) => (
                  <option
                    key={f.id}
                    value={f.id}
                    className="bg-[#18181B] text-zinc-100"
                  >
                    {f.label} ({f.tag})
                  </option>
                ))}
              </select>

              <button
                type="button"
                onClick={() => update({ uppercase: !settings.uppercase })}
                disabled={detectedLang.rtl}
                title={
                  detectedLang.rtl
                    ? "Uppercase disabled for RTL scripts"
                    : "Toggle UPPERCASE captions"
                }
                className={`h-8 px-2.5 rounded-lg border text-xs font-semibold tracking-wide transition-colors cursor-pointer shrink-0 disabled:opacity-40 disabled:cursor-not-allowed ${
                  settings.uppercase && !detectedLang.rtl
                    ? "border-amber-500/70 bg-amber-500/15 text-amber-300"
                    : "border-zinc-800 bg-[#121215] text-zinc-400 hover:text-zinc-200"
                }`}
              >
                {settings.uppercase && !detectedLang.rtl ? "AA" : "Aa"}
              </button>
            </div>
          </div>
          {detectedLang.script === "arabic" && (
            <div className="text-[10.5px] text-amber-300/85 text-right">
              Auto-RTL active • Using Cairo bold font for Arabic script
            </div>
          )}
        </div>

        {/* Highlight Color */}
        <div className="py-2 flex items-center justify-between gap-2">
          <span className="text-zinc-200 shrink-0">Highlight</span>
          <div className="flex items-center gap-2">
            <div className="flex items-center gap-1.5">
              {HIGHLIGHT_SWATCHES.map((hex) => (
                <button
                  key={hex}
                  type="button"
                  onClick={() => update({ highlight_color: hex })}
                  title={hex}
                  className={`w-4 h-4 rounded-full border transition-transform cursor-pointer ${
                    settings.highlight_color.toUpperCase() === hex
                      ? "border-white scale-115"
                      : "border-zinc-700 hover:scale-110"
                  }`}
                  style={{ backgroundColor: hex }}
                />
              ))}
            </div>
            <label
              className="relative px-2 py-0.5 rounded-md text-[11px] font-mono font-semibold cursor-pointer select-none border border-black/15"
              style={{
                backgroundColor: settings.highlight_color,
                color: isLightHex(settings.highlight_color) ? "#0E0E10" : "#FAFAFA",
              }}
            >
              {settings.highlight_color.toUpperCase()}
              <input
                type="color"
                value={settings.highlight_color}
                onChange={(e) => update({ highlight_color: e.target.value })}
                className="absolute inset-0 opacity-0 cursor-pointer"
              />
            </label>
          </div>
        </div>

        {/* Base Text Color */}
        <div className="py-2 flex items-center justify-between gap-2">
          <span className="text-zinc-200 shrink-0">Text Color</span>
          <div className="flex items-center gap-2">
            <div className="flex items-center gap-1.5">
              {TEXT_SWATCHES.map((hex) => (
                <button
                  key={hex}
                  type="button"
                  onClick={() => update({ text_color: hex })}
                  title={hex}
                  className={`w-4 h-4 rounded-full border transition-transform cursor-pointer ${
                    settings.text_color.toUpperCase() === hex
                      ? "border-amber-400 scale-115"
                      : "border-zinc-700 hover:scale-110"
                  }`}
                  style={{ backgroundColor: hex }}
                />
              ))}
            </div>
            <label
              className="relative px-2 py-0.5 rounded-md text-[11px] font-mono font-semibold cursor-pointer select-none border border-zinc-700"
              style={{
                backgroundColor: settings.text_color,
                color: isLightHex(settings.text_color) ? "#0E0E10" : "#FAFAFA",
              }}
            >
              {settings.text_color.toUpperCase()}
              <input
                type="color"
                value={settings.text_color}
                onChange={(e) => update({ text_color: e.target.value })}
                className="absolute inset-0 opacity-0 cursor-pointer"
              />
            </label>
          </div>
        </div>

        {/* Words / Chunk */}
        <div className="py-2 flex items-center justify-between gap-3">
          <span className="text-zinc-200">Words/Chunk</span>
          <div className="inline-flex items-center rounded-lg border border-zinc-800 bg-[#121215] overflow-hidden">
            <button
              type="button"
              onClick={() =>
                update({ words_per_chunk: Math.max(1, settings.words_per_chunk - 1) })
              }
              className="w-8 h-7 flex items-center justify-center text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800/80 transition-colors cursor-pointer"
            >
              <Minus className="w-3.5 h-3.5" />
            </button>
            <span className="w-9 text-center text-xs font-medium text-zinc-100 tabular-nums">
              {settings.words_per_chunk}
            </span>
            <button
              type="button"
              onClick={() =>
                update({ words_per_chunk: Math.min(28, settings.words_per_chunk + 1) })
              }
              className="w-8 h-7 flex items-center justify-center text-zinc-400 hover:text-zinc-100 hover:bg-zinc-800/80 transition-colors cursor-pointer"
            >
              <Plus className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>

        {/* Font Size */}
        <div className="py-2 flex items-center justify-between gap-4">
          <div className="flex items-center gap-2 shrink-0">
            <span className="text-zinc-200">Font Size</span>
            <span className="text-[11px] text-zinc-500 tabular-nums">
              {settings.font_size}%
            </span>
          </div>
          <input
            type="range"
            min={55}
            max={175}
            step={5}
            value={settings.font_size}
            onChange={(e) => update({ font_size: Number(e.target.value) })}
            className="notcher-slider w-40"
          />
        </div>

        {/* Vertical Position */}
        <div className="py-2 flex items-center justify-between gap-4">
          <div className="flex items-center gap-2 shrink-0">
            <span className="text-zinc-200">Vertical Position</span>
            <span className="text-[11px] text-zinc-500 tabular-nums">
              {settings.vertical_position}%
            </span>
          </div>
          <input
            type="range"
            min={15}
            max={88}
            step={1}
            value={settings.vertical_position}
            onChange={(e) => update({ vertical_position: Number(e.target.value) })}
            className="notcher-slider w-40"
          />
        </div>

        {/* Subtle Text Backdrop */}
        <div className="py-2 flex items-center justify-between gap-3">
          <span className="text-zinc-200">Subtle Text Backdrop</span>
          <button
            type="button"
            role="switch"
            aria-checked={settings.backdrop}
            onClick={() => update({ backdrop: !settings.backdrop })}
            className={`relative inline-flex items-center h-6 w-12 rounded-full transition-colors cursor-pointer ${
              settings.backdrop ? "bg-amber-500" : "bg-zinc-700"
            }`}
          >
            <span
              className={`text-[9px] font-bold tracking-wider select-none transition-opacity ${
                settings.backdrop
                  ? "pl-1.5 text-[#0E0E10] opacity-100"
                  : "pl-6 text-zinc-300 opacity-90"
              }`}
            >
              {settings.backdrop ? "ON" : "OFF"}
            </span>
            <span
              className={`absolute top-0.5 w-5 h-5 rounded-full bg-[#18181B] shadow transition-transform ${
                settings.backdrop ? "translate-x-[26px]" : "translate-x-0.5"
              }`}
            />
          </button>
        </div>

        {/* Outline Thickness (shown when Backdrop is OFF) */}
        {!settings.backdrop && (
          <div className="pt-2 pb-0.5 flex items-center justify-between gap-4">
            <div className="flex items-center gap-2 shrink-0">
              <span className="text-zinc-200">Outline Stroke</span>
              <span className="text-[11px] text-zinc-500 tabular-nums">
                {settings.outline_width === 0 ? "Off" : settings.outline_width}
              </span>
            </div>
            <input
              type="range"
              min={0}
              max={8}
              step={1}
              value={settings.outline_width}
              onChange={(e) => update({ outline_width: Number(e.target.value) })}
              className="notcher-slider w-40"
            />
          </div>
        )}
      </div>
    </div>
  );
}
