"""界面用渐变卡片、背景和阴影资源。"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from . import theme
from .paths import asset_path

UI_VERSION = 3
S = 2


def _column(top: str, bottom: str, height: int) -> Image.Image:
    col = Image.new("RGBA", (1, max(2, height)))
    a = theme.rgba(top, 255)
    b = theme.rgba(bottom, 255)
    for y in range(height):
        t = y / (height - 1)
        col.putpixel((0, y), tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(4)))
    return col


def _rounded_mask(size: tuple[int, int], radius: int) -> Image.Image:
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=255
    )
    return mask


def make_card(
    width: int,
    height: int,
    radius: int = 16,
    *,
    top: str = "#10243A",
    bottom: str = "#0B1A2C",
    border: str = "#1A3B57",
) -> Image.Image:
    w, h = width * S, height * S
    card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    grad = _column(top, bottom, h).resize((w, h))
    mask = _rounded_mask((w, h), radius * S)
    card.paste(grad, (0, 0), mask)
    draw = ImageDraw.Draw(card)
    draw.rounded_rectangle(
        (1, 1, w - 2, h - 2),
        radius=radius * S,
        outline=theme.rgba(border, 255),
        width=S,
    )
    # 顶部高光
    draw.line(
        [(radius * S, 2), (w - radius * S, 2)],
        fill=(255, 255, 255, 18),
        width=S,
    )
    return card.resize((width, height), Image.Resampling.LANCZOS)


def make_background(width: int = 460, height: int = 720) -> Image.Image:
    w, h = width * S, height * S
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))

    # 外阴影
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle(
        (18, 16, w - 18, h - 12),
        radius=52,
        fill=(0, 0, 0, 255),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(16 * S))
    img.alpha_composite(shadow)

    # 面板渐变
    panel_box = (16, 10, w - 16, h - 10)
    pw, ph = panel_box[2] - panel_box[0], panel_box[3] - panel_box[1]
    grad = _column("#0C1A2C", "#060E1A", ph).resize((pw, ph))
    mask = Image.new("L", (pw, ph), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, pw - 1, ph - 1), radius=52, fill=255
    )
    panel = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    panel.paste(grad, (0, 0), mask)
    img.alpha_composite(panel, (panel_box[0], panel_box[1]))

    # 顶部青色氛围光
    glow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse(
        (-160, -250, 620, 330),
        fill=theme.rgba(theme.CYAN, 26),
    )
    gd.ellipse(
        (520, -210, 1120, 260),
        fill=theme.rgba(theme.BLUE, 34),
    )
    gd.ellipse(
        (120, 1250, 920, 1650),
        fill=theme.rgba(theme.CYAN, 14),
    )
    glow = glow.filter(ImageFilter.GaussianBlur(80))
    # 只在面板内部显示光晕
    clip = Image.new("L", (w, h), 0)
    ImageDraw.Draw(clip).rounded_rectangle(
        (panel_box[0] + 2, panel_box[1] + 2, panel_box[2] - 2, panel_box[3] - 2),
        radius=50,
        fill=255,
    )
    glow.putalpha(Image.composite(glow.getchannel("A"), Image.new("L", (w, h), 0), clip))
    img.alpha_composite(glow)

    # 底部海浪装饰
    deco = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dd = ImageDraw.Draw(deco)
    for offset, alpha in ((0, 24), (24, 18), (48, 12)):
        y = h - 76 + offset
        dd.arc(
            (-160 + offset, y - 90, 560 + offset, y + 90),
            200,
            340,
            fill=theme.rgba(theme.CYAN, alpha),
            width=2 * S,
        )
        dd.arc(
            (360 - offset, y - 120, 1120 - offset, y + 90),
            200,
            340,
            fill=theme.rgba(theme.BLUE, alpha),
            width=2 * S,
        )
    img.alpha_composite(deco)

    # 细微圆点纹理
    dots = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dot_draw = ImageDraw.Draw(dots)
    for yy in range(120, h - 60, 46):
        for xx in range(46, w - 40, 46):
            dot_draw.ellipse(
                (xx, yy, xx + 1.2 * S, yy + 1.2 * S),
                fill=(150, 215, 245, 14),
            )
    img.alpha_composite(dots)

    # 边框
    border = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    bd = ImageDraw.Draw(border)
    bd.rounded_rectangle(
        (panel_box[0], panel_box[1], panel_box[2] - 1, panel_box[3] - 1),
        radius=52,
        outline=(40, 88, 125, 230),
        width=S,
    )
    img.alpha_composite(border)
    return img.resize((width, height), Image.Resampling.LANCZOS)


def make_shadow() -> Image.Image:
    w, h = 260, 42
    img = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((26 * S, 12 * S, (w - 26) * S, (h - 10) * S), fill=(0, 8, 16, 135))
    img = img.filter(ImageFilter.GaussianBlur(8 * S))
    return img.resize((w, h), Image.Resampling.LANCZOS)


def ensure_ui_assets(force: bool = False) -> Path:
    root = asset_path("ui")
    manifest = root / f"v{UI_VERSION}.txt"
    root.mkdir(parents=True, exist_ok=True)
    if manifest.exists() and not force:
        return root
    make_background(460, 720).save(root / "dashboard_bg.png")
    make_shadow().save(root / "pet_shadow.png")
    make_card(408, 104, 18).save(root / "card_balance.png")
    make_card(408, 108, 18).save(root / "card_metrics.png")
    make_card(408, 194, 20, top="#0B1B2D", bottom="#091625").save(root / "card_stream.png")
    make_card(196, 70, 15, top="#10253C", bottom="#0B1B2C").save(root / "stat_small.png")
    manifest.write_text(str(UI_VERSION), encoding="utf-8")
    return root


if __name__ == "__main__":
    ensure_ui_assets(force=True)
    print("ui assets generated")
