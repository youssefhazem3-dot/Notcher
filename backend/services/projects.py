"""One saved project per novel: its chapters, cast, scenes and generated images."""
from __future__ import annotations

import json
import re
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from backend.services.config_store import PROJECT_ROOT

PROJECTS_DIR = PROJECT_ROOT / "projects"
_ID_RE = re.compile(r"[a-z0-9]{12}")
_lock = threading.Lock()


def project_dir(project_id: str) -> Path:
    if not _ID_RE.fullmatch(project_id or ""):
        raise ValueError("Invalid project id")
    return PROJECTS_DIR / project_id


def media_dir(project_id: str, kind: str, fallback: Path) -> Path:
    """Where a project keeps its own images and dropped files, so they outlive the temp folder."""
    if project_id and (project_dir(project_id) / "project.json").exists():
        fallback = project_dir(project_id) / kind
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def _write(project: dict[str, Any]) -> dict[str, Any]:
    folder = project_dir(project["id"])
    folder.mkdir(parents=True, exist_ok=True)
    target, temp = folder / "project.json", folder / "project.json.tmp"
    temp.write_text(json.dumps(project, ensure_ascii=False), encoding="utf-8")
    if target.exists():
        shutil.copyfile(target, folder / "project.backup.json")
    temp.replace(target)
    return project


def load_project(project_id: str) -> dict[str, Any]:
    folder = project_dir(project_id)
    for name in ("project.json", "project.backup.json"):
        try:
            data = json.loads((folder / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("id") == project_id:
            return data
    raise FileNotFoundError("Project not found")


def create_project(name: str, data: dict[str, Any]) -> dict[str, Any]:
    now = time.time()
    with _lock:
        return _write({**data, "id": uuid.uuid4().hex[:12], "name": name.strip()[:120] or "Untitled novel",
                       "created": now, "updated": now})


def save_project(project_id: str, data: dict[str, Any]) -> dict[str, Any]:
    with _lock:
        existing = load_project(project_id)
        return _write({**existing, **data, "id": project_id, "created": existing.get("created"),
                       "updated": time.time()})


def list_projects() -> list[dict[str, Any]]:
    found = []
    for folder in PROJECTS_DIR.iterdir() if PROJECTS_DIR.exists() else []:
        try:
            data = load_project(folder.name)
        except (ValueError, FileNotFoundError):
            continue
        found.append({"id": data["id"], "name": data.get("name") or "Untitled novel",
                      "updated": data.get("updated") or 0, "chapters": len(data.get("chapters") or [])})
    return sorted(found, key=lambda p: p["updated"], reverse=True)


def trash_project(project_id: str) -> None:
    """Move a project to projects/.trash instead of destroying it."""
    with _lock:
        source = project_dir(project_id)
        if not source.exists():
            raise FileNotFoundError("Project not found")
        trash = PROJECTS_DIR / ".trash"
        trash.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(trash / f"{project_id}-{int(time.time())}"))
