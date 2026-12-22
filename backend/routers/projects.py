from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from backend.services import projects
from backend.services.book_import import read_book

router = APIRouter(tags=["projects"])

MAX_BOOK_BYTES = 60 * 1024 * 1024


class CreateProjectRequest(BaseModel):
    name: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


async def _call(fn, *args):
    try:
        return await asyncio.to_thread(fn, *args)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not access the project folder: {exc}")


@router.get("/projects")
async def list_all() -> list[dict[str, Any]]:
    return await _call(projects.list_projects)


@router.post("/projects")
async def create(req: CreateProjectRequest) -> dict[str, Any]:
    return await _call(projects.create_project, req.name, req.data)


@router.get("/projects/{project_id}")
async def load(project_id: str) -> dict[str, Any]:
    return await _call(projects.load_project, project_id)


@router.put("/projects/{project_id}")
async def save(project_id: str, data: dict[str, Any]) -> dict[str, Any]:
    saved = await _call(projects.save_project, project_id, data)
    return {"id": project_id, "updated": saved["updated"]}


@router.delete("/projects/{project_id}")
async def delete(project_id: str) -> dict[str, bool]:
    await _call(projects.trash_project, project_id)
    return {"ok": True}


@router.post("/import/book")
async def import_book(file: UploadFile = File(...)) -> dict[str, Any]:
    data = await file.read(MAX_BOOK_BYTES + 1)
    if len(data) > MAX_BOOK_BYTES:
        raise HTTPException(status_code=400, detail="This file is larger than 60 MB.")
    title, chapters = await _call(read_book, file.filename or "book.txt", data)
    return {"title": title, "chapters": chapters}
