export interface DetectedLanguage {
  code: string;
  label: string;
  rtl: boolean;
  script: "arabic" | "hebrew" | "cjk" | "cyrillic" | "devanagari" | "latin";
}

const ARABIC_RE = /[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]/g;
const PERSIAN_RE = /[پچژگک]/g;
const URDU_RE = /[ٹڈڑںےہ]/g;
const HEBREW_RE = /[\u0590-\u05FF]/g;
const KANA_RE = /[\u3040-\u30FF]/g;
const HANGUL_RE = /[\uAC00-\uD7AF]/g;
const CJK_RE = /[\u4E00-\u9FFF]/g;
const CYRILLIC_RE = /[\u0400-\u04FF]/g;
const DEVANAGARI_RE = /[\u0900-\u097F]/g;

export function detectLanguage(text: string): DetectedLanguage {
  const sample = (text || "").trim().slice(0, 3000);
  if (!sample) {
    return { code: "en", label: "English", rtl: false, script: "latin" };
  }

  const count = (re: RegExp) => (sample.match(re) || []).length;
  const candidates: [number, string][] = [
    [count(ARABIC_RE), "arabic"],
    [count(HEBREW_RE), "hebrew"],
    [count(KANA_RE) * 2, "japanese"],
    [count(HANGUL_RE), "korean"],
    [count(CJK_RE), "chinese"],
    [count(CYRILLIC_RE), "cyrillic"],
    [count(DEVANAGARI_RE), "devanagari"],
  ];
  candidates.sort((a, b) => b[0] - a[0]);
  const [topCount, topScript] = candidates[0];

  if (topCount >= 3) {
    if (topScript === "arabic") {
      const ur = count(URDU_RE);
      const fa = count(PERSIAN_RE);
      if (ur >= 2 && ur >= fa) return { code: "ur", label: "Urdu", rtl: true, script: "arabic" };
      if (fa >= 2) return { code: "fa", label: "Persian", rtl: true, script: "arabic" };
      return { code: "ar", label: "Arabic", rtl: true, script: "arabic" };
    }
    if (topScript === "hebrew") return { code: "he", label: "Hebrew", rtl: true, script: "hebrew" };
    if (topScript === "japanese") return { code: "ja", label: "Japanese", rtl: false, script: "cjk" };
    if (topScript === "korean") return { code: "ko", label: "Korean", rtl: false, script: "cjk" };
    if (topScript === "chinese") return { code: "zh", label: "Chinese", rtl: false, script: "cjk" };
    if (topScript === "cyrillic") return { code: "ru", label: "Russian", rtl: false, script: "cyrillic" };
    if (topScript === "devanagari") return { code: "hi", label: "Hindi", rtl: false, script: "devanagari" };
  }

  const lower = ` ${sample.toLowerCase()} `;
  if (/[ğışİĞŞ]/.test(sample)) return { code: "tr", label: "Turkish", rtl: false, script: "latin" };
  if (/[ąęłńśźżĄĘŁŃŚŹŻ]/.test(sample)) return { code: "pl", label: "Polish", rtl: false, script: "latin" };
  if (
    /[ñ¿¡]/.test(sample) ||
    [" el ", " la ", " que ", " los ", " pero ", " una "].filter((w) => lower.includes(w)).length >= 3
  ) {
    return { code: "es", label: "Spanish", rtl: false, script: "latin" };
  }
  if (
    [" le ", " les ", " dans ", " avec ", " est ", " une ", " pas "].filter((w) => lower.includes(w)).length >= 3
  ) {
    return { code: "fr", label: "French", rtl: false, script: "latin" };
  }
  if (
    /[ßäöüÄÖÜ]/.test(sample) ||
    [" der ", " die ", " das ", " und ", " nicht ", " ein "].filter((w) => lower.includes(w)).length >= 3
  ) {
    return { code: "de", label: "German", rtl: false, script: "latin" };
  }
  if (
    /[ãõÃÕ]/.test(sample) ||
    [" não ", " para ", " com ", " uma ", " ele "].filter((w) => lower.includes(w)).length >= 3
  ) {
    return { code: "pt", label: "Portuguese", rtl: false, script: "latin" };
  }
  if (
    [" che ", " non ", " per ", " con ", " della ", " gli "].filter((w) => lower.includes(w)).length >= 3
  ) {
    return { code: "it", label: "Italian", rtl: false, script: "latin" };
  }

  return { code: "en", label: "English", rtl: false, script: "latin" };
}
