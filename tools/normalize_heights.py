"""Uniform character-height pass for the preview pipeline.

Scales each clip uniformly around its feet so all characters have the same
feet-to-head height while preserving head/body proportions and motion.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image

from normalize_faces import components

ROOT = Path(__file__).resolve().parents[1]
SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "review" / "lower_norm"
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "review" / "final_norm"
OUT.mkdir(parents=True, exist_ok=True)
TARGET_H = 342
BOTTOM = 353

STATES = [
    ("idle", "ds6"), ("chat", "ds2"), ("thinking", "ds1"), ("working", "ds4"),
    ("basin", "ds7"), ("alert", "ds3"), ("happy", "ds8"), ("pat", "ds3(1)"),
]


def body_box(frame: Image.Image) -> tuple[int, int, int, int]:
    alpha = np.asarray(frame.convert("RGBA"))[:, :, 3] > 0
    _, _, y1, _, y2 = components(alpha)[0]
    return 0, y1, 320, y2


for mood, label in STATES:
    paths = sorted(SRC.glob(f"{mood}_*.webp"))
    frames = [Image.open(p).convert("RGBA") for p in paths]
    heights = [body_box(f)[3] - body_box(f)[1] + 1 for f in frames]
    avg_h = sum(heights) / len(heights)
    scale = TARGET_H / max(1.0, avg_h)
    print(f"{label:7s} {mood:8s} h={avg_h:.1f} scale={scale:.4f}")
    for i, frame in enumerate(frames):
        nw, nh = max(1, round(320 * scale)), max(1, round(360 * scale))
        resized = frame.resize((nw, nh), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (320, 360), (0, 0, 0, 0))
        canvas.alpha_composite(
            resized,
            (round(160 - nw / 2), round(BOTTOM - BOTTOM * scale)),
        )
        canvas.save(OUT / f"{mood}_{i:02d}.webp", "WEBP", lossless=True, method=4)
