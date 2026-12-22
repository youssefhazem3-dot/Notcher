from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.routers import ai, media, narration, projects, render, system, voices
from backend.services.ffmpeg_locator import FONTS_DIR, PROJECT_ROOT
from backend.services.renderer import render_manager

FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"

app = FastAPI(title="Notcher", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    # Only this machine: the API can read files and holds the user's API keys
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(system.router, prefix="/api")
app.include_router(voices.router, prefix="/api")
app.include_router(media.router, prefix="/api")
app.include_router(render.router, prefix="/api")
app.include_router(ai.router, prefix="/api")
app.include_router(narration.router, prefix="/api")
app.include_router(projects.router, prefix="/api")

if FONTS_DIR.exists():
    app.mount("/assets/fonts", StaticFiles(directory=str(FONTS_DIR)), name="fonts")

# WebSocket-based lifecycle tracking: immune to browser background timer throttling
_active_ws_clients: int = 0
_ever_connected: bool = False
_last_disconnect_ts: float = time.monotonic()
_startup_ts: float = time.monotonic()


@app.websocket("/api/lifecycle/ws")
async def lifecycle_ws(ws: WebSocket) -> None:
    global _active_ws_clients, _ever_connected, _last_disconnect_ts
    await ws.accept()
    _active_ws_clients += 1
    _ever_connected = True
    try:
        while True:
            await ws.receive_text()
    except (WebSocketDisconnect, Exception):
        pass
    finally:
        _active_ws_clients = max(0, _active_ws_clients - 1)
        _last_disconnect_ts = time.monotonic()


if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str):
        candidate = FRONTEND_DIST / full_path
        if full_path and full_path != "index.html" and candidate.exists() and candidate.is_file():
            return FileResponse(str(candidate))
        # Always ask for the page again, or the window keeps showing the version before an update
        return FileResponse(str(FRONTEND_DIST / "index.html"), headers={"Cache-Control": "no-cache"})


def find_free_port(preferred: int = 8765) -> int:
    for port in (preferred, *range(8766, 8795)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _find_chromium_app_browser() -> str | None:
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    return shutil.which("msedge") or shutil.which("chrome")


def _configure_clean_edge_profile(user_data_dir: Path) -> None:
    """Suppress Edge Copilot writing assistance, mini-menu, sidebar, and video enhance overlays."""
    default_dir = user_data_dir / "Default"
    default_dir.mkdir(parents=True, exist_ok=True)
    prefs_path = default_dir / "Preferences"
    prefs: dict = {}
    if prefs_path.exists():
        try:
            prefs = json.loads(prefs_path.read_text(encoding="utf-8"))
        except Exception:
            prefs = {}

    edge_cfg = prefs.setdefault("edge", {})
    if isinstance(edge_cfg, dict):
        edge_cfg["compose_inline_enabled"] = False
        edge_cfg["compose_enabled"] = False
        edge_cfg["writing_assistance_enabled"] = False
        edge_cfg["mini_menu_enabled"] = False
        edge_cfg["video_super_resolution_enabled"] = False
        edge_cfg["enhance_video_enabled"] = False
        edge_cfg["picture_in_picture_overlay_enabled"] = False
        edge_cfg["hub_sidebar_enabled"] = False

    browser_cfg = prefs.setdefault("browser", {})
    if isinstance(browser_cfg, dict):
        browser_cfg["show_hub_apps_tower"] = False

    spell_cfg = prefs.setdefault("spellcheck", {})
    if isinstance(spell_cfg, dict):
        spell_cfg["use_spelling_service"] = False

    try:
        prefs_path.write_text(json.dumps(prefs), encoding="utf-8")
    except Exception:
        pass


def _launch_app_window(url: str) -> None:
    # Wait briefly for uvicorn to bind
    for _ in range(40):
        try:
            with socket.create_connection(("127.0.0.1", int(url.rsplit(":", 1)[1])), timeout=0.2):
                break
        except OSError:
            time.sleep(0.1)

    browser = _find_chromium_app_browser()
    if browser:
        user_data_dir = Path(os.environ.get("LOCALAPPDATA", str(PROJECT_ROOT))) / "Notcher" / "AppProfile"
        user_data_dir.mkdir(parents=True, exist_ok=True)
        _configure_clean_edge_profile(user_data_dir)
        disabled_features = ",".join(
            [
                "msEdgeCompose",
                "msEdgeComposeInline",
                "msEdgeComposeOnSelection",
                "msEdgeVideoSuperResolution",
                "msEdgeVideoEnhance",
                "msEdgeHoverVideoControl",
                "msEdgeMiniMenu",
                "msEdgeSidebarV2",
                "msUndersideButton",
                "msEdgeDiscover",
                "msEdgeSplitScreen",
                "msEdgeWritingAssistance",
            ]
        )
        subprocess.Popen(
            [
                browser,
                f"--app={url}",
                "--window-size=1380,860",
                f"--user-data-dir={user_data_dir}",
                f"--disable-features={disabled_features}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-extensions",
                "--disable-sync",
                "--disable-component-extensions-with-background-pages",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        webbrowser.open(url)


def _has_active_renders() -> bool:
    return any(
        job.status.state in ("queued", "tts", "captions", "rendering")
        for job in render_manager.jobs.values()
    )


def _start_lifecycle_watchdog(server: uvicorn.Server) -> None:
    global _startup_ts
    _startup_ts = time.monotonic()

    def watch() -> None:
        while not server.should_exit:
            time.sleep(1.5)
            if _active_ws_clients > 0 or _has_active_renders():
                continue
            now = time.monotonic()
            # Give 6s grace after window closes (allows F5 reload), or 90s if browser never connected
            if _ever_connected and (now - _last_disconnect_ts) > 6.0:
                server.should_exit = True
                break
            if (not _ever_connected) and (now - _startup_ts) > 90.0:
                server.should_exit = True
                break

    t = threading.Thread(target=watch, daemon=True)
    t.start()


def _ensure_stdio_for_pythonw() -> None:
    """Under pythonw.exe on Windows, sys.stdout/sys.stderr are None, which crashes uvicorn's TTY logger."""
    if sys.stdout is None or sys.stderr is None:
        log_file = (PROJECT_ROOT / "notcher.log").open("w", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_file
        if sys.stderr is None:
            sys.stderr = log_file


def main() -> None:
    _ensure_stdio_for_pythonw()

    parser = argparse.ArgumentParser(description="Run Notcher local server")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open-app", action="store_true", help="Open standalone app window")
    parser.add_argument("--auto-exit", action="store_true", help="Shut down cleanly when app window closes")
    args = parser.parse_args()

    port = find_free_port(args.port)
    url = f"http://127.0.0.1:{port}"

    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        log_config=None,
        use_colors=False,
    )
    server = uvicorn.Server(config)

    if args.open_app:
        threading.Thread(target=_launch_app_window, args=(url,), daemon=True).start()

    if args.auto_exit:
        _start_lifecycle_watchdog(server)

    server.run()


if __name__ == "__main__":
    main()
