"""Draw first-pass rig regions for the single-base 2D puppet.

Preview only; no assets are modified.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "review" / "final_clean" / "idle_00.webp"
OUT = ROOT / "review" / "rig_regions.png"

base = Image.open(BASE).convert("RGBA")
canvas = Image.new("RGB", (760, 430), (245, 250, 252))
bg = Image.new("RGB", (320, 360), (250, 254, 255))
bg.paste(base, (0, 0), base)
canvas.paste(bg, (20, 45))

overlay = Image.new("RGBA", (320, 360), (0, 0, 0, 0))
d = ImageDraw.Draw(overlay)
# Rough first-pass regions: colour only, for the user to correct.
d.ellipse((30, 0, 290, 195), fill=(255, 80, 80, 85))          # head + hair
d.rectangle((100, 300, 220, 358), fill=(40, 180, 90, 100))     # legs + shoes
d.polygon([(176, 238), (250, 250), (310, 295), (300, 340), (220, 345), (190, 300)],
          fill=(60, 110, 255, 85))                             # tail
# Body is whatever is left.
canvas.paste(overlay, (20, 45), overlay)
d = ImageDraw.Draw(canvas)
font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 17)
small = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 14)
d.text((20, 10), "单基准 2D 纸偶：第一版区域划分", font=font, fill=(20, 70, 88))
# Pivots
for (x, y), label, color in [
    ((160, 158), "head pivot", (200, 30, 30)),
    ((160, 320), "leg pivot", (20, 130, 60)),
    ((215, 270), "tail pivot", (30, 70, 210)),
]:
    px, py = x + 20, y + 45
    d.ellipse((px - 4, py - 4, px + 4, py + 4), fill=color, outline="white", width=1)
    d.line((px - 10, py, px + 10, py), fill=color, width=1)
    d.line((px, py - 10, px, py + 10), fill=color, width=1)
    d.text((px + 8, py - 18), label, font=small, fill=color)
# Legend
x0 = 365
d.text((x0, 60), "红：头 + 头发", font=font, fill=(180, 50, 50))
d.text((x0, 92), "绿：双腿 + 鞋", font=font, fill=(20, 130, 60))
d.text((x0, 124), "蓝：尾巴", font=font, fill=(40, 80, 210))
d.text((x0, 156), "其余：身体/裙摆/手臂", font=font, fill=(60, 90, 100))
d.multiline_text(
    (x0, 215),
    "需要你确认：\n"
    "1. 头部与脖子分界\n"
    "2. 裙摆下缘/腿的起点\n"
    "3. 尾巴根部\n"
    "4. 手臂是否单独拆层",
    font=small,
    fill=(40, 60, 70),
    spacing=8,
)
canvas.save(OUT)
print(OUT)
