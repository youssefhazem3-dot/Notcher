"""Lets the user's text model choose camera, atmosphere and colors for each picture."""

from __future__ import annotations

import re
from typing import Any, get_args

from backend.models import AISettings, EffectPick, Look, Motion, Overlay, PictureStory
from backend.services.script import ask_director

PICTURES_PER_CALL = 10

_MOTIONS = {
    "director": "travels between the wide view and close-ups; the best default for calm or long scenes",
    "zoom_in": "slow push toward the subject: focus, realization, rising tension",
    "zoom_out": "starts close and reveals the scene: loneliness, scale, endings",
    "pan_left": "sweep to the left", "pan_right": "sweep to the right: travel, establishing a place",
    "pan_up": "rises: hope, awe, tall things", "pan_down": "sinks: defeat, falling, discovery below",
    "drift": "slow floating diagonals: dreamy, quiet", "orbit": "gentle circling: intimacy, wonder",
    "tilt3d": "turns in space: elegant, otherworldly", "spiral": "rolls while pushing in: dizziness, losing control",
    "dutch": "leaning camera: unease, madness", "handheld": "shaky and human: urgency, panic, realism",
    "punch": "sudden snaps to a close-up: shock, fights, comedy", "heartbeat": "pulsing: fear, dread, adrenaline",
    "quake": "hits that shake the frame: explosions, impacts, roars", "none": "completely still",
}
_OVERLAYS = {
    "none": "nothing; right for many scenes", "dust": "specks in the light: quiet rooms, old places",
    "light_rays": "sunbeams", "light_leak": "warm lens glow: nostalgia, romance", "bokeh": "soft lights: romance, city night",
    "sparkles": "twinkles: beauty, joy, treasure", "fireflies": "summer night outdoors", "magic": "violet and blue motes: spells, spirits",
    "embers": "sparks: fire, battle, destruction", "sakura": "cherry petals: spring, parting, Japanese settings",
    "leaves": "autumn", "snow": "it is snowing", "rain": "it is raining", "storm": "rain with lightning", "fog": "mist, smoke, dread",
    "speed_lines": "anime action lines: attacks, shouting, running", "film": "old film grain: flashbacks, the past",
}
_LOOKS = {
    "none": "original colors", "cinematic": "teal and orange; good general drama", "vivid": "bright, lively, comedic",
    "golden": "warm evening sun", "dream": "soft glow: dreams, romance", "memory": "sepia: flashbacks", "vintage": "faded, nostalgic",
    "noir": "black and white: death, despair, crime", "moonlight": "blue night", "frost": "pale and cold: winter, numbness, grief",
    "neon": "violet glow: magic, cyberpunk", "horror": "drained green: horror, sickness", "blood": "deep red: rage, slaughter",
}


def _menu(options: dict[str, str]) -> str:
    return "\n".join(f"- {name}: {hint}" for name, hint in options.items())


_PROMPT = f"""You direct the visuals of a narrated light-novel video. Each numbered picture stays on screen while its part of the story is read. Choose the effects that carry the mood of that part.
Return ONLY JSON: {{"pictures":[{{"i":0,"motion":"zoom_in","motion_strength":1.0,"overlay":"rain","look":"moonlight","fx_strength":1.0}}]}}

motion, the camera:
{_menu(_MOTIONS)}

overlay, the atmosphere drawn over the picture:
{_menu(_OVERLAYS)}

look, the colors:
{_menu(_LOOKS)}

Rules:
- Include every picture number exactly once, and use only the names above.
- Judge from what really happens where and when in the story, not from single words. "A storm of applause" is not weather, and rain in a memory or a metaphor is not falling now.
- Weather, fire, petals and leaves only if they are present in that scene. Indoors, no rain or snow on top of the picture.
- Restraint: keep strong effects (quake, punch, heartbeat, speed_lines, storm, blood, noir, horror) for the moments that earn them. Parts read calmly get gentle ones, and overlay "none" is often right.
- Neighbouring pictures in the same place and time keep the same look, so the video feels like one film. Change it when place, time or mood changes.
- Avoid the same motion twice in a row.
- motion_strength is 0.5 (subtle) to 1.6 (strong); fx_strength is 0.5 to 1.3."""


def _excerpt(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= 1800 else f"{text[:1100]} [...] {text[-600:]}"


def _pick(story: PictureStory, item: dict[str, Any]) -> EffectPick:
    def choice(key: str, kind: Any, default: str) -> str:
        value = str(item.get(key) or "").strip().lower().replace(" ", "_").replace("-", "_")
        return value if value in get_args(kind) else default

    def number(key: str, high: float) -> float:
        try:
            return round(min(high, max(0.4, float(item.get(key, 1.0)))), 2)
        except (TypeError, ValueError):
            return 1.0

    return EffectPick(
        id=story.id,
        # Clips already move by themselves
        motion=choice("motion", Motion, "director") if story.is_image else "none",
        motion_strength=number("motion_strength", 1.6),
        overlay=choice("overlay", Overlay, "none"),
        look=choice("look", Look, "none"),
        fx_strength=number("fx_strength", 1.3),
    )


async def pick_effects(pictures: list[PictureStory], before: list[EffectPick], ai: AISettings) -> list[EffectPick]:
    """Choose effects for up to PICTURES_PER_CALL pictures. `before` are the choices just ahead of them."""
    pictures = pictures[:PICTURES_PER_CALL]
    if not pictures:
        return []
    body = "\n\n".join(
        f"[{i}] {'Picture' if p.is_image else 'Video clip'}: {p.name[:160] or 'untitled'}\n"
        + (f"Emotions in the reading: {p.emotions}\n" if p.emotions else "")
        + f"Story: {_excerpt(p.text) or '(no text; judge by the name)'}"
        for i, p in enumerate(pictures)
    )
    context = "\n".join(f"motion {b.motion}, overlay {b.overlay}, look {b.look}" for b in before[-3:])
    prompt = (f"JUST BEFORE (already chosen, for continuity):\n{context}\n\n" if context else "") + f"PICTURES:\n{body}"
    reply = await ask_director(_PROMPT, prompt, "pictures", ai)
    return [_pick(p, reply[i]) for i, p in enumerate(pictures) if i in reply]
