"""Rebuild final animation assets with border-connected chroma key.

The earlier key removed every green-ish pixel, which punched small holes in
teal eye highlights.  This pass only removes the green region connected to the
image border, so interior eye pixels are never keyed out.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from process_green import FFMPEG, normalise, union_bbox

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "pet_rebuild"
TMP = ROOT / "review" / "rebuild_tmp"
FRAMES = 30


def key_connected(path: Path) -> Image.Image:
    image = Image.open(path).convert("RGB")
    rgb = np.asarray(image).astype(np.int16)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    candidate = (g > r + 8) & (g > b + 16) & (g > 45)
    candidate |= (g > r + 22) & (g > b + 30) & (g > 70)

    mask = Image.fromarray(np.where(candidate, 255, 0).astype(np.uint8), "L").convert("RGB")
    # The green screen surrounds the character; only its connected region is
    # background. Isolated teal/eye pixels stay opaque.
    ImageDraw.floodfill(mask, (0, 0), (128, 0, 0))
    connected = np.asarray(mask)[..., 0] == 128
    # Remove enclosed patches of bright screen green, but keep the much bluer
    # eye/iris pixels (where B is normally at least as high as G).
    enclosed_green = (
        (~connected)
        & candidate
        & (g > 130)
        & (g > b + 28)
        & (g > r + 8)
    )
    background = connected | enclosed_green
    alpha = np.where(background, 0, 255).astype(np.uint8)
    alpha_image = Image.fromarray(alpha, "L")
    alpha_image = (
        alpha_image.filter(ImageFilter.MinFilter(3))
        .filter(ImageFilter.MaxFilter(3))
    )

    keep = np.asarray(alpha_image) > 0
    g_fixed = np.minimum(rgb[..., 1], np.maximum(rgb[..., 0], rgb[..., 2]) + 3)
    rgb[..., 1] = np.where(keep, g_fixed, rgb[..., 1])
    out = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB").convert("RGBA")
    out.putalpha(alpha_image)
    return out


def extract(clip: str, count: int, folder: Path, *, ss: float | None = None, fps: float = 7.5) -> list[Path]:
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    cmd = [str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y"]
    if ss is not None:
        cmd += ["-ss", str(ss), "-t", "3.72"]
    cmd += ["-i", str(Path("E:/") / clip), "-vf", f"fps={fps}", "-frames:v", str(count), str(folder / "src_%03d.png")]
    subprocess.run(cmd, check=True)
    files = sorted(folder.glob("src_*.png"))
    if len(files) < count:
        raise RuntimeError(f"{clip}: {len(files)} < {count}")
    return files[:count]


def rotate_to_best_loop(frames: list[Image.Image]) -> list[Image.Image]:
    arrays = [np.asarray(im.convert("RGBA")).astype(np.int16) for im in frames]
    diffs = [np.abs(arrays[i] - arrays[(i + 1) % len(arrays)]).mean() for i in range(len(arrays))]
    cut = min(range(len(arrays)), key=lambda i: diffs[i])
    return frames[cut:] + frames[:cut]


def main() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    shutil.rmtree(TMP, ignore_errors=True)

    loops = {
        "ds6.mp4": ["idle", "sleepy"],
        "ds2.mp4": ["chat"],
        "ds1.mp4": ["thinking", "plan"],
        "ds3.mp4": ["alert", "error"],
        "ds4.mp4": ["working"],
        "ds7.mp4": ["basin"],
        "ds8.mp4": ["happy"],
    }
    for clip, moods in loops.items():
        base = Path(clip).stem
        files = extract(clip, FRAMES, TMP / base)
        images = [key_connected(p) for p in files]
        box = union_bbox(images)
        frames = [normalise(im, box, (200, 55, 65) if m == "error" else None) for m in moods for im in images]
        # reorder per mood
        for mood in moods:
            index = moods.index(mood)
            chunk = frames[index * FRAMES:(index + 1) * FRAMES]
            for i, im in enumerate(rotate_to_best_loop(chunk)):
                im.save(OUT / f"{mood}_{i:02d}.webp", "WEBP", lossless=True, method=4)
        print(clip, moods, box)

    # Click: use a stable 8-frame segment (1.05s..1.63s of the source)
    files = extract("ds3 (1).mp4", 44, TMP / "click", ss=0.30, fps=12.0)
    images = [key_connected(p) for p in files]
    box = union_bbox(images)
    stable = [normalise(im, box, None) for im in images[9:17]]
    for mood in ("pat", "poke"):
        for i in range(24):
            stable[i % 8].save(OUT / f"{mood}_{i:02d}.webp", "WEBP", lossless=True, method=4)
    (OUT / "v10.txt").write_text("10", encoding="utf-8")
    print("pat/poke stable", box)


if __name__ == "__main__":
    main()
