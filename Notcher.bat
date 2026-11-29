@echo off
setlocal
cd /d "%~dp0"

REM 1) Prefer bundled portable Python runtime if present (zero-install portable edition)
if exist "python_embed\pythonw.exe" (
    start "" "python_embed\pythonw.exe" -m backend.main --open-app --auto-exit
    exit /b 0
)

REM 2) Use existing local virtual environment
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m backend.main --open-app --auto-exit
    exit /b 0
)

REM 3) First-time auto-setup using system Python (if shared without .venv or python_embed)
where python >nul 2>nul
if errorlevel 1 (
    echo [Notcher] Python 3.10+ was not found on this PC.
    echo Please install Python from https://www.python.org/downloads/ (check "Add Python to PATH")
    echo or use the Notcher-Portable-Win11.zip bundle.
    pause
    exit /b 1
)

echo [Notcher] First-time setup: creating local Python environment...
python -m venv .venv
if errorlevel 1 (
    echo [Notcher] Failed to create virtual environment.
    pause
    exit /b 1
)

echo [Notcher] Installing dependencies (one-time)...
".venv\Scripts\pip.exe" install --upgrade pip -q
".venv\Scripts\pip.exe" install -r requirements.txt -q
if errorlevel 1 (
    echo [Notcher] Dependency installation failed. Check your internet connection and try again.
    pause
    exit /b 1
)

start "" ".venv\Scripts\pythonw.exe" -m backend.main --open-app --auto-exit
exit /b 0
