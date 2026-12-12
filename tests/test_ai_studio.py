from __future__ import annotations

import asyncio
import time
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import app
from backend.models import AISettings
from backend.services import ai_providers
from backend.services.ai_providers import (
    _PollinationsCooldownError,
    generate_image_file,
    is_model_compatible_for_role,
    reset_provider_cooldowns,
)
from backend.services.ai_scenes import plan_scenes_offline


def test_strict_capability_filtering_blocks_wrong_models():
    # Text-only LLMs must be blocked in Image Generation slots
    for bad_img_provider, bad_model in [
        ("gemini_image", "gemini-2.5-flash"),
        ("gemini_image", "gemini-2.5-pro"),
        ("openai_image", "gpt-4o"),
        ("openai_image", "llama3.2"),
        ("openai_image", "qwen2.5:7b"),
        ("openai_image", "deepseek-r1"),
        ("pollinations", "gpt-4o"),
        ("a1111", "llama3.2:latest"),
        ("huggingface", "nomic-embed-text"),
    ]:
        ok, reason = is_model_compatible_for_role(bad_img_provider, bad_model, "image")
        assert not ok, f"Expected {bad_model} to be rejected for image slot on {bad_img_provider}"
        assert reason

    # Image / embedding / audio models must be blocked in Story Brain (Text) slots
    for bad_txt_provider, bad_model in [
        ("ollama", "nomic-embed-text"),
        ("ollama", "mxbai-embed-large"),
        ("openai_compat", "dall-e-3"),
        ("openai_compat", "gpt-image-1"),
        ("openai_compat", "whisper-1"),
        ("openai_compat", "tts-1"),
        ("gemini", "imagen-3.0-generate-002"),
        ("gemini", "gemini-2.5-flash-image-preview"),
    ]:
        ok, reason = is_model_compatible_for_role(bad_txt_provider, bad_model, "text")
        assert not ok, f"Expected {bad_model} to be rejected for text slot on {bad_txt_provider}"
        assert reason

    # Valid models in proper slots pass cleanly
    assert is_model_compatible_for_role("ollama", "qwen2.5:3b", "text")[0]
    assert is_model_compatible_for_role("gemini", "gemini-2.5-flash", "text")[0]
    assert is_model_compatible_for_role("openai_compat", "gpt-4o-mini", "text")[0]
    assert is_model_compatible_for_role("pollinations", "flux", "image")[0]
    assert is_model_compatible_for_role("gemini_image", "imagen-3.0-generate-002", "image")[0]
    assert is_model_compatible_for_role("gemini_image", "gemini-2.5-flash-image-preview", "image")[0]
    assert is_model_compatible_for_role("openai_image", "gpt-image-1", "image")[0]


def test_smart_scene_director_groups_dialogue_and_caps_fight_beats():
    chapter = """
Meili: […Ah, my apo~logies.]

Anastasia: [Beatrice-chan, are ya alright? Ah wait, no, it ain’t propa’ of me to use a word like “Alright”.]

Beatrice: [Betty is completely fine, I suppose.]

Subaru: [Hey, don't scare us like that!]

Meili: [Hehe, I didn't mean to~]

△▼△▼△▼△

Suddenly, steel screamed as Julius lunged forward and clashed blades with the assassin!

Sparks exploded across the stone floor while magic lightning shattered the pillars.

He parried the second sword strike and leaped backward from the raging flames.

Another slash tore through the mist as the shield cracked under the brutal impact.

With one final roar, the blade struck true and ended the battle in a burst of light.
""".strip()

    ai = AISettings(
        text_provider="builtin",
        style_preset="anime_ln",
        custom_style="Re:Zero light novel color plate, moody dusk lighting",
    )
    res = plan_scenes_offline(chapter, "Corridor Clash", estimated_duration_sec=45.0, ai=ai)

    # Dialogue (5 lines) should stay consolidated into 1 single dialogue image,
    # and the 5-paragraph fight after △▼△ should become 2 key combat beats (total 3 scenes, NOT 10!)
    assert 2 <= len(res.scenes) <= 4, f"Expected smart paced 2-4 scenes, got {len(res.scenes)}"
    assert res.scenes[0].beat_type == "dialogue"
    assert res.scenes[0].paragraph_start == 0
    assert res.scenes[0].paragraph_end == 4  # All 5 dialogue lines held on 1 image!
    assert any(s.beat_type == "action" for s in res.scenes[1:])
    assert "Re:Zero light novel color plate" in res.scenes[0].prompt
    assert "Meili" in res.character_sheet


def test_ai_api_endpoints_and_capability_enforcement():
    client = TestClient(app)

    # 1) Discover built-in text & free image models
    r_txt = client.post("/api/ai/discover-models", json={"role": "text", "provider": "builtin"})
    assert r_txt.status_code == 200
    assert len(r_txt.json()["models"]) == 1

    r_img = client.post("/api/ai/discover-models", json={"role": "image", "provider": "pollinations"})
    assert r_img.status_code == 200
    assert any(m["id"] == "flux" for m in r_img.json()["models"])

    # 2) Plan scenes endpoint works offline out of the box
    r_plan = client.post(
        "/api/ai/plan-scenes",
        json={
            "title": "Test",
            "text": "Meili: […Ah, my apo~logies.]\n\nSubaru: [Wait right there!]",
            "estimated_duration_sec": 12.0,
            "aspect_ratio": "16:9",
            "ai": {"text_provider": "builtin", "style_preset": "custom", "custom_style": "oil painting"},
        },
    )
    assert r_plan.status_code == 200
    planned = r_plan.json()
    assert len(planned["scenes"]) == 1
    assert "oil painting" in planned["scenes"][0]["prompt"]

    # 3) Trying to generate an image with a text-only LLM must be rejected with HTTP 400!
    r_bad = client.post(
        "/api/ai/generate-image",
        json={
            "scene_id": "sc-1",
            "prompt": "A quiet moonlit hall",
            "aspect_ratio": "16:9",
            "ai": {
                "image_provider": "gemini_image",
                "image_model": "gemini-2.5-flash",
                "image_api_key": "dummy",
            },
        },
    )
    assert r_bad.status_code == 400
    assert "text-only" in r_bad.json()["detail"].lower()

    # 4) When AI features are disabled, AI endpoints cleanly refuse to run
    r_off = client.post(
        "/api/ai/plan-scenes",
        json={
            "title": "Test",
            "text": "Hello world.",
            "estimated_duration_sec": 8.0,
            "aspect_ratio": "16:9",
            "ai": {"enabled": False},
        },
    )
    assert r_off.status_code == 400
    assert "disabled" in r_off.json()["detail"].lower()


def test_cloudflare_capability_and_dual_provider_failover(monkeypatch, tmp_path: Path):
    """
    Verify:
      1) Cloudflare blocks text-only LLMs (@cf/meta/llama-3.1-8b-instruct) in the image slot.
      2) While Pollinations is in 45s cooldown, Cloudflare immediately serves the next scene.
      3) If Cloudflare fails (e.g. daily limit), it seamlessly falls back to Pollinations.
      4) If Pollinations fails/cools down while Cloudflare is configured, Cloudflare takes over immediately.
    """
    assert not is_model_compatible_for_role("cloudflare", "@cf/meta/llama-3.1-8b-instruct", "image")[0]
    assert is_model_compatible_for_role("cloudflare", "@cf/black-forest-labs/flux-1-schnell", "image")[0]

    reset_provider_cooldowns()
    calls: list[str] = []

    async def fake_pollinations(prompt, aspect_ratio, ai, dest_path, seed, wait_for_cooldown=True):
        calls.append(f"pollinations(wait={wait_for_cooldown})")
        ai_providers._pollinations_next_ready_ts = time.monotonic() + 45.0
        dest_path.write_bytes(b"png")
        return dest_path, "Pollinations (flux)"

    async def fake_cloudflare(prompt, aspect_ratio, ai, dest_path, seed):
        calls.append("cloudflare")
        dest_path.write_bytes(b"png")
        return dest_path, "Cloudflare (flux-1-schnell)"

    monkeypatch.setattr(ai_providers, "_generate_pollinations_image", fake_pollinations)
    monkeypatch.setattr(ai_providers, "_generate_cloudflare_image", fake_cloudflare)

    dual_ai = AISettings(
        image_provider="auto_free",
        image_model="flux",
        cf_account_id="acct123",
        cf_api_token="tok123",
        cf_model="@cf/black-forest-labs/flux-1-schnell",
    )

    # Scene 1: Pollinations is ready -> uses Pollinations (entering 45s cooldown)
    _, prov1 = asyncio.run(generate_image_file("Scene 1", "16:9", dual_ai, tmp_path / "s1.png"))
    assert "Pollinations" in prov1

    # Scene 2: Pollinations is cooling down -> immediately routes to Cloudflare with 0 wait!
    _, prov2 = asyncio.run(generate_image_file("Scene 2", "16:9", dual_ai, tmp_path / "s2.png"))
    assert "Cloudflare" in prov2

    # Scene 3: Simulate Cloudflare quota failure -> automatically fails over to Pollinations!
    async def failing_cloudflare(*args, **kwargs):
        calls.append("cloudflare_fail")
        raise RuntimeError("Cloudflare 429 daily Neurons exhausted")

    monkeypatch.setattr(ai_providers, "_generate_cloudflare_image", failing_cloudflare)
    _, prov3 = asyncio.run(generate_image_file("Scene 3", "16:9", dual_ai, tmp_path / "s3.png"))
    assert "Pollinations" in prov3

    # Scene 4: Simulate Pollinations 402 cooldown while Cloudflare is working -> Cloudflare takes over immediately!
    reset_provider_cooldowns()

    async def cooldown_pollinations(prompt, aspect_ratio, ai, dest_path, seed, wait_for_cooldown=True):
        if not wait_for_cooldown:
            raise _PollinationsCooldownError(35.0)
        dest_path.write_bytes(b"png")
        return dest_path, "Pollinations (flux)"

    monkeypatch.setattr(ai_providers, "_generate_pollinations_image", cooldown_pollinations)
    monkeypatch.setattr(ai_providers, "_generate_cloudflare_image", fake_cloudflare)
    _, prov4 = asyncio.run(generate_image_file("Scene 4", "16:9", dual_ai, tmp_path / "s4.png"))
    assert "Cloudflare" in prov4
    reset_provider_cooldowns()
