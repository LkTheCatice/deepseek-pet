"""Build native-resolution review material from review/final_norm.

No upscaling, no interpolation, no exe/assets changes.
"""

from __future__ import annotations

import shutil
import subprocess
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "review" / "final_norm"
OUT = ROOT / "review" / "final_assets"
GRID = ROOT / "review" / "final_assets_grid"
OUT.mkdir(parents=True, exist_ok=True)
GRID.mkdir(parents=True, exist_ok=True)
FFMPEG = ROOT / ".video_deps" / "imageio_ffmpeg" / "binaries" / "ffmpeg-win-x86_64-v7.1.exe"

STATES = [
    ("ds6", "idle"), ("ds2", "chat"), ("ds1", "thinking"), ("ds4", "working"),
    ("ds7", "basin"), ("ds3", "alert"), ("ds8", "happy"), ("ds3(1)", "pat"),
]
ALIASES = {"plan": "thinking", "error": "alert", "sleepy": "idle", "poke": "pat"}
font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 16)
title_font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 20)

# Copy the eight unique sets, then create the four aliases used by the app.
for mood in [m for _, m in STATES]:
    folder = OUT / mood
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    for path in sorted(SRC.glob(f"{mood}_*.webp")):
        shutil.copy2(path, folder / path.name)
for alias, source in ALIASES.items():
    folder = OUT / alias
    if folder.exists():
        shutil.rmtree(folder)
    shutil.copytree(OUT / source, folder)

# Contact sheet at native 320x360.
contact = Image.new("RGB", (4 * 330, 2 * 410), (245, 250, 252))
d = ImageDraw.Draw(contact)
for i, (src, mood) in enumerate(STATES):
    col, row = i % 4, i // 4
    x, y = col * 330, row * 410
    im = Image.open(SRC / f"{mood}_00.webp").convert("RGBA")
    bg = Image.new("RGB", (320, 360), (250, 254, 255))
    bg.paste(im, (0, 0), im)
    contact.paste(bg, (x + 5, y + 38))
    d.text((x + 8, y + 8), f"{src} · {mood}", font=title_font, fill=(20, 70, 88))
    count = 24 if mood == "pat" else 30
    d.text((x + 8, y + 380), f"{count} frames · native WebP", font=font, fill=(110, 140, 150))
contact.save(ROOT / "review" / "final_assets_contact.png")

# Native-rate grid animation.
for old in GRID.glob("*.png"):
    old.unlink()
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
        d.text((x + 8, y + 8), f"{src} · {mood}", font=title_font, fill=(20, 70, 88))
        d.text((x + 8, y + 380), f"{count} frames · native", font=font, fill=(110, 140, 150))
    out.save(GRID / f"f_{n:02d}.png")
subprocess.run(
    [
        str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
        "-framerate", "7.5", "-i", str(GRID / "f_%02d.png"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16",
        str(ROOT / "review" / "final_assets_grid.mp4"),
    ],
    check=True,
)

# Zip for review, no exe/data.
zip_path = ROOT / "review" / "DeepSeekPet-final-assets-320.zip"
if zip_path.exists():
    zip_path.unlink()
with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
    for folder in sorted(OUT.iterdir()):
        for path in sorted(folder.glob("*.webp")):
            zf.write(path, Path("final_assets") / folder.name / path.name)
print("zip", zip_path.stat().st_size)
