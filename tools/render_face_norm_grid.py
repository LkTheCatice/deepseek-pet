from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
STATES = [
    ("ds6", "idle"), ("ds2", "chat"), ("ds1", "thinking"), ("ds4", "working"),
    ("ds7", "basin"), ("ds3", "alert"), ("ds8", "happy"), ("ds3(1)", "pat"),
]
OUT = ROOT / "review" / "face_norm_grid_video"
OUT.mkdir(parents=True, exist_ok=True)
font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 17)
cw, ch = 240, 300


def path_for(mood: str, n: int) -> Path:
    count = 24 if mood in ("pat", "poke") else 30
    return ROOT / "review" / "face_norm" / f"{mood}_{n % count:02d}.webp"


for n in range(30):
    out = Image.new("RGB", (4 * cw, 2 * ch), (245, 250, 252))
    d = ImageDraw.Draw(out)
    for idx, (src, mood) in enumerate(STATES):
        col, row = idx % 4, idx // 4
        x, y = col * cw, row * ch
        im = Image.open(path_for(mood, n)).convert("RGBA")
        bg = Image.new("RGB", (320, 360), (250, 254, 255))
        bg.paste(im, (0, 0), im)
        bg.thumbnail((cw - 20, ch - 36))
        out.paste(bg, (x + (cw - bg.width) // 2, y + 28))
        d.text((x + 10, y + 6), f"{src} · {mood}", font=font, fill=(20, 70, 88))
    out.save(OUT / f"f_{n:02d}.png")
