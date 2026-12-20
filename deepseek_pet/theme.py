"""视觉主题、字体与文本工具。"""

from __future__ import annotations

import math
import re
import tkinter.font as tkfont
from datetime import datetime
from typing import Iterable

# 色板
CHROMA = "#000000"
BG_TOP = "#0A1526"
BG_BOTTOM = "#060E1A"
PANEL = "#0A1728"
CARD = "#0D1E32"
CARD_2 = "#10253D"
CARD_3 = "#0A192A"
BORDER = "#1A3A56"
BORDER_SOFT = "#143049"
TEXT = "#ECF8FF"
TEXT_SOFT = "#BAD2E5"
MUTED = "#7896B2"
FAINT = "#4E6C88"
CYAN = "#59E1FF"
CYAN_DEEP = "#1D9EC4"
BLUE = "#4198FF"
MINT = "#63F5C6"
YELLOW = "#FFD166"
ORANGE = "#FFA45C"
RED = "#FF7C8D"
PURPLE = "#B394FF"
WHITE = "#FFFFFF"
DARK_TEXT = "#06151F"

UI_FAMILY = "Microsoft YaHei UI"
MONO_FAMILY = "Cascadia Code"
_UI_FALLBACKS = ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "Arial")
_MONO_FALLBACKS = ("Cascadia Code", "Cascadia Mono", "Consolas", "Courier New")


def init_fonts(root) -> None:
    global UI_FAMILY, MONO_FAMILY
    families = set(tkfont.families(root))
    UI_FAMILY = next((f for f in _UI_FALLBACKS if f in families), "TkDefaultFont")
    MONO_FAMILY = next((f for f in _MONO_FALLBACKS if f in families), "TkFixedFont")
    try:
        root.tk.call("tk", "scaling", 1.0)
    except Exception:
        pass


def ui(size: int, weight: str = "normal") -> tuple[str, int, str]:
    return (UI_FAMILY, size, weight)


def mono(size: int, weight: str = "normal") -> tuple[str, int, str]:
    return (MONO_FAMILY, size, weight)


def mix(color_a: str, color_b: str, t: float) -> str:
    a = tuple(int(color_a.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4))
    b = tuple(int(color_b.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4))
    return "#" + "".join(f"{int(a[i] + (b[i] - a[i]) * t):02x}" for i in range(3))


def rgba(hex_color: str, alpha: int) -> tuple[int, int, int, int]:
    hex_color = hex_color.lstrip("#")
    return (
        int(hex_color[0:2], 16),
        int(hex_color[2:4], 16),
        int(hex_color[4:6], 16),
        max(0, min(255, alpha)),
    )


def rounded_points(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    radius: float,
    steps: int = 7,
) -> list[float]:
    """构造圆角矩形的扁平坐标序列，供 Canvas polygon 使用。"""
    r = min(radius, (x2 - x1) / 2, (y2 - y1) / 2)
    points: list[float] = []
    corners = (
        (x2 - r, y1 + r, -90, 0),
        (x2 - r, y2 - r, 0, 90),
        (x1 + r, y2 - r, 90, 180),
        (x1 + r, y1 + r, 180, 270),
    )
    for cx, cy, start, end in corners:
        for i in range(steps + 1):
            angle = math.radians(start + (end - start) * i / steps)
            points.extend((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return points


def round_rect(canvas, x1, y1, x2, y2, radius, **kwargs):
    return canvas.create_polygon(
        rounded_points(x1, y1, x2, y2, radius), smooth=False, **kwargs
    )


def switch(canvas, x, y, on: bool, *, tag: str):
    track_on = CYAN_DEEP
    track_off = "#1B3348"
    round_rect(canvas, x, y, x + 38, y + 21, 10.5, fill=track_on if on else track_off, outline="", tags=tag)
    cx = x + 28 if on else x + 10
    canvas.create_oval(
        cx - 7.5,
        y + 3,
        cx + 7.5,
        y + 18,
        fill=WHITE if on else "#8AA4BA",
        outline="",
        tags=tag,
    )


# ---------------------------------------------------------------------------
# 文本
# ---------------------------------------------------------------------------

_MD_PATTERNS = (
    (re.compile(r"```[a-zA-Z0-9_+-]*\n?"), ""),
    (re.compile(r"!\[([^\]]*)\]\([^)]*\)"), r"\1"),
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),
    (re.compile(r"(\*\*|__)(.*?)\1"), r"\2"),
    (re.compile(r"(\*|_)(.*?)\1"), r"\2"),
    (re.compile(r"`([^`]*)`"), r"\1"),
    (re.compile(r"^#{1,6}\s*", re.MULTILINE), ""),
    (re.compile(r"^\s*[-*+]\s+", re.MULTILINE), "· "),
    (re.compile(r"^\s*>\s?", re.MULTILINE), ""),
)


def clean_stream(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    for pattern, repl in _MD_PATTERNS:
        text = pattern.sub(repl, text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def clip(text: str, limit: int) -> str:
    text = " ".join(text.split()) if "\n" not in text else text.strip()
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)].rstrip() + "…"


def tail_text(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return "…" + text[-limit:].lstrip()


def wrap_pixels(
    text: str,
    font,
    width: int,
    *,
    max_lines: int = 99,
    tail: bool = False,
) -> list[str]:
    """按像素宽度换行，兼容中英文。max_lines 限制行数。"""
    text = text.replace("\r", "")
    if not text:
        return []
    raw_lines = text.split("\n")
    lines: list[str] = []
    for raw in raw_lines:
        if raw == "":
            lines.append("")
            continue
        current = ""
        for char in raw:
            trial = current + char
            if not current or font.measure(trial) <= width:
                current = trial
            elif char in "。，、！？；：）】」』" and font.measure(trial) <= width + 8:
                # 避免标点单独掉到下一行。
                current = trial
            else:
                lines.append(current)
                current = char
        if current:
            lines.append(current)
    while lines and lines[-1] == "":
        lines.pop()
    if len(lines) > max_lines:
        if tail:
            lines = lines[-max_lines:]
            lines[0] = "…" + lines[0]
        else:
            lines = lines[:max_lines]
            last = lines[-1]
            while font.measure(last + "…") > width and len(last) > 1:
                last = last[:-1]
            lines[-1] = last + "…"
    return lines


def format_seconds(value: float | None) -> str:
    if value is None:
        return "—"
    if value < 1:
        return f"{value * 1000:.0f} ms"
    return f"{value:.2f} s"


def format_speed(value: float | None) -> str:
    if value is None or value <= 0:
        return "—"
    if value >= 100:
        return f"{value:.0f}"
    if value >= 10:
        return f"{value:.1f}"
    return f"{value:.2f}"


def format_tokens(value: int | float | None) -> str:
    if value is None:
        return "—"
    value = int(value)
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if value >= 10_000:
        return f"{value / 1000:.1f}K"
    if value >= 1000:
        return f"{value / 1000:.2f}K"
    return str(value)


def format_money(value: float | None, currency: str = "CNY") -> str:
    if value is None:
        return "—"
    symbol = {"CNY": "¥", "USD": "$"}.get((currency or "CNY").upper(), "")
    prefix = symbol if symbol else (currency or "") + " "
    if abs(value) >= 1000:
        return f"{prefix}{value:,.2f}"
    return f"{prefix}{value:.2f}"


def format_cost(value: float | None) -> str:
    if value is None:
        return "—"
    if 0 < abs(value) < 0.01:
        return f"¥{value:.4f}"
    return f"¥{value:.2f}"


def time_ago(timestamp: float | None) -> str:
    if not timestamp:
        return "尚未刷新"
    delta = max(0.0, datetime.now().timestamp() - timestamp)
    if delta < 20:
        return "刚刚更新"
    if delta < 60:
        return f"{int(delta)} 秒前更新"
    if delta < 3600:
        return f"{int(delta // 60)} 分钟前更新"
    return datetime.fromtimestamp(timestamp).strftime("%H:%M 更新")


def tail_line_count(text: str, n: int = 3) -> str:
    lines = [line for line in text.strip().splitlines() if line.strip()]
    return "\n".join(lines[-n:])


def weighted(values: Iterable[float]) -> float:
    vals = [v for v in values if v is not None and v > 0]
    return sum(vals) / len(vals) if vals else 0.0
