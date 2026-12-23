"""Camera moves, color looks and atmosphere for pictures and clips.

The camera maths lives twice: here for the export and in frontend/src/utils/effects.ts for the
live preview. Change both together.
"""

from __future__ import annotations

import hashlib
import math
import os
import subprocess
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, get_args

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

from backend.models import Look, Motion, Overlay
from backend.services.ffmpeg_locator import SUBPROCESS_NO_WINDOW, find_ffmpeg

FX_DIR = Path(tempfile.gettempdir()) / "notcher_fx_v2"
FPS = 30

Point = tuple[float, float]
CENTER: list[Point] = [(0.5, 0.5), (0.35, 0.45), (0.65, 0.45)]

# ------------------------------------------------------------------ camera moves

# Seconds one move lasts. A picture that stays longer keeps moving instead of slowing to a crawl.
_LEG = {
    "director": 9.0, "zoom_in": 12.0, "zoom_out": 12.0, "pan_left": 12.0, "pan_right": 12.0, "pan_up": 12.0,
    "pan_down": 12.0, "drift": 11.0, "spiral": 12.0, "dutch": 10.0,
}


@dataclass
class CameraPlan:
    """Eased key poses (time, center x, center y, zoom, degrees) plus continuous motion on top."""

    keys: list[tuple[float, float, float, float, float]]
    # channel (x, y, z, r = degrees, h / v = 3D turn), size, cycles per second, phase
    waves: list[tuple[str, float, float, float]] = field(default_factory=list)
    pulse: float = 0.0
    impact: bool = False


def camera_plan(motion: Motion, duration: float, focus: list[Point], strength: float, seed: int) -> CameraPlan:
    s = strength
    f0, f1, f2 = (list(focus) + CENTER)[:3] if len(focus) < 3 else focus[:3]

    def legs(poses: list[tuple[float, float, float, float]], shift: int = 0) -> CameraPlan:
        n = max(1, math.floor(duration / _LEG[motion] + 0.5))
        step = duration / n
        return CameraPlan([(i * step, *poses[(i + shift) % len(poses)]) for i in range(n + 1)])

    if motion == "director":
        wide = (0.5, 0.5, 1.05, 0.0)
        shots = [
            wide,
            (*f0, 1 + 0.42 * s, 0.7 * s),
            (*f1, 1 + 0.28 * s, -0.6 * s),
            (0.5, 0.42, 1 + 0.12 * s, 0.0),
            (*f2, 1 + 0.36 * s, -0.8 * s),
            (*f0, 1 + 0.55 * s, 0.4 * s),
        ]
        return legs(shots, seed * 2 % len(shots))
    if motion == "zoom_in":
        return legs([(0.5, 0.5, 1.02, 0.0), (*f0, 1.02 + 0.33 * s, 0.0)])
    if motion == "zoom_out":
        return legs([(*f0, 1.04 + 0.36 * s, 0.0), (0.5, 0.5, 1.02, 0.0)])
    if motion in ("pan_left", "pan_right", "pan_up", "pan_down"):
        z = 1 + 0.26 * s
        ends = {
            "pan_left": [(1.0, 0.5), (0.0, 0.5)], "pan_right": [(0.0, 0.5), (1.0, 0.5)],
            "pan_up": [(0.5, 1.0), (0.5, 0.0)], "pan_down": [(0.5, 0.0), (0.5, 1.0)],
        }[motion]
        return legs([(x, y, z, 0.0) for x, y in ends])
    if motion == "drift":
        z = 1 + 0.2 * s
        return legs([(0.2, 0.25, z, -0.8 * s), (0.8, 0.7, z + 0.1 * s, 0.8 * s), (0.75, 0.25, z, 0.5 * s), (0.25, 0.75, z + 0.1 * s, -0.5 * s)])
    if motion == "spiral":
        return legs([(0.5, 0.5, 1.04, -4.0 * s), (*f0, 1.1 + 0.42 * s, 5.0 * s)])
    if motion == "dutch":
        z = 1 + 0.12 * s
        return legs([(0.42, 0.5, z, -4.5 * s), (0.58, 0.5, z + 0.08 * s, 4.5 * s)])
    if motion == "punch":
        near, far = 1 + 0.4 * s, 1.03
        keys, t, close = [(0.0, 0.5, 0.5, far, 0.0)], 0.0, False
        while t < duration:
            hold = 3.2 if close else 3.8
            x, y, z = (*f0, near) if close else (0.5, 0.5, far)
            keys.append((t + hold, x, y, z + 0.05 * s, 0.0))
            close = not close
            x, y, z = (*f0, near) if close else (0.5, 0.5, far)
            keys.append((t + hold + 0.22, x, y, z, 0.0))
            t += hold + 0.22
        return CameraPlan(keys)

    still = [(0.0, 0.5, 0.5, 1.0, 0.0)]
    if motion == "orbit":
        still = [(0.0, 0.5, 0.5, 1 + 0.18 * s, 0.0)]
        return CameraPlan(still, [("x", 0.075 * s, 0.09, 0.0), ("y", 0.065 * s, 0.09, math.pi / 2), ("r", 0.9 * s, 0.09, 1.0), ("z", 0.04 * s, 0.045, 0.0)])
    if motion == "tilt3d":
        still = [(0.0, 0.5, 0.5, 1.1 + 0.08 * s, 0.0)]
        return CameraPlan(still, [("h", 0.085 * s, 0.1, 0.0), ("v", 0.045 * s, 0.07, 1.3), ("x", 0.035 * s, 0.1, math.pi), ("z", 0.03 * s, 0.05, 0.5)])
    if motion == "handheld":
        still = [(0.0, 0.5, 0.5, 1.05 + 0.05 * s, 0.0)]
        return CameraPlan(still, [
            ("x", 0.012 * s, 0.31, 0.0), ("x", 0.006 * s, 0.83, 2.0), ("x", 0.002 * s, 2.3, 1.0),
            ("y", 0.012 * s, 0.27, 1.0), ("y", 0.007 * s, 0.71, 0.3), ("y", 0.002 * s, 2.7, 4.0),
            ("r", 0.5 * s, 0.23, 0.7), ("r", 0.22 * s, 0.67, 2.2), ("z", 0.012 * s, 0.13, 0.0),
        ])
    if motion == "heartbeat":
        return CameraPlan([(0.0, *f0, 1.05, 0.0)], [("z", 0.02 * s, 0.08, 0.0)], pulse=0.075 * s)
    if motion == "quake":
        still = [(0.0, 0.5, 0.5, 1 + 0.12 * s, 0.0)]
        return CameraPlan(still, [
            ("x", 0.03 * s, 7.1, 0.0), ("x", 0.018 * s, 11.3, 1.0), ("y", 0.032 * s, 8.3, 2.0),
            ("y", 0.016 * s, 12.7, 0.4), ("r", 1.3 * s, 6.1, 0.8),
        ], impact=True)
    return CameraPlan(still)


def _pose(plan: CameraPlan, t: float) -> dict[str, float]:
    keys = plan.keys
    a = b = keys[-1]
    for i in range(len(keys) - 1):
        if t < keys[i + 1][0]:
            a, b = keys[i], keys[i + 1]
            break
    u = min(1.0, max(0.0, (t - a[0]) / (b[0] - a[0]))) if b[0] > a[0] else 0.0
    u = u * u * (3 - 2 * u)
    pose = {c: a[i] + (b[i] - a[i]) * u for i, c in enumerate("xyzr", start=1)} | {"h": 0.0, "v": 0.0}
    env = 0.1 + math.exp(-2.4 * (t % 4.0)) if plan.impact else 1.0
    for channel, size, hz, phase in plan.waves:
        pose[channel] += env * size * math.sin(2 * math.pi * hz * t + phase)
    if plan.pulse:
        beat = t % 1.3
        pose["z"] += plan.pulse * (math.exp(-(((beat - 0.12) / 0.07) ** 2)) + 0.6 * math.exp(-(((beat - 0.42) / 0.08) ** 2)))
    return pose


def camera_corners(plan: CameraPlan, t: float, w: float, h: float) -> list[Point]:
    """The part of a w x h picture on screen: its top-left, top-right, bottom-left, bottom-right corners."""
    p = _pose(plan, t)
    cos, sin = math.cos(math.radians(p["r"])), math.sin(math.radians(p["r"]))
    m = 1 + max(abs(p["h"]), abs(p["v"]))
    reach = abs(sin)
    z = max(p["z"], m * (cos + reach * max(w / h, h / w)))
    hx, hy = 0.5 * m / z * (cos + reach * h / w), 0.5 * m / z * (cos + reach * w / h)
    cx, cy = min(max(p["x"], hx), 1 - hx) * w, min(max(p["y"], hy), 1 - hy) * h
    out = []
    for sx, sy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
        dx, dy = sx * 0.5 * w / z * (1 - p["v"] * sy), sy * 0.5 * h / z * (1 - p["h"] * sx)
        out.append((cx + dx * cos - dy * sin, cy + dx * sin + dy * cos))
    return out


def camera_filter(plan: CameraPlan, first_frame: int, frames: int, w: int, h: int) -> str:
    """The same camera as one FFmpeg filter, for a stretch starting `first_frame` frames into the picture."""
    t0, t1 = first_frame / FPS, (first_frame + frames) / FPS
    keys = plan.keys
    legs = [(a, b) for a, b in zip(keys, keys[1:]) if b[0] > t0 and a[0] < t1] or [(keys[-1], keys[-1])]

    def channel(i: int, name: str) -> str:
        if i:
            expr = ""
            for a, b in reversed(legs):
                move = f"{a[i]:.5f}" if a[i] == b[i] else f"({a[i]:.5f}+({b[i] - a[i]:.5f})*ld(1))"
                expr = f"if(lt(ld(0),{b[0]:.4f}),{move},{expr})" if expr else move
        else:
            expr = "0"
        for ch, size, hz, phase in plan.waves:
            if ch == name:
                expr += f"+ld(2)*{size:.6f}*sin({2 * math.pi * hz:.6f}*ld(0)+{phase:.5f})"
        if name == "z" and plan.pulse:
            expr += (
                f"+{plan.pulse:.5f}*(exp(-pow((mod(ld(0),1.3)-0.12)/0.07,2))"
                "+0.6*exp(-pow((mod(ld(0),1.3)-0.42)/0.08,2)))"
            )
        return expr

    ease = ""
    for a, b in reversed(legs):
        u = f"clip((ld(0)-{a[0]:.4f})/{max(b[0] - a[0], 1e-3):.4f},0,1)"
        ease = f"if(lt(ld(0),{b[0]:.4f}),{u},{ease})" if ease else u
    # Registers: 0 time, 1 eased progress, 2 shake envelope, 3 angle, 4 h, 5 v, 6 zoom, 7 margin
    setup = ";".join([
        f"st(0,(on+{first_frame - 1})/{FPS})",  # FFmpeg counts frames from 1
        f"st(1,{ease})",
        "st(1,ld(1)*ld(1)*(3-2*ld(1)))",
        "st(2,0.1+exp(-2.4*mod(ld(0),4)))" if plan.impact else "st(2,1)",
        f"st(3,({channel(4, 'r')})*PI/180)",
        f"st(4,{channel(0, 'h')})",
        f"st(5,{channel(0, 'v')})",
        "st(7,1+max(abs(ld(4)),abs(ld(5))))",
        f"st(6,max({channel(3, 'z')},ld(7)*(cos(ld(3))+abs(sin(ld(3)))*{max(w / h, h / w):.6f})))",
    ])
    spread_x = f"st(8,0.5*ld(7)/ld(6)*(cos(ld(3))+abs(sin(ld(3)))*{h / w:.6f}))"
    spread_y = f"st(8,0.5*ld(7)/ld(6)*(cos(ld(3))+abs(sin(ld(3)))*{w / h:.6f}))"
    parts = []
    for n, (sx, sy) in enumerate(((-1, -1), (1, -1), (-1, 1), (1, 1))):
        dx, dy = f"({sx * 0.5 * w}/ld(6)*(1-({sy})*ld(5)))", f"({sy * 0.5 * h}/ld(6)*(1-({sx})*ld(4)))"
        parts.append(f"x{n}='{setup};{spread_x};clip({channel(1, 'x')},ld(8),1-ld(8))*{w}+{dx}*cos(ld(3))-{dy}*sin(ld(3))'")
        parts.append(f"y{n}='{setup};{spread_y};clip({channel(2, 'y')},ld(8),1-ld(8))*{h}+{dx}*sin(ld(3))+{dy}*cos(ld(3))'")
    return "perspective=" + ":".join(parts) + ":sense=source:eval=frame"


def find_focus(image: Image.Image) -> list[Point]:
    """Three spots worth moving the camera to: where detail and color stand out."""
    small = ImageOps.fit(image.convert("RGB"), (64, 40))
    a = np.asarray(small, dtype=np.float32) / 255
    detail = np.zeros((40, 64), np.float32)
    detail[:, 1:] += np.abs(np.diff(a, axis=1)).sum(2)
    detail[1:, :] += np.abs(np.diff(a, axis=0)).sum(2)
    color = np.abs(a - np.median(a, axis=(0, 1))).sum(2)
    score = detail / (detail.max() + 1e-6) + 0.8 * color / (color.max() + 1e-6)
    heat = Image.fromarray((score / (score.max() + 1e-6) * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(4))
    score = np.asarray(heat, dtype=np.float32)
    yy, xx = np.mgrid[0:40, 0:64]
    # Faces and action sit near the middle, slightly above it
    score = score * np.exp(-(((xx - 31.5) / 30) ** 2) - ((yy - 17) / 19) ** 2)
    points: list[Point] = []
    for _ in range(3):
        y, x = np.unravel_index(int(score.argmax()), score.shape)
        points.append((round((int(x) + 0.5) / 64, 3), round((int(y) + 0.5) / 40, 3)))
        score = score * (1 - np.exp(-(((xx - x) / 13) ** 2) - ((yy - y) / 10) ** 2))
    return points


# ------------------------------------------------------------------ color looks

VIGNETTE: dict[str, float] = {
    "cinematic": 0.45, "noir": 0.65, "memory": 0.5, "horror": 0.8, "golden": 0.3, "moonlight": 0.55,
    "blood": 0.7, "vintage": 0.45, "frost": 0.2, "neon": 0.45,
}


def _grade(a: np.ndarray, look: str) -> np.ndarray:
    luma = (a @ np.array([0.299, 0.587, 0.114], np.float32))[..., None]

    def saturate(x: np.ndarray, k: float) -> np.ndarray:
        return luma + (x - luma) * k

    def contrast(x: np.ndarray, k: float) -> np.ndarray:
        return (x - 0.5) * k + 0.5

    def rgb(*c: float) -> np.ndarray:
        return np.array(c, np.float32)

    if look == "cinematic":
        return contrast(saturate(a, 0.92), 1.14) + (1 - luma) * rgb(-0.05, 0.015, 0.055) + luma * rgb(0.06, 0.012, -0.055)
    if look == "noir":
        return np.repeat(contrast(luma, 1.4) - 0.02, 3, axis=2)
    if look == "memory":
        return contrast(luma, 0.92) * rgb(1.08, 0.92, 0.7) + rgb(0.05, 0.035, 0.02)
    if look == "dream":
        return saturate(a, 1.05) * 0.9 + rgb(0.1, 0.07, 0.11)
    if look == "horror":
        return contrast(saturate(a, 0.38), 1.22) * rgb(0.72, 0.86, 0.76) - 0.02
    if look == "golden":
        return contrast(saturate(a, 1.12), 1.05) * rgb(1.13, 1.0, 0.76) + luma * rgb(0.05, 0.02, 0)
    if look == "moonlight":
        return contrast(saturate(a, 0.5), 1.08) * rgb(0.55, 0.74, 1.08)
    if look == "blood":
        return contrast(luma, 1.25) * rgb(1.12, 0.26, 0.22) + saturate(a, 0.6) * rgb(0.18, 0.05, 0.05)
    if look == "vintage":
        return contrast(saturate(a, 0.72), 0.86) * rgb(1.05, 0.98, 0.84) + rgb(0.045, 0.035, 0.055)
    if look == "vivid":
        return contrast(saturate(a, 1.42), 1.14)
    if look == "frost":
        return contrast(saturate(a, 0.55), 0.95) * rgb(0.9, 1.0, 1.12) + rgb(0.03, 0.05, 0.08)
    if look == "neon":
        return contrast(saturate(a, 1.3), 1.15) * 0.92 + (1 - luma) * rgb(0.06, -0.03, 0.14) + luma * rgb(0.05, -0.04, 0.06)
    return a


def apply_look(image: Image.Image, look: Look, strength: float) -> Image.Image:
    """Recolor a whole RGB picture. Done once per picture, so looks cost no render time per frame."""
    if look == "none":
        return image
    rows = np.asarray(image, dtype=np.uint8)
    out = np.empty_like(rows)
    for y in range(0, rows.shape[0], 256):  # in strips, to keep large pictures light on memory
        a = rows[y : y + 256].astype(np.float32) / 255
        out[y : y + 256] = (np.clip(a + (_grade(a, look) - a) * min(1.3, strength), 0, 1) * 255 + 0.5).astype(np.uint8)
    styled = Image.fromarray(out)
    if look in ("dream", "neon"):  # glow around the bright parts
        small = styled.resize((max(2, styled.width // 6), max(2, styled.height // 6)), Image.Resampling.BILINEAR)
        glow = small.point(lambda v: max(0, v - 110) * 255 // 145).filter(ImageFilter.GaussianBlur(max(2, small.width / 45)))
        light = np.asarray(glow.resize(styled.size, Image.Resampling.BICUBIC), dtype=np.float32) * min(1.0, 0.5 * strength)
        base = np.asarray(styled, dtype=np.float32)
        styled = Image.fromarray((255 - (255 - base) * (255 - light) / 255).astype(np.uint8))
    return styled


def write_lut(look: Look, strength: float, dest: Path) -> Path:
    """The look as a color table, for video clips."""
    n = 25
    steps = np.linspace(0, 1, n, dtype=np.float32)
    b, g, r = np.meshgrid(steps, steps, steps, indexing="ij")
    grid = np.stack([r, g, b], axis=-1).reshape(1, -1, 3)
    graded = np.clip(grid + (_grade(grid, look) - grid) * min(1.3, strength), 0, 1).reshape(-1, 3)
    dest.write_text(f"LUT_3D_SIZE {n}\n" + "\n".join("%.5f %.5f %.5f" % tuple(c) for c in graded) + "\n", encoding="ascii")
    return dest


def write_vignette(look: Look, strength: float, w: int, h: int, dest: Path) -> Path:
    """How much light each part of the frame keeps, as a gray picture."""
    y, x = np.mgrid[-1 : 1 : h * 1j, -1 : 1 : w * 1j]
    edge = np.clip((np.sqrt((x**2 + y**2) / 2) - 0.45) / 0.55, 0, 1) * min(0.95, VIGNETTE.get(look, 0.0) * strength)
    keep = (1 - edge) * 254 + np.random.default_rng(0).random((h, w))  # dithered: no banding
    Image.fromarray(keep.astype(np.uint8)).save(dest, compress_level=1)
    return dest


# ------------------------------------------------------------------ atmosphere

# Each effect is a seamless loop: everything in it completes whole cycles over its frames.
OVERLAY_FRAMES = {"film": 90, "speed_lines": 48}
_DEFAULT_FRAMES = 240
_SHAPES = {"landscape": (16, 9), "portrait": (9, 16), "square": (12, 12)}


def _overlay_size(name: str, shape: str) -> tuple[int, int]:
    """Soft effects are drawn small and enlarged; fine grain and hard lines need the pixels."""
    unit = 60 if name in OVERLAY_FRAMES else 40
    w, h = _SHAPES[shape]
    return w * unit, h * unit


def overlay_frames(name: str) -> int:
    return OVERLAY_FRAMES.get(name, _DEFAULT_FRAMES)


def shape_of(w: float, h: float) -> str:
    return "landscape" if w > h * 1.15 else "portrait" if h > w * 1.15 else "square"


def _dot(img: np.ndarray, x: float, y: float, sigma_x: float, sigma_y: float, color: np.ndarray) -> None:
    rx, ry = int(sigma_x * 3) + 1, int(sigma_y * 3) + 1
    x0, x1 = max(0, int(x) - rx), min(img.shape[1], int(x) + rx + 1)
    y0, y1 = max(0, int(y) - ry), min(img.shape[0], int(y) + ry + 1)
    if x0 >= x1 or y0 >= y1:
        return
    gx = np.exp(-(((np.arange(x0, x1) - x) / sigma_x) ** 2) / 2)
    gy = np.exp(-(((np.arange(y0, y1) - y) / sigma_y) ** 2) / 2)
    img[y0:y1, x0:x1] += (np.outer(gy, gx)[..., None] * color).astype(np.float32)


def _painter(name: str, w: int, h: int) -> Callable[[int], np.ndarray]:
    """A function drawing frame i of an effect as light on black (float RGB, 0-1)."""
    rng = np.random.default_rng(int(hashlib.md5(name.encode()).hexdigest()[:8], 16))
    total = overlay_frames(name)
    tau = 2 * math.pi
    unit = math.sqrt(w * h / (960 * 540))  # sizes below are for a 960 x 540 frame

    def color(*c: float) -> np.ndarray:
        return np.array(c, np.float32)

    def particles(count, sigma, colors, rise=(0, 0), side=(0, 0), sway=0.0, blink=0.0, bright=(0.3, 1.0), glint=False):
        """Soft dots. rise and side are whole trips across the frame per loop."""
        x0, y0 = rng.random(count), rng.random(count)
        vy, vx = rng.integers(rise[0], rise[1] + 1, count), rng.integers(side[0], side[1] + 1, count)
        size = np.maximum(0.6, rng.uniform(*sigma, count) * unit)
        light = rng.uniform(*bright, count)
        tint = rng.integers(0, len(colors), count)
        p1, p2, p3 = rng.random((3, count)) * tau
        m1, m2 = rng.integers(1, 4, count), rng.integers(1, 4, count)
        mb = rng.integers(2, 9, count)

        def draw(i: int) -> np.ndarray:
            img = np.zeros((h, w, 3), np.float32)
            t = i / total
            pad = 40 * unit
            xs = (x0 + vx * t) % 1 * (w + 2 * pad) - pad + sway * w * np.sin(tau * m1 * t + p1)
            ys = (y0 - vy * t) % 1 * (h + 2 * pad) - pad + sway * h * 0.7 * np.sin(tau * m2 * t + p2)
            glow = light * (1 - blink + blink * np.clip(np.sin(tau * mb * t + p3), 0, 1) ** 2)
            for k in range(count):
                if glow[k] < 0.02:
                    continue
                c = colors[tint[k]] * glow[k]
                s = size[k]
                if glint:
                    _dot(img, xs[k], ys[k], s * 5, s * 0.45, c)
                    _dot(img, xs[k], ys[k], s * 0.45, s * 5, c)
                    _dot(img, xs[k], ys[k], s * 1.1, s * 1.1, c)
                else:
                    _dot(img, xs[k], ys[k], s, s, c)
                    if s > 1.2 * unit and blink:
                        _dot(img, xs[k], ys[k], s * 4, s * 4, c * 0.22)
            return img

        return draw

    def smooth(paint: Callable[[float, np.ndarray, np.ndarray], np.ndarray]) -> Callable[[int], np.ndarray]:
        """For soft shapes: paint a quarter-size frame and enlarge it."""
        sw, sh = w // 4, h // 4
        yy, xx = np.mgrid[0 : 1 : sh * 1j, 0 : 1 : sw * 1j].astype(np.float32)

        def draw(i: int) -> np.ndarray:
            small = paint(i / total, xx, yy).astype(np.float32)
            return np.stack(
                [np.asarray(Image.fromarray(small[..., c]).resize((w, h), Image.Resampling.BILINEAR)) for c in range(3)], axis=-1
            )

        return draw

    def lens_discs(count: int):
        """Big out-of-focus lights with a clear edge, wandering slowly."""
        x0, y0, size = rng.random(count), rng.random(count), rng.uniform(0.03, 0.085, count)
        light, phase, turns = rng.uniform(0.14, 0.34, count), rng.random((3, count)) * tau, rng.integers(1, 3, (3, count))
        tints = [color(1, 0.72, 0.4), color(1, 0.5, 0.6), color(0.55, 0.75, 1)]

        def discs(t, xx, yy):
            out = np.zeros((*xx.shape, 3), np.float32)
            for k in range(count):
                cx = x0[k] + 0.06 * math.sin(tau * turns[0][k] * t + phase[0][k])
                cy = y0[k] + 0.06 * math.sin(tau * turns[1][k] * t + phase[1][k])
                far = np.hypot((xx - cx) * w, (yy - cy) * h) / (size[k] * max(w, h))
                ring = np.exp(-(far**6)) * (0.75 + 0.25 * np.minimum(far, 1) ** 2)
                out += ring[..., None] * tints[k % 3] * light[k] * (0.6 + 0.4 * math.sin(tau * turns[2][k] * t + phase[2][k]))
            return out

        return smooth(discs)

    def clouds(scale: float, cycles: int) -> Callable[[float], np.ndarray]:
        sh, sw = h // 4, w // 4
        fy, fx = np.fft.fftfreq(sh)[:, None] * sh, np.fft.rfftfreq(sw)[None, :] * sw
        power = np.exp(-(np.hypot(fx * h / w, fy) / scale) ** 1.2)
        spec = power * np.exp(1j * rng.random(power.shape) * tau)
        spec[0, 0] = 0
        # Every wave drifts right by whole turns, so the loop closes without a jump
        drift = np.round(fx * cycles * 0.5) + rng.integers(-1, 2, power.shape)
        norm = np.fft.irfft2(spec, s=(sh, sw)).std() * 2.2

        def at(t: float) -> np.ndarray:
            return np.clip(np.fft.irfft2(spec * np.exp(-1j * tau * drift * t), s=(sh, sw)) / norm * 0.5 + 0.5, 0, 1)

        return at

    def falling_rain(count: int):
        x0, y0, depth = rng.random(count), rng.random(count), rng.random(count)
        trips = np.round(10 + depth * 8).astype(int)

        def draw(i: int) -> np.ndarray:
            im = Image.new("L", (w * 2, h * 2))
            pen = ImageDraw.Draw(im)
            t = i / total
            for k in range(count):
                length = (26 + 44 * depth[k]) * 2 * unit
                y = ((y0[k] + trips[k] * t) % 1) * (h * 2 + length * 2) - length
                x = x0[k] * (w * 2 + 200) - y * 0.16
                pen.line((x, y, x - length * 0.16, y + length), fill=int(70 + 110 * depth[k]), width=2 if depth[k] < 0.75 else 3)
            g = np.asarray(im.resize((w, h), Image.Resampling.BILINEAR), np.float32) / 255
            return g[..., None] * color(0.8, 0.9, 1.0)

        return draw

    def petals(colors: list[tuple[int, int, int]], count: int, narrow: float):
        x0, y0, size = rng.random(count), rng.random(count), rng.uniform(5, 13, count) * unit
        fall, side = rng.integers(1, 3, count), rng.integers(0, 2, count)
        spin, flip = rng.integers(2, 6, count), rng.integers(2, 7, count)
        phase = rng.random((3, count)) * tau
        tint = rng.integers(0, len(colors), count)

        def draw(i: int) -> np.ndarray:
            im = Image.new("RGB", (w * 2, h * 2))
            pen = ImageDraw.Draw(im)
            t = i / total
            for k in range(count):
                x = ((x0[k] + side[k] * t) % 1) * (w + 60 * unit) - 30 * unit + 22 * unit * math.sin(tau * 3 * t + phase[0][k])
                y = ((y0[k] + fall[k] * t) % 1) * (h + 60 * unit) - 30 * unit
                a = tau * spin[k] * t + phase[1][k]
                squash = narrow * (0.35 + 0.65 * abs(math.cos(tau * flip[k] / 2 * t + phase[2][k])))
                pts = []
                for q in range(14):
                    b = q / 14 * tau
                    # Pointed at one end, round at the other
                    r = size[k] * (1 - 0.32 * math.cos(b) ** 3)
                    px, py = r * math.cos(b), r * squash * math.sin(b)
                    pts.append(((x + px * math.cos(a) - py * math.sin(a)) * 2, (y + px * math.sin(a) + py * math.cos(a)) * 2))
                shade = 0.72 + 0.28 * squash / narrow
                pen.polygon(pts, fill=tuple(int(c * shade) for c in colors[tint[k]]))
            return np.asarray(im.resize((w, h), Image.Resampling.BILINEAR), np.float32) / 255

        return draw

    if name == "dust":
        return particles(110, (0.8, 2.4), [color(1, 0.94, 0.8)], rise=(0, 1), side=(0, 1), sway=0.035, blink=0.55, bright=(0.25, 0.85))
    if name == "embers":
        return particles(120, (0.8, 2.3), [color(1, 0.5, 0.12), color(1, 0.32, 0.06), color(1, 0.75, 0.3)], rise=(1, 3), side=(0, 1), sway=0.03, blink=0.5, bright=(0.6, 1.3))
    if name == "magic":
        return particles(110, (0.8, 2.4), [color(0.62, 0.4, 1), color(0.3, 0.75, 1), color(1, 0.55, 0.95)], rise=(1, 2), sway=0.05, blink=0.6, bright=(0.6, 1.3))
    if name == "fireflies":
        return particles(42, (1.5, 2.8), [color(0.8, 1, 0.35), color(1, 0.95, 0.4)], sway=0.09, blink=0.95, bright=(0.7, 1.2))
    if name == "sparkles":
        return particles(48, (0.9, 2.3), [color(1, 1, 1), color(1, 0.92, 0.7), color(0.8, 0.92, 1)], blink=1.0, bright=(0.7, 1.2), glint=True)
    if name == "bokeh":
        return lens_discs(24)
    if name == "snow":
        near = particles(60, (2.0, 4.2), [color(1, 1, 1)], rise=(-2, -2), side=(0, 1), sway=0.03, bright=(0.45, 0.8))
        far = particles(230, (0.7, 1.6), [color(1, 1, 1)], rise=(-1, -1), side=(0, 1), sway=0.02, bright=(0.5, 1.0))
        return lambda i: near(i) + far(i)
    if name == "rain":
        return falling_rain(330)
    if name == "storm":
        rain = falling_rain(430)
        strikes = [(40, 1.0), (47, 0.7), (165, 0.8), (171, 1.0), (178, 0.5)]
        return lambda i: rain(i) + sum(0.8 * p * math.exp(-(i - f) / 3.2) for f, p in strikes if f <= i < f + 30) * color(0.85, 0.92, 1)
    if name == "fog":
        a, b = clouds(1.7, 1), clouds(3.4, 2)

        def fog(t, xx, yy):
            mass = np.clip(a(t) * 0.75 + b(t) * 0.45 - 0.28, 0, 1)
            return (mass * (0.28 + 0.62 * yy))[..., None] * color(0.86, 0.9, 0.95)

        return smooth(fog)
    if name == "sakura":
        return petals([(255, 183, 206), (255, 205, 220), (250, 160, 190)], 46, 0.62)
    if name == "leaves":
        return petals([(222, 120, 38), (196, 74, 30), (235, 170, 60)], 34, 0.5)
    if name == "light_rays":
        freqs, turns, shifts = rng.integers(7, 34, 7), rng.integers(-2, 3, 7), rng.random(7) * tau

        def rays(t, xx, yy):
            x, y = xx + 0.08, (yy + 0.25) * h / w
            angle, far = np.arctan2(y, x), np.hypot(x, y)
            beams = sum(np.sin(f * angle * 2 + s + tau * n * t) for f, n, s in zip(freqs, turns, shifts)) / 7
            light = np.clip(beams * 1.9 + 0.12, 0, 1) * np.clip(1.25 - far, 0, 1) * (0.62 + 0.08 * math.sin(tau * 2 * t))
            return light[..., None] * color(1, 0.86, 0.58)

        return smooth(rays)
    if name == "light_leak":
        def leak(t, xx, yy):
            out = np.zeros((*xx.shape, 3), np.float32)
            for k, c in enumerate((color(1, 0.38, 0.1), color(1, 0.12, 0.35), color(1, 0.7, 0.25))):
                cx = 0.5 + 0.62 * math.cos(tau * (t + k / 3))
                cy = 0.5 + 0.55 * math.sin(tau * (t * (1 if k != 1 else -1) + k / 3))
                blob = np.exp(-(((xx - cx) / 0.3) ** 2) - ((yy - cy) / 0.42) ** 2)
                out += blob[..., None] * c * (0.5 + 0.2 * math.sin(tau * 2 * t + k))
            return out

        return smooth(leak)
    if name == "speed_lines":
        def lines(i: int) -> np.ndarray:
            r = np.random.default_rng(900 + i // 2)  # redrawn 15 times a second, like hand-drawn anime
            im = Image.new("L", (w * 2, h * 2))
            pen = ImageDraw.Draw(im)
            for _ in range(95):
                a, wide = r.random() * tau, r.uniform(0.003, 0.016)
                inner, far = r.uniform(0.62, 0.95), 2.2
                tip = (w * (1 + inner * math.cos(a)), h * (1 + inner * math.sin(a)))
                ends = [(w * (1 + far * math.cos(a + d)), h * (1 + far * math.sin(a + d))) for d in (-wide, wide)]
                pen.polygon([tip, *ends], fill=int(r.uniform(130, 235)))
            g = np.asarray(im.resize((w, h), Image.Resampling.BILINEAR), np.float32) / 255
            return np.repeat(g[..., None], 3, axis=2)

        return lines
    if name == "film":
        def film(i: int) -> np.ndarray:
            r = np.random.default_rng(500 + i // 2)
            g = np.clip(r.normal(0.03, 0.035, (h, w)), 0, 0.3).astype(np.float32)
            g += 0.03 * abs(math.sin(tau * 9 * i / total))
            slow = np.random.default_rng(700 + i // 9)
            for _ in range(int(slow.integers(0, 4))):
                x = int(slow.integers(2, w - 2))
                g[:, x : x + 1] += slow.uniform(0.15, 0.4)
            for _ in range(int(r.integers(0, 5))):
                x, y, s = int(r.integers(0, w)), int(r.integers(0, h)), int(r.integers(1, 4))
                g[y : y + s, x : x + s] += 0.7
            return g[..., None] * color(1, 0.96, 0.88)

        return film
    raise ValueError(f"Unknown atmosphere: {name}")


_making: dict[str, threading.Lock] = {}
_making_guard = threading.Lock()


def overlay_file(name: Overlay, shape: str) -> Path:
    """A looping clip of light on black, made on first use. Preview and export both screen it over the picture."""
    if name == "none" or name not in get_args(Overlay) or shape not in _SHAPES:
        raise ValueError(f"Unknown atmosphere: {name}")
    clip = FX_DIR / f"{name}_{shape}.mp4"
    with _making_guard:
        lock = _making.setdefault(clip.name, threading.Lock())
    with lock:
        if clip.exists():
            return clip
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            raise RuntimeError("FFmpeg could not be found.")
        FX_DIR.mkdir(parents=True, exist_ok=True)
        w, h = _overlay_size(name, shape)
        part = FX_DIR / f"{uuid.uuid4().hex[:8]}.mp4"
        proc = subprocess.Popen(
            [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(FPS), "-i", "pipe:0",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(part),
            ],
            stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=SUBPROCESS_NO_WINDOW,
        )
        try:
            draw = _painter(name, w, h)
            dither = np.random.default_rng(1).random((h, w, 1), dtype=np.float32)  # no banding in soft glows

            def frame(i: int) -> bytes:
                return np.minimum(draw(i) * 254 + dither, 255).astype(np.uint8).tobytes()

            frames, step = overlay_frames(name), 16
            try:
                with ThreadPoolExecutor(max(1, min(4, (os.cpu_count() or 2) - 2))) as pool:
                    for i in range(0, frames, step):
                        for image in pool.map(frame, range(i, min(frames, i + step))):
                            proc.stdin.write(image)
            except OSError:
                pass  # FFmpeg stopped early; its message below says why
            _, err = proc.communicate()
            if proc.returncode != 0:
                raise RuntimeError(f"Could not make the {name} effect: {err.decode('utf-8', 'replace')[-300:]}")
            os.replace(part, clip)
        finally:
            if proc.poll() is None:
                proc.kill()
            part.unlink(missing_ok=True)
    return clip


def overlay_still(name: Overlay) -> Path:
    """One small frame of an effect for the picker, without making the whole loop."""
    if name == "none" or name not in get_args(Overlay):
        raise ValueError(f"Unknown atmosphere: {name}")
    dest = FX_DIR / f"{name}_still.jpg"
    if not dest.exists():
        FX_DIR.mkdir(parents=True, exist_ok=True)
        frame = np.clip(_painter(name, 640, 360)(44 % overlay_frames(name)), 0, 1)
        part = dest.with_suffix(f".{uuid.uuid4().hex[:6]}.jpg")
        Image.fromarray((frame * 255).astype(np.uint8)).resize((240, 135), Image.Resampling.LANCZOS).save(part, quality=85)
        os.replace(part, dest)
    return dest
