import { Minus, Plus, X } from "lucide-react";
import { useState } from "react";
import type { DetectedLanguage } from "../language";
import type { CaptionAnimation, CaptionPreset, CaptionPresetEntry, CaptionSettings, ExportOptions } from "../types";
import { CAPTION_FONTS } from "../utils/media";
import { Chip, fieldClass, smallButtonClass } from "./ui";

interface CaptionsTabProps {
  settings: CaptionSettings;
  detectedLang: DetectedLanguage;
  onChange: (next: CaptionSettings) => void;
  savedStyles: CaptionPresetEntry[];
  onChangeSavedStyles: (next: CaptionPresetEntry[]) => void;
  exportOptions: ExportOptions;
  onChangeExport: (next: ExportOptions) => void;
}

const ANIMATIONS: { id: CaptionAnimation; label: string }[] = [
  { id: "none", label: "None" },
  { id: "fade", label: "Fade in" },
  { id: "pop", label: "Pop" },
  { id: "slide_up", label: "Slide up" },
  { id: "bounce", label: "Bounce" },
  { id: "reveal", label: "Word by word" },
];

const PRESETS: { id: CaptionPreset; label: string; defaultWords: number }[] = [
  { id: "karaoke", label: "Karaoke", defaultWords: 4 },
  { id: "clean_batch", label: "Clean Batch", defaultWords: 5 },
  { id: "reading_block", label: "Reading Block", defaultWords: 12 },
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

function ColorSwatchRow({
  label,
  value,
  swatches,
  activeBorderClass,
  pillBorderClass,
  onChange,
}: {
  label: string;
  value: string;
  swatches: string[];
  activeBorderClass: string;
  pillBorderClass: string;
  onChange: (hex: string) => void;
}) {
  return (
    <div className="py-2 flex items-center justify-between gap-2">
      <span className="text-zinc-200 shrink-0">{label}</span>
      <div className="flex items-center gap-2">
        <div className="flex items-center gap-1.5">
          {swatches.map((hex) => (
            <button
              key={hex}
              type="button"
              onClick={() => onChange(hex)}
              title={hex}
              className={`w-4 h-4 rounded-full border transition-transform cursor-pointer ${
                value.toUpperCase() === hex
                  ? `${activeBorderClass} scale-115`
                  : "border-zinc-700 hover:scale-110"
              }`}
              style={{ backgroundColor: hex }}
            />
          ))}
        </div>
        <label
          className={`relative px-2 py-0.5 rounded-md text-[11px] font-mono font-semibold cursor-pointer select-none border ${pillBorderClass}`}
          style={{
            backgroundColor: value,
            color: isLightHex(value) ? "#0E0E10" : "#FAFAFA",
          }}
        >
          {value.toUpperCase()}
          <input
            type="color"
            value={value}
            onChange={(e) => onChange(e.target.value)}
            className="absolute inset-0 opacity-0 cursor-pointer"
          />
        </label>
      </div>
    </div>
  );
}

export function CaptionsTab({
  settings,
  detectedLang,
  onChange,
  savedStyles,
  onChangeSavedStyles,
  exportOptions,
  onChangeExport,
}: CaptionsTabProps) {
  const [styleName, setStyleName] = useState("");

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

      <div className="grid grid-cols-2 gap-1.5 shrink-0">
        <Chip on={settings.speaker_colors} title="Each character's words get their own color" onClick={() => update({ speaker_colors: !settings.speaker_colors })}>
          Speaker colors
        </Chip>
        <Chip on={settings.emotion_styles} title="Shouts grow, whispers shrink and slant" onClick={() => update({ emotion_styles: !settings.emotion_styles })}>
          Emotion styles
        </Chip>
        <Chip on={exportOptions.burn_captions} title="Draw captions into the video picture" onClick={() => onChangeExport({ ...exportOptions, burn_captions: !exportOptions.burn_captions })}>
          In video
        </Chip>
        <Chip on={exportOptions.export_subtitles} title="Save .srt and .vtt files next to the video" onClick={() => onChangeExport({ ...exportOptions, export_subtitles: !exportOptions.export_subtitles })}>
          Subtitle files
        </Chip>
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
                {CAPTION_FONTS.map((f) => (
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

        <div className="py-2 flex items-center justify-between gap-2">
          <span className="text-zinc-200">Animation</span>
          <select
            value={settings.animation}
            aria-label="Caption animation"
            onChange={(e) => update({ animation: e.target.value as CaptionAnimation })}
            className={fieldClass}
          >
            {ANIMATIONS.map((a) => <option key={a.id} value={a.id}>{a.label}</option>)}
          </select>
        </div>

        {/* Highlight Color */}
        <ColorSwatchRow
          label="Highlight"
          value={settings.highlight_color}
          swatches={HIGHLIGHT_SWATCHES}
          activeBorderClass="border-white"
          pillBorderClass="border-black/15"
          onChange={(hex) => update({ highlight_color: hex })}
        />

        {/* Base Text Color */}
        <ColorSwatchRow
          label="Text Color"
          value={settings.text_color}
          swatches={TEXT_SWATCHES}
          activeBorderClass="border-amber-400"
          pillBorderClass="border-zinc-700"
          onChange={(hex) => update({ text_color: hex })}
        />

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

        <div className="py-2 space-y-1.5">
          <form
            className="flex items-center gap-1.5"
            onSubmit={(e) => {
              e.preventDefault();
              const name = styleName.trim();
              if (!name) return;
              const saved = { ...settings, speaker_color_map: {} };
              onChangeSavedStyles([...savedStyles.filter((s) => s.name !== name), { name, settings: saved }]);
              setStyleName("");
            }}
          >
            <span className="text-zinc-200 mr-auto">My styles</span>
            <input value={styleName} maxLength={40} onChange={(e) => setStyleName(e.target.value)} placeholder="Name this look" aria-label="Style name" className={fieldClass} />
            <button type="submit" disabled={!styleName.trim()} className={smallButtonClass}>Save</button>
          </form>
          {savedStyles.length > 0 && (
            <div className="flex flex-wrap gap-1">
              {savedStyles.map((s) => (
                <span key={s.name} className="h-6 rounded-md bg-zinc-800 text-[11px] text-zinc-200 inline-flex items-center">
                  <button type="button" onClick={() => onChange({ ...settings, ...s.settings })} className="pl-2 pr-1 h-full hover:text-amber-300 cursor-pointer">
                    {s.name}
                  </button>
                  <button
                    type="button"
                    aria-label={`Delete style ${s.name}`}
                    onClick={() => onChangeSavedStyles(savedStyles.filter((x) => x.name !== s.name))}
                    className="px-1 h-full text-zinc-500 hover:text-rose-300 cursor-pointer"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
