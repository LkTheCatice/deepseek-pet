"""v2 浅色背景资源。卡片直接由 Canvas 绘制，保持清晰和轻量。"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from . import light
from .paths import asset_path

UI2_VERSION = 5
S = 2
W, H = 500, 720


def _column(top: str, bottom: str, height: int) -> Image.Image:
    col = Image.new("RGBA", (1, max(2, height)))
    a = light.rgba(top, 255)
    b = light.rgba(bottom, 255)
    for y in range(height):
        t = y / (height - 1)
        col.putpixel(
            (0, y), tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(4))
        )
    return col


def make_background() -> Image.Image:
    margin = 8
    pw, ph = (W - margin * 2) * S, (H - margin * 2) * S
    radius = 22 * S
    panel = _column(light.PANEL_TOP, light.PANEL_BOTTOM, ph).resize((pw, ph)).convert(
        "RGBA"
    )

    for box, alpha in (
        ((-140 * S, -180 * S, 330 * S, 190 * S), 70),
        ((70 * S, 500 * S, 620 * S, 900 * S), 36),
    ):
        gm = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(gm).ellipse(box, fill=alpha)
        gm = gm.filter(ImageFilter.GaussianBlur(50 * S))
        layer = Image.new("RGBA", (pw, ph), light.rgba(light.AQUA_LIGHT, 255))
        layer.putalpha(gm)
        panel.alpha_composite(layer)

    deco = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    dd = ImageDraw.Draw(deco)
    for i, off in enumerate((0, 22, 44)):
        col = light.rgba(light.AQUA, 30 - i * 6)
        dd.arc(
            (-80 * S + off * S, ph - 170 * S + off * S, 300 * S + off * S, ph + 60 * S + off * S),
            200,
            340,
            fill=col,
            width=S,
        )
        dd.arc(
            (pw - 300 * S - off * S, ph - 190 * S + off * S, pw + 80 * S - off * S, ph + 60 * S + off * S),
            200,
            340,
            fill=col,
            width=S,
        )
    panel.alpha_composite(deco)

    dots = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    dr = ImageDraw.Draw(dots)
    for cx, cy, rad in (
        (62, 250, 3.0),
        (64, 262, 1.6),
        (430, 220, 2.4),
        (452, 360, 3.0),
        (64, 520, 2.2),
    ):
        dr.ellipse(
            (
                (cx - rad - margin) * S,
                (cy - rad - margin) * S,
                (cx + rad - margin) * S,
                (cy + rad - margin) * S,
            ),
            outline=light.rgba(light.AQUA, 70),
            width=S,
        )
    panel.alpha_composite(dots)

    mask = Image.new("L", (pw, ph), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, pw - 1, ph - 1), radius=radius, fill=255
    )
    panel.putalpha(mask)

    border = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    ImageDraw.Draw(border).rounded_rectangle(
        (1, 1, pw - 2, ph - 2),
        radius=radius - S,
        outline=light.rgba(light.BORDER_STRONG, 245),
        width=S,
    )
    panel.alpha_composite(border)

    img = Image.new("RGBA", (W * S, H * S), (0, 0, 0, 0))
    img.alpha_composite(panel, (margin * S, margin * S))
    return img.resize((W, H), Image.Resampling.LANCZOS)


def account_card(low: bool = False) -> Image.Image:
    w, h = 444, 126
    tint_top = "#FCEFEB" if low else "#E8F7FB"
    tint_bottom = "#FFF9F6" if low else "#FBFEFF"
    img = Image.new("RGBA", (w * 2, h * 2), (0, 0, 0, 0))
    grad = _column(tint_top, tint_bottom, h * 2).resize((w * 2, h * 2))
    mask = Image.new("L", (w * 2, h * 2), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, w * 2 - 1, h * 2 - 1), radius=20 * 2, fill=255
    )
    img.paste(grad, (0, 0), mask)
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        (1, 1, w * 2 - 2, h * 2 - 2),
        radius=20 * 2,
        outline=light.rgba(light.CORAL if low else light.BORDER_STRONG, 230),
        width=2,
    )
    draw.ellipse(
        (w * 2 - 150 * 2, -70 * 2, w * 2 + 30 * 2, 110 * 2),
        fill=light.rgba(light.CORAL if low else light.AQUA_LIGHT, 28),
    )
    return img.resize((w, h), Image.Resampling.LANCZOS)


def ensure_assets(force: bool = False) -> Path:
    root = asset_path("ui2")
    manifest = root / f"v{UI2_VERSION}.txt"
    root.mkdir(parents=True, exist_ok=True)
    if manifest.exists() and not force:
        return root
    make_background().save(root / "dashboard_bg.png")
    account_card(False).save(root / "account.png")
    account_card(True).save(root / "account_low.png")
    manifest.write_text(str(UI2_VERSION), encoding="utf-8")
    return root


if __name__ == "__main__":
    ensure_assets(force=True)
    print("ui2 assets generated")
