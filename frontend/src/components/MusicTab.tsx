import { FolderOpen, Play, Square, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import type { ExportOptions, MusicMood, MusicSettings, MusicTrack } from "../types";
import { Chip, SliderRow, fieldClass, panelClass, smallButtonClass } from "./ui";

const MOODS: { id: MusicMood; label: string }[] = [
  { id: "any", label: "Any scene" },
  { id: "calm", label: "Calm" },
  { id: "happy", label: "Happy" },
  { id: "sad", label: "Sad" },
  { id: "tense", label: "Tense" },
  { id: "action", label: "Action" },
  { id: "mystery", label: "Mystery" },
];

export function MusicTab({ music, builtin, sfxCount, exportOptions, onChange, onChangeExport, onError }: {
  music: MusicSettings;
  builtin: MusicTrack[];
  sfxCount: number;
  exportOptions: ExportOptions;
  onChange: (next: MusicSettings) => void;
  onChangeExport: (next: ExportOptions) => void;
  onError: (msg: string) => void;
}) {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState<string | null>(null);

  const stop = () => {
    audioRef.current?.pause();
    audioRef.current = null;
    setPlaying(null);
  };
  useEffect(() => () => audioRef.current?.pause(), []);

  const play = (path: string) => {
    const same = playing === path;
    stop();
    if (same) return;
    const audio = new Audio(api.soundUrl(path));
    audioRef.current = audio;
    audio.volume = Math.min(1, 0.25 + music.volume / 100);
    audio.onended = () => setPlaying(null);
    audio.play().then(() => setPlaying(path)).catch(() => {
      if (audioRef.current === audio) onError("This sound could not be played.");
    });
  };

  const update = (patch: Partial<MusicSettings>) => onChange({ ...music, ...patch });
  const has = (path: string) => music.tracks.some((t) => t.path === path);
  const addTracks = (tracks: MusicTrack[]) => {
    const fresh = tracks.filter((t) => !has(t.path));
    if (fresh.length) update({ tracks: [...music.tracks, ...fresh], enabled: true });
  };

  const pickFiles = async () => {
    try {
      const { paths } = await api.openAudioDialog();
      addTracks(paths.map((path) => ({ path, label: path.split(/[\\/]/).pop() ?? path, mood: "any" })));
    } catch (err) {
      onError(err instanceof Error ? err.message : "Could not open the file picker");
    }
  };

  return (
    <div className={panelClass}>
      <div className="grid grid-cols-2 gap-1.5 shrink-0">
        <Chip on={music.enabled} onClick={() => update({ enabled: !music.enabled })}>Music</Chip>
        <Chip on={music.match_mood} title="Change track when the story's mood changes" onClick={() => update({ match_mood: !music.match_mood })}>
          Match mood
        </Chip>
        <Chip on={music.ducking} title="Lower the music while someone speaks" onClick={() => update({ ducking: !music.ducking })}>
          Duck under voice
        </Chip>
        <Chip on={music.sfx_enabled} title="Play the sound effects set on script lines" onClick={() => update({ sfx_enabled: !music.sfx_enabled })}>
          Effects{sfxCount ? ` (${sfxCount})` : ""}
        </Chip>
      </div>

      <div className="grid grid-cols-2 gap-4 shrink-0">
        <SliderRow label="Music volume" value={music.volume} display={`${music.volume}%`} min={0} max={100} step={1} onChange={(volume) => update({ volume })} />
        <SliderRow label="Effects volume" value={music.sfx_volume} display={`${music.sfx_volume}%`} min={0} max={100} step={1} onChange={(sfx_volume) => update({ sfx_volume })} />
      </div>

      {music.tracks.length > 0 && (
        <div className="space-y-1 shrink-0">
          {music.tracks.map((t) => (
            <div key={t.path} className="flex items-center gap-2 px-2 py-1 rounded-lg border border-zinc-800/80 bg-[#121215]">
              <button type="button" onClick={() => play(t.path)} aria-label={`Play ${t.label}`} className="w-6 h-6 rounded bg-zinc-800 hover:bg-zinc-700 text-amber-400 flex items-center justify-center shrink-0 cursor-pointer">
                {playing === t.path ? <Square className="w-2.5 h-2.5 fill-current" /> : <Play className="w-2.5 h-2.5 fill-current ml-0.5" />}
              </button>
              <span className="flex-1 min-w-0 truncate text-xs text-zinc-200" title={t.path}>{t.label || t.path}</span>
              <select
                value={t.mood}
                aria-label={`Mood for ${t.label}`}
                onChange={(e) =>
                  update({ tracks: music.tracks.map((x) => (x.path === t.path ? { ...x, mood: e.target.value as MusicMood } : x)) })
                }
                className={fieldClass}
              >
                {MOODS.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
              </select>
              <button
                type="button"
                aria-label={`Remove ${t.label}`}
                onClick={() => {
                  if (playing === t.path) stop();
                  update({ tracks: music.tracks.filter((x) => x.path !== t.path) });
                }}
                className="p-1 text-zinc-500 hover:text-rose-300 cursor-pointer"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          ))}
        </div>
      )}

      <div className="flex flex-wrap gap-1.5 shrink-0">
        <button type="button" onClick={pickFiles} className={smallButtonClass}>
          <FolderOpen className="w-3 h-3" /> Add my music
        </button>
        {builtin.some((t) => t.mood !== "any" && !has(t.path)) && (
          <button type="button" onClick={() => addTracks(builtin.filter((t) => t.mood !== "any"))} className={smallButtonClass}>
            Add a track for every mood
          </button>
        )}
        {builtin.filter((t) => !has(t.path)).map((t) => (
          <button key={t.path} type="button" onClick={() => addTracks([t])} className={smallButtonClass}>+ {t.label}</button>
        ))}
      </div>

      <label className="flex items-center gap-2 text-[11.5px] text-zinc-400 cursor-pointer shrink-0">
        <input
          type="checkbox"
          checked={exportOptions.normalize_loudness}
          onChange={(e) => onChangeExport({ ...exportOptions, normalize_loudness: e.target.checked })}
          className="accent-amber-500"
        />
        Even out loudness for YouTube and TikTok
      </label>
    </div>
  );
}
