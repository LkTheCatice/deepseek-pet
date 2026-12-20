"""Render all-state 30fps previews and a trimmed idle loop."""

from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "assets" / "pet"
FRAMES = ROOT / "review" / "all30_frames"
OUT = ROOT / "review" / "all30_preview"
FRAMES.mkdir(parents=True, exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)
FFMPEG = ROOT / ".video_deps" / "imageio_ffmpeg" / "binaries" / "ffmpeg-win-x86_64-v7.1.exe"

STATES = ["idle", "chat", "thinking", "working", "basin", "alert", "happy", "pat"]


def flatten(mood: str, indexes: list[int], folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for p in folder.glob("*.png"):
        p.unlink()
    for n, i in enumerate(indexes):
        im = Image.open(SRC / f"{mood}_{i:02d}.webp").convert("RGBA")
        bg = Image.new("RGB", (320, 360), (250, 254, 255))
        bg.paste(im, (0, 0), im)
        bg.save(folder / f"f_{n:03d}.png")


def interpolate(folder: Path, count: int, out: Path, fps: int = 30) -> None:
    subprocess.run(
        [
            str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
            "-framerate", str(count / 4.0),
            "-i", str(folder / "f_%03d.png"),
            "-vf",
            f"minterpolate=fps={fps}:mi_mode=mci:mc_mode=obmc:me_mode=bidir:vsbmc=1,format=yuv420p",
            "-c:v", "libx264", "-crf", "17", "-preset", "medium",
            str(out),
        ],
        check=True,
    )


for mood in STATES:
    count = 24 if mood == "pat" else 30
    folder = FRAMES / mood
    flatten(mood, list(range(count)), folder)
    interpolate(folder, count, OUT / f"{mood}_30fps.mp4")

# Idle: frames 3..27 gave the closest end-to-start pose while keeping 25 frames.
idle_indexes = list(range(3, 28))
idle_folder = FRAMES / "idle_trimmed"
flatten("idle", idle_indexes, idle_folder)
interpolate(idle_folder, len(idle_indexes), OUT / "idle_trimmed_30fps.mp4")

# Loop twice to make the seam visible for review.
loop_folder = FRAMES / "idle_trimmed_loop"
flatten("idle", idle_indexes + idle_indexes, loop_folder)
interpolate(loop_folder, len(idle_indexes) * 2, OUT / "idle_trimmed_loop.mp4")
