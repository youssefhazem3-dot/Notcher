from __future__ import annotations

import asyncio
import base64
import io
import re
import time
import urllib.parse
from pathlib import Path
from typing import Literal

import httpx
from PIL import Image

from backend.models import (
    AISettings,
    AspectPreset,
    DiscoveredModel,
    DiscoverModelsResponse,
)

ModelRole = Literal["text", "image"]

# Shared runtime cooldown / backoff state so Pollinations and Cloudflare seamlessly tag-team
POLLINATIONS_FREE_COOLDOWN_SEC = 46.0
CLOUDFLARE_ERROR_BACKOFF_SEC = 60.0
_pollinations_next_ready_ts: float = 0.0
_cloudflare_backoff_until_ts: float = 0.0


class _PollinationsCooldownError(RuntimeError):
    def __init__(self, wait_seconds: float) -> None:
        super().__init__(f"Pollinations free cooldown active ({int(round(wait_seconds))}s remaining)")
        self.wait_seconds = wait_seconds


class _QuotaExceededError(RuntimeError):
    """Raised when an external AI provider hits its free daily or per-minute quota (HTTP 429)."""

    retry_after: float | None = 30.0  # None once the daily allowance is gone


class _ProviderBusyError(RuntimeError):
    """The provider is overloaded or briefly down; the same request may work shortly."""


class _BlockedReplyError(RuntimeError):
    """The model answered with nothing, usually because its content filter stepped in."""


def _sanitize_error_text(text: str) -> str:
    """Strip any ?key=... query parameter so API keys are never echoed in UI error banners."""
    return re.sub(r"([?&]key=)[^&\s'\"]+", r"\1***", text or "")


def _raise_friendly_http_error(res: httpx.Response, provider_label: str) -> None:
    if res.status_code < 400:
        return
    if res.status_code == 429:
        error = _QuotaExceededError(
            f"{provider_label} free quota limit reached (HTTP 429). Wait a bit for quota reset or switch providers."
        )
        hint = re.search(r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', res.text or "")
        if "PerDay" in (res.text or ""):
            error.retry_after = None
        elif hint:
            error.retry_after = float(hint.group(1)) + 1
        raise error
    if res.status_code in (500, 502, 503, 504):
        raise _ProviderBusyError(f"{provider_label} is overloaded right now (HTTP {res.status_code}).")
    if res.status_code in (401, 403):
        raise RuntimeError(f"{provider_label} authentication failed (HTTP {res.status_code}). Check your API key/token.")
    snippet = _sanitize_error_text(res.text[:220]).strip()
    raise RuntimeError(f"{provider_label} request failed (HTTP {res.status_code}): {snippet}")


def reset_provider_cooldowns() -> None:
    """Reset runtime cooldown timers (helpful in tests)."""
    global _pollinations_next_ready_ts, _cloudflare_backoff_until_ts
    _pollinations_next_ready_ts = 0.0
    _cloudflare_backoff_until_ts = 0.0

# Patterns identifying non-text or image-only models
_EMBEDDING_OR_AUDIO_RE = re.compile(
    r"(embed|embedding|bge-|e5-|whisper|tts|speech|audio|transcribe|rerank|moderation|omni-moderation)",
    re.IGNORECASE,
)

_IMAGE_MODEL_RE = re.compile(
    r"(imagen|nano-banana|dall-e|dalle|gpt-image|flux|stable-diffusion|sdxl|sd3|sd15|animagine|pony|juggernaut|dreamshaper|midjourney|ideogram|recraft|playground-v|kandinsky|kolors|pixart|hunyuan-image|image-gen|image-generation|-image\b|image-preview|turbo$)",
    re.IGNORECASE,
)

_TEXT_ONLY_MODEL_RE = re.compile(
    r"^(llama|qwen|mistral|mixtral|deepseek|phi|gemma|codellama|starcoder|yi|vicuna|orca|command-r|claude|gpt-3|gpt-4|gpt-5|o1|o3|o4|sonar|grok)",
    re.IGNORECASE,
)


def is_model_compatible_for_role(provider: str, model_id: str, role: ModelRole) -> tuple[bool, str]:
    """
    Strictly enforce capability separation so a text-only LLM is never used in an image
    generation slot and an image/embedding/audio model is never used in the Story Brain slot.
    """
    mid = (model_id or "").strip()
    if not mid:
        return False, "Select a model first."

    low = mid.lower()

    # Embeddings / speech / moderation models fit neither Story Brain nor Scene Illustrator
    if _EMBEDDING_OR_AUDIO_RE.search(low):
        return False, f"'{mid}' is an embedding or audio model and cannot be used for {role} tasks."

    if role == "text":
        if provider == "builtin":
            return True, ""
        # Reject image-only generators in the Story Brain text slot
        if _IMAGE_MODEL_RE.search(low) and "vision" not in low:
            return False, f"'{mid}' is an image generation model and cannot be used as the Story Brain (text reasoning)."
        return True, ""

    # role == "image"
    if provider in ("pollinations", "auto_free"):
        if low in ("flux", "flux-anime", "flux-realism", "flux-3d", "turbo"):
            return True, ""
        return False, f"'{mid}' is not a supported Pollinations image model."

    if provider == "cloudflare":
        if low.startswith("@cf/") and _IMAGE_MODEL_RE.search(low):
            return True, ""
        if _TEXT_ONLY_MODEL_RE.search(low) or "llama" in low or "qwen" in low or "mistral" in low:
            return False, f"'{mid}' is a text-only Cloudflare model and cannot generate images."
        if _IMAGE_MODEL_RE.search(low):
            return True, ""
        return False, f"'{mid}' is not a supported Cloudflare Workers AI image model (expected e.g. @cf/black-forest-labs/flux-1-schnell)."

    if provider == "a1111":
        # Automatic1111 / Forge endpoints only expose Stable Diffusion image checkpoints
        if _TEXT_ONLY_MODEL_RE.search(low):
            return False, f"'{mid}' looks like a text-only LLM, not a Stable Diffusion image checkpoint."
        return True, ""

    # For Gemini / OpenAI / HuggingFace image slots, explicitly block text-only LLMs
    if provider == "gemini_image":
        if "imagen" in low or "nano-banana" in low or "-image" in low or "image-gen" in low:
            return True, ""
        return (
            False,
            f"'{mid}' is a text-only Gemini model and cannot generate images. Choose an Imagen, Nano Banana, or Gemini Image model instead.",
        )

    if _TEXT_ONLY_MODEL_RE.search(low) and not _IMAGE_MODEL_RE.search(low):
        return (
            False,
            f"'{mid}' is a text-only model and cannot generate images. Choose an image generation model instead.",
        )

    if provider == "openai_image" and not _IMAGE_MODEL_RE.search(low):
        return (
            False,
            f"'{mid}' does not look like an image generation model (expected e.g. gpt-image-1, dall-e-3, flux).",
        )

    return True, ""


def validate_model_for_role(provider: str, model_id: str, role: ModelRole) -> None:
    ok, reason = is_model_compatible_for_role(provider, model_id, role)
    if not ok:
        raise ValueError(reason)


def aspect_to_image_size(aspect_ratio: AspectPreset) -> tuple[int, int]:
    if aspect_ratio == "9:16":
        return 768, 1344
    if aspect_ratio == "1:1":
        return 1024, 1024
    if aspect_ratio == "4:5":
        return 896, 1120
    # 16:9 or auto
    return 1280, 720


def aspect_to_openai_size(aspect_ratio: AspectPreset) -> str:
    if aspect_ratio == "9:16":
        return "1024x1536"
    if aspect_ratio == "1:1":
        return "1024x1024"
    if aspect_ratio == "4:5":
        return "1024x1536"
    return "1536x1024"


async def _fetch_gemini_models(api_key: str) -> list[dict]:
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            res = await client.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                params={"key": api_key.strip()},
            )
            _raise_friendly_http_error(res, "Google Gemini")
            return res.json().get("models") or []
    except Exception as exc:
        raise RuntimeError(f"Gemini model lookup failed: {_sanitize_error_text(str(exc))}")


async def _fetch_openai_models(url: str, api_key: str) -> list[dict]:
    headers = {"Authorization": f"Bearer {api_key.strip()}"} if api_key.strip() else {}
    async with httpx.AsyncClient(timeout=8.0) as client:
        res = await client.get(f"{url}/models", headers=headers)
        res.raise_for_status()
        return res.json().get("data") or []


async def discover_models(
    role: ModelRole,
    provider: str,
    base_url: str = "",
    api_key: str = "",
) -> DiscoverModelsResponse:
    """Discover compatible models from the chosen local/cloud provider, strictly filtering by role."""
    if role == "text":
        if provider == "builtin":
            return DiscoverModelsResponse(
                models=[
                    DiscoveredModel(
                        id="builtin-novel-director",
                        label="Built-in Offline Novel Director (Instant, Free)",
                        role="text",
                        provider="builtin",
                    )
                ],
                note="Runs locally with zero setup or RAM usage.",
            )

        if provider == "ollama":
            url = (base_url.strip() or "http://127.0.0.1:11434").rstrip("/")
            try:
                async with httpx.AsyncClient(timeout=6.0) as client:
                    res = await client.get(f"{url}/api/tags")
                    res.raise_for_status()
                    raw = res.json().get("models") or []
            except Exception as exc:
                raise RuntimeError(f"Could not connect to Ollama at {url}: {exc}")

            kept: list[DiscoveredModel] = []
            filtered = 0
            for item in raw:
                mid = str(item.get("name") or "").strip()
                if not mid:
                    continue
                ok, _ = is_model_compatible_for_role("ollama", mid, "text")
                if ok:
                    size_gb = (item.get("size") or 0) / (1024 ** 3)
                    lbl = f"{mid} ({size_gb:.1f} GB RAM)" if size_gb > 0.1 else mid
                    kept.append(DiscoveredModel(id=mid, label=lbl, role="text", provider="ollama"))
                else:
                    filtered += 1
            return DiscoverModelsResponse(
                models=kept,
                filtered_out_count=filtered,
                note=f"Found {len(kept)} local Ollama text model(s)." if kept else "No Ollama text models installed yet (run e.g. 'ollama pull qwen2.5:3b').",
            )

        if provider == "gemini":
            curated = [
                DiscoveredModel(id="gemini-3.5-flash-lite", label="Gemini 3.5 Flash-Lite (Latest & Fast)", role="text", provider="gemini"),
                DiscoveredModel(id="gemini-2.5-flash-lite", label="Gemini 2.5 Flash-Lite", role="text", provider="gemini"),
                DiscoveredModel(id="gemini-2.5-pro", label="Gemini 2.5 Pro (Deep Reasoning)", role="text", provider="gemini"),
            ]
            if not api_key.strip():
                return DiscoverModelsResponse(
                    models=curated,
                    note="Enter your Gemini API key to live-detect all available text models.",
                )
            raw = await _fetch_gemini_models(api_key)

            kept: list[DiscoveredModel] = []
            filtered = 0
            for item in raw:
                methods = item.get("supportedGenerationMethods") or []
                full_name = str(item.get("name") or "")
                mid = full_name.removeprefix("models/")
                if "generateContent" not in methods:
                    filtered += 1
                    continue
                ok, _ = is_model_compatible_for_role("gemini", mid, "text")
                if ok:
                    disp = item.get("displayName") or mid
                    kept.append(DiscoveredModel(id=mid, label=f"{disp} ({mid})", role="text", provider="gemini"))
                else:
                    filtered += 1

            # Sort newest Helium & Flash models to the top
            def _gemini_rank(m: DiscoveredModel) -> tuple[int, str]:
                low = m.id.lower()
                if low == "gemini-helium":
                    return (0, low)
                if "helium" in low:
                    return (1, low)
                if "3.5-flash" in low:
                    return (2, low)
                if "3." in low and "flash" in low:
                    return (3, low)
                if "flash-lite" in low:
                    return (4, low)
                if "flash" in low:
                    return (5, low)
                if "hydrogen" in low or "carbon" in low or "neon" in low:
                    return (6, low)
                if "pro" in low:
                    return (7, low)
                return (8, low)

            kept.sort(key=_gemini_rank)
            return DiscoverModelsResponse(
                models=kept or curated,
                filtered_out_count=filtered,
                note=f"Loaded {len(kept)} Gemini text model(s); hid {filtered} non-text model(s).",
            )

        if provider == "openai_compat":
            url = (base_url.strip() or "https://api.openai.com/v1").rstrip("/")
            try:
                raw = await _fetch_openai_models(url, api_key)
            except Exception as exc:
                raise RuntimeError(f"Could not fetch models from {url}/models: {exc}")

            kept = []
            filtered = 0
            for item in raw:
                mid = str(item.get("id") or "").strip()
                if not mid:
                    continue
                ok, _ = is_model_compatible_for_role("openai_compat", mid, "text")
                if ok:
                    kept.append(DiscoveredModel(id=mid, label=mid, role="text", provider="openai_compat"))
                else:
                    filtered += 1
            kept.sort(key=lambda m: m.id)
            return DiscoverModelsResponse(
                models=kept[:60],
                filtered_out_count=filtered,
                note=f"Found {len(kept)} compatible text model(s); hid {filtered} image/audio/embedding model(s).",
            )

    # role == "image"
    if provider == "auto_free":
        return DiscoverModelsResponse(
            models=[
                DiscoveredModel(id="flux", label="FLUX (Pollinations + Cloudflare Auto-Failover)", role="image", provider="auto_free"),
                DiscoveredModel(id="flux-anime", label="FLUX Anime (Pollinations + Cloudflare Auto-Failover)", role="image", provider="auto_free"),
                DiscoveredModel(id="turbo", label="SDXL Turbo (Pollinations + Cloudflare Auto-Failover)", role="image", provider="auto_free"),
            ],
            note="Alternates automatically: uses Cloudflare while Pollinations cools down (45s), and falls back cleanly if either is unavailable.",
        )

    if provider == "pollinations":
        return DiscoverModelsResponse(
            models=[
                DiscoveredModel(id="flux", label="FLUX (Free, 45s Cooldown or Key)", role="image", provider="pollinations"),
                DiscoveredModel(id="flux-anime", label="FLUX Anime (Light Novel Style)", role="image", provider="pollinations"),
                DiscoveredModel(id="turbo", label="SDXL Turbo (Fastest)", role="image", provider="pollinations"),
            ],
            note="Free without a key (auto-waits 45s cooldown, or uses Cloudflare if configured).",
        )

    if provider == "cloudflare":
        return DiscoverModelsResponse(
            models=[
                DiscoveredModel(id="@cf/black-forest-labs/flux-1-schnell", label="FLUX.1 Schnell (Free 10k Neurons/day)", role="image", provider="cloudflare"),
                DiscoveredModel(id="@cf/bytedance/stable-diffusion-xl-lightning", label="SDXL Lightning (Ultra Fast)", role="image", provider="cloudflare"),
                DiscoveredModel(id="@cf/stabilityai/stable-diffusion-xl-base-1.0", label="SDXL Base 1.0", role="image", provider="cloudflare"),
            ],
            note="Requires free Cloudflare Account ID + Workers AI API Token (10,000 free Neurons/day, resets daily).",
        )

    if provider == "gemini_image":
        curated = [
            DiscoveredModel(id="imagen-3.0-generate-002", label="Imagen 3 (High-Quality Illustrations)", role="image", provider="gemini_image"),
            DiscoveredModel(id="gemini-2.5-flash-image-preview", label="Gemini 2.5 Flash Image", role="image", provider="gemini_image"),
            DiscoveredModel(id="gemini-2.0-flash-exp-image-generation", label="Gemini 2.0 Flash Image Gen", role="image", provider="gemini_image"),
        ]
        if not api_key.strip():
            return DiscoverModelsResponse(
                models=curated,
                note="Image-capable Gemini / Imagen models only (text-only Gemini models are hidden).",
            )
        raw = await _fetch_gemini_models(api_key)

        kept = []
        filtered = 0
        for item in raw:
            mid = str(item.get("name") or "").removeprefix("models/")
            ok, _ = is_model_compatible_for_role("gemini_image", mid, "image")
            if ok:
                disp = item.get("displayName") or mid
                kept.append(DiscoveredModel(id=mid, label=f"{disp} ({mid})", role="image", provider="gemini_image"))
            else:
                filtered += 1
        return DiscoverModelsResponse(
            models=kept or curated,
            filtered_out_count=filtered,
            note=f"Found {len(kept)} Gemini image model(s); blocked {filtered} text-only model(s).",
        )

    if provider == "openai_image":
        curated = [
            DiscoveredModel(id="gpt-image-1", label="GPT Image 1", role="image", provider="openai_image"),
            DiscoveredModel(id="dall-e-3", label="DALL·E 3", role="image", provider="openai_image"),
        ]
        url = (base_url.strip() or "https://api.openai.com/v1").rstrip("/")
        if not api_key.strip() and "api.openai.com" in url:
            return DiscoverModelsResponse(models=curated, note="Image generation models only.")
        try:
            raw = await _fetch_openai_models(url, api_key)
        except Exception:
            return DiscoverModelsResponse(models=curated, note="Using curated OpenAI image models.")

        kept = []
        filtered = 0
        for item in raw:
            mid = str(item.get("id") or "").strip()
            ok, _ = is_model_compatible_for_role("openai_image", mid, "image")
            if ok:
                kept.append(DiscoveredModel(id=mid, label=mid, role="image", provider="openai_image"))
            else:
                filtered += 1
        return DiscoverModelsResponse(
            models=kept or curated,
            filtered_out_count=filtered,
            note=f"Found {len(kept)} image model(s); blocked {filtered} text-only model(s).",
        )

    if provider == "huggingface":
        return DiscoverModelsResponse(
            models=[
                DiscoveredModel(id="black-forest-labs/FLUX.1-schnell", label="FLUX.1 Schnell (Fast & Crisp)", role="image", provider="huggingface"),
                DiscoveredModel(id="cagliostrolab/animagine-xl-4.0", label="Animagine XL 4.0 (Anime Light Novel)", role="image", provider="huggingface"),
                DiscoveredModel(id="stabilityai/stable-diffusion-xl-base-1.0", label="SDXL Base 1.0", role="image", provider="huggingface"),
            ],
            note="Requires a free HuggingFace Inference API token (hf_...).",
        )

    if provider == "a1111":
        url = (base_url.strip() or "http://127.0.0.1:7860").rstrip("/")
        try:
            async with httpx.AsyncClient(timeout=6.0) as client:
                res = await client.get(f"{url}/sdapi/v1/sd-models")
                res.raise_for_status()
                raw = res.json() or []
        except Exception as exc:
            raise RuntimeError(f"Could not reach local WebUI (A1111/Forge) at {url}: {exc}")

        kept = []
        for item in raw:
            title = str(item.get("title") or item.get("model_name") or "").strip()
            if title:
                kept.append(DiscoveredModel(id=title, label=title, role="image", provider="a1111"))
        return DiscoverModelsResponse(
            models=kept,
            note=f"Found {len(kept)} local Stable Diffusion checkpoint(s).",
        )

    raise ValueError(f"Unknown provider '{provider}' for role '{role}'.")


async def call_text_brain(
    system_prompt: str,
    user_prompt: str,
    ai: AISettings,
) -> str:
    """Invoke the configured Text / Reasoning provider (strictly capability-validated)."""
    validate_model_for_role(ai.text_provider, ai.text_model, "text")

    if ai.text_provider == "ollama":
        url = (ai.text_base_url.strip() or "http://127.0.0.1:11434").rstrip("/")
        payload = {
            "model": ai.text_model,
            "stream": False,
            "format": "json",
            # Ollama otherwise trims long chapters to a small default window
            "options": {"num_ctx": 16384 if len(system_prompt) + len(user_prompt) > 24000 else 8192},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        async with httpx.AsyncClient(timeout=120.0) as client:
            res = await client.post(f"{url}/api/chat", json=payload)
            res.raise_for_status()
            data = res.json()
        return str((data.get("message") or {}).get("content") or "")

    if ai.text_provider == "gemini":
        if not ai.text_api_key.strip():
            raise ValueError("Enter a Gemini API key in AI Models to use Gemini as the Story Brain.")
        key = ai.text_api_key.strip()
        payload = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3},
        }

        async def _post_gemini(model_id: str) -> httpx.Response:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent"
            async with httpx.AsyncClient(timeout=90.0) as client:
                return await client.post(url, params={"key": key}, json=payload)

        res = await _post_gemini(ai.text_model)

        # Auto-recover if Google retired/rotated the selected model name for newer keys (HTTP 404)
        if res.status_code == 404:
            suggested = re.search(r"use\s+models/([A-Za-z0-9._-]+)", res.text or "")
            fallback_model = suggested.group(1) if suggested else ""
            if not fallback_model:
                try:
                    disc = await discover_models("text", "gemini", api_key=key)
                    if disc.models:
                        fallback_model = disc.models[0].id
                except Exception:
                    fallback_model = "gemini-3.5-flash-lite"
            if fallback_model and fallback_model != ai.text_model:
                res = await _post_gemini(fallback_model)

        _raise_friendly_http_error(res, "Google Gemini")
        data = res.json()
        cands = data.get("candidates") or []
        parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
        reply = "".join(str(p.get("text") or "") for p in parts)
        if not reply.strip():
            reason = (data.get("promptFeedback") or {}).get("blockReason") or (cands[0].get("finishReason") if cands else "")
            raise _BlockedReplyError(f"Gemini gave no answer for this part{f' ({reason})' if reason else ''}.")
        return reply

    if ai.text_provider == "openai_compat":
        url = (ai.text_base_url.strip() or "https://api.openai.com/v1").rstrip("/")
        headers = {"Content-Type": "application/json"}
        if ai.text_api_key.strip():
            headers["Authorization"] = f"Bearer {ai.text_api_key.strip()}"
        payload = {
            "model": ai.text_model,
            "temperature": 0.3,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        async with httpx.AsyncClient(timeout=90.0) as client:
            res = await client.post(f"{url}/chat/completions", headers=headers, json=payload)
            _raise_friendly_http_error(res, "OpenAI-compatible API")
            data = res.json()
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError("Text API returned no choices.")
        return str((choices[0].get("message") or {}).get("content") or "")

    raise ValueError(f"Unsupported text provider: {ai.text_provider}")


def _save_verified_png(raw_bytes: bytes, dest_path: Path) -> Path:
    with Image.open(io.BytesIO(raw_bytes)) as im:
        rgb = im.convert("RGB")
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        rgb.save(dest_path, format="PNG")
    return dest_path


def _reference_png(path: Path) -> bytes:
    with Image.open(path) as im:
        rgb = im.convert("RGB")
        rgb.thumbnail((1024, 1024))
        out = io.BytesIO()
        rgb.save(out, format="PNG")
    return out.getvalue()


_REFERENCE_NOTE = "Keep each character's face, hair and outfit exactly as in the attached reference images. "


def _has_cloudflare_creds(ai: AISettings) -> bool:
    return bool((ai.cf_account_id or "").strip() and (ai.cf_api_token or "").strip())


def _get_pollinations_key(ai: AISettings) -> str:
    if (ai.pollinations_api_key or "").strip():
        return ai.pollinations_api_key.strip()
    if ai.image_provider == "pollinations" and (ai.image_api_key or "").strip():
        return ai.image_api_key.strip()
    return ""


def _parse_retry_after_seconds(body_text: str, default_sec: float = POLLINATIONS_FREE_COOLDOWN_SEC) -> float:
    m = re.search(r"retry\s+after\s+(\d+(?:\.\d+)?)\s*s", body_text or "", re.IGNORECASE)
    if m:
        try:
            return max(2.0, min(90.0, float(m.group(1)) + 1.5))
        except ValueError:
            pass
    return default_sec


async def _generate_pollinations_image(
    prompt: str,
    aspect_ratio: AspectPreset,
    ai: AISettings,
    dest_path: Path,
    seed: int,
    wait_for_cooldown: bool = True,
) -> tuple[Path, str]:
    global _pollinations_next_ready_ts

    model = ai.image_model if ai.image_provider in ("pollinations", "auto_free") else "flux"
    if model not in ("flux", "flux-anime", "flux-realism", "flux-3d", "turbo"):
        model = "flux"
    w, h = aspect_to_image_size(aspect_ratio)
    encoded = urllib.parse.quote(prompt[:1500], safe="")
    pol_key = _get_pollinations_key(ai)

    if pol_key:
        url = (
            f"https://gen.pollinations.ai/image/{encoded}"
            f"?width={w}&height={h}&model={urllib.parse.quote(model)}&seed={seed}&nologo=true&key={urllib.parse.quote(pol_key)}"
        )
        async with httpx.AsyncClient(timeout=90.0, follow_redirects=True) as client:
            res = await client.get(url)
            res.raise_for_status()
            if not res.headers.get("content-type", "").startswith("image/"):
                raise RuntimeError("Pollinations did not return an image.")
            _save_verified_png(res.content, dest_path)
        return dest_path, f"Pollinations ({model})"

    # Free anonymous tier: honor 45s per-IP cooldown cleanly
    for attempt in range(2):
        remaining = _pollinations_next_ready_ts - time.monotonic()
        if remaining > 0.2:
            if not wait_for_cooldown:
                raise _PollinationsCooldownError(remaining)
            await asyncio.sleep(remaining)

        url = (
            f"https://image.pollinations.ai/prompt/{encoded}"
            f"?width={w}&height={h}&model={urllib.parse.quote(model)}&seed={seed}&nologo=true"
        )
        async with httpx.AsyncClient(timeout=90.0, follow_redirects=True) as client:
            res = await client.get(url)

        if res.status_code == 402 or res.status_code == 429:
            retry_sec = _parse_retry_after_seconds(res.text)
            _pollinations_next_ready_ts = time.monotonic() + retry_sec
            if not wait_for_cooldown or attempt >= 1:
                raise _PollinationsCooldownError(retry_sec)
            await asyncio.sleep(retry_sec)
            continue

        res.raise_for_status()
        if not res.headers.get("content-type", "").startswith("image/"):
            raise RuntimeError("Pollinations did not return an image.")
        _save_verified_png(res.content, dest_path)
        _pollinations_next_ready_ts = time.monotonic() + POLLINATIONS_FREE_COOLDOWN_SEC
        return dest_path, f"Pollinations ({model})"

    raise _PollinationsCooldownError(POLLINATIONS_FREE_COOLDOWN_SEC)


async def _generate_cloudflare_image(
    prompt: str,
    aspect_ratio: AspectPreset,
    ai: AISettings,
    dest_path: Path,
    seed: int,
) -> tuple[Path, str]:
    global _cloudflare_backoff_until_ts

    account_id = (ai.cf_account_id or "").strip()
    api_token = (ai.cf_api_token or "").strip()
    if not account_id or not api_token:
        raise ValueError("Enter your Cloudflare Account ID and Workers AI API Token in AI Models.")

    cf_model = (
        ai.image_model
        if ai.image_provider == "cloudflare" and (ai.image_model or "").strip()
        else (ai.cf_model or "@cf/black-forest-labs/flux-1-schnell").strip()
    )
    validate_model_for_role("cloudflare", cf_model, "image")

    w, h = aspect_to_image_size(aspect_ratio)
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{cf_model}"
    headers = {
        "Authorization": f"Bearer {api_token}",
        "Content-Type": "application/json",
    }

    if "flux" in cf_model.lower():
        payload = {"prompt": prompt[:2000], "steps": 4}
    else:
        # SDXL / SDXL-Lightning accept explicit width/height (multiples of 64, <=1024)
        cf_w = max(512, min(1024, (w // 64) * 64))
        cf_h = max(512, min(1024, (h // 64) * 64))
        payload = {"prompt": prompt[:2000], "width": cf_w, "height": cf_h}

    try:
        async with httpx.AsyncClient(timeout=90.0) as client:
            res = await client.post(url, headers=headers, json=payload)
            if res.status_code in (401, 403, 429) or res.status_code >= 500:
                _cloudflare_backoff_until_ts = time.monotonic() + CLOUDFLARE_ERROR_BACKOFF_SEC
            _raise_friendly_http_error(res, "Cloudflare Workers AI")

            ctype = res.headers.get("content-type", "").lower()
            if ctype.startswith("image/"):
                raw = res.content
            else:
                body = res.json()
                b64 = (body.get("result") or {}).get("image")
                if not b64:
                    raise RuntimeError(f"Cloudflare Workers AI returned no image data: {str(body)[:180]}")
                raw = base64.b64decode(b64)
        _save_verified_png(raw, dest_path)
        _cloudflare_backoff_until_ts = 0.0
        short_lbl = cf_model.split("/")[-1]
        return dest_path, f"Cloudflare ({short_lbl})"
    except Exception:
        if _cloudflare_backoff_until_ts <= time.monotonic():
            _cloudflare_backoff_until_ts = time.monotonic() + CLOUDFLARE_ERROR_BACKOFF_SEC
        raise


async def _generate_smart_dual_image(
    prompt: str,
    aspect_ratio: AspectPreset,
    ai: AISettings,
    dest_path: Path,
    seed: int,
    prefer: Literal["auto", "pollinations", "cloudflare"] = "auto",
) -> tuple[Path, str]:
    """
    Coordinate Pollinations + Cloudflare Workers AI seamlessly:
      - Uses Cloudflare immediately while Pollinations is in its 45s free cooldown.
      - Uses Pollinations when ready (saving daily Cloudflare Neurons) or if Cloudflare is unconfigured/out of quota.
      - Automatically fails over from either provider to the other if one errors!
    """
    now = time.monotonic()
    cf_configured = _has_cloudflare_creds(ai)
    cf_healthy = cf_configured and (now >= _cloudflare_backoff_until_ts)
    pol_ready_now = bool(_get_pollinations_key(ai)) or (now >= _pollinations_next_ready_ts)

    async def _try_cf_then_pol() -> tuple[Path, str]:
        try:
            return await _generate_cloudflare_image(prompt, aspect_ratio, ai, dest_path, seed)
        except Exception as cf_err:
            try:
                return await _generate_pollinations_image(
                    prompt, aspect_ratio, ai, dest_path, seed, wait_for_cooldown=True
                )
            except Exception as pol_err:
                raise RuntimeError(f"Cloudflare failed ({cf_err}) and Pollinations fallback failed ({pol_err})")

    # Decide primary order
    if prefer == "cloudflare":
        if cf_configured:
            return await _try_cf_then_pol()
        return await _generate_pollinations_image(
            prompt, aspect_ratio, ai, dest_path, seed, wait_for_cooldown=True
        )

    # prefer == "auto" or "pollinations":
    if pol_ready_now:
        try:
            return await _generate_pollinations_image(
                prompt, aspect_ratio, ai, dest_path, seed, wait_for_cooldown=False
            )
        except Exception as pol_err:
            if cf_configured:
                try:
                    return await _generate_cloudflare_image(prompt, aspect_ratio, ai, dest_path, seed)
                except Exception:
                    pass
            # If Pollinations only hit cooldown and CF isn't usable, wait out cooldown cleanly!
            if isinstance(pol_err, _PollinationsCooldownError):
                return await _generate_pollinations_image(
                    prompt, aspect_ratio, ai, dest_path, seed, wait_for_cooldown=True
                )
            raise

    # Pollinations is currently in cooldown!
    if cf_healthy:
        return await _try_cf_then_pol()

    # Neither Cloudflare healthy nor Pollinations immediate -> wait out Pollinations cooldown cleanly
    return await _generate_pollinations_image(
        prompt, aspect_ratio, ai, dest_path, seed, wait_for_cooldown=True
    )


async def generate_image_file(
    prompt: str,
    aspect_ratio: AspectPreset,
    ai: AISettings,
    dest_path: Path,
    seed: int = 42,
    references: list[Path] | None = None,
) -> tuple[Path, str]:
    """
    Generate a single scene image using the configured image-capable provider.
    Gemini image and GPT Image models also look at the characters' reference portraits.
    """
    portraits = [_reference_png(p) for p in (references or [])[:3]]
    validate_model_for_role(ai.image_provider, ai.image_model, "image")
    w, h = aspect_to_image_size(aspect_ratio)

    if ai.image_provider == "auto_free":
        return await _generate_smart_dual_image(prompt, aspect_ratio, ai, dest_path, seed, prefer="auto")

    if ai.image_provider == "pollinations":
        return await _generate_smart_dual_image(prompt, aspect_ratio, ai, dest_path, seed, prefer="pollinations")

    if ai.image_provider == "cloudflare":
        return await _generate_smart_dual_image(prompt, aspect_ratio, ai, dest_path, seed, prefer="cloudflare")

    if ai.image_provider == "gemini_image":
        if not ai.image_api_key.strip():
            raise ValueError("Enter your Gemini API key in AI Models to generate images with Gemini/Imagen.")
        key = ai.image_api_key.strip()
        if "imagen" in ai.image_model.lower():
            aspect_map = {"16:9": "16:9", "9:16": "9:16", "1:1": "1:1", "4:5": "3:4", "auto": "16:9"}
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{ai.image_model}:predict"
            payload = {
                "instances": [{"prompt": prompt}],
                "parameters": {"sampleCount": 1, "aspectRatio": aspect_map.get(aspect_ratio, "16:9")},
            }
            async with httpx.AsyncClient(timeout=90.0) as client:
                res = await client.post(url, params={"key": key}, json=payload)
                _raise_friendly_http_error(res, "Google Imagen")
                preds = res.json().get("predictions") or []
            if not preds or not preds[0].get("bytesBase64Encoded"):
                raise RuntimeError("Imagen returned no image bytes.")
            raw = base64.b64decode(preds[0]["bytesBase64Encoded"])
            _save_verified_png(raw, dest_path)
            return dest_path, f"Google {ai.image_model}"
        else:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{ai.image_model}:generateContent"
            payload = {
                "contents": [{"parts": [
                    {"text": f"{_REFERENCE_NOTE if portraits else ''}Generate a high-quality illustration ({w}x{h}): {prompt}"},
                    *({"inlineData": {"mimeType": "image/png", "data": base64.b64encode(p).decode()}} for p in portraits),
                ]}],
                "generationConfig": {"responseModalities": ["IMAGE", "TEXT"]},
            }
            async with httpx.AsyncClient(timeout=90.0) as client:
                res = await client.post(url, params={"key": key}, json=payload)
                _raise_friendly_http_error(res, "Google Gemini Image")
                cands = res.json().get("candidates") or []
            for cand in cands:
                for part in (cand.get("content") or {}).get("parts") or []:
                    inline = part.get("inlineData") or part.get("inline_data")
                    if inline and inline.get("data"):
                        raw = base64.b64decode(inline["data"])
                        _save_verified_png(raw, dest_path)
                        return dest_path, f"Google {ai.image_model}"
            raise RuntimeError(f"Model '{ai.image_model}' did not return image data.")

    if ai.image_provider == "openai_image":
        url = (ai.image_base_url.strip() or "https://api.openai.com/v1").rstrip("/")
        headers = {"Content-Type": "application/json"}
        if ai.image_api_key.strip():
            headers["Authorization"] = f"Bearer {ai.image_api_key.strip()}"
        payload = {
            "model": ai.image_model,
            "prompt": prompt,
            "n": 1,
            "size": aspect_to_openai_size(aspect_ratio),
        }
        if "dall-e" in ai.image_model.lower():
            payload["response_format"] = "b64_json"
        async with httpx.AsyncClient(timeout=90.0) as client:
            if portraits and "gpt-image" in ai.image_model.lower():
                res = await client.post(
                    f"{url}/images/edits",
                    headers={k: v for k, v in headers.items() if k != "Content-Type"},
                    data={**payload, "n": "1", "prompt": _REFERENCE_NOTE + prompt},
                    files=[("image[]", (f"ref{i}.png", p, "image/png")) for i, p in enumerate(portraits)],
                )
            else:
                res = await client.post(f"{url}/images/generations", headers=headers, json=payload)
            _raise_friendly_http_error(res, "OpenAI Image API")
            items = res.json().get("data") or []
            if not items:
                raise RuntimeError("Image API returned no images.")
            first = items[0]
            if first.get("b64_json"):
                raw = base64.b64decode(first["b64_json"])
            elif first.get("url"):
                img_res = await client.get(first["url"])
                img_res.raise_for_status()
                raw = img_res.content
            else:
                raise RuntimeError("Image API response contained neither b64_json nor url.")
        _save_verified_png(raw, dest_path)
        return dest_path, f"OpenAI ({ai.image_model})"

    if ai.image_provider == "huggingface":
        if not ai.image_api_key.strip():
            raise ValueError("Enter a HuggingFace token (hf_...) in AI Models to use HuggingFace Image Inference.")
        url = f"https://router.huggingface.co/hf-inference/models/{ai.image_model}"
        headers = {"Authorization": f"Bearer {ai.image_api_key.strip()}"}
        payload = {"inputs": prompt, "parameters": {"width": w, "height": h}}
        async with httpx.AsyncClient(timeout=120.0) as client:
            res = await client.post(url, headers=headers, json=payload)
            _raise_friendly_http_error(res, "HuggingFace Image API")
            _save_verified_png(res.content, dest_path)
        return dest_path, f"HuggingFace ({ai.image_model})"

    if ai.image_provider == "a1111":
        url = (ai.image_base_url.strip() or "http://127.0.0.1:7860").rstrip("/")
        payload = {
            "prompt": prompt,
            "negative_prompt": "text, watermark, speech bubble, blurry, low quality, deformed hands",
            "width": min(w, 1024),
            "height": min(h, 1024),
            "steps": 22,
            "cfg_scale": 6.5,
            "seed": seed,
        }
        if ai.image_model:
            payload["override_settings"] = {"sd_model_checkpoint": ai.image_model}
        async with httpx.AsyncClient(timeout=180.0) as client:
            res = await client.post(f"{url}/sdapi/v1/txt2img", json=payload)
            res.raise_for_status()
            images = res.json().get("images") or []
        if not images:
            raise RuntimeError("Local WebUI returned no images.")
        raw = base64.b64decode(images[0].split(",", 1)[-1])
        _save_verified_png(raw, dest_path)
        return dest_path, f"Local WebUI ({ai.image_model})"

    raise ValueError(f"Unsupported image provider: {ai.image_provider}")
