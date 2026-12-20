"""Per-frame leg binding: keep each frame's skirt, replace only legs/shoes.

This is the careful version of the lower-body fix:
- reference legs/shoes come from the clean idle frame;
- each target frame's own visible-leg top is used as the anchor;
- only the leg/shoe rectangle is replaced, never the skirt;
- no global lower-body patch is used.
"""

from __future__ import annotations

from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "review" / "hair_only"
REF = ROOT / "review" / "face_norm" / "idle_00.webp"
OUT = ROOT / "review" / "legbound"
OUT.mkdir(parents=True, exist_ok=True)
BOTTOM = 353
STATES = ["idle", "chat", "thinking", "working", "basin", "alert", "happy", "pat"]


def masks(arr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    h, w = arr.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    r, g, b = (arr[:, :, i].astype(np.int16) for i in range(3))
    skin = (
        (yy >= 295) & (xx > 88) & (xx < 232)
        & (r > 168) & (g > 128) & (b > 100)
        & (r > g + 4) & (g > b - 12)
    )
    shoe = (
        (yy >= 325) & (xx > 78) & (xx < 242)
        & (b > 55) & (b > r + 8) & (b > g + 2) & (r < 105)
    )
    return (arr[:, :, 3] > 0) & skin, (arr[:, :, 3] > 0) & shoe


def comps(mask: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    h, w = mask.shape
    seen = np.zeros_like(mask, bool)
    out = []
    for y in range(h):
        for x in range(w):
            if not mask[y, x] or seen[y, x]:
                continue
            q = deque([(x, y)])
            seen[y, x] = True
            pts = 0
            x1 = x2 = x
            y1 = y2 = y
            while q:
                cx, cy = q.popleft()
                pts += 1
                x1, x2 = min(x1, cx), max(x2, cx)
                y1, y2 = min(y1, cy), max(y2, cy)
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if 0 <= nx < w and 0 <= ny < h and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((nx, ny))
            if pts >= 18:
                out.append((pts, x1, y1, x2, y2))
    return sorted(out, reverse=True)


def nearest_shoe(leg: tuple[int, int, int, int, int], shoes: list[tuple[int, int, int, int, int]]) -> tuple[int, int, int, int, int] | None:
    _, x1, y1, x2, y2 = leg
    cx = (x1 + x2) / 2
    candidates = [s for s in shoes if s[2] >= y1 - 5]
    if not candidates:
        candidates = shoes
    if not candidates:
        return None
    return min(candidates, key=lambda s: abs((s[1] + s[3]) / 2 - cx))


def reference_legs() -> list[Image.Image]:
    frame = Image.open(REF).convert("RGBA")
    skin, shoe = masks(np.asarray(frame))
    shoes = comps(shoe)
    legs = sorted(comps(skin), key=lambda c: c[1])
    legs = [c for c in legs if c[2] > 300 and c[4] > 325][:2]
    legs.sort(key=lambda c: c[1])
    sprites = []
    for leg in legs:
        _, x1, y1, x2, y2 = leg
        sh = nearest_shoe(leg, shoes)
        sx1 = min([x1] + ([sh[1]] if sh else [])) - 5
        sx2 = max([x2] + ([sh[3]] if sh else [])) + 5
        sy2 = max([y2] + ([sh[4]] if sh else []))
        sy1 = max(0, y1 - 2)
        crop = frame.crop((max(0, sx1), sy1, min(320, sx2 + 1), min(354, sy2 + 1)))
        sprites.append(crop)
    return sprites


def target_legs(arr: np.ndarray) -> list[tuple[int, int, int, int, int, int]]:
    skin, shoe = masks(arr)
    shoes = comps(shoe)
    legs = sorted(comps(skin), key=lambda c: c[1])
    legs = [c for c in legs if c[2] > 295 and c[4] > 320][:2]
    legs.sort(key=lambda c: c[1])
    result = []
    for leg in legs:
        _, x1, y1, x2, y2 = leg
        sh = nearest_shoe(leg, shoes)
        cx1 = min([x1] + ([sh[1]] if sh else []))
        cx2 = max([x2] + ([sh[3]] if sh else []))
        cy1 = min([y1] + ([sh[2]] if sh else []))
        center = round((cx1 + cx2) / 2)
        result.append((center, cy1, cx1, cx2, y1, y2))
    return result


def main() -> None:
    refs = reference_legs()
    if len(refs) < 2:
        raise RuntimeError("reference legs not found")
    for mood in STATES:
        for path in sorted(SRC.glob(f"{mood}_*.webp")):
            frame = Image.open(path).convert("RGBA")
            arr = np.asarray(frame).copy()
            legs = target_legs(arr)
            if len(legs) < 2:
                Image.fromarray(arr, "RGBA").save(OUT / path.name, "WEBP", lossless=True, method=4)
                continue
            # Clear all original lower-leg/shoe pixels in one pass so stray
            # shoe pieces cannot survive beside a narrower leg component.
            skin, shoe = masks(arr)
            clear_mask = (skin | shoe).astype(np.uint8) * 255
            # Do not dilate into the white skirt hem; that causes dashed holes.
            arr[..., 3] = np.where(clear_mask > 0, 0, arr[..., 3])
            for idx, (center, top, cx1, cx2, ly1, ly2) in enumerate(legs[:2]):
                if idx >= len(refs):
                    break
                ref = refs[idx]
                target_h = max(18, BOTTOM - top + 2)
                scale = min(1.35, max(0.72, target_h / max(1, ref.height)))
                sw, sh = max(8, round(ref.width * scale)), max(8, round(ref.height * scale))
                base = Image.fromarray(arr, "RGBA")
                base.alpha_composite(
                    ref.resize((sw, sh), Image.Resampling.LANCZOS),
                    (center - sw // 2, BOTTOM - sh + 2),
                )
                arr = np.asarray(base).copy()
            Image.fromarray(arr, "RGBA").save(OUT / path.name, "WEBP", lossless=True, method=4)


if __name__ == "__main__":
    main()
