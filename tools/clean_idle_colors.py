"""Colour-clean the v2 HD idle frames without touching line art luminance.

Preview-only: reads review/idle_hd_v2, writes review/idle_hd_v3.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "review" / "idle_hd_v2" / "frames"
OUT = ROOT / "review" / "idle_hd_v3"
FRAMES = OUT / "frames"
FLAT = OUT / "flat"
FRAMES.mkdir(parents=True, exist_ok=True)
FLAT.mkdir(parents=True, exist_ok=True)
FFMPEG = ROOT / ".video_deps" / "imageio_ffmpeg" / "binaries" / "ffmpeg-win-x86_64-v7.1.exe"

paths = sorted(SRC.glob("frame_*.png"))
assert paths, "run render_idle_hd_v2.py first"

# Read YCbCr once. Only chroma is filtered; luminance (line art) stays sharp.
ycbcrs = [np.asarray(Image.open(p).convert("RGB").convert("YCbCr"), dtype=np.float32) for p in paths]
alphas = [Image.open(p).getchannel("A") for p in paths]
n = len(paths)

for i, p in enumerate(paths):
    window = ycbcrs[max(0, i - 1): min(n, i + 2)]
    chroma_median = np.median(np.stack([w[..., 1:] for w in window]), axis=0)
    arr = ycbcrs[i].copy()
    arr[..., 1:] = chroma_median
    rgb = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "YCbCr").convert("RGB")

    # Gentle chroma-only blur removes blotches/banding without softening outlines.
    y, cb, cr = rgb.convert("YCbCr").split()
    cb = cb.filter(ImageFilter.GaussianBlur(1.0))
    cr = cr.filter(ImageFilter.GaussianBlur(1.0))
    rgb = Image.merge("YCbCr", (y, cb, cr)).convert("RGB")

    out = rgb.convert("RGBA")
    out.putalpha(alphas[i])
    out.save(FRAMES / p.name)
    bg = Image.new("RGB", out.size, (250, 254, 255))
    bg.paste(out, (0, 0), out)
    bg.save(FLAT / p.name)

subprocess.run(
    [
        str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
        "-framerate", "30", "-i", str(FLAT / "frame_%03d.png"),
        "-vf", "format=yuv420p", "-c:v", "libx264", "-crf", "18",
        "-preset", "medium", str(OUT / "idle_hd_v3_30fps.mp4"),
    ],
    check=True,
)
subprocess.run(
    [
        str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
        "-stream_loop", "1", "-framerate", "30", "-i", str(FLAT / "frame_%03d.png"),
        "-vf", "format=yuv420p", "-c:v", "libx264", "-crf", "18",
        "-preset", "medium", str(OUT / "idle_hd_v3_30fps_loop.mp4"),
    ],
    check=True,
)
print("done", n)
