"""把 QQ 消息里的图片落到本地缓存，交给 OCR 读字。

QQ 的 image 段一般长这样：
    {"type": "image", "data": {"file": "AB12CD.image", "url": "https://...", "sub_type": 0}}
url 是 QQ CDN 的临时地址；拿不到时退回 OneBot 的 get_image 动作。
"""

from __future__ import annotations

import base64
import hashlib
import logging
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .paths import data_file

log = logging.getLogger(__name__)

MAX_BYTES = 8 * 1024 * 1024
TIMEOUT = 10.0
_CACHE_KEEP_SECONDS = 3 * 24 * 3600


def cache_dir() -> Path:
    root = data_file("qq-images")
    root.mkdir(parents=True, exist_ok=True)
    return root


def _suffix(data: bytes) -> str:
    head = data[:12]
    if head.startswith(b"\xff\xd8"):
        return ".jpg"
    if head.startswith(b"\x89PNG"):
        return ".png"
    if head.startswith(b"GIF8"):
        return ".gif"
    if head[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if head.startswith(b"BM"):
        return ".bmp"
    return ".img"


def _save(data: bytes) -> Path | None:
    if not data or len(data) > MAX_BYTES:
        return None
    digest = hashlib.sha1(data).hexdigest()[:20]
    path = cache_dir() / f"{digest}{_suffix(data)}"
    if not path.exists():
        try:
            path.write_bytes(data)
        except OSError:
            return None
    return _downscale(path)


def _downscale(path: Path, longest: int = 1600) -> Path:
    """太大的图先缩小：OCR 对 1600px 以内更快，也更稳。"""
    try:
        from PIL import Image
    except Exception:
        return path
    try:
        with Image.open(path) as image:
            if max(image.size) <= longest:
                return path
            image.thumbnail((longest, longest))
            small = path.with_name(f"{path.stem}_s.jpg")
            if not small.exists():
                image.convert("RGB").save(small, "JPEG", quality=85)
            return small
    except Exception:
        return path


def _download(url: str) -> bytes | None:
    if not url.startswith(("http://", "https://")):
        return None
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            data = response.read(MAX_BYTES + 1)
        return data if len(data) <= MAX_BYTES else None
    except Exception:
        log.info("图片下载失败：%s", url[:120], exc_info=False)
        return None


def _decode_inline(value: str) -> bytes | None:
    text = str(value or "")
    try:
        if text.startswith("base64://"):
            return base64.b64decode(text[len("base64://"):])
        if text.startswith("data:image/") and ";base64," in text:
            return base64.b64decode(text.split(",", 1)[1])
    except Exception:
        return None
    return None


def _from_action(payload: Any) -> bytes | None:
    """get_image 的返回可能是 {file, url}、base64:// 或本地路径。"""
    if isinstance(payload, dict):
        inline = _decode_inline(str(payload.get("base64") or payload.get("file") or ""))
        if inline:
            return inline
        url = str(payload.get("url") or "")
        if url:
            data = _download(url)
            if data:
                return data
        local = str(payload.get("file") or "")
        if local and Path(local).is_file():
            try:
                return Path(local).read_bytes()
            except OSError:
                return None
        return None
    if isinstance(payload, str):
        inline = _decode_inline(payload)
        if inline:
            return inline
        if payload.startswith("file://"):
            payload = payload[len("file://"):]
        if Path(payload).is_file():
            try:
                return Path(payload).read_bytes()
            except OSError:
                return None
    return None


def load_image(segment: dict[str, Any], call_action: Callable[[str, dict], Any] | None = None) -> Path | None:
    """把一个 image 段变成磁盘上的文件；失败返回 None。"""
    data = segment.get("data") if isinstance(segment.get("data"), dict) else segment
    if not isinstance(data, dict):
        return None
    inline = _decode_inline(str(data.get("file") or ""))
    if inline:
        return _save(inline)
    path = _download(str(data.get("url") or ""))
    if path:
        return _save(path)
    if call_action is not None:
        file_id = str(data.get("file") or "")
        if file_id:
            try:
                payload = call_action("get_image", {"file": file_id})
            except Exception:
                log.info("get_image 失败", exc_info=False)
                payload = None
            blob = _from_action(payload)
            if blob:
                return _save(blob)
    return None


def prune_cache(keep_seconds: float = _CACHE_KEEP_SECONDS) -> int:
    """删掉几天前的图片缓存，别把硬盘塞满。"""
    cutoff = time.time() - keep_seconds
    removed = 0
    try:
        for path in cache_dir().glob("*"):
            try:
                if path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                continue
    except OSError:
        return removed
    return removed
