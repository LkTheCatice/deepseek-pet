"""Generate native-resolution frame-count previews from the current clean assets.

No app/exe changes.  Preview only.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "assets" / "pet"
FRAMES = ROOT / "review" / "framecount_frames"
OUT = ROOT / "review" / "framecount_preview"
FRAMES.mkdir(parents=True, exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)
FFMPEG = ROOT / ".video_deps" / "imageio_ffmpeg" / "binaries" / "ffmpeg-win-x86_64-v7.1.exe"

STATES = ["idle", "chat", "alert", "pat"]


def render(mood: str, fps: float, suffix: str) -> None:
    folder = FRAMES / mood
    folder.mkdir(parents=True, exist_ok=True)
    count = 24 if mood == "pat" else 30
    for p in folder.glob("*.png"):
        p.unlink()
    for i in range(count):
        im = Image.open(SRC / f"{mood}_{i:02d}.webp").convert("RGBA")
        bg = Image.new("RGB", (320, 360), (250, 254, 255))
        bg.paste(im, (0, 0), im)
        bg.save(folder / f"f_{i:03d}.png")
    subprocess.run(
        [
            str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
            "-framerate", str(count / 4.0),
            "-i", str(folder / "f_%03d.png"),
            "-vf",
            f"minterpolate=fps={fps}:mi_mode=mci:mc_mode=obmc:me_mode=bidir:vsbmc=1,format=yuv420p",
            "-c:v", "libx264", "-crf", "17", "-preset", "medium",
            str(OUT / f"{mood}_{suffix}.mp4"),
        ],
        check=True,
    )


for mood in STATES:
    render(mood, 15, "15fps")
    render(mood, 30, "30fps")
render("idle", 60, "60fps")
