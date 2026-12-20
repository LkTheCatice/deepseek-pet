"""Repair lower-body composite seams.

Instead of pasting a fixed skirt/legs patch (which tears when the body bobs),
this keeps every state's original skirt and only replaces the visible legs and
shoes with one clean reference pair. The reference pair is anchored to each
frame's own visible-leg top, so it always meets that frame's hem.
"""

from __future__ import annotations

from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "review" / "hair_feet_norm"
REF = ROOT / "review" / "face_norm" / "idle_00.webp"
OUT = ROOT / "review" / "fixed_norm"
OUT.mkdir(parents=True, exist_ok=True)
BOTTOM = 353

STATES = ["idle", "chat", "thinking", "working", "basin", "alert", "happy", "pat"]


def lower_mask(arr: np.ndarray) -> np.ndarray:
    h, w = arr.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    r, g, b = (arr[:, :, i].astype(np.int16) for i in range(3))
    skin = (
        (yy >= 295) & (xx > 95) & (xx < 225)
        & (r > 168) & (g > 128) & (b > 100)
        & (r > g + 4) & (g > b - 12)
    )
    shoe = (
        (yy >= 325) & (xx > 95) & (xx < 225)
        & (b > 55) & (b > r + 8) & (b > g + 2) & (r < 105)
    )
    return (arr[:, :, 3] > 0) & (skin | shoe)


def make_reference() -> Image.Image:
    frame = Image.open(REF).convert("RGBA")
    arr = np.asarray(frame).copy()
    mask = lower_mask(arr)
    ys, xs = np.where(mask)
    x1, x2 = int(xs.min()), int(xs.max())
    y1, y2 = int(ys.min()), int(ys.max())
    pad = 1
    x1, y1 = max(0, x1 - pad), max(0, y1 - pad)
    x2, y2 = min(320, x2 + pad + 1), min(360, y2 + pad + 1)
    crop = Image.new("RGBA", (x2 - x1, y2 - y1), (0, 0, 0, 0))
    alpha = Image.fromarray((mask[y1:y2, x1:x2] * 255).astype(np.uint8), "L")
    alpha = alpha.filter(ImageFilter.MaxFilter(3))
    crop.paste(frame.crop((x1, y1, x2, y2)), (0, 0), alpha)
    return crop


def leg_top_and_center(arr: np.ndarray, mask: np.ndarray) -> tuple[int, int]:
    ys, xs = np.where(mask)
    if len(ys) == 0:
        return 310, 160
    return int(ys.min()), int(round(xs.mean()))


def main() -> None:
    ref = make_reference()
    for mood in STATES:
        for path in sorted(SRC.glob(f"{mood}_*.webp")):
            frame = Image.open(path).convert("RGBA")
            arr = np.asarray(frame).copy()
            mask = lower_mask(arr)
            top, center = leg_top_and_center(arr, mask)
            # Erase only original skin/shoes; the skirt stays untouched.
            arr[:, :, 3] = np.where(mask, 0, arr[:, :, 3])
            base = Image.fromarray(arr, "RGBA")
            target_h = max(16, BOTTOM - top + 2)
            scale = min(1.35, max(0.75, target_h / max(1, ref.height)))
            sw = max(8, round(ref.width * scale))
            sh = max(8, round(ref.height * scale))
            sprite = ref.resize((sw, sh), Image.Resampling.LANCZOS)
            base.alpha_composite(
                sprite,
                (center - sw // 2, BOTTOM - sh + 2),
            )
            base.save(OUT / path.name, "WEBP", lossless=True, method=4)


if __name__ == "__main__":
    main()
