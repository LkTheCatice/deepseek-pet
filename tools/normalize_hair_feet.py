"""Hair-colour unification + reference-shoe replacement preview.

Does not touch assets/pet or the release package.
"""

from __future__ import annotations

from collections import deque
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "review" / "face_norm"
OUT = ROOT / "review" / "hair_feet_norm"
OUT.mkdir(parents=True, exist_ok=True)

STATES = [
    ("ds6", "idle"), ("ds2", "chat"), ("ds1", "thinking"), ("ds4", "working"),
    ("ds7", "basin"), ("ds3", "alert"), ("ds8", "happy"), ("ds3(1)", "pat"),
]

# Positive = PIL counter-clockwise.  These turn the two shoes toward the
# straight-forward stance of the idle reference.
FOOT_ANGLES = {
    "idle": (0, 0),
    "chat": (16, -16),
    "thinking": (-10, 10),
    "working": (16, -16),
    "basin": (0, 0),
    "alert": (12, -4),
    "happy": (8, -8),
    "pat": (-8, 8),
}


def rgb_to_hsv(rgb: np.ndarray) -> np.ndarray:
    arr = rgb.astype(np.float32) / 255.0
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    mx = np.max(arr, axis=-1)
    mn = np.min(arr, axis=-1)
    diff = mx - mn
    h = np.zeros_like(mx)
    s = np.where(mx > 0, diff / np.maximum(mx, 1e-6), 0)
    mask = diff > 1e-6
    idx = mask & (mx == r)
    h[idx] = ((g[idx] - b[idx]) / diff[idx]) % 6
    idx = mask & (mx == g)
    h[idx] = (b[idx] - r[idx]) / diff[idx] + 2
    idx = mask & (mx == b)
    h[idx] = (r[idx] - g[idx]) / diff[idx] + 4
    return np.stack([(h / 6.0) % 1.0, s, mx], axis=-1)


def hsv_to_rgb(hsv: np.ndarray) -> np.ndarray:
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    i = np.floor(h * 6).astype(np.int32) % 6
    f = h * 6 - np.floor(h * 6)
    p = v * (1 - s)
    q = v * (1 - f * s)
    t = v * (1 - (1 - f) * s)
    r = np.choose(i, [v, q, p, p, t, v])
    g = np.choose(i, [t, v, v, q, p, p])
    b = np.choose(i, [p, p, t, v, v, q])
    return np.clip(np.stack([r, g, b], axis=-1) * 255, 0, 255)


def hair_mask(
    arr: np.ndarray,
    face_box: tuple[int, int, int, int],
    include_face: bool = False,
) -> np.ndarray:
    h, w = arr.shape[:2]
    yy = np.arange(h)[:, None]
    r, g, b = (arr[:, :, i].astype(np.int16) for i in range(3))
    mask = (
        (arr[:, :, 3] > 0)
        & (yy < 190)
        & (b > r + 10)
        & (b > g + 5)
        & (b > 45)
        & ((r + g + b) > 70)
    )
    if include_face:
        # ds3's bangs are inside the face bbox; recolor them too, but never skin.
        skin = (r > g + 7) & (g > b + 3) & (r > 150)
        mask &= ~skin
    else:
        x1, y1, x2, y2 = face_box
        mask[y1:y2, x1:x2] = False
    return mask


def shoe_components(arr: np.ndarray) -> list[tuple[int, np.ndarray, int, int, int, int]]:
    h, w = arr.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w]
    r, g, b = (arr[:, :, i].astype(np.int16) for i in range(3))
    mask = (
        (arr[:, :, 3] > 0)
        & (yy > 330)
        & (xx > 80)
        & (xx < 240)
        & (b > 55)
        & (b > r + 8)
        & (b > g + 2)
        & (r < 100)
    )
    seen = np.zeros_like(mask, dtype=bool)
    comps = []
    for y in range(330, h):
        for x in range(80, 240):
            if not mask[y, x] or seen[y, x]:
                continue
            q = deque([(x, y)])
            seen[y, x] = True
            pts = []
            x1 = x2 = x
            y1 = y2 = y
            while q:
                cx, cy = q.popleft()
                pts.append((cx, cy))
                x1, x2 = min(x1, cx), max(x2, cx)
                y1, y2 = min(y1, cy), max(y2, cy)
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if 0 <= nx < w and 0 <= ny < h and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        q.append((nx, ny))
            if len(pts) > 70:
                comps.append((len(pts), pts, x1, y1, x2, y2))
    comps.sort(reverse=True, key=lambda c: c[0])
    return comps[:4]


def make_reference_shoes() -> list[Image.Image]:
    frame = Image.open(SRC / "idle_00.webp").convert("RGBA")
    comps = shoe_components(np.asarray(frame))
    shoes = []
    for _, pts, x1, y1, x2, y2 in sorted(comps, key=lambda c: c[2])[:2]:
        pad = 2
        cx1, cy1 = max(0, x1 - pad), max(0, y1 - pad)
        cx2, cy2 = min(320, x2 + pad + 1), min(360, y2 + pad + 1)
        crop = Image.new("RGBA", (cx2 - cx1, cy2 - cy1), (0, 0, 0, 0))
        src = frame.crop((cx1, cy1, cx2, cy2))
        mask = Image.new("L", crop.size, 0)
        mp = mask.load()
        for px, py in pts:
            mp[px - cx1, py - cy1] = 255
        mask = mask.filter(ImageFilter.MaxFilter(3))
        crop.paste(src, (0, 0), mask)
        shoes.append(crop)
    return shoes


def rotate_shoe(frame: Image.Image, pts: list[tuple[int, int]], x1: int, y1: int, x2: int, y2: int, angle: float) -> Image.Image:
    if abs(angle) < 0.5:
        return frame
    pad = 8
    cx1, cy1 = max(0, x1 - pad), max(0, y1 - pad)
    cx2, cy2 = min(320, x2 + pad + 1), min(360, y2 + pad + 1)
    local = Image.new("RGBA", (cx2 - cx1, cy2 - cy1), (0, 0, 0, 0))
    mask = Image.new("L", local.size, 0)
    mp = mask.load()
    for px, py in pts:
        mp[px - cx1, py - cy1] = 255
    mask = mask.filter(ImageFilter.MaxFilter(3))
    sprite = frame.crop((cx1, cy1, cx2, cy2)).convert("RGBA")
    sprite.putalpha(mask)
    rotated = sprite.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
    center = ((x1 + x2) / 2, (y1 + y2) / 2)
    # clear original shoe pixels, then paste the rotated shoe at the same ankle
    arr = np.asarray(frame).copy()
    cd = np.zeros((360, 320), dtype=np.uint8)
    for px, py in pts:
        if 0 <= px < 320 and 0 <= py < 360:
            cd[py, px] = 255
    clear_img = Image.fromarray(cd, "L").filter(ImageFilter.MaxFilter(5))
    arr[..., 3] = np.where(np.asarray(clear_img) > 0, 0, arr[..., 3])
    base = Image.fromarray(arr, "RGBA")
    base.alpha_composite(
        rotated,
        (round(center[0] - rotated.width / 2), round(center[1] - rotated.height / 2)),
    )
    return base


def main() -> None:
    # Target hair colour from ds8.
    ref = np.asarray(Image.open(SRC / "happy_00.webp").convert("RGBA"))
    from normalize_faces import metrics

    def face_box(frame: Image.Image):
        info = metrics(frame)
        return info[1], info[2], info[3] + 1, info[4] + 1

    target_mask = hair_mask(ref, face_box(Image.open(SRC / "happy_00.webp")))
    target_hsv = rgb_to_hsv(ref[..., :3][target_mask])
    target_mean = target_hsv.mean(axis=0)
    ref_shoes = make_reference_shoes()
    for src, mood in STATES:
        paths = sorted(SRC.glob(f"{mood}_*.webp"))
        frames = [Image.open(p).convert("RGBA") for p in paths]
        means = []
        for frame in frames:
            arr = np.asarray(frame)
            mask = hair_mask(arr, face_box(frame))
            if mask.any():
                means.append(rgb_to_hsv(arr[..., :3][mask]).mean(axis=0))
        src_mean = np.mean(np.array(means), axis=0) if means else target_mean
        dh = (target_mean[0] - src_mean[0] + 0.5) % 1.0 - 0.5
        ds = target_mean[1] - src_mean[1]
        dv = target_mean[2] - src_mean[2]
        include_face = mood == "alert"
        if include_face:
            # ds3 has a visible purple cast in the bangs, not only the side hair.
            dh -= 0.018
            ds -= 0.02
            dv += 0.008
        print(src, "hair hsv shift", round(dh, 3), round(ds, 3), round(dv, 3))

        for idx, frame in enumerate(frames):
            arr = np.asarray(frame).copy()
            mask = hair_mask(arr, face_box(frame), include_face=include_face)
            if mask.any():
                hsv = rgb_to_hsv(arr[..., :3].copy())
                hsv[mask, 0] = (hsv[mask, 0] + dh) % 1.0
                hsv[mask, 1] = np.clip(hsv[mask, 1] + ds, 0, 1)
                hsv[mask, 2] = np.clip(hsv[mask, 2] + dv, 0, 1)
                arr[..., :3] = hsv_to_rgb(hsv).astype(np.uint8)
            frame = Image.fromarray(arr, "RGBA")

            # Replace only the shoes with the front-facing idle pair, resized
            # to the original shoe slot. Legs remain original for now.
            arr = np.asarray(frame).copy()
            comps = shoe_components(arr)
            feet = sorted(comps, key=lambda c: c[2])[:2]
            for shoe_idx, (_, pts, x1, y1, x2, y2) in enumerate(feet):
                if shoe_idx >= len(ref_shoes):
                    continue
                cd = np.zeros((360, 320), dtype=np.uint8)
                for px, py in pts:
                    cd[py, px] = 255
                clear_img = Image.fromarray(cd, "L").filter(ImageFilter.MaxFilter(5))
                arr[..., 3] = np.where(np.asarray(clear_img) > 0, 0, arr[..., 3])
                frame = Image.fromarray(arr, "RGBA")
                sprite = ref_shoes[shoe_idx].resize(
                    (max(8, x2 - x1 + 1), max(8, y2 - y1 + 1)),
                    Image.Resampling.LANCZOS,
                )
                frame.alpha_composite(sprite, (x1, y1))
            frame.save(OUT / f"{mood}_{idx:02d}.webp", "WEBP", lossless=True, method=4)


if __name__ == "__main__":
    main()
