from __future__ import annotations

import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
STATES = [
    ("ds6", "idle"), ("ds2", "chat"), ("ds1", "thinking"), ("ds4", "working"),
    ("ds7", "basin"), ("ds3", "alert"), ("ds8", "happy"), ("ds3(1)", "pat"),
]
OUT = ROOT / "review" / "face_norm_video"
OUT.mkdir(parents=True, exist_ok=True)
font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 13)
cw, ch = 160, 190


def frame_path(root: Path, mood: str, n: int) -> Path:
    count = 24 if mood in ("pat", "poke") else 30
    return root / f"{mood}_{n % count:02d}.webp"


for n in range(30):
    out = Image.new("RGB", (4 * cw, 4 * ch), (245, 250, 252))
    d = ImageDraw.Draw(out)
    for idx, (src, mood) in enumerate(STATES):
        row, col = idx // 2, (idx % 2) * 2
        x, y = col * cw, row * ch
        paths = [
            ("原", frame_path(ROOT / "assets" / "pet", mood, n)),
            ("对齐", frame_path(ROOT / "review" / "face_norm", mood, n)),
        ]
        for j, (label, path) in enumerate(paths):
            im = Image.open(path).convert("RGBA")
            bg = Image.new("RGB", (320, 360), (250, 254, 255))
            bg.paste(im, (0, 0), im)
            bg.thumbnail((cw - 6, ch - 24))
            out.paste(bg, (x + j * cw + 3, y + 17))
            d.text((x + j * cw + 5, y + 2), f"{src} {label}", font=font, fill=(20, 70, 88))
    out.save(OUT / f"f_{n:02d}.png")
