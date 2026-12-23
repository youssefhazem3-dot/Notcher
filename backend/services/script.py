"""Turns a chapter into a performable script: who speaks each line, and with what emotion."""
from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass
from typing import Any, Optional, get_args

import httpx

from backend.models import AISettings, LineEmotion, ScriptLine
from backend.services.novel_parser import (
    _ORNAMENT_RE,
    guess_character_gender,
    is_known_first_name,
    parse_speaker_prefix,
    split_into_paragraphs,
)

NARRATOR = "Narrator"  # first-person "I said" lines; always read by the narrator voice
EMOTIONS: tuple[str, ...] = get_args(LineEmotion)
PARAGRAPH_PAUSE_SECONDS = 0.65
SCENE_BREAK_PAUSE_SECONDS = 1.15

# (speed, pitch Hz, volume %) at full intensity and natural strength
_PROSODY: dict[str, tuple[float, int, int]] = {
    "neutral": (0.0, 0, 0),
    "happy": (0.05, 8, 5),
    "excited": (0.11, 13, 12),
    "tender": (-0.10, -3, -14),
    "teasing": (-0.07, 8, 0),
    "sarcastic": (-0.07, -5, 0),
    "serious": (-0.07, -6, 0),
    "questioning": (0.0, 6, 0),
    "sad": (-0.15, -9, -14),
    "somber": (-0.12, -7, -10),
    "fearful": (0.12, 11, -5),
    "angry": (0.10, 5, 20),
    "shouting": (0.07, 14, 32),
    "whispering": (-0.12, -6, -38),
}

# ---------------------------------------------------------------- quotes

_QUOTE_PAIRS = {'"': '"', "“": "”", "«": "»", "「": "」", "『": "』", "„": "“"}
_SPOKEN_END = tuple(".,!?…—–-~。！？、،؟")


def split_quotes(paragraph: str) -> list[tuple[str, bool]]:
    """Split a paragraph into (text, is_dialogue) pieces that rejoin to the same words."""
    pieces: list[tuple[str, bool]] = []
    cursor = 0
    i = 0
    n = len(paragraph)
    while i < n:
        close = _QUOTE_PAIRS.get(paragraph[i])
        if close is None:
            i += 1
            continue
        j = paragraph.find(close, i + 1)
        # A quote left open runs to the end: speech that continues into the next paragraph
        end = n if j < 0 else j + 1
        inner = paragraph[i + 1 : (n if j < 0 else j)].strip()
        before = paragraph[cursor:i].strip()
        # 'called him "king" and left' is emphasis, not speech
        is_speech = any(c.isalnum() for c in inner) and (
            inner.endswith(_SPOKEN_END) or not before or before[-1] in ".,:;!?…—–،؛。"
        )
        if is_speech:
            if before:
                pieces.append((before, False))
            pieces.append((paragraph[i:end].strip(), True))
            cursor = end
        i = end
    rest = paragraph[cursor:].strip()
    if rest:
        if pieces and not any(c.isalnum() for c in rest):
            pieces[-1] = (f"{pieces[-1][0]} {rest}", pieces[-1][1])
        else:
            pieces.append((rest, False))
    return pieces or [(paragraph, False)]


# ----------------------------------------------------------- attribution


def _verbs(emotion: str, intensity: float, words: str) -> dict[str, tuple[str, float]]:
    return {w: (emotion, intensity) for w in words.split()}


_VERB_EMOTION: dict[str, tuple[str, float]] = {
    **_verbs("shouting", 0.9, "shouted yelled screamed bellowed roared howled hollered shrieked shouts"),
    **_verbs("whispering", 0.8, "whispered murmured breathed mumbled muttered mouthed whispers"),
    **_verbs("angry", 0.7, "snapped growled snarled hissed spat barked seethed demanded"),
    **_verbs("sad", 0.9, "sobbed wept choked whimpered wailed"),
    **_verbs("sad", 0.7, "begged pleaded implored"),
    **_verbs("somber", 0.6, "sighed lamented"),
    **_verbs("happy", 0.7, "laughed chuckled giggled beamed cheered grinned smiled"),
    **_verbs("teasing", 0.7, "teased joked purred smirked quipped"),
    **_verbs("sarcastic", 0.7, "scoffed sneered mocked drawled"),
    **_verbs("fearful", 0.7, "gasped stammered stuttered panicked squeaked quavered"),
    **_verbs("excited", 0.7, "exclaimed blurted"),
    **_verbs("questioning", 0.5, "asked inquired wondered questioned asks"),
    **_verbs("serious", 0.6, "warned ordered commanded declared insisted"),
    **_verbs(
        "", 0.0,
        "said says replied answered added continued told called cried responded agreed announced explained admitted "
        "began remarked noted protested repeated suggested observed interrupted promised offered urged finished "
        "replies thought",
    ),
}
_VERBS = "|".join(sorted((re.escape(v) for v in _VERB_EMOTION), key=len, reverse=True))
_TITLE = (
    r"(?:(?:Mr|Mrs|Ms|Dr|Lord|Lady|Sir|Dame|Captain|King|Queen|Prince|Princess|Master|Miss|Professor|General|"
    r"Commander|Father|Mother|Brother|Sister|Uncle|Aunt|Old)\.?\s+)?"
)
_WORD = r"[A-Z\u00C0-\u00DE][\w\u00C0-\u024F]+(?:[-'’][A-Za-z]+)*"
_NAME = rf"{_TITLE}{_WORD}(?:\s+{_WORD})?"
_ADV = r"(?:\s+\w+ly)?"
_SUBJ_VERB = re.compile(
    rf"\b(?P<who>{_NAME}|[Hh]e|[Ss]he|I){_ADV}\s+(?:(?:had|then|only|just)\s+)?(?P<verb>{_VERBS})\b"
)
_VERB_SUBJ = re.compile(rf"\b(?P<verb>{_VERBS}){_ADV}\s+(?P<who>{_NAME}|(?:he|she|I)\b)")
_BARE_VERB = re.compile(rf"\b({_VERBS})\b")

_AR_SAID = re.compile(
    r"(?:^|\s)[وف]?(?P<verb>قال|صرخ|همس|سأل|أجاب|رد|صاح|تمتم|أضاف|هتف)(?P<fem>ت)?\s+(?P<who>[\u0621-\u064A]{2,})"
)
_AR_EMOTION = {
    "صرخ": ("shouting", 0.9), "صاح": ("shouting", 0.8), "همس": ("whispering", 0.8),
    "تمتم": ("whispering", 0.6), "سأل": ("questioning", 0.5), "هتف": ("excited", 0.7),
}
_AR_NOT_NAMES = frozenset("له لها لهم في من على إن أن بصوت وهو وهي ذلك هذا بهدوء لي عن إلى".split())

_NOT_NAMES = frozenset(
    "The A An And But Or So Then When While As If In On At To From With Without He She It They We You I His Her Its "
    "Their My Our Your This That These Those There Here What Who Why How Where Which No Not Yes Now Just Even After "
    "Before Once Suddenly Finally Still Yet For Of By Someone Somebody Everyone Nobody Anyone Something Nothing One "
    "Two Three All Both Each Every Another Other Again Instead Perhaps Maybe Chapter God Oh Well Okay".split()
)


def _clean_name(raw: str) -> Optional[str]:
    words = raw.strip().split()
    while words and words[0] in _NOT_NAMES:
        words = words[1:]
    while words and words[-1] in _NOT_NAMES:
        words = words[:-1]
    return re.sub(r"['’]s$", "", " ".join(words)) or None


@dataclass
class _Tag:
    who: Optional[str]  # a name, "he", "she" or "I"
    verb: str


def _find_tag(narration: str, after_quote: bool) -> Optional[_Tag]:
    """Find a dialogue tag ('she said') in the narration beside a quote."""
    clauses = [c for c in re.split(r"(?<=[.!?…])\s+", narration) if c]
    if not clauses:
        return None
    clause = clauses[0] if after_quote else clauses[-1]
    # Before a quote, only a clause leading straight into it is a tag
    if not after_quote and not clause.rstrip().endswith((",", ":", "—", "–", "،")):
        return None
    hits = [m for m in (_VERB_SUBJ.search(clause), _SUBJ_VERB.search(clause)) if m]
    for m in sorted(hits, key=lambda x: x.start()):
        who = m.group("who")
        if who == "I" or who.lower() in ("he", "she"):
            return _Tag(who if who == "I" else who.lower(), m.group("verb"))
        name = _clean_name(who)
        if name:
            return _Tag(name, m.group("verb"))
    ar = _AR_SAID.search(clause)
    if ar:
        who = ar.group("who")
        if who in _AR_NOT_NAMES:
            who = "she" if ar.group("fem") else "he"
        return _Tag(who, ar.group("verb"))
    # "the guard said": no usable name, but the verb still carries emotion
    bare = _BARE_VERB.search(clause)
    return _Tag(None, bare.group(1)) if bare else None


# --------------------------------------------------------------- emotion


def _cues(*rows: tuple[str, str, float]) -> list[tuple[re.Pattern[str], str, float]]:
    return [(re.compile(p, re.IGNORECASE), e, i) for p, e, i in rows]


_CONTEXT_CUES = _cues(
    (r"\b(voice (?:breaking|broke|cracking|cracked)|tears|crying|sobbing|weeping|grief)\b|تبكي|يبكي|دموع", "sad", 0.8),
    (r"\b(under (?:his|her|their) breath|hushed|in a whisper|barely audible)\b", "whispering", 0.7),
    (r"\b(furious(?:ly)?|angrily|glar(?:ed|ing)|through (?:gritted|clenched) teeth|slamm(?:ed|ing)|with rage)\b|بغضب", "angry", 0.8),
    (r"\b(trembl(?:ed|ing)|shaking|terrified|nervously|panick(?:ed|ing)|voice shook|afraid)\b|بخوف", "fearful", 0.7),
    (r"\b(gently|softly|tenderly|kindly|lovingly)\b|بلطف", "tender", 0.6),
    (r"\b(coldly|flatly|grimly|sternly|firmly|gravely)\b", "serious", 0.7),
    (r"\b(sadly|mournfully|quietly|bitterly)\b|بحزن", "somber", 0.6),
    (r"\b(smil(?:ed|ing)|grinn(?:ed|ing)|cheerfully|happily|laughing|brightly)\b|بسعادة", "happy", 0.6),
    (r"\b(smirk(?:ed|ing)?|wink(?:ed|ing)?|playfully|mischievously)\b", "teasing", 0.6),
    (r"\b(sarcastically|dryly|mockingly|rolled (?:his|her) eyes)\b|بسخرية", "sarcastic", 0.7),
    (r"\b(excitedly|eagerly|breathlessly)\b", "excited", 0.7),
)
_SPEECH_CUES = _cues(
    (r"\b(shut up|get out|how dare|damn you|bastard|i['’]ll kill|liar|you lied)\b", "angry", 0.7),
    (r"\b(i love you|i missed you|i['’]m here for you|my love|dearest)\b", "tender", 0.6),
    (r"\b(i['’]m (?:so )?sorry|forgive me|goodbye|farewell|s?he['’]s (?:dead|gone))\b", "sad", 0.6),
    (r"\b(run|watch out|look out|help|hurry|behind you)\b[^.?]*!", "fearful", 0.8),
    (r"\b(hehe|fufu|ufufu|ehehe|oh my|ara ara)\b|\w~", "teasing", 0.7),
    (r"\b(haha|yay|wonderful|we did it|thank you so much)\b", "happy", 0.7),
)


def _speech_emotion(quote: str, verb: str, context: str) -> tuple[str, float]:
    emotion, intensity = _VERB_EMOTION.get(verb) or _AR_EMOTION.get(verb) or ("", 0.0)
    if emotion and emotion != "questioning":
        return emotion, intensity
    for pattern, emo, amount in _CONTEXT_CUES:
        if context and pattern.search(context):
            return emo, amount
    for pattern, emo, amount in _SPEECH_CUES:
        if pattern.search(quote):
            return emo, min(1.0, round(amount + (0.15 if "!" in quote else 0.0), 2))
    marks = quote.count("!") + quote.count("！")
    cased = [c for c in quote if c.upper() != c.lower()]
    if len(cased) >= 5 and all(c.isupper() for c in cased):
        return "shouting", 0.9
    if "?!" in quote or "!?" in quote or marks >= 2:
        return "excited", 0.8
    if marks == 1:
        return "excited", 0.5
    if emotion or quote.rstrip("\"”’'»]」 ").endswith(("?", "؟", "？")):
        return "questioning", 0.5
    if quote.count("…") + quote.count("...") >= 2:
        return "somber", 0.5
    return "neutral", 0.5


# ---------------------------------------------------------------- script


def is_speakable(text: str) -> bool:
    return any(c.isalnum() for c in _ORNAMENT_RE.sub(" ", text))


def speakable_paragraphs(text: str) -> list[tuple[str, float]]:
    """Paragraphs that get read, with the pause after each. Dividers become longer pauses."""
    out: list[tuple[str, float]] = []
    for para in split_into_paragraphs(text):
        if is_speakable(para):
            out.append((para, PARAGRAPH_PAUSE_SECONDS))
        elif out:
            out[-1] = (out[-1][0], SCENE_BREAK_PAUSE_SECONDS)
    return out


class _Cast:
    """Tracks who is around, so pronouns and untagged lines can be matched to a person."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.known: list[str] = []
        self.recent: list[str] = []  # latest speaker last
        self.mentioned: list[str] = []  # latest person the narration named last
        self._genders: dict[str, str] = {}

    def gender(self, name: str) -> str:
        if name not in self._genders:
            self._genders[name] = guess_character_gender(name, self.text)
        return self._genders[name]

    def canonical(self, name: str) -> str:
        """'Sarah' and 'Sarah Whitlock' are the same person."""
        if name in self.known:
            return name
        words = name.split()
        for other in self.known:
            other_words = other.split()
            if (len(other_words) == 1 and other_words[0] in words) or (len(words) == 1 and words[0] in other_words):
                return other
        return name

    def meet(self, name: str) -> None:
        name = self.canonical(name)
        if name != NARRATOR and name not in self.known:
            self.known.append(name)

    def spoke(self, name: Optional[str]) -> None:
        if name:
            self.meet(name)
            if name in self.recent:
                self.recent.remove(name)
            self.recent.append(name)

    def names_in(self, narration: str) -> list[str]:
        """Known people named in a stretch of narration, in reading order."""
        found = [(m.start(), n) for n in self.known if (m := re.search(rf"\b{re.escape(n)}\b", narration))]
        return [n for _, n in sorted(found)]

    def mention(self, narration: str) -> None:
        for name in self.names_in(narration):
            if name in self.mentioned:
                self.mentioned.remove(name)
            self.mentioned.append(name)

    def resolve(self, who: str, narration: str = "") -> Optional[str]:
        if who == "I":
            return NARRATOR
        if who in ("he", "she"):
            want = "male" if who == "he" else "female"
            # Named right here, then the latest speaker, then whoever the story mentioned last
            order = [
                *self.names_in(narration),
                *(n for n in reversed(self.recent) if n != NARRATOR),
                *reversed(self.mentioned),
                *self.known,
            ]
            return next((n for n in order if self.gender(n) == want), None)
        return self.canonical(who)

    def first_named_in(self, narration: str) -> Optional[str]:
        return next(iter(self.names_in(narration)), None)

    def addressed_in(self, quote: str) -> Optional[str]:
        """The person a line is spoken to: '"Sarah, please."' or '"Wait, Sarah!"'"""
        for name in self.known:
            n = re.escape(name)
            if re.search(rf"^\W*{n}\s*[,!?،؟]|[,،]\s*{n}\s*[.,!?…،؟]", quote):
                return name
        return None


def _tags_for(pieces: list[tuple[str, bool]]) -> dict[int, _Tag]:
    tags: dict[int, _Tag] = {}
    for k, (_, spoken) in enumerate(pieces):
        if not spoken:
            continue
        after = _find_tag(pieces[k + 1][0], True) if k + 1 < len(pieces) and not pieces[k + 1][1] else None
        before = _find_tag(pieces[k - 1][0], False) if k > 0 and not pieces[k - 1][1] else None
        tag = after or before
        if tag:
            tags[k] = tag
    return tags


def build_script(text: str) -> list[ScriptLine]:
    """Offline script: splits speech from narration and works out who is talking."""
    paragraphs = [para for para, _ in speakable_paragraphs(text)]
    parsed = [(parse_speaker_prefix(p)[0], split_quotes(p)) for p in paragraphs]
    tagged = [_tags_for(pieces) if not prefix else {} for prefix, pieces in parsed]
    cast = _Cast(text)
    lines: list[ScriptLine] = []

    # Meet everyone first, so an early "he said" can point at someone named later
    for (prefix, _), tags in zip(parsed, tagged):
        for name in ([prefix] if prefix else [t.who for t in tags.values()]):
            if name and name not in ("he", "she", "I"):
                cast.meet(name)
    # People introduced only by an action beat: 'John looked away. "I had no choice."'
    for prefix, pieces in parsed:
        if prefix or pieces[0][1] or len(pieces) < 2:
            continue
        beat = re.match(rf"({_NAME})\s+[a-z]", pieces[0][0])
        name = _clean_name(beat.group(1)) if beat else None
        if name and is_known_first_name(name) or name and re.search(rf"[a-z,]\s+{re.escape(name)}\b", text):
            cast.meet(name)

    last_spoken_para = -10
    open_speaker: Optional[str] = None

    for p_idx, (para, (prefix, pieces), tags) in enumerate(zip(paragraphs, parsed, tagged)):
        if prefix:
            # "Name: line" stays whole, exactly as light novels write it
            body = parse_speaker_prefix(para)[2]
            emotion, intensity = _speech_emotion(body, "", "")
            lines.append(ScriptLine(paragraph=p_idx, text=para, kind="dialogue", speaker=prefix,
                                    emotion=emotion, intensity=intensity))
            cast.spoke(prefix)
            last_spoken_para, open_speaker = p_idx, None
            continue

        narration = " ".join(t for t, spoken in pieces if not spoken)
        if not any(spoken for _, spoken in pieces):
            lines.append(ScriptLine(paragraph=p_idx, text=para))
            cast.mention(para)
            open_speaker = None
            continue

        who = next((cast.resolve(t.who, narration) for t in tags.values() if t.who), None)
        if not who:
            # An action beat: 'John looked away. "I had no choice."'
            who = cast.first_named_in(narration)
        if not who and (beat := re.match(r"(He|She|I)\b", narration)):
            pronoun = beat.group(1)
            who = cast.resolve(pronoun if pronoun == "I" else pronoun.lower())
        if not who:
            who = open_speaker
        if not who and not tags and last_spoken_para == p_idx - 1 and len(cast.recent) >= 2:
            # Untagged back-and-forth alternates, but nobody calls out their own name
            spoken_text = " ".join(t for t, spoken in pieces if spoken)
            addressed = cast.addressed_in(spoken_text)
            who = next((n for n in (cast.recent[-2], cast.recent[-1]) if n != addressed), None)

        for k, (piece, spoken) in enumerate(pieces):
            if not spoken:
                lines.append(ScriptLine(paragraph=p_idx, text=piece))
                continue
            tag = tags.get(k) or next(iter(tags.values()), None)
            emotion, intensity = _speech_emotion(piece, tag.verb if tag else "", narration)
            lines.append(ScriptLine(paragraph=p_idx, text=piece, kind="dialogue", speaker=who,
                                    emotion=emotion, intensity=intensity))
        cast.mention(narration)
        cast.spoke(who)
        last_spoken_para = p_idx
        final_text, final_spoken = pieces[-1]
        left_open = final_spoken and (len(final_text) < 2 or final_text[-1] not in _QUOTE_PAIRS.values())
        open_speaker = who if left_open else None

    for i, line in enumerate(lines):
        line.id = f"L{i}"
    return lines


def resolve_script(text: str, previous: Optional[list[ScriptLine]] = None) -> list[ScriptLine]:
    """Script for the current text, keeping AI and hand-made choices on unchanged lines."""
    fresh = build_script(text)
    if not previous:
        return fresh
    matcher = difflib.SequenceMatcher(None, [x.text for x in previous], [x.text for x in fresh], autojunk=False)
    for block in matcher.get_matching_blocks():
        for k in range(block.size):
            old, new = previous[block.a + k], fresh[block.b + k]
            if old.source != "auto" or old.take:
                fresh[block.b + k] = old.model_copy(
                    update={"id": new.id, "paragraph": new.paragraph, "kind": new.kind}
                )
    return fresh


def line_prosody(emotion: str, intensity: float, strength: float) -> tuple[float, int, int]:
    """Speed, pitch (Hz) and volume (%) changes, for engines that cannot act."""
    speed, pitch, volume = _PROSODY.get(emotion, _PROSODY["neutral"])
    amount = max(0.0, min(1.0, intensity)) * max(0.0, min(2.0, strength))
    return round(speed * amount, 3), int(round(pitch * amount)), int(round(volume * amount))


def acting_direction(line: ScriptLine, strength: float) -> str:
    """Plain-language direction, for engines that can act."""
    if strength <= 0.05:
        return ""
    if line.style.strip():
        return line.style.strip()
    if line.emotion == "neutral":
        return ""
    amount = line.intensity * strength
    level = "slightly " if amount < 0.4 else ("very " if amount > 0.85 else "")
    words = {
        "whispering": "whispered, hushed", "shouting": "loud, shouting", "questioning": "curious, questioning",
        "somber": "somber, subdued", "tender": "tender, gentle", "serious": "serious, measured",
    }.get(line.emotion, line.emotion)
    return f"{level}{words}"


def script_characters(lines: list[ScriptLine]) -> list[tuple[str, int, str]]:
    """(name, line count, sample line) in order of appearance."""
    found: dict[str, tuple[int, str]] = {}
    for line in lines:
        if line.kind == "dialogue" and line.speaker and line.speaker != NARRATOR:
            count, sample = found.get(line.speaker, (0, parse_speaker_prefix(line.text)[2][:90]))
            found[line.speaker] = (count + 1, sample)
    return [(name, count, sample) for name, (count, sample) in found.items()]


# ------------------------------------------------------------ AI direction

AI_LINES_PER_CALL = 45
SFX_NAMES = ("thunder", "knock", "heartbeat", "impact", "whoosh", "bell")

_DIRECTOR_PROMPT = (
    "You are a voice director preparing a novel chapter for audiobook actors. You get numbered lines, already split "
    "into narration (N) and spoken dialogue (D). Read the whole passage, then decide who speaks each D line and how "
    "every line should be performed.\n"
    'Return ONLY JSON: {"lines":[{"i":0,"speaker":"Name","emotion":"sad","intensity":0.7,'
    '"style":"voice cracking, holding back tears","pause":0.4,"sfx":""}]}\n'
    f"emotion is one of: {', '.join(EMOTIONS)}. intensity is 0 to 1.\n"
    "Rules:\n"
    "- Include every line number exactly once.\n"
    "- speaker: for D lines, the character's name, spelled the same every time and matching KNOWN CHARACTERS when it "
    f'is the same person. Use "{NARRATOR}" when a first-person narrator speaks, and "" when it cannot be known. '
    'For N lines always "".\n'
    "- Judge emotion from the situation and subtext, not single words. Most narration is neutral, intensity 0.3-0.5.\n"
    '- style: under 12 words describing delivery, or "".\n'
    "- pause: seconds of silence after the line, 0 to 2. Use 0 for the normal pause.\n"
    f'- sfx: only when that sound literally happens in the line, one of: {", ".join(SFX_NAMES)}. Otherwise "".'
)


class UnreadableReply(ValueError):
    """The model replied with something other than the requested JSON."""


def _parse_direction(raw: str, key: str) -> dict[int, dict[str, Any]]:
    start, end = raw.find("{"), raw.rfind("}")
    if not 0 <= start < end:
        raise UnreadableReply("the model did not reply with JSON")
    out: dict[int, dict[str, Any]] = {}
    for item in json.loads(raw[start : end + 1]).get(key) or []:
        if isinstance(item, dict) and str(item.get("i", "")).strip().isdigit():
            out[int(item["i"])] = item
    return out


def _apply_direction(line: ScriptLine, item: dict[str, Any]) -> ScriptLine:
    def num(key: str, default: float, high: float) -> float:
        try:
            return max(0.0, min(high, float(item.get(key, default))))
        except (TypeError, ValueError):
            return default

    emotion = str(item.get("emotion") or "").strip().lower()
    update: dict[str, Any] = {
        "emotion": emotion if emotion in EMOTIONS else line.emotion,
        "intensity": round(num("intensity", line.intensity, 1.0), 2),
        "style": str(item.get("style") or "").strip()[:200],
        "source": "ai",
    }
    pause = num("pause", 0.0, 2.0)
    if pause > 0.05:
        update["pause_after"] = round(pause, 2)
    sfx = str(item.get("sfx") or "").strip().lower()
    if sfx in SFX_NAMES:
        update["sfx"] = f"builtin:{sfx}"
    # A written "Name:" tag is certain, so the AI never overrides it
    if line.kind == "dialogue" and not parse_speaker_prefix(line.text)[0]:
        speaker = " ".join(str(item.get("speaker") or "").split())[:60]
        if speaker.lower() not in ("", "unknown", "none", "null"):
            update["speaker"] = speaker
    return line.model_copy(update=update)


class DirectionProblem(Exception):
    """Why a section could not be directed. Kinds: busy (wait), blocked (try fewer lines), fatal."""

    def __init__(self, kind: str, reason: str, retry_after: Optional[float] = None) -> None:
        super().__init__(reason)
        self.kind, self.retry_after = kind, retry_after


async def ask_director(system: str, prompt: str, key: str, ai: AISettings) -> dict[int, dict[str, Any]]:
    """Ask the text model for a numbered JSON list under `key`. Every failure becomes a DirectionProblem."""
    from backend.services.ai_providers import (
        _BlockedReplyError,
        _ProviderBusyError,
        _QuotaExceededError,
        call_text_brain,
    )

    try:
        return _parse_direction(await call_text_brain(system, prompt, ai), key)
    except _QuotaExceededError as exc:
        raise DirectionProblem("fatal" if exc.retry_after is None else "busy", str(exc), exc.retry_after)
    except (_ProviderBusyError, httpx.TransportError) as exc:
        raise DirectionProblem("busy", str(exc) or "The AI took too long to answer.")
    except _BlockedReplyError as exc:
        raise DirectionProblem("blocked", str(exc))
    except (json.JSONDecodeError, UnreadableReply) as exc:
        raise DirectionProblem("blocked", f"The AI's answer could not be read ({exc}).")
    except Exception as exc:
        raise DirectionProblem("fatal", str(exc) or type(exc).__name__)


async def direct_script(
    lines: list[ScriptLine],
    ai: AISettings,
    known_characters: list[str],
    line_ids: Optional[list[str]] = None,
    with_context: bool = True,
) -> list[ScriptLine]:
    """Ask the text model to direct one section of the script; other lines come back unchanged."""
    wanted = set(line_ids) if line_ids is not None else None
    chunk = [i for i, x in enumerate(lines) if wanted is None or x.id in wanted][:AI_LINES_PER_CALL]
    if not chunk:
        return lines
    names = list(dict.fromkeys([*known_characters, *(n for n, _, _ in script_characters(lines))]))

    def label(line: ScriptLine, with_speaker: bool = False) -> str:
        if line.kind != "dialogue":
            return "N"
        return f"D {line.speaker or '?'}" if with_speaker else "D"

    before = lines[max(0, chunk[0] - 6) : chunk[0]] if with_context else []
    context = "\n".join(f"({label(x, True)}) {x.text[:200]}" for x in before)
    body = "\n".join(f"[{i}] ({label(lines[i])}) {lines[i].text[:600]}" for i in chunk)
    prompt = (
        f"KNOWN CHARACTERS: {', '.join(names) or 'none yet'}\n"
        + (f"JUST BEFORE (context only):\n{context}\n" if context else "")
        + f"LINES TO DIRECT:\n{body}"
    )
    directed = await ask_director(_DIRECTOR_PROMPT, prompt, "lines", ai)
    result = list(lines)
    for i in chunk:
        if i in directed and result[i].source != "user":
            result[i] = _apply_direction(result[i], directed[i])
    return result
