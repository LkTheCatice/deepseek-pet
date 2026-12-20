from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
A = ROOT / "review" / "final_clean"
B = ROOT / "review" / "warp_alert"
OUT = ROOT / "review" / "warp_alert_frames"
OUT.mkdir(parents=True, exist_ok=True)
font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 17)

for i in range(30):
    canvas = Image.new("RGB", (660, 400), (245, 250, 252))
    d = ImageDraw.Draw(canvas)
    for j, (label, folder) in enumerate((("原版", A), ("原像素变形", B))):
        im = Image.open(folder / f"alert_{i:02d}.webp").convert("RGBA")
        bg = Image.new("RGB", (320, 360), (250, 254, 255))
        bg.paste(im, (0, 0), im)
        canvas.paste(bg, (j * 330 + 5, 35))
        d.text((j * 330 + 8, 8), label, font=font, fill=(20, 70, 88))
    canvas.save(OUT / f"f_{i:02d}.png")

ffmpeg = ROOT / ".video_deps" / "imageio_ffmpeg" / "binaries" / "ffmpeg-win-x86_64-v7.1.exe"
subprocess.run(
    [
        str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y",
        "-framerate", "7.5", "-i", str(OUT / "f_%02d.png"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16",
        str(ROOT / "review" / "warp_alert_compare.mp4"),
    ],
    check=True,
)
