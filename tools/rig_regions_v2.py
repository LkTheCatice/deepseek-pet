"""Refined region guide with coordinates, for user correction."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "review" / "final_clean" / "idle_00.webp"
OUT = ROOT / "review" / "rig_regions_v2.png"

base = Image.open(BASE).convert("RGBA")
W, H = 760, 500
canvas = Image.new("RGB", (W, H), (245, 250, 252))
ox, oy = 30, 80
bg = Image.new("RGB", (320, 360), (250, 254, 255))
bg.paste(base, (0, 0), base)
canvas.paste(bg, (ox, oy))

d = ImageDraw.Draw(canvas)
small = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 13)
font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 16)

# coordinate grid on the sprite
for x in range(0, 321, 20):
    color = (220, 232, 236) if x % 100 else (190, 210, 218)
    d.line((ox + x, oy, ox + x, oy + 360), fill=color, width=1)
for y in range(0, 361, 20):
    color = (220, 232, 236) if y % 100 else (190, 210, 218)
    d.line((ox, oy + y, ox + 320, oy + y), fill=color, width=1)
for x in range(0, 321, 40):
    d.text((ox + x + 1, oy + 362), str(x), font=small, fill=(100, 120, 128))
for y in range(0, 361, 40):
    d.text((ox - 27, oy + y - 6), str(y), font=small, fill=(100, 120, 128))

# Region boundaries only (no opaque fill).
red = (210, 60, 60)
green = (20, 140, 70)
blue = (40, 80, 210)
# head/neck cut
d.line((ox + 70, oy + 160, ox + 250, oy + 160), fill=red, width=3)
d.text((ox + 72, oy + 164), "head/neck y=160", font=small, fill=red)
# side hair extent
d.line((ox + 55, oy + 160, ox + 55, oy + 215), fill=red, width=2)
d.line((ox + 265, oy + 160, ox + 265, oy + 215), fill=red, width=2)
# legs
d.rectangle((ox + 110, oy + 315, ox + 205, oy + 355), outline=green, width=3)
d.text((ox + 112, oy + 318), "legs y=315", font=small, fill=green)
# tail
tail = [(ox + 205, oy + 270), (ox + 250, oy + 275), (ox + 300, oy + 320),
        (ox + 290, oy + 345), (ox + 225, oy + 340), (ox + 198, oy + 300)]
d.line(tail + [tail[0]], fill=blue, width=3)
d.text((ox + 208, oy + 250), "tail root (205,270)", font=small, fill=blue)

# pivots
for (x, y), label, color in [
    ((160, 160), "head (160,160)", red),
    ((160, 318), "legs (160,318)", green),
    ((212, 275), "tail (212,275)", blue),
]:
    px, py = ox + x, oy + y
    d.ellipse((px - 5, py - 5, px + 5, py + 5), fill=color, outline="white", width=1)
    d.text((px + 8, py - 18), label, font=small, fill=color)

# notes
x0 = 380
d.text((x0, 80), "第二版：只画边界，不铺满颜色", font=font, fill=(20, 70, 88))
d.multiline_text(
    (x0, 120),
    "请确认或直接改坐标：\n\n"
    "头部：脸 + 头发为整层\n"
    "脖子分界：y ≈ 160\n"
    "两侧长发可延伸到 y ≈ 215\n\n"
    "腿脚：只从裙摆下缘开始\n"
    "腿层：x 110–205，y 315–355\n\n"
    "尾巴：从 (205,270) 附近起\n"
    "手臂：暂时留在身体层\n\n"
    "如果某个边界不对，\n"
    "直接告诉我新的 x/y 即可。",
    font=small,
    fill=(45, 65, 75),
    spacing=7,
)
canvas.save(OUT)
print(OUT)
