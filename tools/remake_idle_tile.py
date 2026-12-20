"""Rebuild idle with Tile 0.30 repaint, nose removal, 30fps and colour cleanup.

Preview-only: writes review/idle_remake, never touches assets/pet.
"""

from __future__ import annotations

import json
import subprocess
import time
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "assets" / "pet"
COMFY = Path(r"E:\AI\ComfyUI\ComfyUI")
OUT = ROOT / "review" / "idle_remake"
UP = OUT / "upscaled"
REP = OUT / "repainted"
FRAMES = OUT / "frames"
FLAT = OUT / "flat"
for d in (UP, REP, FRAMES, FLAT):
    d.mkdir(parents=True, exist_ok=True)
FFMPEG = ROOT / ".video_deps" / "imageio_ffmpeg" / "binaries" / "ffmpeg-win-x86_64-v7.1.exe"
API = "http://127.0.0.1:8188"
INDEXES = list(range(3, 28))
N = len(INDEXES)


def api(path: str, data: dict | None = None) -> dict:
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(
        API + path,
        data=body,
        headers={"Content-Type": "application/json"} if body else {},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())


def wait(prompt_id: str) -> list[dict]:
    for _ in range(240):
        time.sleep(3)
        entry = api(f"/history/{prompt_id}").get(prompt_id)
        if entry and entry.get("outputs"):
            return next(iter(entry["outputs"].values()))["images"]
    raise RuntimeError(f"no output for {prompt_id}")


def upscale_all() -> None:
    wf: dict[str, dict] = {}
    loads = []
    for n in range(N):
        node_id = str(n + 1)
        wf[node_id] = {
            "class_type": "LoadImage",
            "inputs": {"image": f"idle_hd/idle_{INDEXES[n]:02d}.png"},
        }
        loads.append(node_id)
    prev = loads[0]
    for n in range(1, N):
        node_id = f"b{n}"
        wf[node_id] = {
            "class_type": "ImageBatch",
            "inputs": {"image1": [prev, 0], "image2": [loads[n], 0]},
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
    wf["save"] = {
        "class_type": "SaveImage",
        "inputs": {"filename_prefix": "remake_up", "images": ["scale", 0]},
    }
    images = wait(api("/prompt", {"prompt": wf})["prompt_id"])
    print("upscaled", len(images))
    for p in UP.glob("*.png"):
        p.unlink()
    for i, info in enumerate(images):
        Image.open(COMFY / "output" / info["filename"]).convert("RGB").save(UP / f"up_{i:02d}.png")


def repaint_all() -> None:
    for p in REP.glob("*.png"):
        p.unlink()
    for i in range(N):
        src = UP / f"up_{i:02d}.png"
        input_name = f"remake_rep/up_{i:02d}.png"
        target = COMFY / "input" / input_name
        target.parent.mkdir(parents=True, exist_ok=True)
        Image.open(src).convert("RGB").save(target)
        wf = {
            "prompt": {
                "1": {"class_type": "LoadImage", "inputs": {"image": input_name}},
                "2": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "dreamshaper_8.safetensors"}},
                "3": {
                    "class_type": "CLIPTextEncode",
                    "inputs": {
                        "text": "masterpiece, best quality, anime illustration, 1girl, blue hair, blue eyes, maid outfit, whale apron, clean lineart, detailed eyes, sharp focus, plain background",
                        "clip": ["2", 1],
                    },
                },
                "4": {
                    "class_type": "CLIPTextEncode",
                    "inputs": {
                        "text": "lowres, blurry, worst quality, low quality, text, watermark, extra fingers, bad anatomy",
                        "clip": ["2", 1],
                    },
                },
                "5": {"class_type": "VAEEncode", "inputs": {"pixels": ["1", 0], "vae": ["2", 2]}},
                "6": {
                    "class_type": "ControlNetLoader",
                    "inputs": {"control_net_name": "control_lora_rank128_v11f1e_sd15_tile_fp16.safetensors"},
                },
                "7": {
                    "class_type": "ControlNetApplyAdvanced",
                    "inputs": {
                        "positive": ["3", 0],
                        "negative": ["4", 0],
                        "control_net": ["6", 0],
                        "image": ["1", 0],
                        "strength": 0.55,
                        "start_percent": 0.0,
                        "end_percent": 1.0,
                    },
                },
                "8": {
                    "class_type": "KSampler",
                    "inputs": {
                        "seed": 12345,
                        "steps": 14,
                        "cfg": 6.5,
                        "sampler_name": "euler",
                        "scheduler": "normal",
                        "denoise": 0.30,
                        "model": ["2", 0],
                        "positive": ["7", 0],
                        "negative": ["7", 1],
                        "latent_image": ["5", 0],
                    },
                },
                "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["2", 2]}},
                "10": {"class_type": "SaveImage", "inputs": {"filename_prefix": f"remake_rep_{i:02d}", "images": ["9", 0]}},
            }
        }
        images = wait(api("/prompt", wf)["prompt_id"])
        Image.open(COMFY / "output" / images[0]["filename"]).convert("RGB").save(REP / f"rep_{i:02d}.png")
        print("repaint", i + 1, "/", N)


def remove_nose(image: Image.Image) -> Image.Image:
    """Remove the small nose line and the red dot above it; keep the mouth."""
    a = np.asarray(image).astype(np.float32)
    yy, xx = np.indices(a.shape[:2])
    out = image.copy()
    draw = ImageDraw.Draw(out)
    for cx, cy, r in [(259, 232, 4), (268, 241, 4)]:
        d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
        ring = (d >= r + 1) & (d <= r + 7)
        col = np.median(a[ring], axis=0)
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=tuple(int(v) for v in col))
    mask = Image.new("L", image.size, 0)
    md = ImageDraw.Draw(mask)
    md.ellipse((255, 228, 263, 236), fill=255)
    md.ellipse((264, 237, 272, 245), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(1.0))
    return Image.composite(out, image, mask)


def interpolate_and_colour() -> None:
    import shutil
    input_dir = COMFY / "input" / "remake_rep"
    input_dir.mkdir(parents=True, exist_ok=True)
    for i in range(N):
        shutil.copyfile(REP / f"rep_{i:02d}.png", input_dir / f"rep_{i:02d}.png")

    wf: dict[str, dict] = {}
    loads = []
    for n in range(N):
        node_id = str(n + 1)
        wf[node_id] = {
            "class_type": "LoadImage",
            "inputs": {"image": f"remake_rep/rep_{n:02d}.png"},
        }
        loads.append(node_id)
    prev = loads[0]
    for n in range(1, N):
        node_id = f"b{n}"
        wf[node_id] = {
            "class_type": "ImageBatch",
            "inputs": {"image1": [prev, 0], "image2": [loads[n], 0]},
        }
        prev = node_id
    wf["rife"] = {
        "class_type": "RIFE_VFI",
        "inputs": {
            "ckpt_name": "rife47.pth",
            "frames": [prev, 0],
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
        "inputs": {"filename_prefix": "remake_rife", "images": ["rife", 0]},
    }
    images = wait(api("/prompt", {"prompt": wf})["prompt_id"])
    print("rife", len(images))
    for p in FRAMES.glob("*.png"):
        p.unlink()
    for p in FLAT.glob("*.png"):
        p.unlink()

    alphas = [
        Image.open(SRC / f"idle_{i:02d}.webp").convert("RGBA").getchannel("A").resize((640, 720), Image.Resampling.LANCZOS)
        for i in INDEXES
    ]
    rgba = []
    for j, info in enumerate(images):
        rgb = Image.open(COMFY / "output" / info["filename"]).convert("RGB")
        t = j / max(1, len(images) - 1) * (len(alphas) - 1)
        a = int(t)
        b = min(a + 1, len(alphas) - 1)
        alpha = Image.blend(alphas[a], alphas[b], t - a) if b != a else alphas[a]
        im = rgb.convert("RGBA")
        im.putalpha(alpha)
        rgba.append(im)

    ycbcrs = [np.asarray(im.convert("RGB").convert("YCbCr"), dtype=np.float32) for im in rgba]
    n = len(ycbcrs)
    for i, im in enumerate(rgba):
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
        bg = Image.new("RGB", final.size, (250, 254, 255))
        bg.paste(final, (0, 0), final)
        bg.save(FLAT / f"frame_{i:03d}.png")

    for loop, name in [(False, "idle_remake_30fps.mp4"), (True, "idle_remake_30fps_loop.mp4")]:
        cmd = [str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y"]
        if loop:
            cmd += ["-stream_loop", "1"]
        cmd += [
            "-framerate", "30", "-i", str(FLAT / "frame_%03d.png"),
            "-vf", "format=yuv420p", "-c:v", "libx264", "-crf", "18",
            "-preset", "medium", str(OUT / name),
        ]
        subprocess.run(cmd, check=True)
    print("done", n)


if __name__ == "__main__":
    upscale_all()
    repaint_all()
    # Nose removal is applied to repainted keyframes before interpolation.
    for i in range(N):
        p = REP / f"rep_{i:02d}.png"
        remove_nose(Image.open(p).convert("RGB")).save(p)
    interpolate_and_colour()
