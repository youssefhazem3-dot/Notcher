from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

from backend.services.config_store import load_config, save_config


def suggest_filename(chapter_text: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9\s]+", "", chapter_text or "").strip()
    words = cleaned.split()[:5]
    if words:
        slug = "_".join(words).lower()[:48]
        return f"{slug}.mp4"
    return f"notcher_{datetime.now().strftime('%Y%m%d_%H%M')}.mp4"


def _run_powershell_dialog(mode: str, initial_dir: str, initial_file: str) -> str | list[str]:
    """Fallback native Windows Explorer Open/Save dialog via built-in .NET WinForms (works in Embeddable Python without tkinter)."""
    init_dir = (initial_dir or str(Path.home() / "Videos")).replace("'", "''")
    init_file = (initial_file or "notcher_video.mp4").replace("'", "''")

    if mode == "open_media":
        ps_script = f"""
Add-Type -AssemblyName System.Windows.Forms
$owner = New-Object System.Windows.Forms.Form
$owner.TopMost = $true
$dlg = New-Object System.Windows.Forms.OpenFileDialog
$dlg.Title = 'Attach Background Videos or Images'
$dlg.InitialDirectory = '{init_dir}'
$dlg.Multiselect = $true
$dlg.Filter = 'Videos & Images (*.mp4;*.mov;*.mkv;*.webm;*.avi;*.m4v;*.png;*.jpg;*.jpeg;*.webp;*.bmp)|*.mp4;*.mov;*.mkv;*.webm;*.avi;*.m4v;*.png;*.jpg;*.jpeg;*.webp;*.bmp|Image Files (*.png;*.jpg;*.jpeg;*.webp;*.bmp)|*.png;*.jpg;*.jpeg;*.webp;*.bmp|Video Files (*.mp4;*.mov;*.mkv;*.webm;*.avi;*.m4v)|*.mp4;*.mov;*.mkv;*.webm;*.avi;*.m4v|All Files (*.*)|*.*'
$result = $dlg.ShowDialog($owner)
$owner.Dispose()
if ($result -eq [System.Windows.Forms.DialogResult]::OK) {{ $dlg.FileNames | ForEach-Object {{ Write-Output $_ }} }}
"""
    elif mode == "open_video":
        ps_script = f"""
Add-Type -AssemblyName System.Windows.Forms
$owner = New-Object System.Windows.Forms.Form
$owner.TopMost = $true
$dlg = New-Object System.Windows.Forms.OpenFileDialog
$dlg.Title = 'Attach Background Video'
$dlg.InitialDirectory = '{init_dir}'
$dlg.Filter = 'Video Files (*.mp4;*.mov;*.mkv;*.webm;*.avi;*.m4v)|*.mp4;*.mov;*.mkv;*.webm;*.avi;*.m4v|All Files (*.*)|*.*'
$result = $dlg.ShowDialog($owner)
$owner.Dispose()
if ($result -eq [System.Windows.Forms.DialogResult]::OK) {{ Write-Output $dlg.FileName }}
"""
    else:
        ps_script = f"""
Add-Type -AssemblyName System.Windows.Forms
$owner = New-Object System.Windows.Forms.Form
$owner.TopMost = $true
$dlg = New-Object System.Windows.Forms.SaveFileDialog
$dlg.Title = 'Save Rendered Video As'
$dlg.InitialDirectory = '{init_dir}'
$dlg.FileName = '{init_file}'
$dlg.DefaultExt = 'mp4'
$dlg.Filter = 'MP4 Video (*.mp4)|*.mp4'
$result = $dlg.ShowDialog($owner)
$owner.Dispose()
if ($result -eq [System.Windows.Forms.DialogResult]::OK) {{ Write-Output $dlg.FileName }}
"""
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    res = subprocess.run(
        ["powershell", "-NoProfile", "-STA", "-WindowStyle", "Hidden", "-Command", ps_script],
        capture_output=True,
        text=True,
        creationflags=creationflags,
    )
    if res.returncode != 0:
        return [] if mode == "open_media" else ""
    lines = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
    if mode == "open_media":
        return lines
    return lines[-1] if lines else ""


def _run_tk_dialog_cli(mode: str, initial_dir: str, initial_file: str) -> None:
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError:
        selected = _run_powershell_dialog(mode, initial_dir, initial_file)
        if mode == "open_media":
            print(json.dumps({"paths": selected if isinstance(selected, list) else []}))
        else:
            print(json.dumps({"path": selected or None}))
        return

    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
    root.update()

    if mode == "open_media":
        selected_many = filedialog.askopenfilenames(
            parent=root,
            title="Attach Background Videos or Images",
            initialdir=initial_dir or str(Path.home() / "Videos"),
            filetypes=[
                ("Videos & Images", "*.mp4 *.mov *.mkv *.webm *.avi *.m4v *.png *.jpg *.jpeg *.webp *.bmp"),
                ("Image Files", "*.png *.jpg *.jpeg *.webp *.bmp"),
                ("Video Files", "*.mp4 *.mov *.mkv *.webm *.avi *.m4v"),
                ("All Files", "*.*"),
            ],
        )
        root.destroy()
        paths = [str(p) for p in selected_many] if selected_many else []
        print(json.dumps({"paths": paths}))
        return

    selected = ""
    if mode == "open_video":
        selected = filedialog.askopenfilename(
            parent=root,
            title="Attach Background Video",
            initialdir=initial_dir or str(Path.home() / "Videos"),
            filetypes=[
                ("Video Files", "*.mp4 *.mov *.mkv *.webm *.avi *.m4v"),
                ("All Files", "*.*"),
            ],
        )
    elif mode == "save_mp4":
        selected = filedialog.asksaveasfilename(
            parent=root,
            title="Save Rendered Video As",
            initialdir=initial_dir or str(Path.home() / "Videos"),
            initialfile=initial_file or "notcher_video.mp4",
            defaultextension=".mp4",
            filetypes=[("MP4 Video", "*.mp4")],
        )

    root.destroy()
    print(json.dumps({"path": selected or None}))


async def _invoke_dialog_subprocess(
    mode: str,
    initial_dir: Optional[str] = None,
    initial_file: Optional[str] = None,
) -> dict:
    project_root = str(Path(__file__).resolve().parents[2])
    cmd = [
        sys.executable,
        "-m",
        "backend.services.native_dialogs",
        "--mode",
        mode,
        "--initial-dir",
        initial_dir or "",
        "--initial-file",
        initial_file or "",
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=project_root,
        creationflags=creationflags,
    )
    stdout, _ = await proc.communicate()
    if proc.returncode != 0:
        return {}
    try:
        lines = [ln.strip() for ln in stdout.decode("utf-8", errors="replace").splitlines() if ln.strip()]
        if not lines:
            return {}
        return json.loads(lines[-1])
    except Exception:
        return {}


async def pick_background_media() -> list[str]:
    cfg = load_config()
    initial_dir = cfg.get("last_video_dir")
    if initial_dir and not Path(initial_dir).exists():
        initial_dir = None
    payload = await _invoke_dialog_subprocess("open_media", initial_dir=initial_dir)
    paths = [p for p in (payload.get("paths") or []) if isinstance(p, str) and p.strip()]
    if paths:
        save_config({"last_video_dir": str(Path(paths[0]).parent)})
    return paths


async def pick_background_video() -> Optional[str]:
    cfg = load_config()
    initial_dir = cfg.get("last_video_dir")
    if initial_dir and not Path(initial_dir).exists():
        initial_dir = None
    payload = await _invoke_dialog_subprocess("open_video", initial_dir=initial_dir)
    path = payload.get("path") or None
    if path:
        save_config({"last_video_dir": str(Path(path).parent)})
    return path


async def pick_save_mp4_path(chapter_text: str = "") -> Optional[str]:
    cfg = load_config()
    initial_dir = cfg.get("last_save_dir")
    if initial_dir and not Path(initial_dir).exists():
        initial_dir = None
    suggested = suggest_filename(chapter_text)
    payload = await _invoke_dialog_subprocess("save_mp4", initial_dir=initial_dir, initial_file=suggested)
    path = payload.get("path") or None
    if path:
        if not path.lower().endswith(".mp4"):
            path = f"{path}.mp4"
        save_config({"last_save_dir": str(Path(path).parent)})
    return path


def open_in_explorer(path: str) -> bool:
    target = Path(path)
    if not target.exists():
        return False
    try:
        if target.is_dir():
            os.startfile(str(target))
        else:
            subprocess.Popen(["explorer", "/select,", str(target)])
        return True
    except Exception:
        return False


def open_file_default(path: str) -> bool:
    target = Path(path)
    if not target.exists():
        return False
    try:
        os.startfile(str(target))
        return True
    except Exception:
        return False


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", required=True, choices=["open_media", "open_video", "save_mp4"])
    parser.add_argument("--initial-dir", default="")
    parser.add_argument("--initial-file", default="")
    args = parser.parse_args()
    _run_tk_dialog_cli(args.mode, args.initial_dir, args.initial_file)
