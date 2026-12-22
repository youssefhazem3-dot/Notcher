from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Optional

from backend.models import DetectedCharacter, ScriptLine, VoiceInfo, VoiceSettings

EmotionTag = Literal["neutral", "excited", "teasing", "somber", "angry", "questioning"]
GenderGuess = Literal["male", "female", "unknown"]


@dataclass
class ParsedParagraph:
    raw_text: str
    speaker: Optional[str]
    display_prefix: str
    display_body: str
    tts_text: str
    emotion: EmotionTag
    speed_delta: float
    pitch_delta: int


# Non-character labels that often precede a colon in novels/posts
_NON_SPEAKER_LABELS: frozenset[str] = frozenset({
    "chapter", "prologue", "epilogue", "part", "act", "scene", "interlude",
    "arc", "volume", "vol", "book", "section", "episode", "day", "night",
    "hour", "time", "date", "year", "note", "notes", "tl", "tl note",
    "t/n", "tn", "author", "author note", "editor", "warning", "disclaimer",
    "title", "summary", "synopsis", "status", "stats", "name", "race",
    "class", "level", "lv", "hp", "mp", "skill", "skills", "ability",
    "abilities", "equipment", "item", "items", "quest", "location", "place",
    "update", "edit", "ps", "p.s", "spoiler", "spoilers", "trigger warning",
    "content warning", "pov", "meanwhile", "later", "earlier", "afterward",
    "however", "still", "yet", "then", "next", "finally", "suddenly",
})

# Common anime / light-novel / English / Arabic character first names for fast offline gender casting
_FEMALE_NAMES: frozenset[str] = frozenset({
    "meili", "anastasia", "beatrice", "emilia", "rem", "ram", "felt", "priscilla",
    "crusch", "frederica", "petra", "echidna", "minerva", "satella", "carmilla",
    "daphne", "sekhmet", "typhon", "pandora", "elsa", "shaula", "liliana",
    "mimmi", "mimi", "theresia", "fortuna", "sylphy", "roxy", "eris", "zenith",
    "lilia", "norn", "aisha", "asuna", "mikasa", "historia", "annie", "sasha",
    "hinata", "sakura", "nami", "robin", "vivi", "hancock", "makima", "power",
    "yor", "anya", "frieren", "fern", "violet", "zero", "kurisu", "mayuri",
    "alice", "claire", "elena", "emma", "sophia", "olivia", "ava", "mia",
    "chloe", "luna", "aria", "lily", "rose", "sarah", "hannah", "rachel",
    "rebecca", "elizabeth", "victoria", "catherine", "margaret", "charlotte",
    "amelia", "evelyn", "grace", "zoe", "nora", "layla", "sara", "fatima",
    "aisha", "mariam", "maryam", "nour", "salma", "hana", "yasmin", "amira",
    "nadia", "leila", "lina", "maya", "reem", "zainab", "khadija",
})

_MALE_NAMES: frozenset[str] = frozenset({
    "subaru", "julius", "reinhard", "otto", "garfiel", "roswaal", "wilhelm",
    "felix", "ferris", "al", "aldebaran", "rom", "kadomon", "ricardo",
    "hetaro", "tivel", "tivie", "regulus", "betelgeuse", "petelgeuse", "ley",
    "roy", "louis", "strider", "heinkel", "markus", "rudeus", "paul", "ruijerd",
    "orsted", "kirito", "eren", "armin", "levi", "naruto", "sasuke", "kakashi",
    "luffy", "zoro", "sanji", "denji", "aki", "loid", "stark", "himmel",
    "okabe", "arthur", "john", "james", "william", "henry", "charles", "george",
    "edward", "thomas", "richard", "robert", "michael", "david", "daniel",
    "matthew", "lucas", "liam", "noah", "oliver", "ethan", "jack", "ryan",
    "adam", "alex", "eric", "mark", "paul", "peter", "kevin", "jason",
    "brian", "chris", "christopher", "andrew", "benjamin", "samuel", "joseph",
    "mohamed", "mohammed", "muhammad", "ahmed", "ahmad", "yousef", "youssef",
    "omar", "ali", "hassan", "hussein", "khaled", "khalid", "tariq", "kareem",
    "karim", "zaid", "zayd", "ibrahim", "mustafa", "adam", "bilal", "hamza",
})

# Speaker prefix pattern: "Meili: […Ah, my apo~logies.]" or "Anastasia: \"Hello\"" or "Subaru: Wait..."
_SPEAKER_RE = re.compile(
    r"^\s*([A-Z\u00C0-\u024F\u0600-\u06FF\u3040-\u9FFF][^\n:：\[\]\"“”「」『』.!?؟,;]{0,28}?)\s*([:：])\s*(.+)$",
    re.UNICODE,
)

# High-confidence dialogue opening punctuation after a speaker colon
_DIALOGUE_OPENERS = ('[', '"', '“', '「', '『', '«', "'", '‘', '—', '–', '…')

# Dialect pronunciation polish (keeps the character's accent/dialect intact while
# helping TTS pronounce clipped spellings cleanly without stuttering or misreading!)
_DIALECT_POLISH_MAP: list[tuple[re.Pattern[str], str]] = [
    # "propa'" -> "proppa" (keeps the clipped dialect sound instead of formal "proper")
    (re.compile(r"\bpropa['’]?(?=\W|$)", re.IGNORECASE), "proppa"),
    # "ya'self" -> "ya self" (keeps casual "ya" accent without mid-word apostrophe glitch)
    (re.compile(r"\bya['’]self\b", re.IGNORECASE), "ya self"),
    (re.compile(r"\byer['’]?self\b", re.IGNORECASE), "yer self"),
    (re.compile(r"\bme['’]?self\b", re.IGNORECASE), "me self"),
    # "haven'" without apostrophe reads as "safe haven" (HAY-ven); "havin" keeps the clipped dialect sound!
    (re.compile(r"\bhaven['’](?=\W|$)", re.IGNORECASE), "havin"),
    (re.compile(r"\bhasn['’](?=\W|$)", re.IGNORECASE), "hasn't"),
    (re.compile(r"\bhadn['’](?=\W|$)", re.IGNORECASE), "hadn't"),
    (re.compile(r"\bdidn['’](?=\W|$)", re.IGNORECASE), "didn't"),
    (re.compile(r"\bdoesn['’](?=\W|$)", re.IGNORECASE), "doesn't"),
    (re.compile(r"\bdon['’](?=\W|$)", re.IGNORECASE), "don't"),
    (re.compile(r"\bwasn['’](?=\W|$)", re.IGNORECASE), "wasn't"),
    (re.compile(r"\bweren['’](?=\W|$)", re.IGNORECASE), "weren't"),
    (re.compile(r"\bcouldn['’](?=\W|$)", re.IGNORECASE), "couldn't"),
    (re.compile(r"\bwouldn['’](?=\W|$)", re.IGNORECASE), "wouldn't"),
    (re.compile(r"\bshouldn['’](?=\W|$)", re.IGNORECASE), "shouldn't"),
    (re.compile(r"\bisn['’](?=\W|$)", re.IGNORECASE), "isn't"),
    (re.compile(r"\baren['’](?=\W|$)", re.IGNORECASE), "aren't"),
    (re.compile(r"\bwon['’](?=\W|$)", re.IGNORECASE), "won't"),
    (re.compile(r"\bcan['’](?=\W|$)", re.IGNORECASE), "can't"),
    # Leading-apostrophe casual words: smooth ASCII apostrophe/spacing while preserving casual tone
    (re.compile(r"(?<!\w)['’]em\b", re.IGNORECASE), "em"),
    (re.compile(r"(?<!\w)['’]cause\b", re.IGNORECASE), "cuz"),
    (re.compile(r"(?<!\w)['’]cuz\b", re.IGNORECASE), "cuz"),
    (re.compile(r"\bol['’](?=\s)", re.IGNORECASE), "ole"),
    (re.compile(r"\blil['’](?=\s)", re.IGNORECASE), "lil"),
    (re.compile(r"\bo['’](?=\s)", re.IGNORECASE), "uh"),
    (re.compile(r"\bt['’](?=\s)", re.IGNORECASE), "ta"),
]

# Short interjections ending in '~' sound great with natural vowel elongation
_TRAILING_TILDE_INTERJECTIONS: dict[str, str] = {
    "ah": "aaah",
    "oh": "oooh",
    "no": "nooo",
    "eh": "eeeh",
    "uh": "uuuh",
    "um": "uuumm",
    "hm": "hmmm",
    "hmm": "hmmmm",
    "hey": "heeey",
    "nya": "nyaaa",
    "nyaa": "nyaaaa",
    "yah": "yaaah",
    "yeah": "yeaaah",
    "aww": "awwww",
    "aw": "aaaww",
    "ow": "oooww",
    "ew": "eeeww",
    "wa": "waaa",
    "wah": "waaah",
    "uwah": "uwaaah",
}

# Japanese honorifics attached by hyphen: Beatrice-chan -> Beatrice chan
_HONORIFIC_HYPHEN_RE = re.compile(
    r"\b([A-Za-z]{2,})-(chan|kun|san|sama|tan|dono|senpai|sensei|nee|nii)\b",
    re.IGNORECASE,
)

# Stutters like "W-wait", "N-no", "S-sorry", "B-but" (avoid TTS spelling out "double-you wait")
_STUTTER_RE = re.compile(r"\b([A-Za-z])-\1([A-Za-z]{1,})\b", re.IGNORECASE)
_DOUBLE_STUTTER_RE = re.compile(r"\b([A-Za-z]{1,2})-\1([A-Za-z]{2,})\b", re.IGNORECASE)

# Ornamental divider chars (keep in sync with tts.py)
_ORNAMENT_RE = re.compile(r"[△▲▽▼※★☆◆◇■□●○•·▪▫═─━┃┄┅┆┇┈┉┊┋^*_=+|<>]+")

# Emotion signal patterns
_EXCITED_WORDS_RE = re.compile(
    r"\b(uwah|whoa|waah|ahhh|argh|screamed|shouted|yelled|panick|hurry|run|watch out|stop|impossible|no way)\b",
    re.IGNORECASE,
)
_ANGRY_WORDS_RE = re.compile(
    r"\b(bastard|shut up|damn|fool|glared|snapped|roared|growled|furious|rage|kill you|how dare)\b",
    re.IGNORECASE,
)
_SOMBER_WORDS_RE = re.compile(
    r"\b(whispered|murmured|muttered|sighed|quietly|softly|tears|crying|forgive me|i'm sorry|sadly|faded|silence)\b",
    re.IGNORECASE,
)
_TEASING_WORDS_RE = re.compile(
    r"\b(hehe|fufu|ufufu|ehehe|oh my|my my|teas|playful|ara)\b",
    re.IGNORECASE,
)

# Precompiled pronoun & dialogue detectors used in guess_character_gender
_COLON_DIALOGUE_RE = re.compile(r"^\s*[:：]\s*[\[\"“「]")
_FEM_PRONOUN_RE = re.compile(r"\b(she|her|hers|herself|girl|woman|maiden)\b")
_MALE_PRONOUN_RE = re.compile(r"\b(he|him|his|himself|boy|man|guy)\b")


def normalize_chapter_text(text: str) -> str:
    """Preserve exact novel punctuation/quotes/dashes; only normalize line endings and stray spaces."""
    cleaned = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n[ \t]*\n+", "\n\n", cleaned)
    return cleaned.strip()


def split_into_paragraphs(text: str) -> list[str]:
    """Split novel text on blank-line paragraph gaps (joining soft wraps inside each paragraph)."""
    normalized = normalize_chapter_text(text)
    if not normalized:
        return []
    paragraphs: list[str] = []
    for p in re.split(r"\n[ \t]*\n+", normalized):
        joined = re.sub(r"\s*\n\s*", " ", p).strip()
        if joined:
            paragraphs.append(joined)
    return paragraphs


_SAID_RE = re.compile(
    r"\b(?:said|says|asked|replied|answered|added|whispered|shouted|yelled|cried|muttered|murmured|continued|"
    r"قال|قالت|سأل|سألت|أجاب|أجابت|رد|ردت|صاح|صاحت|صرخ|صرخت|همس|همست|أضاف|أضافت|تمتم|تمتمت|هتف|هتفت)\b"
)


def parse_speaker_prefix(paragraph: str) -> tuple[Optional[str], str, str]:
    """
    Detect a light-novel speaker prefix like:
      'Meili: […Ah, my apo~logies.]' -> ('Meili', 'Meili:', '[…Ah, my apo~logies.]')
    Returns (speaker_name_or_None, display_prefix, body_text).
    """
    if hidden := re.match(r"([?？]{2,6})\s*([:：])\s*(\S.*)$", paragraph, re.DOTALL):
        return "???", f"{hidden.group(1)}{hidden.group(2)}", hidden.group(3).strip()
    m = _SPEAKER_RE.match(paragraph)
    if not m:
        return None, "", paragraph

    raw_name = m.group(1).strip()
    colon = m.group(2)
    body = m.group(3).strip()

    if not body or not raw_name:
        return None, "", paragraph

    words = raw_name.split()
    if len(words) > 3:
        return None, "", paragraph

    lower_name = raw_name.lower()
    # 'Sarah said: "..."' and its Arabic form introduce a quote; they are narration, not a label
    if _SAID_RE.search(lower_name):
        return None, "", paragraph
    if lower_name in _NON_SPEAKER_LABELS:
        return None, "", paragraph
    if any(lower_name.startswith(f"{lbl} ") for lbl in ("chapter", "part", "act", "scene", "volume", "vol", "book", "note", "arc", "episode", "day")):
        return None, "", paragraph

    # Must either open with dialogue punctuation OR have clean proper-name casing
    starts_like_dialogue = body[0] in _DIALOGUE_OPENERS
    looks_like_name = all(
        (w[0].isupper() or ord(w[0]) >= 0x0600 or w.lower() in ("of", "the", "van", "von", "de"))
        for w in words
    )
    if not (starts_like_dialogue or (looks_like_name and len(words) <= 2)):
        return None, "", paragraph

    # Reject pure numbers or timestamps
    if all(ch.isdigit() or ch in " -#" for ch in raw_name):
        return None, "", paragraph

    return raw_name, f"{raw_name}{colon}", body


def _preserve_case(orig: str, repl: str) -> str:
    if orig.isupper():
        return repl.upper()
    if orig[:1].isupper():
        return repl[:1].upper() + repl[1:]
    return repl


def _elongate_trailing_tilde(match: re.Match[str]) -> str:
    word = match.group(1)
    low = word.lower()
    if low in _TRAILING_TILDE_INTERJECTIONS:
        return _preserve_case(word, _TRAILING_TILDE_INTERJECTIONS[low]) + ","
    return word + ","


def normalize_novel_text_for_tts(text: str, enabled: bool = True) -> str:
    """
    Help TTS read light-novel dialogue naturally WITHOUT erasing the character's
    dialect or accent (captions always remain 100% verbatim).
    Note: intra-word '~' words like 'apo~logies' are cleaned to 'apologies' for
    accurate phonemes and then audibly time-stretched on the exact word audio span!
    """
    if not text:
        return ""

    # Always clean decorative symbols & multi-dashes so TTS never chokes
    cleaned = _ORNAMENT_RE.sub(" ", text)

    if not enabled:
        cleaned = cleaned.replace("~", " ")
        cleaned = re.sub(r"[—–\-]{2,}", " ", cleaned)
        return re.sub(r"\s+", " ", cleaned).strip()

    # 1) Normalize curly quotes/apostrophes to standard ASCII (prevents phonemizer hiccups on dialect words like goin' / ain't)
    cleaned = cleaned.replace("\u2019", "'").replace("\u2018", "'")
    cleaned = cleaned.replace("\u201C", '"').replace("\u201D", '"')

    # 2) Strip dialogue brackets [ ... ] and corner quotes 「 ... 」 (keep inner speech)
    cleaned = cleaned.replace("[", " ").replace("]", " ")
    cleaned = cleaned.replace("「", " ").replace("」", " ").replace("『", " ").replace("』", " ")

    # 3) Tilde handling:
    #    - Trailing tilde on interjections ("Ah~" -> "Aaah,", "No~" -> "Nooo,")
    #    - Intra-word tilde ("apo~logies" -> "apologies", then audibly stretched in TTS audio!)
    cleaned = re.sub(r"\b([A-Za-z]+)~+(?=[.,!?\s\"']|$)", _elongate_trailing_tilde, cleaned)
    cleaned = re.sub(r"(?<=\w)~+(?=\w)", "", cleaned)
    cleaned = cleaned.replace("~", " ")

    # 4) Clean leading dashes/ellipses that stall TTS ("——Uwah," -> "Uwah,", "…Ah," -> "Ah,")
    cleaned = re.sub(r"^\s*[—–\-…\.]+", "", cleaned)
    cleaned = re.sub(r"[—–\-]{2,}", ", ", cleaned)

    # 5) Fix stutters ("W-wait" -> "Wait", "I-I" -> "I, I")
    cleaned = re.sub(r"\bI-I\b", "I, I", cleaned)
    cleaned = _STUTTER_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}", cleaned)
    cleaned = _DOUBLE_STUTTER_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}", cleaned)

    # 6) Honorific hyphens ("Beatrice-chan" -> "Beatrice chan")
    cleaned = _HONORIFIC_HYPHEN_RE.sub(r"\1 \2", cleaned)

    # 7) Dialect-preserving phonetic polish (keeps accent like "proppa", "ya self", "goin'", "ain't", "ya"!)
    for pat, repl in _DIALECT_POLISH_MAP:
        cleaned = pat.sub(repl, cleaned)

    # Smooth "-in'" words like "goin'", "talkin'", "nothin'" by keeping the casual "-in" sound without stray apostrophe stutter
    cleaned = re.sub(r"\b([A-Za-z]{2,}in)'(?=\W|$)", r"\1", cleaned)

    # 8) Smooth mid-sentence ellipses into natural pause commas
    cleaned = re.sub(r"\.{3,}|…+", ", ", cleaned)
    cleaned = re.sub(r",\s*,+", ", ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = re.sub(r"^[,;:\s]+", "", cleaned).strip()
    return cleaned


def detect_line_emotion(raw_body: str, is_dialogue: bool) -> tuple[EmotionTag, float, int]:
    """
    Detect line mood/emotion and return subtle, natural (emotion, speed_delta, pitch_delta).
    Deltas are intentionally restrained so voices feel expressive without distortion.
    """
    if not raw_body:
        return "neutral", 0.0, 0

    has_tilde = "~" in raw_body
    exclamations = raw_body.count("!") + raw_body.count("！")
    questions = raw_body.count("?") + raw_body.count("？") + raw_body.count("؟")
    ellipses = raw_body.count("…") + raw_body.count("...")

    if has_tilde or _TEASING_WORDS_RE.search(raw_body):
        # Playful/stretched lines linger slightly slower with a gentle upward lilt
        return "teasing", -0.06, 3

    if _ANGRY_WORDS_RE.search(raw_body) and (exclamations >= 1 or is_dialogue):
        return "angry", 0.05, -2

    if exclamations >= 2 or "?!" in raw_body or "!?" in raw_body or (exclamations >= 1 and _EXCITED_WORDS_RE.search(raw_body)):
        return "excited", 0.06, 3

    if ellipses >= 2 or _SOMBER_WORDS_RE.search(raw_body):
        return "somber", -0.06, -3

    if is_dialogue and exclamations == 1 and len(raw_body) <= 140:
        return "excited", 0.04, 2

    if is_dialogue and questions >= 1 and len(raw_body) <= 120:
        return "questioning", 0.01, 2

    return "neutral", 0.0, 0


def parse_novel_paragraph(
    paragraph: str,
    settings: VoiceSettings,
) -> ParsedParagraph:
    """Parse one paragraph into speaker, caption prefix/body, TTS text, and emotion prosody."""
    speaker, display_prefix, body = parse_speaker_prefix(paragraph)
    if speaker and not settings.skip_speaker_tags:
        # User wants speaker names read aloud
        display_prefix = ""
        body = paragraph

    tts_text = normalize_novel_text_for_tts(body, enabled=settings.normalize_novel_text)
    if settings.expressive_prosody:
        emotion, spd_d, pitch_d = detect_line_emotion(body, is_dialogue=bool(speaker))
    else:
        emotion, spd_d, pitch_d = "neutral", 0.0, 0

    return ParsedParagraph(
        raw_text=paragraph,
        speaker=speaker,
        display_prefix=display_prefix,
        display_body=body,
        tts_text=tts_text,
        emotion=emotion,
        speed_delta=spd_d,
        pitch_delta=pitch_d,
    )


def is_known_first_name(name: str) -> bool:
    return any(part in _FEMALE_NAMES or part in _MALE_NAMES for part in name.lower().split())


def apply_pronunciations(text: str, pronunciations: dict[str, str]) -> str:
    """Swap written words for how they should be spoken. Longest entries win."""
    entries = {k.strip().lower(): v.strip() for k, v in pronunciations.items() if k.strip() and v.strip()}
    if not entries:
        return text
    pattern = "|".join(re.escape(k) for k in sorted(entries, key=len, reverse=True))
    return re.sub(rf"(?<!\w)(?:{pattern})(?!\w)", lambda m: entries[m.group(0).lower()], text, flags=re.IGNORECASE)


def prepare_speech_text(text: str, settings: VoiceSettings) -> str:
    """Everything between the written page and what the voice is asked to say."""
    return apply_pronunciations(
        normalize_novel_text_for_tts(text, enabled=settings.normalize_novel_text), settings.pronunciations
    )


def guess_character_gender(name: str, full_chapter_text: str) -> GenderGuess:
    """Offline character gender inference via name bank, honorifics, and chapter pronoun context."""
    parts = [p.strip().lower() for p in re.split(r"[\s\-]+", name) if p.strip()]
    if not parts:
        return "unknown"

    # 1) Explicit title prefixes inside speaker name
    if parts[0] in ("lady", "miss", "mrs", "ms", "queen", "princess", "madam", "sister", "mother", "aunt"):
        return "female"
    if parts[0] in ("sir", "lord", "mr", "king", "prince", "master", "brother", "father", "uncle", "old"):
        return "male"

    # 2) Known name bank
    for p in parts:
        if p in _FEMALE_NAMES:
            return "female"
        if p in _MALE_NAMES:
            return "male"

    # 3) Chapter-level honorific & contextual pronoun evidence
    esc = re.escape(name)
    fem_score = 0
    male_score = 0

    if re.search(rf"\b{esc}-(chan|tan|nee|hime)\b", full_chapter_text, re.IGNORECASE):
        fem_score += 4
    if re.search(rf"\b(lady|miss|queen|princess|girl)\s+{esc}\b", full_chapter_text, re.IGNORECASE):
        fem_score += 4
    if re.search(rf"\b{esc}-(kun|nii)\b", full_chapter_text, re.IGNORECASE):
        male_score += 4
    if re.search(rf"\b(sir|lord|king|prince|boy|man)\s+{esc}\b", full_chapter_text, re.IGNORECASE):
        male_score += 4

    # Nearby pronouns in sentences mentioning the character
    for m in re.finditer(rf"\b{esc}\b", full_chapter_text, re.IGNORECASE):
        window = full_chapter_text[max(0, m.start() - 60) : min(len(full_chapter_text), m.end() + 140)].lower()
        # Ignore speaker-tag colon matches right at line start when scoring narration pronouns
        if _COLON_DIALOGUE_RE.match(full_chapter_text[m.end() : m.end() + 6]):
            continue
        fem_score += len(_FEM_PRONOUN_RE.findall(window))
        male_score += len(_MALE_PRONOUN_RE.findall(window))

    if fem_score >= male_score + 2:
        return "female"
    if male_score >= fem_score + 2:
        return "male"

    # 4) Gentle phonetic ending fallback for European/fantasy names
    first = parts[0]
    if len(first) >= 4 and first.endswith(("a", "ia", "ina", "elle", "ette", "ie", "li")):
        return "female"

    return "unknown"


def auto_assign_character_voices(
    characters: list[DetectedCharacter],
    narrator_voice: str,
    available_voices: list[VoiceInfo],
) -> list[DetectedCharacter]:
    """Assign distinct matching-language, matching-source voices to detected characters."""
    if not characters or not available_voices:
        return characters

    narrator_info = next((v for v in available_voices if v.short_name == narrator_voice), None)
    pref_source = narrator_info.source if narrator_info else ("local" if narrator_voice.startswith("local:") else "online")
    pref_lang = narrator_info.language_code if narrator_info else "en"

    pool = [v for v in available_voices if v.source == pref_source and v.language_code == pref_lang]
    if not pool:
        pool = [v for v in available_voices if v.language_code == pref_lang]
    if not pool:
        pool = [v for v in available_voices if v.source == pref_source]
    if not pool:
        pool = list(available_voices)

    female_pool = [v.short_name for v in pool if v.gender.lower() == "female"]
    male_pool = [v.short_name for v in pool if v.gender.lower() == "male" and v.short_name != narrator_voice]
    if not male_pool:
        male_pool = [v.short_name for v in pool if v.gender.lower() == "male"]
    other_pool = [v.short_name for v in pool if v.short_name != narrator_voice] or [narrator_voice]

    f_idx = 0
    m_idx = 0
    o_idx = 0

    assigned: list[DetectedCharacter] = []
    for ch in characters:
        if ch.gender == "female" and female_pool:
            v_id = female_pool[f_idx % len(female_pool)]
            f_idx += 1
        elif ch.gender == "male" and male_pool:
            v_id = male_pool[m_idx % len(male_pool)]
            m_idx += 1
        else:
            v_id = other_pool[o_idx % len(other_pool)]
            o_idx += 1
        assigned.append(ch.model_copy(update={"suggested_voice": v_id}))

    return assigned


def analyze_chapter_characters(
    text: str,
    narrator_voice: str,
    available_voices: list[VoiceInfo],
) -> tuple[list[DetectedCharacter], int, int]:
    """Scan chapter text for dialogue speakers, infer genders, and propose distinct cast voices."""
    normalized = normalize_chapter_text(text)
    if not normalized:
        return [], 0, 0

    from backend.services.script import build_script

    lines = build_script(normalized)
    chars = detect_cast(lines, normalized, narrator_voice, available_voices)
    dialogue_lines = sum(1 for line in lines if line.kind == "dialogue")
    return chars, dialogue_lines, len(split_into_paragraphs(normalized))


def detect_cast(
    lines: list[ScriptLine],
    text: str,
    narrator_voice: str,
    available_voices: list[VoiceInfo],
) -> list[DetectedCharacter]:
    """Everyone who speaks in a script, with a suggested voice each."""
    from backend.services.script import script_characters

    chars = [
        DetectedCharacter(
            name=name, gender=guess_character_gender(name, text), line_count=count, sample_line=sample
        )
        for name, count, sample in script_characters(lines)
    ]
    return auto_assign_character_voices(chars, narrator_voice, available_voices)
