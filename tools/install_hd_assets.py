"""Install the unified HD/30fps frame sets into assets/pet, with a backup."""

from __future__ import annotations

import shutil
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "assets" / "pet"
BACKUP = ROOT / "review" / "assets_pet_before_hd_20261027"
IDLE = ROOT / "review" / "idle_08x" / "frames"
FORMAL = ROOT / "review" / "hd_formal"

MOODS = ["idle", "chat", "thinking", "happy", "error", "sleepy", "working", "alert", "plan", "basin", "pat", "poke"]


def frame_dir(mood: str) -> Path:
    return IDLE if mood == "idle" else FORMAL / mood / "frames"


def main() -> None:
    if not BACKUP.exists():
        shutil.copytree(DEST, BACKUP)
        print("backup", BACKUP)
    total = 0
    total_bytes = 0
    for mood in MOODS:
        src = frame_dir(mood)
        files = sorted(src.glob("frame_*.png"))
        if not files:
            raise SystemExit(f"missing frames for {mood}: {src}")
        for old in DEST.glob(f"{mood}_*.webp"):
            old.unlink()
        for old in DEST.glob(f"{mood}_*.png"):
            old.unlink()
        for i, p in enumerate(files):
            im = Image.open(p).convert("RGBA")
            out = DEST / f"{mood}_{i:02d}.webp"
            im.save(out, "WEBP", quality=92, method=6)
            total += 1
            total_bytes += out.stat().st_size
        print(mood, len(files))
    print("total frames", total, "bytes", total_bytes)


if __name__ == "__main__":
    main()
