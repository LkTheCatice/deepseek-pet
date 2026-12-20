"""Prototype: warp the original leg pixels instead of replacing legs.

Only for ds3 alert first.  No clearing, no reference legs, no pasted patch.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from PIL import Image

from bind_legs import comps, masks, nearest_shoe

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "review" / "final_clean"
OUT = ROOT / "review" / "warp_alert"
OUT.mkdir(parents=True, exist_ok=True)
TARGET_LEN = 31.0


def leg_info(arr: np.ndarray):
    skin, shoe = masks(arr)
    shoes = comps(shoe)
    legs = sorted(comps(skin), key=lambda c: c[1])
    legs = [c for c in legs if c[2] > 295 and c[4] > 320][:2]
    legs.sort(key=lambda c: c[1])
    out = []
    for leg in legs:
        _, x1, y1, x2, y2 = leg
        sh = nearest_shoe(leg, shoes)
        if not sh:
            continue
        _, sx1, sy1, sx2, sy2 = sh
        out.append(
            {
                "cx": (x1 + x2) / 2,
                "top": y1,
                "ankle": sy1 + 4,
                "bottom": sy2,
                "left": x1,
                "right": x2,
            }
        )
    return out


def warp_leg(frame: Image.Image, info: dict, angle_deg: float) -> Image.Image:
    arr = np.asarray(frame.convert("RGBA"), dtype=np.float32)
    h, w = arr.shape[:2]
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, top, ankle = info["cx"], info["top"], info["ankle"]
    leg_len = max(1.0, ankle - top)
    s = TARGET_LEN / leg_len
    s = min(1.35, max(0.75, s))
    # Weight: a capsule around the leg, strongest at the foot/ankle.
    wx = np.exp(-((xx - cx) / 17.0) ** 2)
    wy = np.clip((353.0 - yy) / max(1.0, 353.0 - top), 0.0, 1.0)
    wy *= np.clip((yy - top + 6.0) / 8.0, 0.0, 1.0)
    weight = wx * wy
    # Leg length: anchor the ankle and stretch/compress the skin upward.
    len_y = ankle + (yy - ankle) / s
    # Foot rotation: pivot around the ankle, fade out above the shoe.
    theta = math.radians(angle_deg)
    dx, dy = xx - cx, yy - ankle
    rot_x = cx + dx * math.cos(theta) + dy * math.sin(theta)
    rot_y = ankle - dx * math.sin(theta) + dy * math.cos(theta)
    foot_w = np.clip((yy - (ankle - 18.0)) / 18.0, 0.0, 1.0) * wx
    map_x = xx * (1 - weight) + rot_x * weight
    map_y = yy * (1 - weight) + len_y * weight
    map_x = map_x * (1 - foot_w) + rot_x * foot_w
    map_y = map_y * (1 - foot_w) + rot_y * foot_w
    x0 = np.clip(np.floor(map_x).astype(np.int32), 0, w - 1)
    y0 = np.clip(np.floor(map_y).astype(np.int32), 0, h - 1)
    x1 = np.clip(x0 + 1, 0, w - 1)
    y1 = np.clip(y0 + 1, 0, h - 1)
    fx = (map_x - x0)[..., None]
    fy = (map_y - y0)[..., None]
    topc = arr[y0, x0] * (1 - fx) + arr[y0, x1] * fx
    botc = arr[y1, x0] * (1 - fx) + arr[y1, x1] * fx
    out = topc * (1 - fy) + botc * fy
    outside = (map_x < 0) | (map_x >= w) | (map_y < 0) | (map_y >= h)
    out[outside] = 0
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGBA")


for i in range(30):
    frame = Image.open(SRC / f"alert_{i:02d}.webp").convert("RGBA")
    legs = leg_info(np.asarray(frame))
    if len(legs) < 2:
        frame.save(OUT / f"alert_{i:02d}.webp", "WEBP", lossless=True, method=4)
        continue
    # Left foot is splayed outward; right foot is closer to straight.
    frame = warp_leg(frame, legs[0], -8.0)
    frame = warp_leg(frame, legs[1], 4.0)
    frame.save(OUT / f"alert_{i:02d}.webp", "WEBP", lossless=True, method=4)
