"""Offline green-screen keying for the user's eight DeepSeek pet clips.

The source clips are 752x560 (except ds1, 560x752), 24 fps, ~4.06 s.
We sample 30 frames (7.5 fps), key the green background, despill the edge,
normalise every frame to the same 320x360 sprite canvas, then sharpen.

Run from the project root:
    python tools/process_green.py
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
FFMPEG = ROOT / ".video_deps" / "imageio_ffmpeg" / "binaries" / "ffmpeg-win-x86_64-v7.1.exe"
OUT = ROOT / "assets" / "pet_new"
PREVIEW = ROOT / "review" / "keyed"

# clip file -> moods that use it
CLIPS = {
    "ds2.mp4": ["idle"],
    "ds1.mp4": ["thinking"],
    "ds8.mp4": ["happy"],
    "ds6.mp4": ["sleepy"],
    "ds4.mp4": ["working"],
    "ds7.mp4": ["basin"],
    "ds3.mp4": ["alert", "plan", "error"],
    "ds3 (1).mp4": ["pat", "poke"],
}
FRAMES = 30
TARGET_W, TARGET_H = 320, 360
CHAR_H = 344
CHAR_BOTTOM = 354


def extract(clip: str, folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    command = [
        str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(Path("E:/") / clip),
        "-vf", "fps=7.5",
        "-frames:v", str(FRAMES),
        str(folder / "src_%03d.png"),
    ]
    subprocess.run(command, check=True)
    files = sorted(folder.glob("src_*.png"))
    if len(files) < FRAMES:
        raise RuntimeError(f"{clip}: expected {FRAMES} frames, got {len(files)}")
    return files[:FRAMES]


def key_image(path: Path) -> Image.Image:
    image = Image.open(path).convert("RGB")
    rgb = np.asarray(image).astype(np.int16)
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    # Background is a bright yellow-green (~170, 218, 125).
    keyed = (g > r + 8) & (g > b + 16) & (g > 45)
    keyed |= (g > r + 22) & (g > b + 30) & (g > 70)
    alpha = np.where(keyed, 0, 255).astype(np.uint8)
    alpha_image = Image.fromarray(alpha, "L")
    # Remove the 1px green edge, then restore the silhouette.
    alpha_image = (
        alpha_image.filter(ImageFilter.MinFilter(3))
        .filter(ImageFilter.MaxFilter(3))
    )
    # Despill: no foreground pixel should be greener than both neighbours.
    keep = np.asarray(alpha_image) > 0
    g_fixed = np.minimum(rgb[..., 1], np.maximum(rgb[..., 0], rgb[..., 2]) + 3)
    rgb[..., 1] = np.where(keep, g_fixed, rgb[..., 1])
    out = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), "RGB").convert("RGBA")
    out.putalpha(alpha_image)
    return out


def union_bbox(images: list[Image.Image]) -> tuple[int, int, int, int]:
    left, top, right, bottom = 10**9, 10**9, 0, 0
    for image in images:
        box = image.getchannel("A").getbbox()
        if not box:
            continue
        left = min(left, box[0])
        top = min(top, box[1])
        right = max(right, box[2])
        bottom = max(bottom, box[3])
    if right <= left or bottom <= top:
        raise RuntimeError("empty alpha mask")
    return left, top, right, bottom


def normalise(image: Image.Image, box: tuple[int, int, int, int], tint: tuple[int, int, int] | None) -> Image.Image:
    cropped = image.crop(box)
    scale = min((TARGET_W - 20) / cropped.width, CHAR_H / cropped.height)
    size = (max(1, round(cropped.width * scale)), max(1, round(cropped.height * scale)))
    cropped = cropped.resize(size, Image.Resampling.LANCZOS)
    cropped = cropped.filter(
        ImageFilter.UnsharpMask(radius=1.1, percent=115, threshold=2)
    )
    if tint is not None:
        tinted = Image.new("RGB", cropped.size, tint)
        solid = Image.composite(tinted, cropped.convert("RGB"), cropped.getchannel("A"))
        cropped = Image.blend(cropped.convert("RGB"), solid, 0.10).convert("RGBA")
        cropped.putalpha(image.crop(box).resize(size, Image.Resampling.LANCZOS).getchannel("A"))
    canvas = Image.new("RGBA", (TARGET_W, TARGET_H), (0, 0, 0, 0))
    x = (TARGET_W - cropped.width) // 2
    y = CHAR_BOTTOM - cropped.height
    canvas.alpha_composite(cropped, (x, y))
    return canvas


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    PREVIEW.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.png"):
        old.unlink()
    for clip, moods in CLIPS.items():
        base = Path(clip).stem.replace(" ", "_")
        tmp = ROOT / "review" / "keyed_tmp" / base
        if tmp.exists():
            shutil.rmtree(tmp)
        sources = extract(clip, tmp)
        images = [key_image(path) for path in sources]
        box = union_bbox(images)
        for mood in moods:
            tint = None
            if mood == "error":
                tint = (200, 55, 65)
            elif mood == "plan":
                tint = (255, 190, 95)
            for index, image in enumerate(images):
                frame = normalise(image, box, tint)
                frame.save(OUT / f"{mood}_{index:02d}.png", optimize=True)
                if index in (0, 10, 20):
                    bg = Image.new("RGB", (TARGET_W, TARGET_H), (246, 252, 254))
                    bg.paste(frame, (0, 0), frame)
                    bg.save(PREVIEW / f"{mood}_{index:02d}.png")
        print(f"{clip}: {len(images)} frames, bbox={box} -> {', '.join(moods)}")


if __name__ == "__main__":
    main()
