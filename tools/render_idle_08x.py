"""0.8x slow idle: HD 2x + RIFE 5x (121 frames at 30fps), colour and saturation.

Preview-only: writes under review/idle_08x, never touches assets/pet.
"""

from __future__ import annotations

import json
import subprocess
import time
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "assets" / "pet"
COMFY = Path(r"E:\AI\ComfyUI\ComfyUI")
OUT = ROOT / "review" / "idle_08x"
FRAMES = OUT / "frames"
OUT.mkdir(parents=True, exist_ok=True)
FRAMES.mkdir(parents=True, exist_ok=True)
FFMPEG = ROOT / ".video_deps" / "imageio_ffmpeg" / "binaries" / "ffmpeg-win-x86_64-v7.1.exe"
API = "http://127.0.0.1:8188"

# Trimmed idle loop chosen earlier: source frames 3..27.
SOURCE_INDEXES = list(range(3, 28))
N = len(SOURCE_INDEXES)


def api(path: str, data: dict | None = None) -> dict:
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(
        API + path,
        data=body,
        headers={"Content-Type": "application/json"} if body else {},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def build_workflow() -> dict:
    wf: dict[str, dict] = {}
    load_ids: list[str] = []
    for n in range(N):
        node_id = str(n + 1)
        wf[node_id] = {
            "class_type": "LoadImage",
            "inputs": {"image": f"idle_hd/idle_{SOURCE_INDEXES[n]:02d}.png"},
        }
        load_ids.append(node_id)

    prev = load_ids[0]
    for n in range(1, N):
        node_id = f"b{n}"
        wf[node_id] = {
            "class_type": "ImageBatch",
            "inputs": {"image1": [prev, 0], "image2": [load_ids[n], 0]},
        }
        prev = node_id

    wf["up"] = {
        "class_type": "UpscaleModelLoader",
        "inputs": {"model_name": "4x_NMKD-Superscale-SP_178000_G.pth"},
    }
    wf["us"] = {
        "class_type": "ImageUpscaleWithModel",
        "inputs": {"upscale_model": ["up", 0], "image": [prev, 0]},
    }
    wf["scale"] = {
        "class_type": "ImageScale",
        "inputs": {
            "image": ["us", 0],
            "upscale_method": "lanczos",
            "width": 640,
            "height": 720,
            "crop": "disabled",
        },
    }
    wf["rife"] = {
        "class_type": "RIFE_VFI",
        "inputs": {
            "ckpt_name": "rife47.pth",
            "frames": ["scale", 0],
            "clear_cache_after_n_frames": 10,
            "multiplier": 5,
            "fast_mode": False,
            "ensemble": True,
            "scale_factor": 1.0,
            "dtype": "float16",
            "torch_compile": False,
            "batch_size": 1,
        },
    }
    wf["save"] = {
        "class_type": "SaveImage",
        "inputs": {"filename_prefix": "idle_08x_30fps", "images": ["rife", 0]},
    }
    return wf


def main() -> None:
    wf = build_workflow()
    resp = api("/prompt", {"prompt": wf})
    prompt_id = resp["prompt_id"]
    print("prompt", prompt_id)
    outputs = None
    for _ in range(120):
        time.sleep(3)
        hist = api(f"/history/{prompt_id}")
        entry = hist.get(prompt_id)
        if entry and entry.get("outputs"):
            outputs = entry["outputs"]
            break
        if entry and entry.get("status", {}).get("completed"):
            outputs = entry.get("outputs", {})
            break
    if not outputs or "save" not in outputs:
        raise RuntimeError(f"no output for {prompt_id}: {outputs}")
    images = outputs["save"]["images"]
    print("frames", len(images))
    for p in FRAMES.glob("*.png"):
        p.unlink()

    # Alpha: resize the source alpha to the HD size and interpolate in time.
    source_alphas = []
    for i in SOURCE_INDEXES:
        im = Image.open(SRC / f"idle_{i:02d}.webp").convert("RGBA")
        source_alphas.append(im.getchannel("A").resize((640, 720), Image.Resampling.LANCZOS))

    n_out = len(images)
    for j, info in enumerate(images):
        rgb_path = COMFY / "output" / info["subfolder"] / info["filename"]
        rgb = Image.open(rgb_path).convert("RGB")
        # Compensate the slight softening introduced by RIFE's generated frames.
        rgb = rgb.filter(ImageFilter.UnsharpMask(radius=1.2, percent=55, threshold=3))
        t = j / max(1, n_out - 1) * (len(source_alphas) - 1)
        a = int(t)
        b = min(a + 1, len(source_alphas) - 1)
        alpha = Image.blend(source_alphas[a], source_alphas[b], t - a) if b != a else source_alphas[a]
        out = rgb.convert("RGBA")
        out.putalpha(alpha)
        out.save(FRAMES / f"frame_{j:03d}.png")

    # Colour cleanup: temporal chroma median + gentle chroma blur + +6% saturation.
    colour_imgs = [Image.open(p).convert("RGBA") for p in sorted(FRAMES.glob("frame_*.png"))]
    ycbcrs = [np.asarray(im.convert("RGB").convert("YCbCr"), dtype=np.float32) for im in colour_imgs]
    n = len(ycbcrs)
    for i, im in enumerate(colour_imgs):
        window = ycbcrs[max(0, i - 1): min(n, i + 2)]
        chroma = np.median(np.stack([w[..., 1:] for w in window]), axis=0)
        arr = ycbcrs[i].copy()
        arr[..., 1:] = chroma
        rgb = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "YCbCr").convert("RGB")
        y, cb, cr = rgb.convert("YCbCr").split()
        cb = cb.filter(ImageFilter.GaussianBlur(1.0))
        cr = cr.filter(ImageFilter.GaussianBlur(1.0))
        rgb = Image.merge("YCbCr", (y, cb, cr)).convert("RGB")
        rgb = ImageEnhance.Color(rgb).enhance(1.06)
        final = rgb.convert("RGBA")
        final.putalpha(im.getchannel("A"))
        final.save(FRAMES / f"frame_{i:03d}.png")

    # Light-background preview and a two-loop seam check.
    flat = OUT / "flat"
    flat.mkdir(exist_ok=True)
    for p in flat.glob("*.png"):
        p.unlink()
    for p in sorted(FRAMES.glob("*.png")):
        im = Image.open(p).convert("RGBA")
        bg = Image.new("RGB", im.size, (250, 254, 255))
        bg.paste(im, (0, 0), im)
        bg.save(flat / p.name)

    subprocess.run(
        [
            str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
            "-framerate", "30", "-i", str(flat / "frame_%03d.png"),
            "-vf", "format=yuv420p", "-c:v", "libx264", "-crf", "18",
            "-preset", "medium", str(OUT / "idle_08x_30fps.mp4"),
        ],
        check=True,
    )
    subprocess.run(
        [
            str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
            "-stream_loop", "1", "-framerate", "30", "-i", str(flat / "frame_%03d.png"),
            "-vf", "format=yuv420p", "-c:v", "libx264", "-crf", "18",
            "-preset", "medium", str(OUT / "idle_08x_30fps_loop.mp4"),
        ],
        check=True,
    )
    print("done", n_out, "frames")


if __name__ == "__main__":
    main()
