"""Lower-body reference pass: one pair of legs/shoes for every state."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "review" / "hair_feet_norm"
OUT = ROOT / "review" / "lower_norm"
OUT.mkdir(parents=True, exist_ok=True)

STATES = ["idle", "chat", "thinking", "working", "basin", "alert", "happy", "pat"]
# Keep the whole idle hem + legs + shoes as one consistent lower-body unit.
LEFT, TOP, RIGHT, BOTTOM = 110, 280, 180, 353


def leg_shoe_mask(arr: np.ndarray) -> np.ndarray:
    h, w = arr.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    r, g, b = (arr[:, :, i].astype(np.int16) for i in range(3))
    skin = (yy > 295) & (xx > 90) & (xx < 230) & (r > 170) & (g > 130) & (b > 105) & (r > g + 4)
    shoe = (
        (yy > 325) & (xx > 80) & (xx < 240)
        & (b > 55) & (b > r + 8) & (b > g + 2) & (r < 100)
    )
    return (arr[:, :, 3] > 0) & (skin | shoe)


def main() -> None:
    # Clean reference: the hair/feet experiment already damaged the left shoe.
    ref = Image.open(ROOT / "review" / "face_norm" / "idle_00.webp").convert("RGBA")
    patch = ref.crop((LEFT, TOP, RIGHT, BOTTOM))

    for mood in STATES:
        paths = sorted(SRC.glob(f"{mood}_*.webp"))
        for i, path in enumerate(paths):
            frame = Image.open(path).convert("RGBA")
            arr = np.asarray(frame).copy()
            clear = leg_shoe_mask(arr)
            arr[:, :, 3] = np.where(clear, 0, arr[:, :, 3])
            base = Image.fromarray(arr, "RGBA")
            base.alpha_composite(patch, (LEFT, TOP))
            # Remove detached pale slivers left beside the reference feet.
            out = np.asarray(base).copy()
            h, w = out.shape[:2]
            yy, xx = np.mgrid[0:h, 0:w]
            r, g, b = (out[:, :, i].astype(np.int16) for i in range(3))
            pale = (out[:, :, 3] > 0) & (yy > 330) & (xx > 178) & (r > 175) & (g > 175) & (b > 175) & (np.abs(r - b) < 25)
            out[..., 3] = np.where(pale, 0, out[..., 3])
            Image.fromarray(out, "RGBA").save(
                OUT / f"{mood}_{i:02d}.webp", "WEBP", lossless=True, method=4
            )


if __name__ == "__main__":
    main()
