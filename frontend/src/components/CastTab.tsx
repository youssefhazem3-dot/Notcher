import { ImagePlus, Loader2, Play, Plus, Shuffle, Sparkles, Trash2, X } from "lucide-react";
import { useState } from "react";
import { api } from "../api";
import type { CharacterProfile, DetectedCharacter, VoiceInfo, VoiceSettings } from "../types";
import { speakerColor, voiceSourceOf, type ColorMap } from "../utils/story";
import { Chip, fieldClass, panelClass, smallButtonClass } from "./ui";

interface CastTabProps {
  characters: DetectedCharacter[];
  profiles: CharacterProfile[];
  colors: ColorMap;
  voices: VoiceInfo[];
  settings: VoiceSettings;
  castVoices: Record<string, string>;
  previewLoading: boolean;
  portraitBusy: string | null;
  aiEnabled: boolean;
  onChangeSettings: (next: VoiceSettings) => void;
  onChangeProfile: (name: string, patch: Partial<CharacterProfile>) => void;
  onRemoveProfile: (name: string) => void;
  onRecast: () => void;
  onPreview: (voice: string, sample: string) => void;
  onMakePortrait: (name: string) => void;
  onPickPortrait: (name: string) => void;
}

export function CastTab(props: CastTabProps) {
  const { characters, profiles, voices, settings, castVoices } = props;
  const [openName, setOpenName] = useState<string | null>(null);
  const [newName, setNewName] = useState("");
  const [word, setWord] = useState("");
  const [say, setSay] = useState("");

  const names = [...new Set([...characters.map((c) => c.name), ...profiles.map((p) => p.name)])];
  const pronunciations = settings.pronunciations ?? {};
  const autoCast = settings.auto_cast_voices ?? true;
  const narrator = voices.find((v) => v.short_name === settings.voice);
  const rank = (v: VoiceInfo) =>
    (v.language_code === narrator?.language_code || v.language_code === "multi" ? 0 : 2) +
    (v.source === voiceSourceOf(settings.voice) ? 0 : 1);
  const options = voices.filter((v) => rank(v) < 2 || !narrator).sort((a, b) => rank(a) - rank(b));

  const setVoice = (name: string, voice: string) => {
    const next = { ...(settings.character_voices ?? {}) };
    if (voice) next[name] = voice;
    else delete next[name];
    props.onChangeSettings({ ...settings, character_voices: next });
  };

  const addPronunciation = () => {
    if (!word.trim() || !say.trim()) return;
    props.onChangeSettings({ ...settings, pronunciations: { ...pronunciations, [word.trim()]: say.trim() } });
    setWord("");
    setSay("");
  };

  return (
    <div className={panelClass}>
      <div className="flex items-center gap-2 shrink-0">
        <form
          className="flex-1 flex gap-1.5"
          onSubmit={(e) => {
            e.preventDefault();
            if (!newName.trim()) return;
            props.onChangeProfile(newName.trim(), {});
            setOpenName(newName.trim());
            setNewName("");
          }}
        >
          <input
            value={newName}
            maxLength={80}
            onChange={(e) => setNewName(e.target.value)}
            placeholder="Add a character..."
            aria-label="New character name"
            className={`${fieldClass} flex-1`}
          />
          <button type="submit" className={smallButtonClass} aria-label="Add character"><Plus className="w-3 h-3" /></button>
        </form>
        <Chip
          on={autoCast}
          title="Give every character a fitting voice automatically"
          onClick={() => props.onChangeSettings({ ...settings, auto_cast_voices: !autoCast })}
        >
          Auto-Cast
        </Chip>
        <button type="button" onClick={props.onRecast} disabled={!autoCast} title="Pick automatic voices again" className={smallButtonClass}>
          <Shuffle className="w-3 h-3" /> Recast
        </button>
      </div>

      {names.length === 0 && (
        <div className="py-5 text-center text-xs text-zinc-500">Characters appear here once a chapter has dialogue.</div>
      )}

      {names.map((name) => {
        const detected = characters.find((c) => c.name === name);
        const profile = profiles.find((p) => p.name === name);
        const open = openName === name;
        const voice = castVoices[name] ?? "";
        const color = speakerColor(name, props.colors);
        const gender = profile?.gender && profile.gender !== "unknown" ? profile.gender : detected?.gender ?? "unknown";
        const manual = settings.character_voices?.[name] ?? "";
        const autoVoice = voices.find((v) => v.short_name === voice);
        return (
          <div key={name} className="rounded-xl border border-zinc-800/90 bg-[#121215] shrink-0">
            <div className="flex items-center gap-2 p-1.5">
              <button
                type="button"
                onClick={() => setOpenName(open ? null : name)}
                aria-expanded={open}
                className="flex items-center gap-2 w-[130px] shrink-0 text-left cursor-pointer min-w-0"
              >
                <span
                  className="w-8 h-8 rounded-lg overflow-hidden shrink-0 flex items-center justify-center text-xs font-bold text-[#0E0E10]"
                  style={{ backgroundColor: color }}
                >
                  {profile?.reference_image ? (
                    <img src={api.thumbnailUrl(profile.reference_image)} alt="" className="w-full h-full object-cover" />
                  ) : (
                    name.slice(0, 1).toUpperCase()
                  )}
                </span>
                <span className="min-w-0">
                  <span className="block truncate text-xs font-medium text-zinc-100">{name}</span>
                  <span className="block text-[10px] text-zinc-500">
                    {detected ? `${detected.line_count} ${detected.line_count === 1 ? "line" : "lines"}` : "Not in this chapter"}
                  </span>
                </span>
              </button>
              <select
                value={manual}
                aria-label={`Voice for ${name}`}
                onChange={(e) => setVoice(name, e.target.value)}
                className={`${fieldClass} flex-1 min-w-0`}
              >
                <option value="">
                  {autoCast && autoVoice && !manual ? `Auto: ${autoVoice.display_name.split("—")[0].trim()}` : autoCast ? "Automatic" : "Narrator's voice"}
                </option>
                <option value={settings.voice}>Same as narrator</option>
                {options.filter((v) => v.short_name !== settings.voice).map((v) => (
                  <option key={v.short_name} value={v.short_name}>
                    {v.display_name.split("(")[0].trim()}
                    {v.source === "local" ? " [Local]" : ""}
                  </option>
                ))}
              </select>
              <button
                type="button"
                disabled={props.previewLoading}
                onClick={() => props.onPreview(voice || settings.voice, detected?.sample_line || `Hello, my name is ${name}.`)}
                title={`Hear ${name}`}
                aria-label={`Hear ${name}`}
                className="w-7 h-7 rounded-lg bg-zinc-800 hover:bg-zinc-700 text-amber-400 flex items-center justify-center shrink-0 cursor-pointer disabled:opacity-50"
              >
                <Play className="w-3 h-3 fill-current ml-0.5" />
              </button>
            </div>

            {open && (
              <div className="px-2 pb-2 pt-1.5 border-t border-zinc-800/80 space-y-1.5">
                <textarea
                  rows={2}
                  value={profile?.look ?? ""}
                  maxLength={600}
                  onChange={(e) => props.onChangeProfile(name, { look: e.target.value })}
                  placeholder="How they look: hair, eyes, age, outfit. Used in every picture they appear in."
                  aria-label={`${name}'s appearance`}
                  className="w-full p-1.5 rounded-lg bg-[#0E0E10] border border-zinc-700/80 text-[11px] text-zinc-200 placeholder:text-zinc-500 leading-snug focus:outline-none focus:border-amber-500 resize-none"
                />
                <div className="flex flex-wrap items-center gap-1.5">
                  <select
                    value={gender}
                    aria-label="Gender"
                    onChange={(e) => props.onChangeProfile(name, { gender: e.target.value as CharacterProfile["gender"] })}
                    className={fieldClass}
                  >
                    <option value="unknown">Gender?</option>
                    <option value="female">Female</option>
                    <option value="male">Male</option>
                  </select>
                  <label className={`${smallButtonClass} relative`} title="Caption color">
                    <span className="w-3 h-3 rounded-full" style={{ backgroundColor: color }} />
                    Color
                    <input
                      type="color"
                      value={color}
                      onChange={(e) => props.onChangeProfile(name, { color: e.target.value })}
                      className="absolute inset-0 opacity-0 cursor-pointer"
                    />
                  </label>
                  <button
                    type="button"
                    disabled={!props.aiEnabled || !profile?.look.trim() || props.portraitBusy !== null}
                    title={profile?.look.trim() ? "Create a reference portrait" : "Describe their look first"}
                    onClick={() => props.onMakePortrait(name)}
                    className={smallButtonClass}
                  >
                    {props.portraitBusy === name ? <Loader2 className="w-3 h-3 animate-spin" /> : <Sparkles className="w-3 h-3" />}
                    Portrait
                  </button>
                  <button type="button" onClick={() => props.onPickPortrait(name)} className={smallButtonClass}>
                    <ImagePlus className="w-3 h-3" /> Use picture
                  </button>
                  {profile?.reference_image && (
                    <button
                      type="button"
                      aria-label="Remove picture"
                      title="Remove picture"
                      onClick={() => props.onChangeProfile(name, { reference_image: null })}
                      className={smallButtonClass}
                    >
                      <X className="w-3 h-3" />
                    </button>
                  )}
                  {profile && !detected && (
                    <button type="button" onClick={() => props.onRemoveProfile(name)} className={`${smallButtonClass} ml-auto`}>
                      <Trash2 className="w-3 h-3" /> Remove
                    </button>
                  )}
                </div>
                {profile?.reference_image && (
                  <p className="text-[10.5px] text-zinc-500">
                    The picture itself guides Gemini Image and GPT Image. Other image services use the written look.
                  </p>
                )}
              </div>
            )}
          </div>
        );
      })}

      <div className="pt-2 border-t border-zinc-800/80 space-y-1.5 shrink-0">
        <div className="text-xs text-zinc-200 font-medium">Pronunciation</div>
        <form
          className="flex gap-1.5"
          onSubmit={(e) => {
            e.preventDefault();
            addPronunciation();
          }}
        >
          <input value={word} onChange={(e) => setWord(e.target.value)} placeholder="Written (Xuanyuan)" aria-label="Written word" className={`${fieldClass} flex-1 min-w-0`} />
          <input value={say} onChange={(e) => setSay(e.target.value)} placeholder="Say it like (Shwen-ywen)" aria-label="Spoken as" className={`${fieldClass} flex-1 min-w-0`} />
          <button type="submit" className={smallButtonClass}>Add</button>
        </form>
        <div className="flex flex-wrap gap-1">
          {Object.entries(pronunciations).map(([k, v]) => (
            <span key={k} className="h-6 pl-2 pr-1 rounded-md bg-zinc-800 text-[11px] text-zinc-300 inline-flex items-center gap-1">
              {k} → {v}
              <button
                type="button"
                aria-label={`Remove ${k}`}
                onClick={() => {
                  const next = { ...pronunciations };
                  delete next[k];
                  props.onChangeSettings({ ...settings, pronunciations: next });
                }}
                className="p-0.5 text-zinc-500 hover:text-rose-300 cursor-pointer"
              >
                <X className="w-3 h-3" />
              </button>
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}
