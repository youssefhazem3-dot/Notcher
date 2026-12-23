from __future__ import annotations

import asyncio
import random
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException

from backend.models import (
    DiscoverModelsRequest,
    DiscoverModelsResponse,
    GenerateSceneImageRequest,
    GenerateSceneImageResponse,
    PickEffectsRequest,
    PickEffectsResponse,
    PlanScenesRequest,
    PlanScenesResponse,
)
from backend.services.ai_providers import discover_models, generate_image_file
from backend.services.ai_scenes import plan_scenes_for_chapter, with_character_looks
from backend.services.effects_director import pick_effects
from backend.services.projects import media_dir
from backend.services.script import DirectionProblem
from backend.services.video_probe import is_image_path, probe_video_info

router = APIRouter(prefix="/ai", tags=["ai"])

GENERATED_SCENES_DIR = Path(tempfile.gettempdir()) / "notcher_generated_scenes"
GENERATED_SCENES_DIR.mkdir(parents=True, exist_ok=True)


@router.post("/discover-models", response_model=DiscoverModelsResponse)
async def ai_discover_models(req: DiscoverModelsRequest) -> DiscoverModelsResponse:
    try:
        return await discover_models(
            role=req.role,
            provider=req.provider,
            base_url=req.base_url,
            api_key=req.api_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.post("/pick-effects", response_model=PickEffectsResponse)
async def ai_pick_effects(req: PickEffectsRequest) -> PickEffectsResponse:
    if not req.ai.enabled or req.ai.text_provider == "builtin":
        raise HTTPException(status_code=400, detail="Choose a Story Brain under AI Studio > AI Models first.")
    try:
        return PickEffectsResponse(picks=await pick_effects(req.pictures, req.before, req.ai))
    except DirectionProblem as exc:
        return PickEffectsResponse(problem=exc.kind, problem_reason=str(exc), retry_after=exc.retry_after)


@router.post("/plan-scenes", response_model=PlanScenesResponse)
async def ai_plan_scenes(req: PlanScenesRequest) -> PlanScenesResponse:
    if not req.ai.enabled:
        raise HTTPException(status_code=400, detail="AI features are disabled. Enable AI Features in the AI Studio tab to plan scenes.")
    try:
        return await plan_scenes_for_chapter(
            text=req.text,
            title=req.title,
            estimated_duration_sec=req.estimated_duration_sec,
            aspect_ratio=req.aspect_ratio,
            ai=req.ai,
            characters=req.characters,
            script=req.script,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Scene planning failed: {exc}")


@router.post("/generate-image", response_model=GenerateSceneImageResponse)
async def ai_generate_scene_image(req: GenerateSceneImageRequest) -> GenerateSceneImageResponse:
    if not req.ai.enabled:
        raise HTTPException(status_code=400, detail="AI features are disabled. Enable AI Features in the AI Studio tab to generate images.")
    try:
        safe_id = "".join(ch for ch in req.scene_id if ch.isalnum() or ch in "-_")[:24] or "scene"
        folder = media_dir(req.project_id, "images", GENERATED_SCENES_DIR)
        out_path = folder / f"{safe_id}_{uuid.uuid4().hex[:6]}.png"
        seed = req.seed or random.randint(1, 999_999)
        references = [
            Path(c.reference_image) for c in req.characters
            if c.reference_image and is_image_path(Path(c.reference_image)) and Path(c.reference_image).is_file()
        ]
        saved_path, provider_used = await generate_image_file(
            prompt=with_character_looks(req.prompt, req.characters),
            aspect_ratio=req.aspect_ratio,
            ai=req.ai,
            dest_path=out_path,
            seed=seed,
            references=references,
        )
        info = await asyncio.to_thread(probe_video_info, str(saved_path))
        return GenerateSceneImageResponse(
            scene_id=req.scene_id,
            image_info=info,
            provider_used=provider_used,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Image generation failed: {exc}")
