"""Cache locations for video analysis.

Caches live on D: so the system/temp drive does not grow.  If D: is missing,
fall back to the normal app data directory.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from .paths import home_dir

D_ROOT = Path("D:/DeepSeekPet/cache")


def root() -> Path:
    base = D_ROOT if Path("D:/").exists() else home_dir() / "cache"
    base.mkdir(parents=True, exist_ok=True)
    return base


def video_dir() -> Path:
    path = root() / "video"
    path.mkdir(parents=True, exist_ok=True)
    return path


def storyboard_cache_dir() -> Path:
    path = root() / "storyboard"
    path.mkdir(parents=True, exist_ok=True)
    return path


def media_dir() -> Path:
    path = root() / "media"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _merge_dir(old: Path, target: Path) -> None:
    if not old.is_dir():
        return
    target.mkdir(parents=True, exist_ok=True)
    try:
        for item in old.iterdir():
            dst = target / item.name
            if item.is_dir() and dst.is_dir():
                _merge_dir(item, dst)
            elif not dst.exists():
                shutil.move(str(item), str(dst))
        try:
            old.rmdir()
        except OSError:
            pass
    except OSError:
        pass


def migrate_legacy_caches() -> None:
    migrate_legacy_video()
    local = os.environ.get("LOCALAPPDATA")
    if local:
        _merge_dir(Path(local) / "dsh-video-storyboard" / "cache", storyboard_cache_dir())
    temp = os.environ.get("TEMP")
    if temp:
        _merge_dir(Path(temp) / "dsh-video-storyboard" / "media", media_dir())


def migrate_legacy_video() -> None:
    """Move old %APPDATA%/video storyboards to the D: cache once."""
    old = home_dir() / "video"
    if not old.is_dir():
        return
    target = video_dir()
    try:
        for item in old.iterdir():
            if not item.is_file():
                continue
            dst = target / item.name
            if not dst.exists():
                shutil.move(str(item), str(dst))
        try:
            old.rmdir()
        except OSError:
            pass
    except OSError:
        pass
