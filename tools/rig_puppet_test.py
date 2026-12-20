"""Single-base puppet test: fixed body/legs/tail, small head nod."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "review" / "final_clean" / "idle_00.webp"
OUT = ROOT / "review" / "rig_test30"
OUT.mkdir(parents=True, exist_ok=True)

base = Image.open(BASE).convert("RGBA")
arr = np.asarray(base)
h, w = arr.shape[:2]
yy, xx = np.mgrid[0:h, 0:w]
alpha = arr[:, :, 3] > 0

head = alpha & (yy < 150)
legs = alpha & (yy >= 315) & (xx >= 105) & (xx <= 168)
tail_poly = np.array([(205, 270), (250, 275), (300, 320), (290, 345), (225, 340), (198, 300)])
from PIL import ImageDraw as _ImageDraw

tail_mask_img = Image.new("L", (w, h), 0)
_ImageDraw.Draw(tail_mask_img).polygon([tuple(p) for p in tail_poly], fill=255)
tail = alpha & (np.asarray(tail_mask_img) > 0)


def soft(mask: np.ndarray, radius: float = 1.5) -> Image.Image:
    im = Image.fromarray((mask * 255).astype(np.uint8), "L")
    return im.filter(ImageFilter.GaussianBlur(radius))


head_a = Image.fromarray((head * 255).astype(np.uint8), "L").filter(ImageFilter.MinFilter(3))
legs_a = Image.fromarray((legs * 255).astype(np.uint8), "L")
tail_a = Image.fromarray((tail * 255).astype(np.uint8), "L")
body_cut = alpha & (yy < 145)
body_cut_a = Image.fromarray((body_cut * 255).astype(np.uint8), "L")
body_a = Image.fromarray((alpha * 255).astype(np.uint8), "L")
for mask in (body_cut_a, legs_a, tail_a):
    body_a = Image.fromarray(
        np.minimum(np.asarray(body_a), 255 - np.asarray(mask)).astype(np.uint8), "L"
    )


def layer(mask: Image.Image) -> Image.Image:
    out = base.copy()
    out.putalpha(Image.fromarray(
        (np.asarray(out.getchannel("A")) * (np.asarray(mask) / 255.0)).astype(np.uint8),
        "L",
    ))
    return out


def bleed_rgb(im: Image.Image, passes: int = 3) -> Image.Image:
    """Fill transparent RGB with nearby opaque colour so alpha edges do not
    show white fringes when a layer is rotated over the body."""
    arr = np.asarray(im.convert("RGBA")).copy()
    for _ in range(passes):
        src = arr.copy()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            shifted = np.roll(src, (dy, dx), axis=(0, 1))
            fill = (arr[:, :, 3] == 0) & (shifted[:, :, 3] > 0)
            arr[fill, :3] = shifted[fill, :3]
    return Image.fromarray(arr, "RGBA")


head_layer = bleed_rgb(layer(head_a))
body_layer = bleed_rgb(layer(body_a))
legs_layer = bleed_rgb(layer(legs_a))
tail_layer = bleed_rgb(layer(tail_a))


# Layer proof on a light checker background.
def preview(im: Image.Image) -> Image.Image:
    bg = Image.new("RGB", (320, 360), (250, 254, 255))
    bg.paste(im, (0, 0), im)
    return bg


sheet = Image.new("RGB", (4 * 330, 410), (245, 250, 252))
d = ImageDraw.Draw(sheet)
font = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 18)
for i, (label, im) in enumerate(
    (("base", base), ("head", head_layer), ("body", body_layer), ("legs", legs_layer))
):
    sheet.paste(preview(im), (i * 330 + 5, 40))
    d.text((i * 330 + 8, 10), label, font=font, fill=(20, 70, 88))
sheet.save(ROOT / "review" / "rig_layers.png")

# Head nod test: body/legs/tail fixed; head rotates around the neck.
FRAMES = 120
for i in range(FRAMES):
    phase = 2 * math.pi * i / FRAMES
    angle = 1.8 * math.sin(phase)
    dy = 1.2 * math.sin(phase)
    head_moved = head_layer.rotate(
        angle, resample=Image.Resampling.BICUBIC, center=(160, 155)
    )
    moved = Image.new("RGBA", (320, 360), (0, 0, 0, 0))
    moved.alpha_composite(tail_layer)
    moved.alpha_composite(body_layer)
    moved.alpha_composite(legs_layer)
    head_moved = head_moved.transform(
        (320, 360), Image.AFFINE, (1, 0, 0, 0, 1, dy),
        resample=Image.Resampling.BICUBIC,
    )
    moved.alpha_composite(head_moved)
    moved.save(OUT / f"f_{i:03d}.webp", "WEBP", lossless=True, method=4)













