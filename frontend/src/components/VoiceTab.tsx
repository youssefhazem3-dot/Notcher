import {
  Globe,
  HardDrive,
  Loader2,
  Play,
  RefreshCw,
  Search,
  Sparkles,
  Square,
  Users,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import type { DetectedLanguage } from "../language";
import type { DetectedCharacter, VoiceInfo, VoiceSettings, VoiceSource } from "../types";

interface VoiceTabProps {
  voices: VoiceInfo[];
  loadingVoices: boolean;
  detectedLang: DetectedLanguage;
  detectedCharacters: DetectedCharacter[];
  hasText: boolean;
  settings: VoiceSettings;
  previewState: "idle" | "loading" | "playing";
  onChange: (next: VoiceSettings) => void;
  onTogglePreview: (overrideVoice?: string, sampleText?: string) => void;
  onRefreshVoices: () => void;
}

export function VoiceTab({
  voices,
  loadingVoices,
  detectedLang,
  detectedCharacters,
  hasText,
  settings,
  previewState,
  onChange,
  onTogglePreview,
  onRefreshVoices,
}: VoiceTabProps) {
  const [query, setQuery] = useState("");
  const [sourceFilter, setSourceFilter] = useState<VoiceSource>(() =>
    settings.voice.startsWith("local:") ? "local" : "online"
  );
  const autoSwitchedOfflineRef = useRef(false);

  const onlineCount = useMemo(
    () => voices.filter((v) => v.source === "online").length,
    [voices]
  );
  const localCount = useMemo(
    () => voices.filter((v) => v.source === "local").length,
    [voices]
  );

  // Auto-switch to Local ONCE on startup when launched completely offline (0 online voices loaded),
  // without preventing the user from clicking Online later to check if internet came back!
  useEffect(() => {
    if (
      !autoSwitchedOfflineRef.current &&
      !loadingVoices &&
      onlineCount === 0 &&
      localCount > 0 &&
      sourceFilter === "online"
    ) {
      autoSwitchedOfflineRef.current = true;
      setSourceFilter("local");
    }
  }, [loadingVoices, onlineCount, localCount, sourceFilter]);

  const sourceVoices = useMemo(
    () => voices.filter((v) => v.source === sourceFilter),
    [voices, sourceFilter]
  );

  const grouped = useMemo(() => {
    const q = query.trim().toLowerCase();
    const filtered = q
      ? sourceVoices.filter(
          (v) =>
            v.display_name.toLowerCase().includes(q) ||
            v.language_name.toLowerCase().includes(q) ||
            v.short_name.toLowerCase().includes(q) ||
            v.locale.toLowerCase().includes(q)
        )
      : sourceVoices;

    const map = new Map<string, { code: string; name: string; items: VoiceInfo[] }>();
    for (const v of filtered) {
      let bucket = map.get(v.language_code);
      if (!bucket) {
        bucket = { code: v.language_code, name: v.language_name, items: [] };
        map.set(v.language_code, bucket);
      }
      bucket.items.push(v);
    }

    const list = Array.from(map.values());
    list.sort((a, b) => {
      if (hasText && a.code === detectedLang.code && b.code !== detectedLang.code) return -1;
      if (hasText && b.code === detectedLang.code && a.code !== detectedLang.code) return 1;
      return 0;
    });
    return list;
  }, [sourceVoices, query, detectedLang.code, hasText]);

  const currentVoice = useMemo(
    () => voices.find((v) => v.short_name === settings.voice),
    [voices, settings.voice]
  );

  // Cast dropdown voice pool: prioritize matching language + active source
  const castVoiceOptions = useMemo(() => {
    const langCode = currentVoice?.language_code || detectedLang.code || "en";
    const primary = sourceVoices.filter((v) => v.language_code === langCode);
    const secondary = voices.filter(
      (v) => v.language_code === langCode && v.source !== sourceFilter
    );
    return primary.length > 0 ? [...primary, ...secondary] : sourceVoices.length > 0 ? sourceVoices : voices;
  }, [voices, sourceVoices, currentVoice?.language_code, detectedLang.code, sourceFilter]);

  // Prefer suggesting a matching language voice within the active Online/Local mode
  const matchingFirstVoice = useMemo(
    () =>
      sourceVoices.find((v) => v.language_code === detectedLang.code) ||
      voices.find((v) => v.language_code === detectedLang.code),
    [sourceVoices, voices, detectedLang.code]
  );

  const showLangSwitchHint =
    hasText &&
    matchingFirstVoice &&
    currentVoice &&
    currentVoice.language_code !== detectedLang.code;

  const update = (patch: Partial<VoiceSettings>) =>
    onChange({ ...settings, ...patch });

  const skipSpeakerTags = settings.skip_speaker_tags ?? true;
  const normalizeNovelText = settings.normalize_novel_text ?? true;
  const expressiveProsody = settings.expressive_prosody ?? true;
  const autoCastVoices = settings.auto_cast_voices ?? true;
  const charMap = settings.character_voices ?? {};

  const setCharacterVoice = (name: string, voiceId: string) => {
    const nextMap = { ...charMap };
    if (!voiceId) {
      delete nextMap[name];
    } else {
      nextMap[name] = voiceId;
    }
    update({ character_voices: nextMap });
  };

  return (
    <div className="flex flex-col gap-2 max-h-[296px] overflow-y-auto pr-1">
      {/* Online vs Local (Offline) Mode Switcher */}
      <div className="grid grid-cols-2 gap-2 shrink-0">
        <button
          type="button"
          onClick={() => {
            setSourceFilter("online");
            if (onlineCount === 0 && !loadingVoices) {
              onRefreshVoices();
            }
          }}
          className={`h-8.5 px-3 rounded-xl border text-xs font-medium inline-flex items-center justify-center gap-1.5 transition-all cursor-pointer ${
            sourceFilter === "online"
              ? "border-amber-500/80 bg-amber-500/12 text-amber-300 shadow-[0_0_12px_rgba(245,158,11,0.14)]"
              : "border-zinc-800 bg-[#121215] text-zinc-400 hover:text-zinc-200 hover:border-zinc-700"
          }`}
        >
          <Globe className="w-3.5 h-3.5" />
          <span>Online</span>
          {!loadingVoices && (
            <span className="text-[10.5px] opacity-75 tabular-nums">({onlineCount})</span>
          )}
        </button>

        <button
          type="button"
          onClick={() => setSourceFilter("local")}
          className={`h-8.5 px-3 rounded-xl border text-xs font-medium inline-flex items-center justify-center gap-1.5 transition-all cursor-pointer ${
            sourceFilter === "local"
              ? "border-amber-500/80 bg-amber-500/12 text-amber-300 shadow-[0_0_12px_rgba(245,158,11,0.14)]"
              : "border-zinc-800 bg-[#121215] text-zinc-400 hover:text-zinc-200 hover:border-zinc-700"
          }`}
        >
          <HardDrive className="w-3.5 h-3.5" />
          <span>Local (Offline)</span>
          {!loadingVoices && (
            <span className="text-[10.5px] opacity-75 tabular-nums">({localCount})</span>
          )}
        </button>
      </div>

      {/* Quick 1-click switch suggestion if pasted text is in another language */}
      {showLangSwitchHint && matchingFirstVoice && (
        <div className="px-2.5 py-1.5 rounded-lg bg-amber-500/10 border border-amber-500/25 flex items-center justify-between gap-2 text-[11.5px] shrink-0">
          <span className="text-amber-200 truncate">
            {detectedLang.label} text detected
          </span>
          <button
            type="button"
            onClick={() => {
              setSourceFilter(matchingFirstVoice.source);
              update({ voice: matchingFirstVoice.short_name });
            }}
            className="px-2 py-0.5 rounded-md bg-amber-500 hover:bg-amber-400 text-[#0E0E10] font-semibold text-[11px] shrink-0 transition-colors cursor-pointer"
          >
            Use {matchingFirstVoice.display_name.split("—")[0].trim()}
          </button>
        </div>
      )}

      {/* Search + Preview row */}
      <div className="flex items-center gap-2 shrink-0">
        <div className="relative flex-1">
          <Search className="w-3.5 h-3.5 text-zinc-500 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={
              sourceFilter === "local"
                ? "Filter offline narrator voices..."
                : "Filter online narrator voices..."
            }
            className="w-full h-8.5 pl-8.5 pr-3 rounded-lg bg-[#121215] border border-zinc-800 text-xs text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:border-amber-500/60"
          />
        </div>
        <button
          type="button"
          onClick={() => onTogglePreview()}
          disabled={previewState === "loading"}
          className="h-8.5 px-3 rounded-lg bg-[#121215] border border-zinc-800 hover:border-amber-500/50 text-xs font-medium text-zinc-200 hover:text-amber-300 inline-flex items-center gap-1.5 transition-colors cursor-pointer disabled:opacity-60"
        >
          {previewState === "loading" ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin text-amber-400" />
          ) : previewState === "playing" ? (
            <Square className="w-3 h-3 fill-amber-400 text-amber-400" />
          ) : (
            <Play className="w-3.5 h-3.5 fill-current" />
          )}
          <span>{previewState === "playing" ? "Stop" : "Preview"}</span>
        </button>
      </div>

      {/* Clean Curated Language-Grouped Voice List */}
      <div className="h-[104px] shrink-0 overflow-y-auto rounded-xl border border-zinc-800/90 bg-[#121215] p-1.5 space-y-1.5">
        {loadingVoices ? (
          <div className="h-full flex items-center justify-center text-xs text-zinc-500 gap-2">
            <Loader2 className="w-4 h-4 animate-spin text-amber-400" />
            Loading voices...
          </div>
        ) : grouped.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center text-center px-3 gap-2 text-xs text-zinc-500">
            <span>
              {sourceFilter === "online" && onlineCount === 0
                ? "Could not reach Online Edge TTS voices (offline)."
                : sourceFilter === "local" && localCount === 0
                ? "Local voice models not installed yet. Run scripts/download_local_voices.ps1."
                : "No matching voices found."}
            </span>
            {sourceFilter === "online" && onlineCount === 0 && (
              <button
                type="button"
                onClick={onRefreshVoices}
                className="px-2.5 py-1 rounded-lg bg-zinc-800 hover:bg-zinc-700 border border-zinc-700 text-zinc-200 text-[11px] font-medium inline-flex items-center gap-1.5 transition-colors cursor-pointer"
              >
                <RefreshCw className="w-3 h-3 text-amber-400" />
                Check Connection &amp; Reload
              </button>
            )}
          </div>
        ) : (
          grouped.map((group) => {
            const isDetected = hasText && group.code === detectedLang.code;
            return (
              <div key={group.code}>
                <div
                  className={`px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider flex items-center gap-1 ${
                    isDetected ? "text-amber-400" : "text-zinc-500"
                  }`}
                >
                  {isDetected && <Sparkles className="w-2.5 h-2.5" />}
                  <span>
                    {group.name}
                    {isDetected ? " (Detected)" : ""}
                  </span>
                </div>
                {group.items.map((v) => {
                  const selected = settings.voice === v.short_name;
                  return (
                    <button
                      key={v.short_name}
                      type="button"
                      onClick={() => update({ voice: v.short_name })}
                      className={`w-full text-left px-2.5 py-1.5 rounded-lg text-xs flex items-center justify-between transition-colors cursor-pointer ${
                        selected
                          ? "bg-amber-500/15 text-amber-300 font-medium"
                          : "text-zinc-300 hover:bg-zinc-800/70"
                      }`}
                    >
                      <span className="truncate">{v.display_name}</span>
                      {selected && (
                        <span className="w-1.5 h-1.5 rounded-full bg-amber-400 shrink-0 ml-2" />
                      )}
                    </button>
                  );
                })}
              </div>
            );
          })
        )}
      </div>

      {/* Speed & Pitch sliders */}
      <div className="grid grid-cols-2 gap-4 pt-0.5 shrink-0">
        <div className="flex flex-col gap-1.5">
          <div className="flex items-center justify-between text-xs">
            <span className="text-zinc-300">Speed</span>
            <span className="text-amber-400 font-medium tabular-nums">
              {settings.speed.toFixed(2)}x
            </span>
          </div>
          <input
            type="range"
            min={0.75}
            max={1.5}
            step={0.05}
            value={settings.speed}
            onChange={(e) => update({ speed: Number(e.target.value) })}
            className="notcher-slider w-full"
          />
        </div>

        <div className="flex flex-col gap-1.5">
          <div className="flex items-center justify-between text-xs">
            <span className="text-zinc-300">Pitch</span>
            <span className="text-zinc-300 font-medium tabular-nums">
              {settings.pitch > 0 ? `+${settings.pitch}` : settings.pitch}Hz
            </span>
          </div>
          <input
            type="range"
            min={-15}
            max={15}
            step={1}
            value={settings.pitch}
            onChange={(e) => update({ pitch: Number(e.target.value) })}
            className="notcher-slider w-full"
          />
        </div>
      </div>

      {/* Novel Narration Intelligence Toggles */}
      <div className="pt-1 border-t border-zinc-800/80 space-y-2 shrink-0">
        <div className="grid grid-cols-3 gap-1.5">
          <button
            type="button"
            title="Skip speaking 'Name:' prefixes out loud while keeping them verbatim in subtitles"
            onClick={() => update({ skip_speaker_tags: !skipSpeakerTags })}
            className={`h-7 px-2 rounded-lg border text-[10.5px] font-medium transition-colors cursor-pointer truncate ${
              skipSpeakerTags
                ? "border-amber-500/70 bg-amber-500/12 text-amber-300"
                : "border-zinc-800 bg-[#121215] text-zinc-400 hover:text-zinc-200"
            }`}
          >
            Skip &ldquo;Name:&rdquo;
          </button>
          <button
            type="button"
            title="Keep character dialect intact while smoothing pronunciation and audibly stretching '~' words like apo~logies"
            onClick={() => update({ normalize_novel_text: !normalizeNovelText })}
            className={`h-7 px-2 rounded-lg border text-[10.5px] font-medium transition-colors cursor-pointer truncate ${
              normalizeNovelText
                ? "border-amber-500/70 bg-amber-500/12 text-amber-300"
                : "border-zinc-800 bg-[#121215] text-zinc-400 hover:text-zinc-200"
            }`}
          >
            Natural Read
          </button>
          <button
            type="button"
            title="Subtle speed and pitch shifts for teasing, panic, whispers, anger, and questions"
            onClick={() => update({ expressive_prosody: !expressiveProsody })}
            className={`h-7 px-2 rounded-lg border text-[10.5px] font-medium transition-colors cursor-pointer truncate ${
              expressiveProsody
                ? "border-amber-500/70 bg-amber-500/12 text-amber-300"
                : "border-zinc-800 bg-[#121215] text-zinc-400 hover:text-zinc-200"
            }`}
          >
            Emotion Tone
          </button>
        </div>

        {/* Auto-Detected Character Cast Panel */}
        {detectedCharacters.length > 0 && (
          <div className="rounded-xl border border-zinc-800/90 bg-[#121215] p-2 space-y-1.5">
            <div className="flex items-center justify-between text-[11px]">
              <span className="text-zinc-200 font-medium inline-flex items-center gap-1.5">
                <Users className="w-3.5 h-3.5 text-amber-400" />
                Character Cast ({detectedCharacters.length})
              </span>
              <button
                type="button"
                onClick={() => update({ auto_cast_voices: !autoCastVoices })}
                className={`px-2 py-0.5 rounded-md border text-[10px] font-medium transition-colors cursor-pointer ${
                  autoCastVoices
                    ? "border-amber-500/70 bg-amber-500/15 text-amber-300"
                    : "border-zinc-700 bg-[#18181B] text-zinc-400"
                }`}
              >
                Auto-Cast: {autoCastVoices ? "On" : "Off"}
              </button>
            </div>

            <div className="space-y-1 max-h-[96px] overflow-y-auto pr-0.5">
              {detectedCharacters.map((ch) => {
                const manualVoice = charMap[ch.name];
                const effectiveVoice =
                  manualVoice || (autoCastVoices ? ch.suggested_voice : settings.voice);

                return (
                  <div
                    key={ch.name}
                    className="flex items-center gap-1.5 text-[11px] bg-[#18181B] border border-zinc-800/80 rounded-lg px-2 py-1"
                  >
                    <span
                      className={`w-4 h-4 rounded text-[9px] font-bold flex items-center justify-center shrink-0 ${
                        ch.gender === "female"
                          ? "bg-amber-500/20 text-amber-300"
                          : ch.gender === "male"
                          ? "bg-sky-500/20 text-sky-300"
                          : "bg-zinc-700/60 text-zinc-400"
                      }`}
                      title={`Detected: ${ch.gender}`}
                    >
                      {ch.gender === "female" ? "F" : ch.gender === "male" ? "M" : "?"}
                    </span>

                    <span className="text-zinc-100 font-medium truncate max-w-[74px]" title={ch.name}>
                      {ch.name}
                    </span>

                    <select
                      value={effectiveVoice}
                      onChange={(e) => setCharacterVoice(ch.name, e.target.value)}
                      className="flex-1 min-w-0 h-6 px-1.5 rounded bg-[#0E0E10] border border-zinc-700/80 text-[10.5px] text-zinc-200 focus:outline-none focus:border-amber-500 cursor-pointer"
                    >
                      <option value={settings.voice}>Narrator (Default)</option>
                      {castVoiceOptions.map((v) => (
                        <option key={v.short_name} value={v.short_name}>
                          {v.display_name.split("(")[0].trim()}
                          {v.source === "local" ? " [Local]" : ""}
                        </option>
                      ))}
                    </select>

                    <button
                      type="button"
                      onClick={() => onTogglePreview(effectiveVoice, `${ch.name}: ${ch.sample_line}`)}
                      disabled={previewState === "loading"}
                      title={`Preview ${ch.name}'s voice`}
                      className="w-6 h-6 rounded bg-zinc-800 hover:bg-zinc-700 text-amber-400 flex items-center justify-center shrink-0 cursor-pointer disabled:opacity-50"
                    >
                      <Play className="w-2.5 h-2.5 fill-current ml-0.5" />
                    </button>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
