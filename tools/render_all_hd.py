"""HD 2x + RIFE 30fps + colour cleanup for all non-idle pet actions.

Preview-only output goes to review/hd_all/<state>.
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
IN_DIR = COMFY / "input" / "hd_all"
OUT_ROOT = ROOT / "review" / "hd_all"
IN_DIR.mkdir(parents=True, exist_ok=True)
OUT_ROOT.mkdir(parents=True, exist_ok=True)
FFMPEG = ROOT / ".video_deps" / "imageio_ffmpeg" / "binaries" / "ffmpeg-win-x86_64-v7.1.exe"
API = "http://127.0.0.1:8188"

STATES = ["chat", "thinking", "working", "basin", "alert", "happy", "pat"]


def api(path: str, data: dict | None = None) -> dict:
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(
        API + path,
        data=body,
        headers={"Content-Type": "application/json"} if body else {},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def build_workflow(state: str, count: int) -> tuple[dict, list[str]]:
    wf: dict[str, dict] = {}
    load_ids: list[str] = []
    for n in range(count):
        node_id = str(n + 1)
        wf[node_id] = {
            "class_type": "LoadImage",
            "inputs": {"image": f"hd_all/{state}_{n:02d}.png"},
        }
        load_ids.append(node_id)

    prev = load_ids[0]
    for n in range(1, count):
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
            "multiplier": 4,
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
        "inputs": {"filename_prefix": f"hd_{state}_30fps", "images": ["rife", 0]},
    }
    return wf, load_ids


def render_state(state: str) -> None:
    count = 24 if state == "pat" else 30
    src_paths = [SRC / f"{state}_{i:02d}.webp" for i in range(count)]
    for p in IN_DIR.glob(f"{state}_*.png"):
        p.unlink()
    in_paths = []
    for i, src in enumerate(src_paths):
        out = IN_DIR / f"{state}_{i:02d}.png"
        Image.open(src).convert("RGBA").save(out)
        in_paths.append(out)

    wf, _ = build_workflow(state, count)
    prompt_id = api("/prompt", {"prompt": wf})["prompt_id"]
    print(state, "prompt", prompt_id)
    images = None
    for _ in range(180):
        time.sleep(3)
        entry = api(f"/history/{prompt_id}").get(prompt_id)
        if entry and entry.get("outputs"):
            images = entry["outputs"]["save"]["images"]
            break
    if not images:
        raise RuntimeError(f"{state}: no output")

    out = OUT_ROOT / state
    frames = out / "frames"
    flat = out / "flat"
    frames.mkdir(parents=True, exist_ok=True)
    flat.mkdir(parents=True, exist_ok=True)
    for p in frames.glob("*.png"):
        p.unlink()
    for p in flat.glob("*.png"):
        p.unlink()

    # Match alpha to the source timeline.
    source_alphas = [
        Image.open(p).convert("RGBA").getchannel("A").resize((640, 720), Image.Resampling.LANCZOS)
        for p in src_paths
    ]

    # First pass: recover RGBA frames from Comfy outputs.
    rgba: list[Image.Image] = []
    for j, info in enumerate(images):
        rgb = Image.open(COMFY / "output" / info["subfolder"] / info["filename"]).convert("RGB")
        t = j / max(1, len(images) - 1) * (len(source_alphas) - 1)
        a = int(t)
        b = min(a + 1, len(source_alphas) - 1)
        alpha = Image.blend(source_alphas[a], source_alphas[b], t - a) if b != a else source_alphas[a]
        im = rgb.convert("RGBA")
        im.putalpha(alpha)
        rgba.append(im)

    # Colour: temporal chroma median + chroma blur, then +6% saturation.
    ycbcrs = [np.asarray(im.convert("RGB").convert("YCbCr"), dtype=np.float32) for im in rgba]
    n = len(ycbcrs)
    for i, im in enumerate(rgba):
        window = ycbcrs[max(0, i - 1): min(n, i + 2)]
        chroma_median = np.median(np.stack([w[..., 1:] for w in window]), axis=0)
        arr = ycbcrs[i].copy()
        arr[..., 1:] = chroma_median
        rgb = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "YCbCr").convert("RGB")
        y, cb, cr = rgb.convert("YCbCr").split()
        cb = cb.filter(ImageFilter.GaussianBlur(1.0))
        cr = cr.filter(ImageFilter.GaussianBlur(1.0))
        rgb = Image.merge("YCbCr", (y, cb, cr)).convert("RGB")
        rgb = ImageEnhance.Color(rgb).enhance(1.06)
        final = rgb.convert("RGBA")
        final.putalpha(im.getchannel("A"))
        final.save(frames / f"frame_{i:03d}.png")
        bg = Image.new("RGB", final.size, (250, 254, 255))
        bg.paste(final, (0, 0), final)
        bg.save(flat / f"frame_{i:03d}.png")

    for loop, name in [(False, f"{state}_hd_30fps.mp4"), (True, f"{state}_hd_30fps_loop.mp4")]:
        cmd = [str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y"]
        if loop:
            cmd += ["-stream_loop", "1"]
        cmd += [
            "-framerate", "30", "-i", str(flat / "frame_%03d.png"),
            "-vf", "format=yuv420p", "-c:v", "libx264", "-crf", "18",
            "-preset", "medium", str(out / name),
        ]
        subprocess.run(cmd, check=True)
    print(state, "done", n)


if __name__ == "__main__":
    for state in STATES:
        render_state(state)
