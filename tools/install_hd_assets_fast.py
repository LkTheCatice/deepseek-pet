"""Fast parallel WebP install for the unified HD frame sets."""

from __future__ import annotations

import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "assets" / "pet"
IDLE = ROOT / "review" / "idle_08x" / "frames"
FORMAL = ROOT / "review" / "hd_formal"
MOODS = ["idle", "chat", "thinking", "happy", "error", "sleepy", "working", "alert", "plan", "basin", "pat", "poke"]


def frame_dir(mood: str) -> Path:
    return IDLE if mood == "idle" else FORMAL / mood / "frames"


def encode(job: tuple[str, int, str, str]) -> tuple[str, int, int]:
    mood, index, src, dst = job
    im = Image.open(src).convert("RGBA")
    out = Path(dst)
    im.save(out, "WEBP", quality=90, method=4, alpha_quality=90)
    return mood, index, out.stat().st_size


def main() -> None:
    total = 0
    total_bytes = 0
    for mood in MOODS:
        files = sorted(frame_dir(mood).glob("frame_*.png"))
        if not files:
            raise SystemExit(f"missing frames for {mood}")
        for old in DEST.glob(f"{mood}_*.webp"):
            old.unlink()
        for old in DEST.glob(f"{mood}_*.png"):
            old.unlink()
        jobs = [
            (mood, i, str(p), str(DEST / f"{mood}_{i:02d}.webp"))
            for i, p in enumerate(files)
        ]
        with ProcessPoolExecutor(max_workers=8) as pool:
            for _, _, size in pool.map(encode, jobs, chunksize=4):
                total += 1
                total_bytes += size
        print(mood, len(files), flush=True)
    print("total frames", total, "bytes", total_bytes, flush=True)


if __name__ == "__main__":
    main()
