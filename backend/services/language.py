from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class DetectedLanguage:
    code: str
    label: str
    rtl: bool
    script: str


_ARABIC_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_PERSIAN_CHARS_RE = re.compile(r"[پچژگک]")
_URDU_CHARS_RE = re.compile(r"[ٹڈڑںےہ]")
_HEBREW_RE = re.compile(r"[\u0590-\u05FF]")
_KANA_RE = re.compile(r"[\u3040-\u30FF]")
_HANGUL_RE = re.compile(r"[\uAC00-\uD7AF]")
_CJK_RE = re.compile(r"[\u4E00-\u9FFF]")
_CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")


def detect_language(text: str) -> DetectedLanguage:
    """Fast, offline Unicode script + lightweight language detector for captions & voice sorting."""
    sample = (text or "").strip()[:3000]
    if not sample:
        return DetectedLanguage("en", "English", False, "latin")

    ar_count = len(_ARABIC_RE.findall(sample))
    he_count = len(_HEBREW_RE.findall(sample))
    kana_count = len(_KANA_RE.findall(sample))
    hangul_count = len(_HANGUL_RE.findall(sample))
    cjk_count = len(_CJK_RE.findall(sample))
    cyr_count = len(_CYRILLIC_RE.findall(sample))
    dev_count = len(_DEVANAGARI_RE.findall(sample))

    # Dominant non-Latin scripts first
    non_latin = [
        (ar_count, "arabic"),
        (he_count, "hebrew"),
        (kana_count * 2, "japanese"),
        (hangul_count, "korean"),
        (cjk_count, "chinese"),
        (cyr_count, "cyrillic"),
        (dev_count, "devanagari"),
    ]
    top_count, top_script = max(non_latin, key=lambda x: x[0])

    if top_count >= 3:
        if top_script == "arabic":
            ur_hits = len(_URDU_CHARS_RE.findall(sample))
            fa_hits = len(_PERSIAN_CHARS_RE.findall(sample))
            if ur_hits >= 2 and ur_hits >= fa_hits:
                return DetectedLanguage("ur", "Urdu", True, "arabic")
            if fa_hits >= 2:
                return DetectedLanguage("fa", "Persian", True, "arabic")
            return DetectedLanguage("ar", "Arabic", True, "arabic")
        if top_script == "hebrew":
            return DetectedLanguage("he", "Hebrew", True, "hebrew")
        if top_script == "japanese":
            return DetectedLanguage("ja", "Japanese", False, "cjk")
        if top_script == "korean":
            return DetectedLanguage("ko", "Korean", False, "cjk")
        if top_script == "chinese":
            return DetectedLanguage("zh", "Chinese", False, "cjk")
        if top_script == "cyrillic":
            return DetectedLanguage("ru", "Russian", False, "cyrillic")
        if top_script == "devanagari":
            return DetectedLanguage("hi", "Hindi", False, "devanagari")

    # Lightweight Latin-script language hints
    lower = f" {sample.lower()} "
    if any(ch in sample for ch in "ğışİĞŞ"):
        return DetectedLanguage("tr", "Turkish", False, "latin")
    if any(ch in sample for ch in "ąęłńśźżĄĘŁŃŚŹŻ"):
        return DetectedLanguage("pl", "Polish", False, "latin")
    if any(ch in sample for ch in "ñ¿¡") or sum(w in lower for w in (" el ", " la ", " que ", " los ", " pero ", " una ")) >= 3:
        return DetectedLanguage("es", "Spanish", False, "latin")
    if sum(w in lower for w in (" le ", " les ", " dans ", " avec ", " est ", " une ", " pas ")) >= 3:
        return DetectedLanguage("fr", "French", False, "latin")
    if any(ch in sample for ch in "ßäöüÄÖÜ") or sum(w in lower for w in (" der ", " die ", " das ", " und ", " nicht ", " ein ")) >= 3:
        return DetectedLanguage("de", "German", False, "latin")
    if any(ch in sample for ch in "ãõÃÕ") or sum(w in lower for w in (" não ", " para ", " com ", " uma ", " ele ")) >= 3:
        return DetectedLanguage("pt", "Portuguese", False, "latin")
    if sum(w in lower for w in (" che ", " non ", " per ", " con ", " della ", " gli ")) >= 3:
        return DetectedLanguage("it", "Italian", False, "latin")

    return DetectedLanguage("en", "English", False, "latin")
