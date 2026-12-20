"""v2 海盐蓝 + 奶白主题。"""

from __future__ import annotations

from . import theme

CHROMA = "#000000"

PANEL_TOP = "#FCFEFF"
PANEL_BOTTOM = "#EAF6FA"
CARD = "#FFFFFF"
CARD_SOFT = "#F3FAFC"
CARD_CREAM = "#FFF9ED"
CARD_MINT = "#EEF9F5"
BORDER = "#D5E8EF"
BORDER_STRONG = "#B5D9E5"
TEXT = "#17384A"
TEXT_SOFT = "#365B6C"
MUTED = "#6B8A98"
FAINT = "#96ADB7"
AQUA = "#2E9FBE"
AQUA_DEEP = "#1B7C99"
AQUA_PALE = "#DFF4FA"
AQUA_LIGHT = "#8BD8E8"
BLUE = "#4A8FD8"
CORAL = "#E56F5D"
CORAL_PALE = "#FCEAE6"
MINT = "#4FB89A"
GOLD = "#D6A23F"
PURPLE = "#8F7BD6"
WHITE = "#FFFFFF"
DARK_TEXT = "#FFFFFF"


def ui(size: int, weight: str = "normal"):
    return theme.ui(size, weight)


def mono(size: int, weight: str = "normal"):
    return theme.mono(size, weight)


def rgba(hex_color: str, alpha: int):
    return theme.rgba(hex_color, alpha)


def mix(a: str, b: str, t: float) -> str:
    return theme.mix(a, b, t)
