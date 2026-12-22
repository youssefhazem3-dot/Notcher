import type { ReactNode } from "react";

export const panelClass = "flex flex-col gap-2.5 max-h-[296px] overflow-y-auto pr-1";
export const fieldClass =
  "h-7 px-2 rounded-lg bg-[#0E0E10] border border-zinc-700/80 text-[11px] text-zinc-200 placeholder:text-zinc-500 focus:outline-none focus:border-amber-500";
export const smallButtonClass =
  "whitespace-nowrap h-7 px-2.5 rounded-lg border border-zinc-700/80 bg-zinc-800/80 hover:bg-zinc-700 text-[11px] font-medium text-zinc-200 inline-flex items-center justify-center gap-1.5 transition-colors cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed";

export function Chip({ on, title, onClick, children }: {
  on: boolean;
  title?: string;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      title={title}
      aria-pressed={on}
      onClick={onClick}
      className={`h-7 px-2 rounded-lg border text-[10.5px] font-medium transition-colors cursor-pointer truncate shrink-0 ${
        on
          ? "border-amber-500/70 bg-amber-500/12 text-amber-300"
          : "border-zinc-800 bg-[#121215] text-zinc-400 hover:text-zinc-200"
      }`}
    >
      {children}
    </button>
  );
}

export function SliderRow({ label, value, display, min, max, step, onChange }: {
  label: string;
  value: number;
  display: string;
  min: number;
  max: number;
  step: number;
  onChange: (v: number) => void;
}) {
  return (
    <label className="flex flex-col gap-1.5 text-xs">
      <span className="flex items-center justify-between">
        <span className="text-zinc-300">{label}</span>
        <span className="text-amber-400 font-medium tabular-nums">{display}</span>
      </span>
      <input
        type="range"
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="notcher-slider w-full"
      />
    </label>
  );
}
