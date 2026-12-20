"""DeepSeek 小蓝鱼：基于用户提供的 Q 版立绘生成桌宠动画资源。

角色立绘来自 assets/reference/chibi.jpg，先离线抠成透明 PNG
（assets/reference/cutout_clean.png），运行时只做缩放、漂浮和简单的
表情装饰，不再重绘脸部，以保持原图细节。
"""

from __future__ import annotations

import math
from collections import deque
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from .paths import asset_path

ART_VERSION = 10

W, H = 320, 360
CHAR_HEIGHT = 344
CHAR_BOTTOM = 354
CONTENT_TOP = 10

MOOD_FRAMES = {
    "idle": 121,
    "chat": 117,
    "thinking": 117,
    "happy": 117,
    "error": 117,
    "sleepy": 117,
    "working": 117,
    "alert": 117,
    "plan": 117,
    "basin": 117,
    "watch": 121,
    "pat": 24,
    "poke": 24,
}

# idle is 0.8x via 121 frames; other actions are 30fps. Click waves keep the
# original pre-interpolation 24-frame timing instead of the AI-interpolated
# sequence.
MOOD_FRAME_STEP: dict[str, int] = {}
MOOD_INTERVAL_MS: dict[str, int] = {"pat": 166, "poke": 166}
DEFAULT_INTERVAL_MS = 33

THOUGHT_POINTS = ((284, 150), (298, 129), (308, 108))
SPARKLES = ((58, 190, 8), (267, 148, 7), (296, 245, 5), (47, 280, 5))
Z_POINTS = ((270, 126, 18), (291, 103, 15), (307, 82, 12))


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in (
        "C:/Windows/Fonts/msyhbd.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/segoeui.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _fallback_cutout(source: Image.Image) -> Image.Image:
    """没有离线抠图结果时，用白底泛洪做一层兜底。"""
    src = source.convert("RGB")
    w, h = src.size
    px = src.load()
    bg = bytearray(w * h)
    q: deque[tuple[int, int]] = deque()
    for x in range(w):
        for y in (0, h - 1):
            q.append((x, y))
    for y in range(h):
        for x in (0, w - 1):
            q.append((x, y))
    while q:
        x, y = q.popleft()
        idx = y * w + x
        if bg[idx]:
            continue
        r, g, b = px[x, y]
        if min(r, g, b) < 246:
            continue
        bg[idx] = 1
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                q.append((nx, ny))
    out = src.convert("RGBA")
    op = out.load()
    mask = Image.new("L", (w, h), 0)
    mask.putdata([255 if v else 0 for v in bg])
    band = mask.filter(ImageFilter.MaxFilter(5)).load()
    mp = mask.load()
    for y in range(h):
        for x in range(w):
            r, g, b, a = op[x, y]
            if mp[x, y]:
                op[x, y] = (r, g, b, 0)
            elif band[x, y] and min(r, g, b) > 230:
                lum = 0.299 * r + 0.587 * g + 0.114 * b
                op[x, y] = (r, g, b, max(0, min(255, int((255 - lum) * 8))))
    return out


_CHAR_CACHE: Image.Image | None = None


def _harden_alpha(image: Image.Image, threshold: int = 110) -> Image.Image:
    """把半透明边缘变成二值 alpha，并收缩 1px 去掉透明色键黑边。"""
    image = image.convert("RGBA")
    alpha = image.getchannel("A").filter(ImageFilter.MinFilter(3))
    alpha = alpha.point(lambda value: 255 if value >= threshold else 0)
    image.putalpha(alpha)
    return image


def _load_character() -> Image.Image:
    global _CHAR_CACHE
    if _CHAR_CACHE is not None:
        return _CHAR_CACHE
    cleaned = asset_path("reference", "cutout_clean.png")
    if cleaned.exists():
        image = Image.open(cleaned).convert("RGBA")
    else:
        source = asset_path("reference", "chibi.jpg")
        if not source.exists():
            raise FileNotFoundError(
                "缺少角色立绘 assets/reference/chibi.jpg 或 cutout_clean.png"
            )
        image = _fallback_cutout(Image.open(source))
    bbox = image.getbbox()
    if not bbox:
        raise ValueError("角色立绘的透明区域为空")
    image = image.crop(bbox)
    height = CHAR_HEIGHT
    width = max(1, round(image.width * height / image.height))
    if width > 300:
        width = 300
        height = max(1, round(image.height * width / image.width))
    image = image.resize((width, height), Image.Resampling.LANCZOS)
    image = _harden_alpha(image)
    _CHAR_CACHE = image
    return image


def _star(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill) -> None:
    points = [
        (cx, cy - r),
        (cx + r * 0.28, cy - r * 0.28),
        (cx + r, cy),
        (cx + r * 0.28, cy + r * 0.28),
        (cx, cy + r),
        (cx - r * 0.28, cy + r * 0.28),
        (cx - r, cy),
        (cx - r * 0.28, cy - r * 0.28),
    ]
    draw.polygon(points, fill=fill)


def _paste_character(canvas: Image.Image, char: Image.Image, bob: float, sway: float) -> tuple[int, int]:
    x = round((W - char.width) / 2 + sway)
    y = round(CHAR_BOTTOM - char.height + bob)
    canvas.alpha_composite(char, (x, y))
    return x, y


def _draw_thought(canvas: Image.Image, phase: float) -> None:
    draw = ImageDraw.Draw(canvas)
    for idx, (cx, cy) in enumerate(THOUGHT_POINTS):
        pulse = 0.7 + 0.3 * math.sin(phase + idx * 0.8)
        r = 2.0 + 1.6 * pulse
        # 深色底让气泡在浅色桌面上也能看清；纯色避免黑键透明问题。
        draw.ellipse(
            (cx - r - 2, cy - r - 2, cx + r + 2, cy + r + 2),
            fill=(9, 24, 40, 255),
            outline=(111, 226, 255, 255),
            width=1,
        )
        draw.ellipse(
            (cx - r, cy - r, cx + r, cy + r),
            fill=(181, 247, 255, 255),
        )
        draw.ellipse(
            (cx - 2.0, cy - 2.0, cx - 0.2, cy - 0.2),
            fill=(255, 255, 255, 255),
        )


def _draw_sparkles(canvas: Image.Image, phase: float) -> None:
    draw = ImageDraw.Draw(canvas)
    for idx, (cx, cy, size) in enumerate(SPARKLES):
        pulse = 0.45 + 0.55 * abs(math.sin(phase * 1.3 + idx * 1.7))
        _star(draw, cx, cy, size * pulse, (194, 250, 255, 255))
        _star(draw, cx, cy, size * pulse * 0.45, (255, 240, 181, 255))


def _draw_sweat(canvas: Image.Image) -> None:
    draw = ImageDraw.Draw(canvas)
    # 额头侧边的小汗滴
    cx, cy = 296, 153
    draw.polygon(
        [
            (cx, cy - 12),
            (cx + 7, cy - 1),
            (cx + 6, cy + 8),
            (cx, cy + 12),
            (cx - 6, cy + 8),
            (cx - 7, cy - 1),
        ],
        fill=(182, 239, 255, 255),
        outline=(42, 119, 157, 255),
    )
    draw.ellipse((cx - 3, cy - 2, cx - 1, cy + 1), fill=(255, 255, 255, 255))


def _draw_sleep(canvas: Image.Image, phase: float) -> None:
    draw = ImageDraw.Draw(canvas)
    font = _load_font(16)
    for idx, (x, y, size) in enumerate(Z_POINTS):
        yy = int(y - math.sin(phase + idx) * 2)
        draw.text((x, yy), "z", font=font, fill=(159, 230, 255, 255), stroke_width=1, stroke_fill=(8, 24, 42, 255))


def _draw_error_tint(char: Image.Image) -> Image.Image:
    dim = ImageEnhance.Color(char).enhance(0.55)
    dim = ImageEnhance.Brightness(dim).enhance(0.9)
    return dim


def _heart(draw: ImageDraw.ImageDraw, cx: float, cy: float, size: float, fill, outline) -> None:
    points = []
    for i in range(64):
        t = i / 64 * math.tau
        x = 16 * (math.sin(t) ** 3)
        y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
        points.append((cx + x * size / 32, cy + y * size / 32))
    draw.polygon(points, fill=fill, outline=outline)


def _draw_work_card(canvas: Image.Image, phase: float) -> None:
    d = ImageDraw.Draw(canvas)
    rose = math.sin(phase * 1.3) * 2
    x1, y1 = 242, 206 + rose
    x2, y2 = 304, 262 + rose
    d.rounded_rectangle(
        (x1, y1, x2, y2), radius=9,
        fill=(255, 253, 246, 255), outline=(147, 206, 222, 255), width=1,
    )
    d.rounded_rectangle(
        (x1 + 8, y1 + 9, x1 + 23, y1 + 20), radius=4,
        fill=(190, 236, 247, 255), outline=None,
    )
    for i, width in enumerate((36, 28, 34)):
        yy = y1 + 17 + i * 9
        d.rounded_rectangle(
            (x1 + 8, yy, x1 + 8 + width, yy + 3), radius=1.5,
            fill=(125, 190, 210, 255), outline=None,
        )
    # 小铅笔
    d.polygon(
        [(x2 - 6, y2 - 13), (x2 + 5, y2 - 25), (x2 + 11, y2 - 19), (x2, y2 - 7)],
        fill=(247, 195, 79, 255), outline=(83, 92, 106, 255),
    )
    d.polygon(
        [(x2 + 5, y2 - 25), (x2 + 11, y2 - 19), (x2 + 14, y2 - 26)],
        fill=(238, 158, 149, 255), outline=(83, 92, 106, 255),
    )
    # 正在处理的三颗小点
    for i in range(3):
        rr = 1.6 + 0.9 * (0.5 + 0.5 * math.sin(phase * 4 + i * 1.2))
        cx = x1 + 10 + i * 8
        d.ellipse((cx - rr, y2 + 8 - rr, cx + rr, y2 + 8 + rr), fill=(84, 191, 217, 255))


def _draw_alert_bubble(canvas: Image.Image, symbol: str, accent) -> None:
    d = ImageDraw.Draw(canvas)
    cx, cy = 291, 105
    d.ellipse(
        (cx - 17, cy - 17, cx + 17, cy + 17),
        fill=(255, 253, 248, 255), outline=accent, width=2,
    )
    d.polygon(
        [(cx - 8, cy + 13), (cx + 4, cy + 13), (cx - 3, cy + 24)],
        fill=(255, 253, 248, 255), outline=accent,
    )
    d.line([(cx - 7, cy + 13), (cx + 3, cy + 13)], fill=(255, 253, 248, 255), width=2)
    font = _load_font(22)
    d.text((cx, cy - 1), symbol, font=font, fill=accent, anchor="mm")


def _draw_basin(canvas: Image.Image, phase: float) -> None:
    d = ImageDraw.Draw(canvas)
    shiver = math.sin(phase * 4.5) * 1.1
    cx = 160 + shiver
    dark = (75, 96, 111, 255)
    steel = (151, 176, 191, 255)
    light = (229, 241, 246, 255)
    # 盆身
    d.ellipse((cx - 58, 307, cx + 58, 356), fill=steel, outline=dark, width=2)
    d.rectangle((cx - 55, 322, cx + 55, 345), fill=steel)
    d.ellipse((cx - 58, 334, cx + 58, 360), fill=(108, 132, 146, 255), outline=dark, width=2)
    d.ellipse((cx - 64, 298, cx + 64, 334), fill=light, outline=dark, width=2)
    d.ellipse((cx - 53, 304, cx + 53, 327), fill=(98, 121, 136, 255), outline=dark, width=1)
    # 高光
    d.arc((cx - 48, 306, cx + 20, 326), 195, 320, fill=(255, 255, 255, 220), width=2)
    # 盆耳
    d.arc((cx - 76, 309, cx - 48, 335), 80, 260, fill=dark, width=3)
    d.arc((cx + 48, 309, cx + 76, 335), 280, 100, fill=dark, width=3)
    # 一枚硬币
    d.ellipse((cx + 18, 320, cx + 34, 330), fill=(247, 201, 91, 255), outline=(136, 99, 42, 255))
    d.text((cx + 26, 325), "¥", font=_load_font(8), fill=(132, 91, 30, 255), anchor="mm")


def _draw_pat(canvas: Image.Image, phase: float) -> None:
    d = ImageDraw.Draw(canvas)
    for i, (cx, cy, size) in enumerate(((92, 132, 15), (126, 101, 11), (207, 121, 13))):
        yy = cy - (math.sin(phase * 2 + i) * 6 + 6)
        _heart(
            d, cx, yy, size,
            fill=(255, 166, 185, 235), outline=(164, 78, 100, 230),
        )
    d.arc((108, 102, 208, 170), 205, 335, fill=(242, 164, 180, 170), width=2)


def _draw_poke(canvas: Image.Image, phase: float) -> None:
    d = ImageDraw.Draw(canvas)
    cx, cy = 302, 155
    r = 15 + math.sin(phase * 2) * 1.5
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 251, 243, 255), outline=(228, 111, 93, 255), width=2)
    d.text((cx, cy - 1), "!", font=_load_font(21), fill=(222, 92, 78, 255), anchor="mm")


def _frame(mood: str, index: int, count: int) -> Image.Image:
    phase = index / count * math.tau
    bob = math.sin(phase) * 2.8
    sway = math.sin(phase * 0.55) * 1.2
    char = _load_character()
    if mood in ("error", "sleepy"):
        char = _draw_error_tint(char)
    if mood == "happy":
        bob = -abs(math.sin(phase)) * 4.5 + 0.5
    elif mood == "thinking":
        bob = math.sin(phase) * 2.0 + 1.0
    elif mood == "sleepy":
        bob = math.sin(phase) * 1.0 + 2.5
    elif mood == "working":
        bob = math.sin(phase * 2) * 1.4
        sway = math.sin(phase) * 0.7
    elif mood == "alert":
        bob = -1.2 + math.sin(phase * 4) * 0.8
        sway = math.sin(phase * 4) * 1.2
    elif mood == "plan":
        bob = math.sin(phase) * 1.6 - 1.0
    elif mood == "basin":
        bob = math.sin(phase) * 1.2 + 1.0
        sway = math.sin(phase * 4.5) * 0.9
    elif mood == "pat":
        bob = -abs(math.sin(phase)) * 3.4
    elif mood == "poke":
        bob = -abs(math.sin(phase)) * 5.0
        sway = math.sin(phase * 3) * 1.5
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    _paste_character(canvas, char, bob, sway)
    if mood == "thinking":
        _draw_thought(canvas, phase)
    elif mood == "happy":
        _draw_sparkles(canvas, phase)
    elif mood == "error":
        _draw_sweat(canvas)
    elif mood == "sleepy":
        _draw_sleep(canvas, phase)
    elif mood == "working":
        _draw_work_card(canvas, phase)
    elif mood == "alert":
        _draw_alert_bubble(canvas, "!", (227, 101, 85, 255))
    elif mood == "plan":
        _draw_alert_bubble(canvas, "?", (139, 116, 209, 255))
    elif mood == "basin":
        _draw_basin(canvas, phase)
    elif mood == "pat":
        _draw_pat(canvas, phase)
    elif mood == "poke":
        _draw_poke(canvas, phase)
    return canvas


def _icon() -> Image.Image:
    char = _load_character()
    # 取头部区域做头像，保留蝴蝶结和女仆头饰。
    head_h = int(char.height * 0.58)
    head = char.crop((0, 0, char.width, head_h))
    size = 256
    icon = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    grad = Image.new("RGBA", (size, size))
    for y in range(size):
        t = y / (size - 1)
        color = (
            int(15 + (7 - 15) * t),
            int(48 + (20 - 48) * t),
            int(86 + (38 - 86) * t),
            255,
        )
        for x in range(size):
            grad.putpixel((x, y), color)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, size - 1, size - 1), radius=58, fill=255
    )
    icon.paste(grad, (0, 0), mask)
    scale = min(228 / head.width, 228 / head.height)
    head = head.resize(
        (max(1, int(head.width * scale)), max(1, int(head.height * scale))),
        Image.Resampling.LANCZOS,
    )
    icon.alpha_composite(head, ((size - head.width) // 2, 16))
    draw = ImageDraw.Draw(icon)
    draw.rounded_rectangle(
        (2, 2, size - 3, size - 3),
        radius=57,
        outline=(105, 226, 255, 230),
        width=2,
    )
    return icon


def _preview() -> Image.Image:
    moods = ("idle", "thinking", "happy", "error", "sleepy")
    labels = ("待机", "思考", "开心", "出错", "困困")
    cell_w, cell_h = W, H + 40
    sheet = Image.new("RGBA", (cell_w * len(moods), cell_h), (9, 19, 33, 255))
    d = ImageDraw.Draw(sheet)
    font = _load_font(18)
    for i, (mood, label) in enumerate(zip(moods, labels)):
        frame = _frame(mood, 2, MOOD_FRAMES[mood])
        sheet.alpha_composite(frame, (i * cell_w, 0))
        d = ImageDraw.Draw(sheet)
        d.rounded_rectangle(
            (i * cell_w + 122, 371, i * cell_w + 198, 397),
            radius=13,
            fill=(12, 34, 52, 255),
            outline=(31, 82, 109, 255),
        )
        d.text(
            (i * cell_w + 160, 384),
            label,
            font=font,
            fill=(180, 222, 239, 255),
            anchor="mm",
        )
    return sheet


def ensure_assets(force: bool = False) -> Path:
    root = asset_path("pet")
    manifest = root / f"v{ART_VERSION}.txt"
    if manifest.exists() and not force:
        return root
    root.mkdir(parents=True, exist_ok=True)
    for old in root.glob("*.png"):
        old.unlink(missing_ok=True)
    for mood, count in MOOD_FRAMES.items():
        for i in range(count):
            _frame(mood, i, count).save(root / f"{mood}_{i:02d}.png", optimize=True)
    icon = _icon()
    icon.save(asset_path("app.png"))
    icon.save(
        asset_path("app.ico"),
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    _preview().convert("RGB").save(asset_path("preview.png"), optimize=True)
    manifest.write_text(str(ART_VERSION), encoding="utf-8")
    return root


def frame_path(mood: str, index: int) -> Path:
    count = MOOD_FRAMES.get(mood, MOOD_FRAMES["idle"])
    stem = f"{mood}_{index % count:02d}"
    root = asset_path("pet")
    for suffix in (".webp", ".png"):
        candidate = root / f"{stem}{suffix}"
        if candidate.exists():
            return candidate
    return root / f"{stem}.webp"


def preview_sheet(path: Path) -> None:
    _preview().convert("RGB").save(path)


if __name__ == "__main__":
    ensure_assets(force=True)
    preview_sheet(asset_path("preview.png"))
    print("assets generated")
