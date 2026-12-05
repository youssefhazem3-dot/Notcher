# Notcher

> A sleek, local Windows desktop studio for turning novel chapters into narrated MP4 videos with synced timed captions and looped, muted background footage.

![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0E0E10?style=flat-square&logo=windows)
![Python](https://img.shields.io/badge/Python-3.12-F59E0B?style=flat-square&logo=python&logoColor=white)
![React](https://img.shields.io/badge/React-19%20%2B%20Tailwind%204-38BDF8?style=flat-square&logo=react&logoColor=white)
![FFmpeg](https://img.shields.io/badge/FFmpeg-Hardware%20Accelerated-34D399?style=flat-square)

---

## Table of Contents

- [Features](#features)
- [Quick Start](#quick-start)
  - [Run from Source (Windows)](#run-from-source-windows)
  - [Optional: Build Custom-Icon Launcher & Desktop Shortcut](#optional-build-custom-icon-launcher--desktop-shortcut)
- [Caption Presets & Styling](#caption-presets--styling)
- [Supported Languages & Auto-RTL](#supported-languages--auto-rtl)
- [Aspect Ratios & Export Quality](#aspect-ratios--export-quality)
- [Project Structure](#project-structure)
- [Architecture](#architecture)
- [Running Tests](#running-tests)
- [Notes on Edge TTS](#notes-on-edge-tts)

---

## Features

- **Reddit-Style Intro Title Card:** Add an optional chapter title to show a crisp Reddit-style story card at the start while the narrator reads the title, pauses cleanly, and then begins the chapter (auto-supports LTR & Arabic/RTL titles).
- **Natural Paragraph Pauses & Exact Novel Punctuation:** Blank-line gaps between paragraphs automatically trigger clean narrator pauses (clearing captions while paused), and word timings align back onto your exact pasted text so colons, brackets, quotes, dashes, commas, and periods appear verbatim.
- **Online & Local (Offline) Voices:** Switch freely in the Voice tab between **49 Online Edge TTS voices** (19 languages) and **18 Local Offline neural voices** powered by **Kokoro-82M** (English, Spanish, French, Italian, Portuguese, Hindi) + **Piper** (Arabic) — zero internet required in Local mode, with speed (`0.75x–1.50x`) and pitch (`-15Hz` to `+15Hz`) support on both.
- **Long-Chapter Sync (Zero Drift):** Automatically splits long chapters on paragraph/sentence boundaries, synthesizes chunks reliably with retries, measures exact audio chunk durations via `ffprobe`, and keeps captions locked in sync even across 30+ minute chapters.
- **Auto Language & Right-to-Left (RTL) Captions:** Automatically detects Arabic, Hebrew, Persian, and Urdu scripts, applies proper BiDi run ordering in FFmpeg `libass`, switches Arabic text to bundled **Cairo Bold**, and highlights words smoothly **right-to-left** in both preview and export.
- **Auto-Adapting Muted & Looped Video:** Always strips original background audio, seamlessly loops shorter clips to match narration length, handles ±90° phone rotation metadata, and supports common aspect ratios (`Auto`, `16:9`, `9:16`, `1:1`, `4:5`) with clean center cover-cropping.
- **Crisp 1080p+ Output & GPU Acceleration:** Auto-probes Intel QuickSync (`h264_qsv`) with automatic `libx264` fallback, and defaults to **Auto 1080p+** (keeps 1080p/1440p/4K native while cleanly Lanczos-upscaling lower-res clips *before* burning captions so text stays sharp HD).
- **Native Dark Desktop Window (`Notcher.exe`):** Runs as a true native Windows 11 WebView2 desktop app with a dark title bar, Notcher's Warm Amber icon on the title bar & Taskbar (pins cleanly to the Taskbar without turning into the Edge icon), zero Edge Copilot/Enhance overlays, and instant backend cleanup on close.

---

## Quick Start

### Prerequisites
- **Windows 10 / 11**
- **Python 3.10+** (3.12 recommended)
- **Node.js 20+** (only needed once to build the frontend UI)
- **FFmpeg & FFprobe** (placed in `bin\ffmpeg.exe` & `bin\ffprobe.exe`, or available on your system `PATH`)

### Run from Source (Windows)

1. **Clone the repository:**
   ```powershell
   git clone https://github.com/youssefhazem3-dot/Notcher.git
   cd Notcher
   ```

2. **Install FFmpeg** (skip if `ffmpeg` is already on your `PATH`):
   ```powershell
   winget install -e --id Gyan.FFmpeg
   ```
   *(Or drop portable `ffmpeg.exe` and `ffprobe.exe` into `Notcher\bin\`.)*

3. **Build the frontend UI (one-time):**
   ```powershell
   cd frontend
   npm install
   npm run build
   cd ..
   ```

4. **Launch Notcher:**
   Double-click **`Notcher.bat`** — on first run it automatically creates `.venv`, installs Python dependencies from `requirements.txt`, and opens the Notcher studio window.

### Optional: Download Local Offline Voices & Build Custom-Icon Launcher

To download the local offline voice models (~398 MB: Kokoro-82M + Piper Arabic) into `assets\models\`:
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\download_local_voices.ps1
```

To generate the standalone custom-icon `Notcher.exe` launcher and pin a Desktop shortcut:
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\build_launcher.ps1
powershell -ExecutionPolicy Bypass -File .\create_shortcut.ps1
```

---

## Caption Presets & Styling

All 3 presets render live in the preview canvas and burn identically via `.ass` (Advanced SubStation Alpha) subtitles using bundled fonts:

| Preset | Best For | Behavior |
| :--- | :--- | :--- |
| **Karaoke** | Shorts / TikTok / Reels | Short punchy chunks (`3–6` words) with active-word color glow |
| **Clean Batch** | Minimalist narration | Rhythmic chunks that swap cleanly with a soft fade |
| **Reading Block** | Long novel chapters | Calm multi-line reading block (`10–16` words) with gentle active-word tracking |

**Customization Controls:**
- **7 Bundled Fonts:** `Montserrat ExtraBold`, `Poppins`, `Bebas Neue`, `Playfair Display`, `Cinzel`, `Inter`, and `Cairo` (Arabic & Modern)
- **Colors:** Custom Highlight Color + Base Text Color swatches & hex pickers
- **Layout:** Words/Chunk stepper, Font Size (`55%–175%`), Vertical Position slider, `Aa`/`AA` Uppercase toggle, Subtle Text Backdrop switch, and Outline Stroke thickness

---

## Supported Languages & Auto-RTL

Pasting text in any language automatically:
1. Detects the script and pins matching curated voices at the top of the **Voice** tab (with a 1-click switch hint).
2. Enables **Right-to-Left** editing, live preview, and `libass` BiDi highlight ordering for **Arabic, Hebrew, Persian, and Urdu**.
3. Automatically selects **Cairo Bold** for Arabic script so glyphs connect crisply.

---

## Aspect Ratios & Export Quality

- **Aspect Ratios:** `Auto` (matches attached video), `16:9` (YouTube), `9:16` (TikTok / Reels / Shorts), `1:1` (Square), `4:5` (Instagram) — using Lanczos scale + center cover-crop (zero black bars or stretching).
- **Export Resolutions:** `Auto 1080p+` (default), `Original`, `720p`, `1080p`, `1440p`.
- **Save As Prompt:** Prompts with a native Windows Save As dialog before every render, remembering your last folder.

---

## Project Structure

```text
Notcher/
├── Notcher.bat                    # Smart launcher (portable runtime / .venv / first-time auto-setup)
├── create_shortcut.ps1            # Pins Notcher to Windows Desktop
├── requirements.txt               # Python dependencies
├── scripts/
│   └── build_launcher.ps1         # Compiles native custom-icon Notcher.exe via Windows .NET csc.exe
├── assets/
│   ├── notcher.ico                # Multi-resolution Notcher app icon
│   └── fonts/                     # Bundled TTF fonts (Montserrat, Poppins, Bebas Neue, Playfair, Cinzel, Inter, Cairo)
├── backend/
│   ├── main.py                    # FastAPI app, WebSocket lifecycle watchdog, clean Edge --app launcher
│   ├── models.py                  # Pydantic schemas
│   ├── routers/                   # REST + SSE endpoints (system, voices, media, render)
│   └── services/
│       ├── ffmpeg_locator.py      # Locates ffmpeg/ffprobe + probes h264_qsv vs libx264
│       ├── video_probe.py         # Resolution, rotation, aspect ratio & target dimension math
│       ├── language.py            # Offline Unicode script & RTL language detection
│       ├── tts.py                 # Modular TTSProvider + EdgeTTSProvider (chunking, retry, sync)
│       ├── captions.py            # Word batching + RTL-safe ASS subtitle generator
│       ├── renderer.py            # FFmpeg pipeline (loop, mute, cover-crop, ASS burn, SSE progress)
│       └── native_dialogs.py      # Native Windows Open/Save dialogs (tkinter + WinForms fallback)
├── frontend/                      # React 19 + TypeScript + Vite + Tailwind CSS v4 studio UI
│   └── src/
│       ├── App.tsx
│       ├── api.ts
│       ├── language.ts
│       └── components/            # TopBar, ChapterEditor, VoiceTab, CaptionsTab, BackgroundTab, PreviewStage, ExportDock
└── tests/                         # Automated pytest suite (video probing, captions/RTL, E2E render)
```

---

## Architecture

```mermaid
flowchart LR
    UI["React + Tailwind Studio UI<br/>(Standalone Edge --app Window)"]
    API["FastAPI Local Server"]
    PROBE["FFprobe Inspector<br/>(Aspect, Rotation, FPS)"]
    LANG["Language & RTL Detector"]
    TTS["Edge TTS Service<br/>(Chunked Audio + Word Timings)"]
    ASS["Caption Engine<br/>(Karaoke / Batch / Reading .ass)"]
    FF["FFmpeg Renderer<br/>(Loop + Mute + Crop + ASS + QSV/x264)"]

    UI <-->|"REST + SSE + WebSocket"| API
    API --> PROBE
    API --> LANG
    API --> TTS
    LANG --> ASS
    TTS --> ASS
    PROBE --> ASS
    ASS --> FF
    TTS --> FF
    FF --> OUT["Finished .mp4"]
```

---

## Running Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```

Covers video dimension/rotation/aspect math, RGB→BGR ASS color conversion, all 3 caption presets, Arabic RTL BiDi ordering + Cairo font selection, curated voice API endpoints, and a full end-to-end FFmpeg render verifying seamless video looping and original audio muting.

---

## Notes on Edge TTS

Notcher uses [`edge-tts`](https://github.com/rany2/edge-tts), which connects to Microsoft Edge's free Read Aloud service (requires an internet connection, no API key needed). All synthesis logic is isolated behind a clean `TTSProvider` interface in `backend/services/tts.py` so additional or offline TTS engines can be plugged in cleanly.
