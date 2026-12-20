"""Render 2x, 60fps animation previews from final_norm frames.

Preview only: writes review/hd60, never touches assets/pet or the exe.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "review" / "final_norm"
FRAMES = ROOT / "review" / "hd_frames"
OUT = ROOT / "review" / "hd60"
FRAMES.mkdir(parents=True, exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)
FFMPEG = ROOT / ".video_deps" / "imageio_ffmpeg" / "binaries" / "ffmpeg-win-x86_64-v7.1.exe"

STATES = [
    ("idle", 30), ("chat", 30), ("thinking", 30), ("working", 30),
    ("basin", 30), ("alert", 30), ("happy", 30), ("pat", 24),
]


def resize_rgba(im: Image.Image, size: tuple[int, int]) -> Image.Image:
    """Resize with premultiplied alpha to avoid white fringes on edges."""
    arr = np.asarray(im.convert("RGBA"), dtype=np.float32) / 255.0
    alpha = arr[..., 3:4]
    prem = arr.copy()
    prem[..., :3] *= alpha
    up = Image.fromarray(np.clip(prem * 255, 0, 255).astype(np.uint8), "RGBA")
    up = up.resize(size, Image.Resampling.LANCZOS)
    out = np.asarray(up, dtype=np.float32) / 255.0
    a = out[..., 3:4]
    rgb = np.where(a > 1e-4, out[..., :3] / np.maximum(a, 1e-4), 0)
    out[..., :3] = np.clip(rgb, 0, 1)
    return Image.fromarray(np.clip(out * 255, 0, 255).astype(np.uint8), "RGBA")

for mood, count in STATES:
    folder = FRAMES / mood
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.png"):
        old.unlink()
    for i in range(count):
        im = Image.open(SRC / f"{mood}_{i:02d}.webp").convert("RGBA")
        im = resize_rgba(im, (640, 720))
        bg = Image.new("RGB", (640, 720), (250, 254, 255))
        bg.paste(im, (0, 0), im)
        bg = bg.filter(ImageFilter.UnsharpMask(radius=1.0, percent=120, threshold=3))
        bg.save(folder / f"f_{i:03d}.png")
    subprocess.run(
        [
            str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
            "-framerate", str(count / 4.0),
            "-i", str(folder / "f_%03d.png"),
            "-vf",
            "minterpolate=fps=60:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1,format=yuv420p",
            "-c:v", "libx264", "-crf", "17", "-preset", "medium",
            str(OUT / f"{mood}_hd60.mp4"),
        ],
        check=True,
    )
    print("rendered", mood)
