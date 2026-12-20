"""Face/head proportion normalisation preview (does not touch release assets).

Run from the project root:
    python tools/normalize_faces.py

Outputs review/face_norm/*.webp and review/face_norm_compare.mp4.
"""

from __future__ import annotations

from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "assets" / "pet"
OUT = ROOT / "review" / "face_norm"
PREVIEW = ROOT / "review" / "face_norm_frames"

STATES = [
    ("ds6", "idle"),
    ("ds2", "chat"),
    ("ds1", "thinking"),
    ("ds4", "working"),
    ("ds7", "basin"),
    ("ds3", "alert"),
    ("ds8", "happy"),
    ("ds3(1)", "pat"),
]


def components(mask: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    h, w = mask.shape
    seen = np.zeros_like(mask, dtype=bool)
    result: list[tuple[int, int, int, int, int]] = []
    for y in range(h):
        for x in range(w):
            if not mask[y, x] or seen[y, x]:
                continue
            q = deque([(x, y)])
            seen[y, x] = True
            area = 0
            x1 = x2 = x
            y1 = y2 = y
            while q:
                cx, cy = q.popleft()
                area += 1
                x1 = min(x1, cx)
                x2 = max(x2, cx)
                y1 = min(y1, cy)
                y2 = max(y2, cy)
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if 0 <= nx < w and 0 <= ny < h and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((nx, ny))
            result.append((area, x1, y1, x2, y2))
    result.sort(reverse=True)
    return result


def metrics(frame: Image.Image) -> tuple[int, int, int, int, int, int]:
    arr = np.asarray(frame.convert("RGBA"))
    alpha = arr[:, :, 3] > 0
    body = components(alpha)[0]
    _, _, body_top, _, _ = body
    r, g, b = (arr[:, :, i].astype(int) for i in range(3))
    skin = alpha & (r > 180) & (g > 135) & (b > 100) & (r > g + 4) & (g > b - 5)
    skin[190:, :] = False
    face = components(skin)[0]
    _, fx1, fy1, fx2, fy2 = face
    return body_top, fx1, fy1, fx2, fy2, int(fx2 - fx1 + 1), int(fy2 - fy1 + 1)


def warp_head(frame: Image.Image, sx: float, sy: float, face_cx: float, face_bottom: int) -> Image.Image:
    """Smoothly remap the head without cutting hair or clearing the body."""
    if abs(sx - 1.0) < 0.01 and abs(sy - 1.0) < 0.01:
        return frame
    src = np.asarray(frame.convert("RGBA"), dtype=np.float32)
    h, w = src.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    # Full effect above the chin, fading to zero through the neck/shoulders.
    weight = np.clip((face_bottom + 14 - yy) / 28.0, 0.0, 1.0)
    head_x = face_cx + (xx - face_cx) / max(0.5, sx)
    head_y = face_bottom + (yy - face_bottom) / max(0.5, sy)
    map_x = xx * (1.0 - weight) + head_x * weight
    map_y = yy * (1.0 - weight) + head_y * weight
    x0 = np.floor(map_x).astype(np.int32)
    y0 = np.floor(map_y).astype(np.int32)
    fx = (map_x - x0)[..., None]
    fy = (map_y - y0)[..., None]
    x0 = np.clip(x0, 0, w - 1)
    y0 = np.clip(y0, 0, h - 1)
    x1 = np.clip(x0 + 1, 0, w - 1)
    y1 = np.clip(y0 + 1, 0, h - 1)
    top = src[y0, x0] * (1 - fx) + src[y0, x1] * fx
    bottom = src[y1, x0] * (1 - fx) + src[y1, x1] * fx
    out = top * (1 - fy) + bottom * fy
    # Pixels sampled from outside the original image are transparent.
    outside = (map_x < 0) | (map_x >= w) | (map_y < 0) | (map_y >= h)
    out[outside] = 0
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGBA")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    PREVIEW.mkdir(parents=True, exist_ok=True)
    for f in OUT.glob("*.webp"):
        f.unlink()

    target = None
    source_info = {}
    for source, mood in STATES:
        frames = [
            Image.open(path).convert("RGBA")
            for path in sorted(SRC.glob(f"{mood}_*.webp"))
        ]
        infos = [metrics(frame) for frame in frames]
        avg_head_h = sum(info[4] - info[0] for info in infos) / len(infos)
        source_info[mood] = (frames, infos, avg_head_h)
        print(source, mood, "head_h", round(avg_head_h, 1))
        if mood == "happy":
            target = avg_head_h

    assert target is not None
    print("target head_h", round(target, 1))
    for source, mood in STATES:
        frames, infos, avg_head_h = source_info[mood]
        # Uniform head scale by top-of-head to chin, not by exposed skin width.
        # This preserves face/eye aspect and keeps the body unchanged.
        scale = min(1.2, max(0.8, target / max(1.0, avg_head_h)))
        sx = sy = scale
        print(mood, "scale", round(scale, 2))
        for i, (frame, info) in enumerate(zip(frames, infos)):
            body_top, fx1, fy1, fx2, fy2, fw, fh = info
            out = warp_head(frame, sx, sy, (fx1 + fx2) / 2, fy2)
            out.save(OUT / f"{mood}_{i:02d}.webp", "WEBP", lossless=True, method=4)


if __name__ == "__main__":
    main()
