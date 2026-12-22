from __future__ import annotations

import json
import re
import uuid
from typing import Any

from backend.models import (
    AISettings,
    AspectPreset,
    CharacterProfile,
    PlanScenesResponse,
    SceneBeatKind,
    ScenePlanItem,
    ScriptLine,
    VisualStylePreset,
)
from backend.services.ai_providers import _QuotaExceededError, call_text_brain
from backend.services.novel_parser import parse_speaker_prefix
from backend.services.script import NARRATOR, resolve_script
from backend.services.tts import _has_speakable_text, _prepare_tts_input, split_into_paragraphs

STYLE_PROMPT_MAP: dict[VisualStylePreset, str] = {
    "anime_ln": (
        "authentic Japanese anime light novel color illustration, Studio White Fox / modern seasonal anime key visual aesthetic, "
        "crisp cel-shaded anime faces, expressive anime eyes, cinematic lighting, rich detailed background, no text, no subtitles, no watermarks"
    ),
    "dark_fantasy": (
        "painterly dark fantasy digital concept art, dramatic volumetric lighting, intricate architecture, "
        "atmospheric mist, moody color palette, no text, no watermarks"
    ),
    "cinematic": (
        "cinematic 35mm film still, shallow depth of field, moody natural lighting, "
        "detailed environment, realistic textures, no text, no watermarks"
    ),
    "manga_ink": (
        "detailed Japanese manga illustration, dramatic ink linework, fine screentone shading, "
        "high contrast monochrome, expressive framing, no speech bubbles, no text"
    ),
    "watercolor": (
        "evocative storybook watercolor and gouache illustration, soft luminous highlights, "
        "textured brushwork, rich atmospheric color, no text, no watermarks"
    ),
    "custom": "high quality illustration, atmospheric lighting, no text, no watermarks",
}

_ACTION_RE = re.compile(
    r"\b(sword|blade|slash|slashed|strike|struck|clash|clashed|dodge|dodged|lunge|lunged|punch|kick|"
    r"explosion|exploded|fireball|magic|spell|shield|blood|wound|shattered|impact|battle|fight|attack|"
    r"leaped|sprint|charged|parried|swing|swung|roared|crash|crashed|blast|flames|lightning)\b",
    re.IGNORECASE,
)

_SETTING_SHIFT_RE = re.compile(
    r"\b(outside|inside|entered|stepped into|arrived at|meanwhile|later that|the next morning|"
    r"hallway|corridor|courtyard|forest|castle|tavern|chamber|bedroom|balcony|rooftop|street|plaza|gate|dungeon)\b",
    re.IGNORECASE,
)

_DRAMATIC_RE = re.compile(
    r"\b(suddenly|silence fell|froze|gasped|shocked|trembled|tears|realized|revealed|shadow|darkness|truth)\b",
    re.IGNORECASE,
)


def _look_is_described(look: str, prompt: str) -> bool:
    ignored = {"with", "wearing", "hair", "eyes", "girl", "young", "teenage", "long", "short"}
    traits = [w for w in re.findall(r"\w{4,}", look.lower()) if w not in ignored][:8]
    return bool(traits) and sum(w in prompt.lower() for w in traits) >= max(2, len(traits) // 2)


def with_character_looks(prompt: str, characters: list[CharacterProfile]) -> str:
    """Lead with each visible character's saved look, so providers that trim long prompts keep it."""
    looks = [
        f"{c.name}: {c.look.strip()}" for c in characters[:3] if c.look.strip() and not _look_is_described(c.look, prompt)
    ]
    return f"{'. '.join(looks)}. {prompt}" if looks else prompt


def build_style_suffix(preset: VisualStylePreset, custom_style: str) -> str:
    custom = (custom_style or "").strip()
    if preset == "custom" and custom:
        return f"{custom}, no text, no watermarks"
    base = STYLE_PROMPT_MAP.get(preset, STYLE_PROMPT_MAP["anime_ln"])
    if custom:
        return f"{custom}, {base}"
    return base


def _classify_paragraph(para: str) -> tuple[SceneBeatKind, str | None, bool]:
    """Return (beat_kind, speaker_or_None, has_setting_shift)."""
    speaker, _, body = parse_speaker_prefix(para)
    action_hits = len(_ACTION_RE.findall(para))
    has_shift = bool(_SETTING_SHIFT_RE.search(para))

    if action_hits >= 2 or (action_hits >= 1 and not speaker and len(para) < 260):
        return "action", speaker, has_shift
    if speaker or para.lstrip().startswith(('"', "“", "[", "「")):
        return "dialogue", speaker, has_shift
    if _DRAMATIC_RE.search(para):
        return "dramatic", None, has_shift
    return "establishing", None, has_shift


def _extract_character_sheet_offline(paragraphs: list[str]) -> str:
    speakers: list[str] = []
    seen: set[str] = set()
    for p in paragraphs:
        sp, _, _ = parse_speaker_prefix(p)
        if sp and sp.lower() not in seen:
            seen.add(sp.lower())
            speakers.append(sp)
        if len(speakers) >= 6:
            break
    if not speakers:
        return "Consistent main characters, wardrobe, and environment lighting across all scenes."
    return f"Recurring characters: {', '.join(speakers)}. Keep outfits, faces, and lighting consistent across scenes."


def _summarize_group_prompt(
    group_paras: list[str],
    beat_type: SceneBeatKind,
    speakers: list[str],
    style_suffix: str,
    character_sheet: str,
) -> tuple[str, str]:
    """Build a crisp visual summary + rich image generation prompt from a grouped scene block."""
    joined = " ".join(group_paras)
    # Strip speaker tags and dialogue quotes for cleaner visual cue extraction
    clean = re.sub(r"\b[A-Z][A-Za-z\s]{0,20}:\s*", "", joined)
    clean = re.sub(r"[\[\]\"“”「」~]", " ", clean)
    clean = re.sub(r"\s+", " ", clean).strip()

    # Pull first ~220 chars of narrative visual context
    snippet = clean[:220].rsplit(" ", 1)[0] if len(clean) > 220 else clean
    cast_note = f"featuring {', '.join(speakers[:3])}" if speakers else "focusing on the scene"

    if beat_type == "dialogue":
        summary = f"Conversation ({', '.join(speakers[:3]) or 'Characters'})"
        framing = f"Medium shot of characters conversing in the same setting, {cast_note}, expressive faces and body language"
    elif beat_type == "action":
        summary = "Action / Combat Beat"
        framing = f"Dynamic wide action composition, intense motion and energy, {cast_note}"
    elif beat_type == "dramatic":
        summary = "Dramatic Moment"
        framing = f"Atmospheric close-to-medium cinematic shot, high emotional tension, {cast_note}"
    else:
        summary = "Establishing Scene"
        framing = f"Atmospheric establishing wide shot, {cast_note}"

    prompt = f"{framing}. Scene context: {snippet}. {character_sheet} Style: {style_suffix}."
    return summary, prompt


def plan_scenes_offline(
    text: str,
    title: str,
    estimated_duration_sec: float,
    ai: AISettings,
    script: list[ScriptLine] | None = None,
) -> PlanScenesResponse:
    """
    Fast, 100% offline smart Scene Director enforcing anti-spam pacing:
      - Holds 1 single image across consecutive dialogue lines in the same setting.
      - Caps action/fight runs cleanly to 2-4 key visual beats instead of every move.
      - Splits naturally on explicit scene dividers (△▼△ / *** / ---) or major setting shifts.
    """
    raw_paras = split_into_paragraphs(text)
    # Track explicit scene dividers before filtering
    blocks: list[tuple[str, bool]] = []  # (paragraph_text, forced_scene_break_before)
    pending_break = False
    for p in raw_paras:
        if not _has_speakable_text(_prepare_tts_input(p)):
            pending_break = True
            continue
        blocks.append((p, pending_break))
        pending_break = False

    if not blocks:
        raise ValueError("Paste chapter text before planning scenes.")

    style_suffix = build_style_suffix(ai.style_preset, ai.custom_style)
    character_sheet = _extract_character_sheet_offline([b[0] for b in blocks])
    speaker_of: dict[int, str] = {}
    for line in resolve_script(text, script):
        if line.speaker and line.speaker != NARRATOR:
            speaker_of.setdefault(line.paragraph, line.speaker)

    def _new_group(beat: SceneBeatKind, p_idx: int, para: str, speaker: str | None, word_count: int) -> dict[str, Any]:
        return {
            "beat": beat,
            "start_p": p_idx,
            "end_p": p_idx,
            "paras": [para],
            "speakers": [speaker] if speaker else [],
            "words": word_count,
            "action_paras": 1 if beat == "action" else 0,
        }

    def _append_to_group(
        cur: dict[str, Any],
        p_idx: int,
        para: str,
        speaker: str | None,
        word_count: int,
        is_action: bool = False,
        new_beat: SceneBeatKind | None = None,
    ) -> None:
        if new_beat is not None:
            cur["beat"] = new_beat
        cur["end_p"] = p_idx
        cur["paras"].append(para)
        cur["words"] += word_count
        if is_action:
            cur["action_paras"] += 1
        if speaker and speaker not in cur["speakers"]:
            cur["speakers"].append(speaker)

    # Group paragraphs into paced visual scenes
    groups: list[dict[str, Any]] = []
    for p_idx, (para, forced_break) in enumerate(blocks):
        beat, speaker, has_shift = _classify_paragraph(para)
        speaker = speaker or speaker_of.get(p_idx)
        word_count = max(1, len(para.split()))

        if not groups or forced_break:
            groups.append(_new_group(beat, p_idx, para, speaker, word_count))
            continue

        cur = groups[-1]
        cur_beat: SceneBeatKind = cur["beat"]

        # Anti-spam grouping rules:
        # 1) Ongoing conversation in same setting stays on ONE image until a major shift or ~160 words!
        if cur_beat == "dialogue" and beat == "dialogue" and not has_shift and cur["words"] < 160:
            _append_to_group(cur, p_idx, para, speaker, word_count)
        # 2) Short narration connecting two lines of the same conversation stays in the same dialogue scene
        elif cur_beat == "dialogue" and beat in ("establishing", "dramatic") and not has_shift and word_count < 45 and cur["words"] < 160:
            _append_to_group(cur, p_idx, para, None, word_count)
        # 3) Fight/action beats group 2-3 action paragraphs per key-beat image (2-4 images per fight, not 15!)
        elif cur_beat == "action" and beat == "action" and cur["action_paras"] < 3 and cur["words"] < 110:
            _append_to_group(cur, p_idx, para, speaker, word_count, is_action=True)
        # 4) Calm establishing/narrative paragraphs merge together until setting shifts or ~140 words
        elif cur_beat in ("establishing", "dramatic") and beat == cur_beat and not has_shift and cur["words"] < 140:
            _append_to_group(cur, p_idx, para, None, word_count)
        # 5) Transition from brief opening narration (<30 words) straight into first dialogue
        elif cur_beat == "establishing" and beat == "dialogue" and cur["words"] < 30 and not has_shift:
            _append_to_group(cur, p_idx, para, speaker, word_count, new_beat="dialogue")
        else:
            groups.append(_new_group(beat, p_idx, para, speaker, word_count))

    # Cap excessive scene count on very long chapters to stay sensible (max ~12 scenes by merging smallest neighbors)
    while len(groups) > 12:
        # Find shortest adjacent pair with matching beat (or shortest overall)
        best_i = 0
        best_score = 10**9
        for i in range(len(groups) - 1):
            pair_words = groups[i]["words"] + groups[i + 1]["words"]
            same_bonus = 0.7 if groups[i]["beat"] == groups[i + 1]["beat"] else 1.0
            score = pair_words * same_bonus
            if score < best_score:
                best_score = score
                best_i = i
        a, b = groups[best_i], groups[best_i + 1]
        a["end_p"] = b["end_p"]
        a["paras"].extend(b["paras"])
        a["words"] += b["words"]
        for sp in b["speakers"]:
            if sp not in a["speakers"]:
                a["speakers"].append(sp)
        groups.pop(best_i + 1)

    total_words = sum(g["words"] for g in groups) or 1
    total_dur = max(4.0, float(estimated_duration_sec))

    scenes: list[ScenePlanItem] = []
    for idx, g in enumerate(groups):
        dur = max(2.5, round(total_dur * (g["words"] / total_words), 1))
        summary, prompt = _summarize_group_prompt(
            group_paras=g["paras"],
            beat_type=g["beat"],
            speakers=g["speakers"],
            style_suffix=style_suffix,
            character_sheet=character_sheet,
        )
        scenes.append(
            ScenePlanItem(
                id=f"sc-{uuid.uuid4().hex[:8]}",
                index=idx + 1,
                beat_type=g["beat"],
                summary=summary,
                prompt=prompt,
                paragraph_start=g["start_p"],
                paragraph_end=g["end_p"],
                duration=dur,
                characters=g["speakers"][:3],
            )
        )

    return PlanScenesResponse(
        character_sheet=character_sheet,
        scenes=scenes,
        used_brain="Built-in Offline Director",
    )


def _extract_json_block(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start : end + 1]
    return json.loads(text)


async def plan_scenes_for_chapter(
    text: str,
    title: str,
    estimated_duration_sec: float,
    aspect_ratio: AspectPreset,
    ai: AISettings,
    characters: list[CharacterProfile] | None = None,
    script: list[ScriptLine] | None = None,
) -> PlanScenesResponse:
    """
    Use the configured Story Brain (connected LLM or Built-in Offline Director) to create
    a smart, paced visual storyboard ready for image generation and Phase 1 timeline export.
    """
    if ai.text_provider == "builtin":
        return plan_scenes_offline(text, title, estimated_duration_sec, ai, script)

    raw_paras = [p for p in split_into_paragraphs(text) if _has_speakable_text(_prepare_tts_input(p))]
    if not raw_paras:
        raise ValueError("Paste chapter text before planning scenes.")

    style_suffix = build_style_suffix(ai.style_preset, ai.custom_style)
    # Cover the entire chapter cleanly (even 500+ paragraph light novel chapters!)
    total_p = len(raw_paras)
    char_per_para = 380 if total_p <= 100 else (180 if total_p <= 300 else 110)
    max_paras_sent = min(total_p, 650)
    numbered = "\n".join(f"[{i}] {p[:char_per_para]}" for i, p in enumerate(raw_paras[:max_paras_sent]))
    target_max_scenes = min(30, max(10, total_p // 18))

    system_prompt = (
        "You are an expert anime & novel visual storyboard director. "
        "Image diffusion models (FLUX / SDXL) DO NOT recognize character names on their own — "
        "if you only write 'Subaru and Rem', the image model will invent random generic people!\n\n"
        "Return ONLY valid JSON matching this exact schema:\n"
        "{\n"
        '  "detected_series": "exact anime/light-novel/book series if recognizable from title or names, else empty string",\n'
        '  "series_art_direction": "canonical art style reference if known (e.g. Re:Zero anime key visual, White Fox studio anime style, Shinichirou Otsuka light novel illustration), else empty",\n'
        '  "character_visuals": {\n'
        '    "CharacterName": "EXACT canonical appearance: age/gender, exact hair color & exact hairstyle (e.g. short sky-blue bob covering right eye), exact eye color, iconic outfit & colors"\n'
        "  },\n"
        '  "character_sheet": "one-line summary of the main recurring characters and setting",\n'
        '  "scenes": [\n'
        "    {\n"
        '      "beat_type": "establishing" | "dialogue" | "action" | "dramatic",\n'
        '      "summary": "short 3-6 word label",\n'
        '      "characters_in_scene": ["Name1", "Name2"],\n'
        '      "paragraph_start": 0,\n'
        '      "paragraph_end": 3,\n'
        '      "visual_prompt": "vivid image prompt that EXPLICITLY describes every appearing character by their exact canonical hair color, hairstyle, eye color, and iconic outfit (never just bare names!), plus exact action, expression, setting, camera framing, and lighting. No text or speech bubbles."\n'
        "    }\n"
        "  ]\n"
        "}\n"
        "STRICT RULES:\n"
        "1. CHARACTER ACCURACY: If this chapter is from a known franchise (like Re:Zero, Mushoku Tensei, Solo Leveling, etc.), use the EXACT canonical physical appearance of every character (hair color, bangs/parting, eye color, age, signature clothes — e.g. Subaru's spiky black hair & black-white-orange tracksuit, Rem's short sky-blue bob covering her right eye, Ram's short pink bob covering her left eye & pale crimson eyes, Beatrice's twin cream-blonde drill pigtails & frilly red dress, etc.) AND keep every character consistent across all scenes.\n"
        "2. NEVER WRITE BARE NAMES WITHOUT APPEARANCE: Inside every visual_prompt, inline the concrete physical appearance (hair, eyes, outfit) of the characters shown in that shot.\n"
        "3. MAX 2-3 CHARACTERS PER FRAME: Focus each shot on 1 to 3 focal characters (close-up, two-shot, or wide environmental shot). Never crowd 4-6 random faces into one frame.\n"
        "4. SMART PACING: When characters talk in the same place, hold ONE image across the conversation until the location, mood, or major action changes. During a fight, pick only 2 to 4 key moments (clash, turning point, aftermath).\n"
        f"5. Cover every paragraph from 0 to {max_paras_sent - 1} in order with no gaps, keeping total scenes concise (typically 4 to {target_max_scenes} scenes).\n"
        "6. Never ask for text, captions, logos, speech bubbles, or watermarks in visual_prompt."
    )

    saved_looks = {c.name: c.look.strip() for c in characters or [] if c.look.strip()}
    known_looks = "\n".join(f"- {name}: {look}" for name, look in saved_looks.items())
    user_prompt = (
        f"Chapter Title: {title or 'Untitled'}\n"
        f"Target Aspect Ratio: {aspect_ratio}\n"
        f"Visual Style to weave into every visual_prompt: {style_suffix}\n\n"
        + (f"ESTABLISHED CHARACTER LOOKS (use these exactly, never change them):\n{known_looks}\n\n" if known_looks else "")
        + f"Paragraphs:\n{numbered}"
    )

    try:
        raw_reply = await call_text_brain(system_prompt, user_prompt, ai)
    except _QuotaExceededError:
        fallback = plan_scenes_offline(text, title, estimated_duration_sec, ai, script)
        return fallback.model_copy(
            update={"used_brain": f"Built-in Offline ({ai.text_provider} quota reached)"}
        )
    data = _extract_json_block(raw_reply)
    raw_scenes = data.get("scenes") or []
    if not isinstance(raw_scenes, list) or not raw_scenes:
        return plan_scenes_offline(text, title, estimated_duration_sec, ai, script)

    char_sheet = str(data.get("character_sheet") or "").strip()
    series_art = str(data.get("series_art_direction") or "").strip()
    raw_char_visuals = data.get("character_visuals") or {}
    char_visuals: dict[str, str] = (
        {str(k).strip(): str(v).strip() for k, v in raw_char_visuals.items() if str(k).strip() and str(v).strip()}
        if isinstance(raw_char_visuals, dict)
        else {}
    )
    new_looks = {k: v for k, v in char_visuals.items() if k.lower() not in {n.lower() for n in saved_looks}}
    char_visuals = {**new_looks, **saved_looks}
    if not char_sheet and char_visuals:
        char_sheet = "; ".join(f"{k}: {v}" for k, v in list(char_visuals.items())[:5])

    para_words = [max(1, len(p.split())) for p in raw_paras]
    total_words = sum(para_words) or 1
    total_dur = max(4.0, float(estimated_duration_sec))

    scenes: list[ScenePlanItem] = []
    for idx, item in enumerate(raw_scenes[:32]):
        if not isinstance(item, dict):
            continue
        p_start = max(0, min(len(raw_paras) - 1, int(item.get("paragraph_start", 0))))
        p_end = max(p_start, min(len(raw_paras) - 1, int(item.get("paragraph_end", p_start))))
        span_words = sum(para_words[p_start : p_end + 1]) or 1
        dur = max(2.5, round(total_dur * (span_words / total_words), 1))

        beat_raw = str(item.get("beat_type") or "establishing").lower()
        beat: SceneBeatKind = beat_raw if beat_raw in ("establishing", "dialogue", "action", "dramatic") else "establishing"

        vprompt = str(item.get("visual_prompt") or item.get("prompt") or "").strip()
        if not vprompt:
            continue

        # Safety check: if scene lists characters whose visual traits weren't inlined, inject them cleanly
        scene_chars = item.get("characters_in_scene") or []
        if isinstance(scene_chars, list) and char_visuals:
            missing_traits: list[str] = []
            low_p = vprompt.lower()
            for cname in scene_chars[:3]:
                desc = char_visuals.get(str(cname).strip())
                if desc:
                    # Check if key hair/outfit descriptors are already present
                    desc_words = [w for w in re.findall(r"[a-z]{4,}", desc.lower()) if w not in ("with", "wearing", "hair", "eyes", "girl", "young", "teenage")]
                    if desc_words and sum(1 for w in desc_words[:5] if w in low_p) < 2:
                        missing_traits.append(f"{cname} ({desc})")
            if missing_traits:
                vprompt = f"{vprompt}. Characters: {'; '.join(missing_traits)}"

        if series_art and series_art.split(",")[0].lower() not in vprompt.lower():
            vprompt = f"{series_art}. {vprompt}"

        if style_suffix.split(",")[0].lower() not in vprompt.lower():
            vprompt = f"{vprompt}. Style: {style_suffix}."

        scenes.append(
            ScenePlanItem(
                id=f"sc-{uuid.uuid4().hex[:8]}",
                index=len(scenes) + 1,
                beat_type=beat,
                summary=str(item.get("summary") or f"Scene {idx + 1}")[:60],
                prompt=vprompt,
                paragraph_start=p_start,
                paragraph_end=p_end,
                duration=dur,
                characters=[str(c).strip() for c in scene_chars[:3] if str(c).strip()] if isinstance(scene_chars, list) else [],
            )
        )

    if not scenes:
        return plan_scenes_offline(text, title, estimated_duration_sec, ai, script)

    return PlanScenesResponse(
        character_sheet=char_sheet,
        character_looks=new_looks,
        scenes=scenes,
        used_brain=f"{ai.text_provider}: {ai.text_model}",
    )
