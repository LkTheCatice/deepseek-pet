from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "review" / "final_clean"
GRID = ROOT / "review" / "final_clean_grid"
GRID.mkdir(parents=True, exist_ok=True)
STATES = [
    ("ds6", "idle"), ("ds2", "chat"), ("ds1", "thinking"), ("ds4", "working"),
    ("ds7", "basin"), ("ds3", "alert"), ("ds8", "happy"), ("ds3(1)", "pat"),
]
font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 16)
title = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 20)

contact = Image.new("RGB", (4 * 330, 2 * 410), (245, 250, 252))
d = ImageDraw.Draw(contact)
for i, (src, mood) in enumerate(STATES):
    col, row = i % 4, i // 4
    x, y = col * 330, row * 410
    count = 24 if mood == "pat" else 30
    im = Image.open(SRC / f"{mood}_00.webp").convert("RGBA")
    bg = Image.new("RGB", (320, 360), (250, 254, 255))
    bg.paste(im, (0, 0), im)
    contact.paste(bg, (x + 5, y + 38))
    d.text((x + 8, y + 8), f"{src} · {mood}", font=title, fill=(20, 70, 88))
    d.text((x + 8, y + 386), f"{count} frames · clean", font=font, fill=(110, 140, 150))
contact.save(ROOT / "review" / "final_clean_contact.png")

for n in range(30):
    out = Image.new("RGB", (4 * 330, 2 * 410), (245, 250, 252))
    d = ImageDraw.Draw(out)
    for i, (src, mood) in enumerate(STATES):
        col, row = i % 4, i // 4
        x, y = col * 330, row * 410
        count = 24 if mood == "pat" else 30
        im = Image.open(SRC / f"{mood}_{n % count:02d}.webp").convert("RGBA")
        bg = Image.new("RGB", (320, 360), (250, 254, 255))
        bg.paste(im, (0, 0), im)
        out.paste(bg, (x + 5, y + 38))
        d.text((x + 8, y + 8), f"{src} · {mood}", font=title, fill=(20, 70, 88))
    out.save(GRID / f"f_{n:02d}.png")

ffmpeg = ROOT / ".video_deps" / "imageio_ffmpeg" / "binaries" / "ffmpeg-win-x86_64-v7.1.exe"
subprocess.run(
    [
        str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y",
        "-framerate", "7.5", "-i", str(GRID / "f_%02d.png"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16",
        str(ROOT / "review" / "final_clean_grid.mp4"),
    ],
    check=True,
)
