"""QQ 图片里的文字：本地 RapidOCR（可选依赖）。

没有装 rapidocr-onnxruntime 时 available() 返回 False，调用方自动降级 ——
桌宠不会因为缺这个包而起不来。

OCR 放在单独的工作线程里跑，带超时：模型卡住/首次加载慢时只丢这一张图，
不会把 QQ 的回复流程一起堵死。
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path

log = logging.getLogger(__name__)

# 低于这个置信度的识别结果直接丢掉（糊图、表情包上的字很容易识别成乱码）。
MIN_SCORE = 0.55

# 可重入：_get_engine 会在 ocr 的路径里被调用，普通 Lock 会自己锁死自己。
_lock = threading.RLock()
_engine = None
_missing = False
_failure = ""
_executor: ThreadPoolExecutor | None = None
_timeouts = 0


def available() -> bool:
    """能不能用 OCR。第一次检查后就记住结果，避免每张图都试一次 import。"""
    global _missing, _failure
    if _missing:
        return False
    try:
        import rapidocr_onnxruntime  # noqa: F401
    except Exception as exc:
        _missing = True
        _failure = f"{type(exc).__name__}: {exc}"
        log.warning("OCR 不可用：%s", _failure)
        return False
    return True


def _get_engine():
    global _engine
    if _engine is not None:
        return _engine
    with _lock:
        if _engine is None:
            from rapidocr_onnxruntime import RapidOCR

            _engine = RapidOCR()
    return _engine


def _run_ocr(path: str):
    engine = _get_engine()
    # RapidOCR 返回 (结果列表, 耗时列表)，我们只要结果列表。
    result = engine(path)
    if isinstance(result, tuple):
        return result[0] if result else None
    return result


def _join(result, limit: int) -> str:
    if not result:
        return ""
    lines: list[str] = []
    for item in result:
        try:
            text = str(item[1]).strip()
        except (IndexError, TypeError):
            continue
        try:
            score = float(item[2])
        except (IndexError, TypeError, ValueError):
            score = 1.0
        # 低置信度的结果基本是糊图/表情包猜出来的乱码，宁可当没读到。
        if text and score >= MIN_SCORE:
            lines.append(text)
    return " ".join(lines)[:limit]


def ocr_text(path: Path | str, limit: int = 1200, timeout: float = 20.0) -> str:
    """读出图片里的文字；读不出来/超时返回空串。"""
    global _executor, _timeouts, _missing
    if not available():
        return ""
    with _lock:
        if _executor is None:
            _executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="qq-ocr")
        executor = _executor
    future = executor.submit(_run_ocr, str(path))
    try:
        result = future.result(timeout=timeout)
    except FutureTimeout:
        _timeouts += 1
        log.warning("OCR 超时（第 %d 次），这张图跳过", _timeouts)
        if _timeouts >= 3:
            _missing = True
            log.warning("OCR 连续超时，本次运行不再尝试")
        return ""
    except Exception:
        log.warning("OCR 失败：%s", path, exc_info=True)
        return ""
    return _join(result, limit)
