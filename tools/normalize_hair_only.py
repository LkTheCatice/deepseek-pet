"""Hair-colour-only pass; no leg/skirt compositing."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from normalize_faces import metrics
from normalize_hair_feet import hair_mask, hsv_to_rgb, rgb_to_hsv

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "review" / "face_norm"
OUT = ROOT / "review" / "hair_only"
OUT.mkdir(parents=True, exist_ok=True)

STATES = [
    ("ds6", "idle"), ("ds2", "chat"), ("ds1", "thinking"), ("ds4", "working"),
    ("ds7", "basin"), ("ds3", "alert"), ("ds8", "happy"), ("ds3(1)", "pat"),
]


def face_box(frame: Image.Image) -> tuple[int, int, int, int]:
    info = metrics(frame)
    return info[1], info[2], info[3] + 1, info[4] + 1


ref = np.asarray(Image.open(SRC / "happy_00.webp").convert("RGBA"))
target_mean = rgb_to_hsv(ref[..., :3][hair_mask(ref, face_box(Image.open(SRC / "happy_00.webp")))]).mean(axis=0)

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
        dh -= 0.018
        ds -= 0.02
        dv += 0.008
    print(src, "hair", round(dh, 3), round(ds, 3), round(dv, 3))
    for idx, frame in enumerate(frames):
        arr = np.asarray(frame).copy()
        mask = hair_mask(arr, face_box(frame), include_face=include_face)
        if mask.any():
            hsv = rgb_to_hsv(arr[..., :3].copy())
            hsv[mask, 0] = (hsv[mask, 0] + dh) % 1.0
            hsv[mask, 1] = np.clip(hsv[mask, 1] + ds, 0, 1)
            hsv[mask, 2] = np.clip(hsv[mask, 2] + dv, 0, 1)
            arr[..., :3] = hsv_to_rgb(hsv).astype(np.uint8)
        Image.fromarray(arr, "RGBA").save(
            OUT / f"{mood}_{idx:02d}.webp", "WEBP", lossless=True, method=4
        )
