

"""v2 海盐蓝面板：数据 / 对话双栏，设置收进右上角。"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import time
import tkinter as tk
import webbrowser
import tkinter.font as tkfont
from tkinter import ttk
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import bili_report
from .bili_guard import BiliGuard
from .bili_runner import BiliRunner

from PIL import Image, ImageDraw, ImageTk

from . import cache_paths, light, startup, theme, video_profiles
from .paths import asset_path, home_dir
from .theme import (
    clean_stream,
    format_cost,
    format_money,
    format_seconds,
    format_speed,
    format_tokens,
    round_rect,
    tail_text,
    time_ago,
    wrap_pixels,
)

if TYPE_CHECKING:
    from .application import PetApp

log = logging.getLogger("deepseek_pet.dashboard")


def _friendly_error(raw: object) -> str:
    """把 urllib 的原始报错翻成人话。"""
    text = str(raw or "").strip()
    if not text:
        return "状态未知"
    lowered = text.lower()
    if "10061" in text or "拒绝" in text or "refused" in lowered:
        return "AstrBot 没在运行（6185 连不上）"
    if "timed out" in lowered or "超时" in text or "10060" in text:
        return "AstrBot 没响应（连接超时）"
    if "401" in text or "unauthorized" in lowered:
        return "API Key 不对（AstrBot 面板 → API Keys）"
    if "no such host" in lowered or "getaddrinfo" in lowered:
        return "地址写错了（面板地址那一栏）"
    if len(text) <= 24 and "urlopen" not in lowered and "winerror" not in lowered:
        return text          # 「没配 API Key」这类本身就够清楚，原样显示
    return "状态读取失败（把 AstrBot 面板打开再看看）"


W, H = 500, 720
X0, X1 = 28, 472
# 统一的卡片内边距：所有贴在卡片里的控件都用这三个值算坐标，
# 免得再出现「左边贴边框、右边留 28px」这种不对称。
INSET = 16
IX0, IX1 = X0 + INSET, X1 - INSET          # 44, 456
GAP = 8
HALF = (IX1 - IX0 - GAP) // 2              # 202
BTN_L = (IX0, IX0 + HALF)                  # (44, 246)
BTN_R = (IX1 - HALF, IX1)                  # (254, 456)


class Dashboard:
    def __init__(self, app: "PetApp", root: tk.Tk) -> None:
        self.app = app
        self.root = root
        self.page = "data"
        self._alive = True
        self._photos: dict[str, ImageTk.PhotoImage] = {}
        self._widgets: list[tk.Widget] = []
        self._ids: dict[str, int] = {}
        self._tick_job: str | None = None
        self._fade_job: str | None = None
        self._drag: tuple[int, int, int, int] | None = None
        self._dragged = False
        self._settings_source = str(
            app.cfg.get("data_source")
            or ("dsh" if getattr(app, "bridge_connected", False) else "api")
        )
        self._settings_model = str(app.cfg.get("model") or "deepseek-reasoner")
        self._settings_toggles: dict[str, bool] = {}
        self._settings_model_items: dict[str, tuple[int, int]] = {}
        self._settings_source_items: dict[str, tuple[int, int]] = {}
        self._settings_entries: dict[str, tk.Widget] = {}

        self.win = tk.Toplevel(root)
        self.win.title("DeepSeek 小蓝鱼")
        self.win.overrideredirect(True)
        self.win.configure(bg=light.CHROMA)
        self.win.attributes("-transparentcolor", light.CHROMA)
        self.win.attributes("-topmost", bool(app.cfg.get("always_on_top")))
        try:
            self.win.attributes("-toolwindow", True)
        except tk.TclError:
            pass
        self.win.geometry(f"{W}x{H}+{self._initial_x()}+{self._initial_y()}")
        self.canvas = tk.Canvas(
            self.win,
            width=W,
            height=H,
            bg=light.CHROMA,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack(fill="both", expand=True)
        self._main_canvas = self.canvas
        self.settings_canvas: tk.Canvas | None = None
        self._settings_bg: ImageTk.PhotoImage | None = None
        self._chat_canvas: tk.Canvas | None = None
        self._chat_follow = True
        self._size_job: str | None = None

        self._init_fonts()
        self._load_photos()
        self._draw_chrome()
        self._bind_events()
        self._settings_toggles = {
            "always_on_top": bool(app.cfg.get("always_on_top")),
            "sound": bool(app.cfg.get("sound")),
            "reduce_motion": bool(app.cfg.get("reduce_motion")),
            "auto_start": startup.is_enabled(),
        }
        self.switch_page("data", animate=False)
        self._fade_in()
        self._tick()

    # ------------------------------------------------------------------
    # 基础
    # ------------------------------------------------------------------

    def _init_fonts(self) -> None:
        def f(size, weight="normal", mono=False):
            return tkfont.Font(
                family=theme.MONO_FAMILY if mono else theme.UI_FAMILY,
                size=size,
                weight=weight,
            )

        self.f_title = f(17, "bold")
        self.f_sub = f(10)
        self.f_tab = f(11, "bold")
        self.f_h1 = f(16, "bold")
        self.f_h2 = f(12, "bold")
        self.f_label = f(10)
        self.f_small = f(10)
        self.f_body = f(11)
        self.f_row = f(12)
        self.f_body2 = f(11)
        self.f_value = f(21, "bold")
        self.f_amount = f(30, "bold")
        self.f_num = f(14, "bold", mono=True)
        self.f_num_small = f(11, "normal", mono=True)
        self.f_chart = f(9, "normal", mono=True)
        self.f_button = f(11, "bold")
        self.f_badge = f(9, "bold", mono=True)
        self.f_tiny = f(9)
        self.f_gear = f(15, "normal")

    def _load_photos(self) -> None:
        bg = Image.open(asset_path("ui2", "dashboard_bg.png")).convert("RGBA")
        self._photos["bg"] = ImageTk.PhotoImage(bg, master=self.win)
        icon = Image.open(asset_path("app.png")).convert("RGBA").resize(
            (96, 96), Image.Resampling.LANCZOS
        )
        avatar_mask = Image.new("L", (96, 96), 0)
        ImageDraw.Draw(avatar_mask).rounded_rectangle(
            (0, 0, 95, 95), radius=36, fill=255
        )
        icon.putalpha(avatar_mask)
        icon = icon.resize((48, 48), Image.Resampling.LANCZOS)
        self._photos["avatar"] = ImageTk.PhotoImage(icon, master=self.win)

    def _initial_x(self) -> int:
        x = self.app.cfg.get("dashboard_x")
        if isinstance(x, int):
            return max(8, min(x, self.win.winfo_screenwidth() - W - 8))
        try:
            pet_x = self.app.pet.win.winfo_x()
            return max(12, min(pet_x - W - 18, self.win.winfo_screenwidth() - W - 12))
        except Exception:
            return self.win.winfo_screenwidth() - W - 40

    def _initial_y(self) -> int:
        y = self.app.cfg.get("dashboard_y")
        if isinstance(y, int):
            return max(8, min(y, self.win.winfo_screenheight() - H - 40))
        return max(12, self.win.winfo_screenheight() - H - 70)

    def _fade_in(self) -> None:
        try:
            self.win.attributes("-alpha", 0.0)
        except tk.TclError:
            return

        def step(alpha: float = 0.0) -> None:
            if not self._alive:
                return
            alpha = min(1.0, alpha + 0.2)
            try:
                self.win.attributes("-alpha", alpha)
            except tk.TclError:
                return
            if alpha < 1.0:
                self._fade_job = self.win.after(18, lambda: step(alpha))
            else:
                self._fade_job = None

        step()

    def _draw_chrome(self) -> None:
        self.canvas.create_image(0, 0, image=self._photos["bg"], anchor="nw", tags=("bg",))
        self.canvas.create_image(28, 24, image=self._photos["avatar"], anchor="nw", tags=("drag",))
        self._title_id = self.canvas.create_text(
            86,
            26,
            text=f"DeepSeek {self.app.pet_name}",
            fill=light.TEXT,
            font=self.f_title,
            anchor="nw",
            tags=("drag",),
        )
        self._subtitle_id = self.canvas.create_text(
            87,
            53,
            text="正在连接 DSH…",
            fill=light.MUTED,
            font=self.f_sub,
            anchor="nw",
            tags=("drag",),
        )

        self._button(372, 28, 28, "⚙", self._toggle_settings, "gear_button")
        self._button(408, 28, 28, "—", lambda: self.hide(), "min_button")
        self._button(444, 28, 28, "×", lambda: self.hide(), "close_button", danger=True)

        self._tab_ids: dict[str, tuple[int, int]] = {}
        for key, label, x in (
            ("data", "数据", 28),
            ("chat", "对话", 114),
            ("fun", "娱乐", 200),
        ):
            x1, x2 = x, x + 80
            bg = round_rect(
                self.canvas,
                x1,
                84,
                x2,
                118,
                14,
                fill="#FFFFFF",
                outline=light.BORDER,
                width=1,
                tags=(f"tab_{key}", "chrome"),
            )
            text = self.canvas.create_text(
                (x1 + x2) / 2,
                101,
                text=label,
                fill=light.MUTED,
                font=self.f_tab,
                tags=(f"tab_{key}", "chrome"),
            )
            self._tab_ids[key] = (bg, text)
            self.canvas.tag_bind(
                f"tab_{key}", "<Button-1>", lambda e, k=key: self.switch_page(k)
            )
            self._fit_cursor(f"tab_{key}")

        self._status_bg = round_rect(
            self.canvas,
            348,
            86,
            472,
            116,
            13,
            fill=light.AQUA_PALE,
            outline=light.BORDER_STRONG,
            width=1,
            tags=("chrome",),
        )
        self._status_text = self.canvas.create_text(
            410,
            101,
            text="连接中",
            fill=light.AQUA_DEEP,
            font=self.f_small,
            tags=("chrome",),
        )
        self.canvas.create_line(
            X0, 130, X1, 130, fill=light.BORDER, width=1, tags=("chrome",)
        )
        self.canvas.create_text(
            X1,
            698,
            text="DSH × DeepSeek 小蓝鱼",
            fill="#B6CBD4",
            font=self.f_tiny,
            anchor="e",
            tags=("chrome",),
        )

    def _button(
        self,
        x: int,
        y: int,
        size: int,
        glyph: str,
        command,
        tag: str,
        *,
        danger: bool = False,
    ) -> None:
        shape = round_rect(
            self.canvas,
            x,
            y,
            x + size,
            y + size,
            9,
            fill="#FFFFFF",
            outline=light.BORDER,
            width=1,
            tags=(tag, "chrome"),
        )
        text = self.canvas.create_text(
            x + size / 2,
            y + size / 2 - 1,
            text=glyph,
            fill=light.CORAL if danger else light.MUTED,
            font=self.f_gear if glyph == "⚙" else self.f_button,
            tags=(tag, "chrome"),
        )
        hover = light.CORAL_PALE if danger else light.AQUA_PALE
        self.canvas.tag_bind(tag, "<Button-1>", lambda e: command())
        self.canvas.tag_bind(
            tag,
            "<Enter>",
            lambda e: (
                self.canvas.itemconfigure(shape, fill=hover),
                self.canvas.itemconfigure(
                    text, fill=light.CORAL if danger else light.AQUA_DEEP
                ),
                self.canvas.configure(cursor="hand2"),
            ),
        )
        self.canvas.tag_bind(
            tag,
            "<Leave>",
            lambda e: (
                self.canvas.itemconfigure(shape, fill="#FFFFFF"),
                self.canvas.itemconfigure(
                    text, fill=light.CORAL if danger else light.MUTED
                ),
                self.canvas.configure(cursor=""),
            ),
        )

    def _fit_cursor(self, tag: str) -> None:
        canvases = [self.canvas]
        if self.settings_canvas is not None and self.settings_canvas is not self.canvas:
            canvases.append(self.settings_canvas)
        for canvas in canvases:
            canvas.tag_bind(tag, "<Enter>", lambda e, c=canvas: c.configure(cursor="hand2"))
            canvas.tag_bind(tag, "<Leave>", lambda e, c=canvas: c.configure(cursor=""))

    def _bind_events(self) -> None:
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag_move)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.win.bind("<Escape>", lambda e: self._escape())

    def _press(self, event: tk.Event) -> None:
        if event.y < 78 and not (event.x > 390 and event.y < 60):
            self._drag = (
                event.x_root,
                event.y_root,
                self.win.winfo_x(),
                self.win.winfo_y(),
            )
            self._dragged = False

    def _drag_move(self, event: tk.Event) -> None:
        if not self._drag:
            return
        sx, sy, wx, wy = self._drag
        dx, dy = event.x_root - sx, event.y_root - sy
        if abs(dx) + abs(dy) > 4:
            self._dragged = True
        self.win.geometry(f"+{wx + dx}+{wy + dy}")

    def _release(self, _event: tk.Event) -> None:
        if self._drag and self._dragged:
            self.app.cfg.set("dashboard_x", self.win.winfo_x(), save=False)
            self.app.cfg.set("dashboard_y", self.win.winfo_y(), save=False)
            self.app.cfg.save()
        self._drag = None

    def _escape(self) -> None:
        if self.page == "settings":
            self.switch_page("data")
        else:
            self.hide()

    def _tick(self) -> None:
        if not self._alive:
            return
        self._update_chrome()
        if self.page == "data":
            self._update_data()
        elif self.page == "chat":
            self._update_chat()
        self._tick_job = self.win.after(700, self._tick)

    # ------------------------------------------------------------------
    # 页面
    # ------------------------------------------------------------------

    def switch_page(self, page: str, *, animate: bool = True) -> None:
        if page not in ("data", "chat", "fun", "settings"):
            return
        self._clear_page()
        self.page = page
        for key, (bg, text) in self._tab_ids.items():
            active = key == page
            state = "hidden" if page == "settings" else "normal"
            self.canvas.itemconfigure(
                bg,
                fill=light.AQUA if active else "#FFFFFF",
                outline=light.AQUA if active else light.BORDER,
                state=state,
            )
            self.canvas.itemconfigure(
                text, fill=light.WHITE if active else light.MUTED, state=state
            )
        if page == "data":
            self._build_data()
        elif page == "chat":
            self._build_chat()
        elif page == "fun":
            self._build_fun()
        else:
            self._build_settings()
        if hasattr(self.app, "_update_pet_state"):
            self.app._update_pet_state()
        if hasattr(self.app, "compose_pet_message"):
            self.app.compose_pet_message()

    def _clear_page(self) -> None:
        for widget in self._widgets:
            try:
                widget.destroy()
            except tk.TclError:
                pass
        self._widgets.clear()
        if self._size_job:
            try:
                self.win.after_cancel(self._size_job)
            except tk.TclError:
                pass
            self._size_job = None
        self.canvas = self._main_canvas
        if self.settings_canvas is not None:
            try:
                self.settings_canvas.destroy()
            except tk.TclError:
                pass
            self.settings_canvas = None
            self._settings_bg = None
        if self._chat_canvas is not None:
            try:
                self._chat_canvas.destroy()
            except tk.TclError:
                pass
            self._chat_canvas = None
        self.canvas.delete("page")
        self._ids.clear()
        self._settings_model_items.clear()
        self._settings_source_items.clear()
        self._settings_entries.clear()

    def _text(self, x, y, text, font, fill, *, anchor="nw", width=None, tags=("page",)):
        kwargs: dict[str, Any] = {
            "text": text,
            "fill": fill,
            "font": font,
            "anchor": anchor,
            "tags": tags,
        }
        if width:
            kwargs["width"] = width
        return self.canvas.create_text(x, y, **kwargs)

    def _card(self, x1, y1, x2, y2, fill=None, outline=None, radius=14, tags=("page",)):
        return round_rect(
            self.canvas,
            x1,
            y1,
            x2,
            y2,
            radius,
            fill=fill or light.CARD,
            outline=outline or light.BORDER,
            width=1,
            tags=tags,
        )

    def _pill(self, x, y, w, h, text, fg, bg, outline=None):
        round_rect(
            self.canvas,
            x,
            y,
            x + w,
            y + h,
            h / 2,
            fill=bg,
            outline=outline or bg,
            width=1,
            tags=("page",),
        )
        self._text(x + w / 2, y + h / 2, text, self.f_badge, fg, anchor="center")

    # ------------------------------------------------------------------
    # 数据页
    # ------------------------------------------------------------------

    def _build_data(self) -> None:
        self._account_card = self._card(X0, 136, X1, 262)
        self._ids["account_label"] = self._text(
            44, 150, "账户余额", self.f_body, light.MUTED
        )
        self._ids["account_name"] = self._text(
            44, 170, "DeepSeek", self.f_h2, light.TEXT
        )
        self._ids["balance"] = self._text(44, 190, "—", self.f_amount, light.TEXT)
        self._ids["balance_sub"] = self._text(
            45, 232, "等待连接…", self.f_small, light.FAINT
        )
        self._account_badge_bg = round_rect(
            self.canvas, 148, 146, 212, 166, 10,
            fill=light.AQUA_PALE, outline=light.BORDER_STRONG, width=1,
            tags=("page",),
        )
        self._ids["account_badge"] = self._text(
            180, 156, "DSH", self.f_badge, light.AQUA_DEEP, anchor="center"
        )
        self._ids["refresh_btn"] = self._text(
            443, 160, "↻", self.f_h2, light.AQUA_DEEP, anchor="center"
        )
        self.canvas.tag_bind("refresh_balance", "<Button-1>", lambda e: self.app.refresh_balance(manual=True))
        self.canvas.tag_bind(
            "refresh_balance", "<Enter>", lambda e: self.canvas.configure(cursor="hand2")
        )
        self.canvas.tag_bind(
            "refresh_balance", "<Leave>", lambda e: self.canvas.configure(cursor="")
        )
        # 让刷新图标和胶囊可点击
        for item in (self._ids["refresh_btn"],):
            self.canvas.addtag_withtag("refresh_balance", item)
        self.canvas.create_line(306, 155, 306, 246, fill=light.BORDER, width=1, tags=("page",))
        self._text(324, 151, "今日消耗", self.f_small, light.MUTED)
        self._ids["today_cost"] = self._text(324, 168, "¥0.00", self.f_value, light.GOLD)
        self._ids["today_meta"] = self._text(324, 198, "余额变化", self.f_small, light.FAINT)
        self._ids["low_hint"] = self._text(324, 238, "", self.f_small, light.CORAL)

        # 本次会话
        self._card(X0, 274, X1, 366)
        self._text(44, 286, "本次会话", self.f_small, light.TEXT_SOFT)
        self._ids["session_cost"] = self._text(
            444, 286, "", self.f_tiny, light.FAINT, anchor="e"
        )
        reset = self._text(418, 286, "重置", self.f_small, light.AQUA_DEEP, anchor="e")
        self.canvas.addtag_withtag("reset_session", reset)
        self.canvas.tag_bind("reset_session", "<Button-1>", lambda e: self.app.reset_session())
        self.canvas.tag_bind(
            "reset_session", "<Enter>", lambda e: self.canvas.configure(cursor="hand2")
        )
        self.canvas.tag_bind(
            "reset_session", "<Leave>", lambda e: self.canvas.configure(cursor="")
        )
        cols = (
            ("in", 44, "输入 tok", light.AQUA),
            ("out", 154, "输出 tok", light.MINT),
            ("speed", 264, "速度 tok/s", light.GOLD),
            ("cache", 374, "缓存命中", light.PURPLE),
        )
        for key, x, label, color in cols:
            self.canvas.create_oval(x, 305, x + 7, 312, fill=color, outline="", tags=("page",))
            self._ids[f"m_{key}"] = self._text(x, 316, "—", self.f_value, light.TEXT)
            self._text(x, 344, label, self.f_small, light.FAINT)
        # 图表
        self._card(X0, 378, X1, 566)
        self._text(44, 392, "近 7 天消耗", self.f_body, light.TEXT_SOFT)
        self._ids["chart_total"] = self._text(456, 394, "", self.f_small, light.FAINT, anchor="e")
        self._draw_chart()

        # 最近会话
        self._card(X0, 578, X1, 680)
        self._text(44, 586, "最近会话", self.f_body, light.TEXT_SOFT)
        for label, x in (
            ("时间", 44),
            ("模型", 100),
        ):
            self._text(x, 608, label, self.f_tiny, light.FAINT)
        for label, x in (
            ("总 tokens", 280),
            ("速度", 392),
            ("缓存", 456),
        ):
            self._text(x, 608, label, self.f_tiny, light.FAINT, anchor="e")
        self._draw_recent()
        self._text(X0, 688, "消耗按账户余额变化记录，从开始记录起；token 来自 DSH 会话", self.f_tiny, light.FAINT)

        # 账户卡点击刷新
        self.canvas.tag_bind("refresh_balance", "<Button-1>", lambda e: self.app.refresh_balance(manual=True))

    def _account_values(self) -> tuple[str, float | None, str, bool]:
        dsh = getattr(self.app, "bridge_account", None)
        if dsh:
            wallets = dsh.get("wallets") or []
            total = None
            for w in wallets:
                if str(w.get("currency", "CNY")).upper() == "CNY":
                    try:
                        total = float(w.get("balance", 0))
                    except (TypeError, ValueError):
                        total = None
                    break
            if total is None and wallets:
                try:
                    total = float(wallets[0].get("balance", 0))
                except (TypeError, ValueError):
                    total = None
            name = dsh.get("name") or "DSH 账号"
            currency = "CNY"
            return name, total, currency, bool(dsh.get("signedIn", True))
        if (
            str(self.app.cfg.get("data_source") or "dsh") == "dsh"
            and getattr(self.app, "bridge_connected", False)
        ):
            return "DSH 账号未登录", None, "CNY", False
        balance = self.app.balance
        if balance:
            return "DeepSeek API", float(balance.get("total_balance", 0)), str(balance.get("currency", "CNY")), True
        return "DeepSeek API", None, "CNY", False

    def _update_data(self) -> None:
        if self.page != "data":
            return
        app = self.app
        name, amount, currency, signed = self._account_values()
        try:
            basin_line = float(app.cfg.get("basin_line") or 0.0)
        except (TypeError, ValueError):
            basin_line = 1.0
        low = amount is not None and basin_line > 0 and amount < basin_line
        bridge = bool(getattr(app, "bridge_connected", False))
        self._set("account_label", "DSH 账号余额" if bridge else "账户余额")
        self._set("account_name", name)
        self._set("balance", format_money(amount, currency))
        try:
            self.canvas.itemconfigure(
                self._account_badge_bg,
                fill=light.AQUA_PALE if bridge else (light.CARD_CREAM if app.demo else light.CARD_SOFT),
                outline=light.BORDER_STRONG if bridge else "#E8D6AA",
            )
            self.canvas.itemconfigure(
                self._ids["account_badge"],
                text="DSH" if bridge else ("DEMO" if app.demo else "API"),
                fill=light.AQUA_DEEP if bridge else (light.GOLD if app.demo else light.MUTED),
            )
        except tk.TclError:
            pass
        if amount is None:
            if getattr(app, "bridge_connected", False):
                self._set("balance_sub", "账号未登录或找不到库存", light.CORAL)
            elif app.balance_error:
                self._set("balance_sub", "余额读取失败，点右上角刷新", light.CORAL)
            elif app.demo:
                self._set("balance_sub", "演示模式 · 配好 DSH 后自动读取", light.FAINT)
            else:
                self._set("balance_sub", "正在读取账号…", light.FAINT)
        else:
            if bridge:
                sub = "DSH 联合登录 · 可用余额"
            elif app.demo:
                sub = "演示数据 · 绑定 DSH 后读取真实余额"
            else:
                sub = "DeepSeek API · 可用余额"
            self._set("balance_sub", sub, light.MUTED)
        try:
            self.canvas.itemconfigure(
                self._account_card,
                fill=light.CORAL_PALE if low else light.CARD,
                outline="#F0C9C1" if low else light.BORDER,
            )
        except tk.TclError:
            pass
        self._set(
            "low_hint",
            f"低于钢盆线 {format_money(basin_line, 'CNY')} · 钢盆模式" if low else "",
            light.CORAL,
        )
        today = app.stats.today()
        history = getattr(app, "balance_history", None)
        spent = float(history.today_spent()) if history is not None else 0.0
        self._set("today_cost", format_cost(spent))
        self._set(
            "today_meta",
            f"余额变化 · 本机 {int(today.get('requests', 0))} 次",
        )
        s = app.session
        self._set("m_in", format_tokens(s.input_tokens))
        self._set("m_out", format_tokens(s.output_tokens))
        self._set("m_speed", format_speed(s.speed) if s.speed else "—")
        self._set(
            "m_cache",
            f"{s.cache_hit_tokens / s.input_tokens * 100:.0f}%" if s.input_tokens else "—",
        )
        self._set("session_cost", f"≈{format_cost(s.cost)}" if s.requests else "")
        self._set("chart_total", f"合计 {format_cost(self._chart_total())}")
        self._draw_chart()

    def _chart_series(self) -> list[tuple[str, float]]:
        history = getattr(self.app, "balance_history", None)
        if history is None:
            return []
        return history.series(7)

    @staticmethod
    def _total_tokens(row: dict[str, Any]) -> int:
        return int(row.get("prompt_tokens", 0)) + int(row.get("completion_tokens", 0))

    def _chart_total(self) -> float:
        return sum(spent for _, spent in self._chart_series())

    def _draw_chart(self) -> None:
        self.canvas.delete("chart")
        series = self._chart_series()
        values = [spent for _, spent in series]
        max_v = max(values) if values else 0.0
        left, right = 44, 456
        top, bottom = 424, 518
        for i in range(4):
            y = top + (bottom - top) * i / 3
            self.canvas.create_line(
                left, y, right, y, fill="#E6F2F6", width=1, tags=("page", "chart")
            )
        if max_v <= 0:
            self._text(
                250, 466, "还没有余额记录", self.f_small, light.FAINT,
                anchor="center", tags=("page", "chart"),
            )
            return
        step = (right - left) / 7
        for i, (day_key, spent) in enumerate(series):
            v = values[i]
            cx = left + step * (i + 0.5)
            h = max(4.0, (bottom - top - 4) * v / max_v)
            x1, x2 = cx - 13, cx + 13
            y1 = bottom - h
            color = light.AQUA if i == 6 else "#A9DDE9"
            round_rect(
                self.canvas, x1, y1, x2, bottom, 7, fill=color, outline="",
                tags=("page", "chart"),
            )
            if v:
                self._text(
                    cx, y1 - 14, format_cost(v), self.f_chart, light.MUTED,
                    anchor="center", tags=("page", "chart"),
                )
            try:
                weekday = "一二三四五六日"[datetime.strptime(day_key, "%Y-%m-%d").weekday()]
            except ValueError:
                weekday = "?"
            self._text(
                cx, 531, weekday, self.f_chart, light.MUTED,
                anchor="center", tags=("page", "chart"),
            )

    def _draw_recent(self) -> None:
        recent = self.app.stats.recent()
        if not recent:
            self._text(44, 620, "还没有会话记录，去对话页问一句试试。", self.f_small, light.FAINT)
            return
        for i, item in enumerate(recent[:3]):
            y = 622 + i * 20
            if i:
                self.canvas.create_line(44, y - 6, 456, y - 6, fill="#EAF4F7", width=1, tags=("page",))
            self._text(44, y, item.get("time", "--:--"), self.f_num_small, light.FAINT)
            model = str(item.get("model", "deepseek")).replace("deepseek-", "")
            self._text(100, y, model[:12], self.f_tiny, light.TEXT_SOFT)
            self._text(
                280, y, format_tokens(self._total_tokens(item)),
                self.f_num_small, light.AQUA_DEEP, anchor="e",
            )
            self._text(
                392, y, f"{format_speed(item.get('speed'))} tok/s",
                self.f_num_small, light.GOLD, anchor="e",
            )
            prompt = int(item.get("prompt_tokens", 0))
            hit = int(item.get("cache_hit_tokens", 0))
            self._text(
                456, y, f"{hit / prompt * 100:.0f}%" if prompt else "—",
                self.f_num_small, light.FAINT, anchor="e",
            )

    # ------------------------------------------------------------------
    # 对话页
    # ------------------------------------------------------------------

    def _build_fun(self) -> None:
        self._fun_mode = "bili"
        self._build_fun_switch()
        self._build_fun_bili()

    def _build_fun_switch(self) -> None:
        """娱乐页下面的两个功能：看B站 / 上QQ。"""
        for key, label, x1, x2 in (
            ("bili", "看B站", 28, 148),
            ("qq", "上QQ", 152, 272),
        ):
            active = key == self._fun_mode
            pill = round_rect(
                self.canvas, x1, 132, x2, 162, 15,
                fill=light.AQUA if active else "#FFFFFF",
                outline=light.AQUA if active else light.BORDER,
                width=1, tags=("page",),
            )
            text = self.canvas.create_text(
                (x1 + x2) / 2, 147, text=label,
                fill=light.WHITE if active else light.MUTED,
                font=("Microsoft YaHei UI", 11), tags=("page",),
            )
            for item in (pill, text):
                self.canvas.tag_bind(item, "<Button-1>",
                                     lambda _e, k=key: self._fun_switch(k))

    def _fun_switch(self, mode: str) -> None:
        if self._fun_mode == mode:
            return
        self._clear_page()
        self._fun_mode = mode
        self._build_fun_switch()
        if mode == "qq":
            self._build_fun_qq()
        else:
            self._build_fun_bili()

    def _build_fun_bili(self) -> None:
        if not hasattr(self, "_fun_click_at"):
            self._fun_click_at = 0.0
        X0, X1 = 28, 472
        self._card(X0, 168, X1, 338)
        self._text(44, 181, "看B站", ("Microsoft YaHei UI", 14, "bold"), light.TEXT)
        self._fun_status_id = self._text(
            44, 205, "正在读取刷B站状态…", ("Microsoft YaHei UI", 11), light.MUTED
        )
        self._fun_balance_id = self._text(
            44, 228, "", ("Microsoft YaHei UI", 12), light.TEXT
        )
        self._fun_spend_id = self._text(
            44, 250, "", ("Microsoft YaHei UI", 11), light.MUTED
        )
        # 这一行平时是「只读 · 不发评论…」，跑起来就变成实时进度。
        self._fun_live_id = self._text(
            44, 268, "只读 · 不发评论 / 弹幕 / 私信", ("Microsoft YaHei UI", 10), light.FAINT
        )
        self._fun_hint_id = self._fun_live_id

        # 跑一轮时的进度条（不定长，来回滑动表示"在动"）。
        self._fun_bar_bg = round_rect(
            self.canvas, BTN_L[0], 286, BTN_R[1], 291, 3,
            fill=light.AQUA_PALE, outline=light.AQUA_PALE, width=1, tags=("page",),
        )
        self._fun_bar_fg = round_rect(
            self.canvas, BTN_L[0], 286, BTN_L[0] + 60, 291, 3,
            fill=light.AQUA, outline=light.AQUA, width=1, tags=("page",),
        )
        for item in (self._fun_bar_bg, self._fun_bar_fg):
            self.canvas.itemconfigure(item, state="hidden")
        self._fun_bar_job = None
        self._fun_bar_phase = 0.0
        self._fun_notice_until = 0.0

        self._button_large(BTN_L[0], 302, BTN_L[1], 334, "刷一轮", self._start_fun_run, "fun_run", primary=True)
        self._button_large(BTN_R[0], 302, BTN_R[1], 334, "看视频", self._open_fun_video, "fun_video")

        self._fun_report_text = ""
        self._fun_guard = BiliGuard()
        self._fun_runner = BiliRunner()
        self._fun_run_state: dict[str, object] = {"started": 0.0, "accepted": False, "marked": False}
        self._fun_card_photos: dict[str, object] = {}
        self._build_fun_cards()
        self._build_fun_detail()
        self._refresh_fun()
        self._load_fun_report()

    # ---------- 刷B站：实时状态 ----------

    def _fun_live(self, text: str, color: str | None = None) -> None:
        try:
            self.canvas.itemconfigure(self._fun_live_id, text=text,
                                      fill=color or light.FAINT)
        except tk.TclError:
            pass

    def _fun_notice(self, text: str, color: str | None = None, seconds: float = 10.0) -> None:
        """临时提示：这段时间内不让周期刷新把状态行盖掉。"""
        self._fun_notice_until = time.time() + seconds
        self._fun_live(text, color)

    def _fun_bar(self, on: bool) -> None:
        state = "normal" if on else "hidden"
        try:
            for item in (self._fun_bar_bg, self._fun_bar_fg):
                self.canvas.itemconfigure(item, state=state)
        except tk.TclError:
            pass
        job = getattr(self, "_fun_bar_job", None)
        if job:
            try:
                self.win.after_cancel(job)
            except Exception:
                pass
            self._fun_bar_job = None
        if on:
            self._fun_bar_phase = 0.0
            self._fun_bar_tick()

    def _fun_bar_tick(self) -> None:
        if self.page != "fun":
            self._fun_bar_job = None
            return
        self._fun_bar_phase = (self._fun_bar_phase + 0.035) % 1.0
        left = BTN_L[0]
        width = BTN_R[1] - BTN_L[0]
        chunk = int(width * 0.26)
        x = left + int((width - chunk) * self._fun_bar_phase)
        try:
            self.canvas.coords(self._fun_bar_fg, x, 286, x + chunk, 291)
            self.canvas.coords(self._fun_bar_bg, left, 286, left + width, 291)
        except tk.TclError:
            self._fun_bar_job = None
            return
        # 文案每秒刷一次就够了：读报告文件是 IO，别 90ms 读一次。
        self._fun_bar_ticks = int(getattr(self, "_fun_bar_ticks", 0)) + 1
        if self._fun_bar_ticks % 11 == 0:
            started = float(self._fun_run_state.get("started") or 0.0)
            if started:
                elapsed = int(time.time() - started)
                phase = str(self._fun_run_state.get("phase") or "running")
                if phase == "queued":
                    self._fun_live(f"已排队 {elapsed}s：等 DSH 插件接单…", light.GOLD)
                else:
                    bvs = len(self._fun_runner.report_bvs())
                    self._fun_live(
                        f"正在跑 · {elapsed // 60}:{elapsed % 60:02d} · 今日报告已收录 {bvs} 条",
                        light.AQUA,
                    )
        self._fun_bar_job = self.win.after(90, self._fun_bar_tick)

    def _build_fun_qq(self) -> None:
        self._card(28, 168, 472, 338)
        self._text(44, 181, "上QQ", ("Microsoft YaHei UI", 14, "bold"), light.TEXT)
        self._fun_qq_status_id = self._text(
            44, 208, "正在读取 QQ 状态…", ("Microsoft YaHei UI", 11), light.MUTED
        )
        self._fun_qq_owner_id = self._text(44, 232, "", ("Microsoft YaHei UI", 11), light.TEXT)
        self._fun_qq_count_id = self._text(44, 256, "", ("Microsoft YaHei UI", 10), light.MUTED)
        self._fun_qq_hint_id = self._text(
            44, 274,
            "原生直连 · 只回私聊；群里要在被点名/昵称叫到时才开口 · NapCat 没开就点上面按钮"
            if self.app.qq_backend() != "astrbot"
            else "AstrBot 托管 · 桌宠不再接 QQ，点下面进面板",
            ("Microsoft YaHei UI", 10), light.FAINT,
        )
        astrbot_mode = self.app.qq_backend() == "astrbot"
        if astrbot_mode:
            # 新版：QQ 交给 AstrBot，这里只做状态显示 + 快速跳转。
            self._button_large(BTN_L[0], 302, BTN_L[1], 334, "打开 AstrBot",
                               self._open_astrbot, "fun_qq_toggle", primary=True)
            self._button_large(BTN_R[0], 302, BTN_R[1], 334, "陪伴小屋",
                               self._open_companion, "fun_qq_contacts")
        else:
            enabled = bool(self.app.cfg.get("qq_enabled"))
            self._button_large(BTN_L[0], 302, BTN_L[1], 334, "下线" if enabled else "上QQ",
                               self._toggle_fun_qq, "fun_qq_toggle", primary=True)
            self._button_large(BTN_R[0], 302, BTN_R[1], 334, "选要聊的人 / 群",
                               self._open_fun_contacts, "fun_qq_contacts")

        if astrbot_mode:
            tip = tk.Frame(self.canvas, bg="#FFFFFF", highlightthickness=1,
                           highlightbackground=light.BORDER)
            self.canvas.create_window(IX0, 346, window=tip, anchor="nw",
                                      width=IX1 - IX0, height=342, tags=("page",))
            tk.Label(
                tip,
                text=("群白名单、谁能找它说话、看图与记忆，都在陪伴小屋的「关系与权限」里设置。\n\n"
                      "桌宠这边只负责把 NapCat 指给 AstrBot，并在上面显示连接状态。"),
                bg="#FFFFFF", fg=light.MUTED, font=("Microsoft YaHei UI", 11),
                anchor="nw", justify="left", wraplength=IX1 - IX0 - 40,
            ).pack(fill="x", padx=14, pady=14)
            self._refresh_fun_qq()
            return

        host = tk.Frame(self.canvas, bg="#FFFFFF", highlightthickness=1,
                        highlightbackground=light.BORDER, highlightcolor=light.AQUA)
        self.canvas.create_window(IX0, 346, window=host, anchor="nw", width=IX1 - IX0, height=342,
                                  tags=("page",))
        head = tk.Frame(host, bg="#FFFFFF")
        head.pack(fill="x", padx=12, pady=(8, 4))
        tk.Label(head, text="谁可以聊（信赖度）", bg="#FFFFFF", fg=light.TEXT,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(side="left")
        tk.Button(head, text="管理", relief="flat", bd=0, bg="#FFFFFF", fg=light.AQUA,
                  activebackground="#FFFFFF", font=("Microsoft YaHei UI", 10),
                  command=self._open_fun_trust).pack(side="right")
        tk.Button(head, text="刷新", relief="flat", bd=0, bg="#FFFFFF", fg=light.MUTED,
                  activebackground="#FFFFFF", font=("Microsoft YaHei UI", 10),
                  command=self._refresh_fun_trust).pack(side="right", padx=8)
        body = tk.Frame(host, bg="#FFFFFF")
        body.pack(fill="both", expand=True, padx=(12, 6), pady=(0, 8))
        self._trust_canvas = tk.Canvas(body, bg="#FFFFFF", highlightthickness=0)
        trust_bar = ttk.Scrollbar(body, orient="vertical", command=self._trust_canvas.yview)
        self._trust_canvas.configure(yscrollcommand=trust_bar.set)
        self._trust_canvas.pack(side="left", fill="both", expand=True)
        trust_bar.pack(side="right", fill="y")
        self._trust_inner = tk.Frame(self._trust_canvas, bg="#FFFFFF")
        self._trust_window = self._trust_canvas.create_window(
            (0, 0), window=self._trust_inner, anchor="nw"
        )
        self._trust_inner.bind(
            "<Configure>",
            lambda _e: self._trust_canvas.configure(
                scrollregion=self._trust_canvas.bbox("all")
            ),
        )
        self._trust_canvas.bind(
            "<Configure>",
            lambda e: self._trust_canvas.itemconfigure(self._trust_window, width=e.width),
        )
        self._fun_trust_list = self._trust_canvas   # 兼容旧引用
        self._refresh_fun_qq()
        self._refresh_fun_trust()

    def _open_trust_detail(self, uid: str) -> None:
        from .qq_ui import QQTrustDetail

        self._trust_detail = QQTrustDetail(self.app, uid)

    def _refresh_fun_qq(self) -> None:
        if self._fun_mode != "qq":
            return
        if self.app.qq_backend() == "astrbot":
            # 只读快照：真正的探测在后台线程里做，界面线程绝不碰网络。
            snap = self.app.astrbot_snapshot()
            running = snap.get("running")
            bots = snap.get("bots") or {}
            if running is None:
                text, color = "正在检查 AstrBot…", light.MUTED
            elif not running:
                text, color = "AstrBot 没在运行（点「打开 AstrBot」会顺便拉起）", light.CORAL
            elif bots.get("ok"):
                text, color = f"AstrBot 在运行 · {snap.get('url') or ''}", light.AQUA
            else:
                text, color = f"AstrBot 在运行 · {_friendly_error(bots.get('error'))}", light.GOLD
            try:
                self.canvas.itemconfigure(self._fun_qq_status_id, text=text, fill=color)
                names = bots.get("bots") or []
                if bots.get("ok") and names:
                    owner_text = "机器人：" + "、".join(str(n) for n in names[:3])
                elif bots.get("ok"):
                    owner_text = "还没有绑定的机器人（去 AstrBot → 消息平台）"
                elif running:
                    owner_text = _friendly_error(bots.get("error"))
                else:
                    owner_text = "AstrBot 没在运行，QQ 暂时没人接"
                self.canvas.itemconfigure(self._fun_qq_owner_id, text=owner_text)
                self.canvas.itemconfigure(self._fun_qq_count_id, text="AstrBot 托管 · 桌宠不接 QQ")
                self.canvas.itemconfigure(
                    self._fun_qq_hint_id,
                    text="点「打开 AstrBot」看面板；点「陪伴小屋」直接进插件页",
                )
            except tk.TclError:
                return
            job = getattr(self, "_fun_qq_job", None)
            if job:
                try:
                    self.win.after_cancel(job)
                except Exception:
                    pass
            try:
                # 还没探测出来就快一点刷新（0.8s），有结果后恢复 5s。
                delay = 800 if snap.get("running") is None else 5000
                self._fun_qq_job = self.win.after(delay, self._refresh_fun_qq)
            except tk.TclError:
                self._fun_qq_job = None
            return
        status = self.app.qq_status()
        running = bool(status.get("running"))
        connected = bool(status.get("connected"))
        if not running:
            text = "未启动（点下面「上QQ」）"
            color = light.MUTED
        elif connected:
            text = f"已连接 QQ {status.get('self_id') or ''}（{status.get('nickname') or '未知昵称'}）"
            color = light.AQUA
        else:
            text = f"等待 NapCat 连接（:{status.get('port')}，重启后约半分钟自动连上）"
            color = light.CORAL
        try:
            self.canvas.itemconfigure(self._fun_qq_status_id, text=text, fill=color)
            owner = status.get("owner") or "未绑定"
            self.canvas.itemconfigure(self._fun_qq_owner_id, text=f"主人：{owner}")
            count_text = (f"原生直连 · 收到 {status.get('received', 0)} 条 · "
                          f"回了 {status.get('replied', 0)} 条")
            offline_at = float(status.get("offline_at") or 0)
            if offline_at:
                left = max(0, int((offline_at - time.time()) // 60))
                count_text += f" · 还有 {left} 分钟自动下线"
            self.canvas.itemconfigure(self._fun_qq_count_id, text=count_text)
        except tk.TclError:
            return
        # 连接是异步建立的，这里自己每 2 秒刷一次，连上就自动变绿。
        job = getattr(self, "_fun_qq_job", None)
        if job:
            try:
                self.win.after_cancel(job)
            except Exception:
                pass
        try:
            self._fun_qq_job = self.win.after(2000, self._refresh_fun_qq)
        except tk.TclError:
            self._fun_qq_job = None

    def _refresh_fun_trust(self) -> None:
        inner = getattr(self, "_trust_inner", None)
        if inner is None:
            return
        try:
            from . import qq_trust

            agent = getattr(self.app, "qq_agent", None)
            store = getattr(agent, "trust", None) if agent is not None else None
            rows = (store or qq_trust.TrustStore()).summary()[:30]
        except Exception:
            rows = []
        for child in list(inner.winfo_children()):
            child.destroy()
        if not rows:
            tk.Label(inner, text="还没有人跟它聊过。", bg="#FFFFFF", fg=light.MUTED,
                     anchor="w", font=("Microsoft YaHei UI", 10)).pack(fill="x", pady=6)
            return
        for row in rows:
            self._trust_row(inner, row)

    def _trust_row(self, parent: tk.Widget, row: dict[str, Any]) -> None:
        """一行可点开的人：点开看完整摘要和它记着的事。"""
        blocked = bool(row.get("blocked"))
        card = tk.Frame(parent, bg="#FBFDFE", cursor="hand2",
                        highlightthickness=1, highlightbackground="#E2EEF3")
        card.pack(fill="x", pady=2)
        head = tk.Frame(card, bg="#FBFDFE")
        head.pack(fill="x", padx=10, pady=(6, 0))
        mark = "⛔ " if blocked else ""
        tk.Label(head, text=f"{mark}{row['uid']}", bg="#FBFDFE", fg=light.TEXT,
                 anchor="w", font=("Microsoft YaHei UI", 11, "bold")).pack(side="left")
        tk.Label(head, text=f"{row['score']:.0f} · {row['tier']}", bg="#FBFDFE",
                 fg="#C0504D" if blocked else light.AQUA,
                 font=("Microsoft YaHei UI", 10, "bold")).pack(side="right")
        brief = str(row.get("digest") or "").strip()
        if brief:
            preview = brief if len(brief) <= 34 else brief[:34] + "…"
        elif row.get("notes"):
            preview = f"记着 {row['notes']} 件事，点开看"
        else:
            preview = "还没整理过，点开看"
        tk.Label(card, text=f"「{preview}」", bg="#FBFDFE", fg=light.MUTED, anchor="w",
                 justify="left", wraplength=340,
                 font=("Microsoft YaHei UI", 10)).pack(fill="x", padx=10, pady=(0, 6))
        for widget in (card, head, *card.winfo_children(), *head.winfo_children()):
            widget.bind("<Button-1>", lambda _e, uid=row["uid"]: self._open_trust_detail(uid))

    def _astrbot_base(self) -> str:
        return str(self.app.cfg.get("astrbot_url") or "http://127.0.0.1:6185").rstrip("/")

    def _open_astrbot(self) -> None:
        """快速跳转：AstrBot 面板。"""
        webbrowser.open(self._astrbot_base())

    def _open_companion(self) -> None:
        """快速跳转：陪伴小屋（插件页）。"""
        from urllib.parse import quote

        webbrowser.open(
            f"{self._astrbot_base()}/#/plugin-page/astrbot_plugin_private_companion/"
            + quote("陪伴小屋")
        )

    def _start_astrbot(self) -> None:
        ok, message = self.app.astrbot_start()
        try:
            from tkinter import messagebox

            messagebox.showinfo("AstrBot", message)
        except Exception:
            pass
        self._refresh_fun_qq_once()

    def _refresh_fun_qq_once(self) -> None:
        self._refresh_fun_qq()

    def _toggle_fun_qq(self) -> None:
        if getattr(self.app, "qq_backend", lambda: "astrbot")() == "astrbot":
            self._start_astrbot()
            return
        enabled = bool(self.app.cfg.get("qq_enabled"))
        status = self.app.qq_status()
        if enabled and not status.get("connected"):
            # 已经"上线"但 NapCat 没在跑：这一下当成"把 NapCat 拉起来"，
            # 而不是把 QQ 关掉（启动时不再自动弹黑框，所以这里要留个入口）。
            self.app.qq_ensure_napcat()
            self.app.qq_notice = "正在拉起 NapCat（会开一个黑框），起来后自动连上"
            self._clear_page()
            self._build_fun_switch()
            self._build_fun_qq()
            return
        self.app.cfg.set("qq_enabled", not enabled)
        try:
            if not enabled:
                # 从"关"切到"开"：要用了才去拉起 NapCat。
                self.app.qq_ensure_napcat()
            self.app.qq_apply()
        except Exception:
            pass
        self._clear_page()
        self._build_fun_switch()
        self._build_fun_qq()

    def _open_fun_contacts(self) -> None:
        from .qq_ui import QQContactsDialog

        self._fun_contacts = QQContactsDialog(self.app)

    def _open_fun_trust(self) -> None:
        from .qq_ui import QQTrustDialog

        self._fun_trust_dialog = QQTrustDialog(self.app)

    def _open_fun_settings(self) -> None:
        self.app.open_settings_center()
        center = getattr(self.app, "_settings_center", None)
        if center is not None:
            try:
                center.show("fun")
            except Exception:
                pass

    def _refresh_fun(self) -> None:
        # 报告有变化就重载卡片（回到娱乐页、或轮询被打断时也能跟上）
        try:
            mtime = self._fun_runner.report_mtime()
            if mtime and mtime != getattr(self, "_fun_report_mtime", 0.0):
                self._fun_report_mtime = mtime
                self._load_fun_report()
        except Exception:
            pass
        self._ensure_fun_poll()

        try:
            status = self.app.bili_status()
        except Exception:
            status = {}
        balance = status.get("balance")
        self.canvas.itemconfigure(
            self._fun_balance_id,
            text=(
                f"余额 ¥{balance:.4f} · 娱乐余额 ¥{status.get('entertainment_balance', 0):.2f}"
                if isinstance(balance, (int, float))
                else f"余额 — · 娱乐余额 ¥{status.get('entertainment_balance', 0):.2f}"
            ),
        )
        videos = int(status.get("videos") or 0)
        raw_limit = status.get("manual_limit")
        limit = int(raw_limit) if raw_limit is not None else 10
        auto_videos = int(status.get("auto_videos") or 0)
        auto_limit = int(status.get("auto_limit") or 5)
        manual_text = f"手动视频 {videos} 条" if limit <= 0 else f"手动视频 {videos}/{limit}"
        self.canvas.itemconfigure(
            self._fun_spend_id,
            text=(
                f"娱乐消耗 ¥{float(status.get('today_spent') or 0):.2f} · "
                f"{manual_text} · 自动 {auto_videos}/{auto_limit}"
            ),
        )
        running = bool(self._fun_run_state.get("started")) and not self._fun_run_state.get("marked")
        notice = time.time() < getattr(self, "_fun_notice_until", 0.0)
        if not running and not notice:
            self.canvas.itemconfigure(
                self._fun_status_id,
                text=status.get("reason") or "可运行",
                fill=light.CORAL if not status.get("allowed", False) else light.MUTED,
            )
        # 跑的时候这行归实时进度用，别被状态刷新覆盖掉。
        if not running and not notice:
            hint = "只读 · 不发评论 / 弹幕 / 私信"
            try:
                qq = self.app.qq_status()
            except Exception:
                qq = {}
            if qq.get("running"):
                if qq.get("connected"):
                    hint += f" · QQ 已连接 {qq.get('self_id') or ''}".rstrip()
                else:
                    hint += " · QQ 等 NapCat 连接"
            try:
                self.canvas.itemconfigure(self._fun_hint_id, text=hint)
            except tk.TclError:
                pass

    @staticmethod
    def _on_fun_wheel(canvas: tk.Canvas, event: tk.Event) -> str:
        delta = int(getattr(event, "delta", 0) or 0)
        steps = -1 if delta > 0 else 1 if delta < 0 else 0
        if steps:
            canvas.yview_scroll(steps, "units")
        return "break"

    def _bind_fun_wheel(self, widget: tk.Widget, canvas: tk.Canvas) -> None:
        """Make the wheel work over labels/frames too, not just the scrollbar."""
        try:
            widget.bind("<MouseWheel>", lambda e: self._on_fun_wheel(canvas, e))
        except Exception:
            pass
        for child in widget.winfo_children():
            self._bind_fun_wheel(child, canvas)

    def _build_fun_cards(self) -> None:
        host = tk.Frame(
            self.canvas, bg="#FFFFFF", highlightthickness=1,
            highlightbackground=light.BORDER, highlightcolor=light.AQUA,
        )
        self.canvas.create_window(IX0, 338, window=host, anchor="nw", width=IX1 - IX0, height=344, tags=("page",))
        self._fun_cards_host = host
        self._fun_cards_canvas = tk.Canvas(host, bg="#FFFFFF", highlightthickness=0)
        # 不要可见滚动条：靠滚轮/触摸板翻，和详情页保持一致。
        self._fun_cards_canvas.pack(side="left", fill="both", expand=True)
        self._fun_cards_inner = tk.Frame(self._fun_cards_canvas, bg="#FFFFFF")
        self._fun_cards_window = self._fun_cards_canvas.create_window(
            (0, 0), window=self._fun_cards_inner, anchor="nw"
        )
        self._fun_cards_inner.bind(
            "<Configure>",
            lambda _e: self._fun_cards_scrolled(),
        )
        self._fun_cards_canvas.bind(
            "<Configure>",
            lambda e: self._fun_cards_canvas.itemconfigure(self._fun_cards_window, width=e.width),
        )
        self._bind_fun_wheel(self._fun_cards_host, self._fun_cards_canvas)
        self._fun_scroll_hint = tk.StringVar(value="")
        tk.Label(
            host, textvariable=self._fun_scroll_hint, bg="#FFFFFF", fg=light.FAINT,
            font=("Microsoft YaHei UI", 9),
        ).place(relx=0.99, rely=0.99, anchor="se")

    def _fun_cards_scrolled(self) -> None:
        try:
            self._fun_cards_canvas.configure(scrollregion=self._fun_cards_canvas.bbox("all"))
        except tk.TclError:
            return
        # 内容超出时给一行很淡的提示，代替滚动条。
        try:
            self._fun_scroll_hint.set("滚轮可翻 ↓" if self._fun_cards_overflows() else "")
        except Exception:
            pass

    def _fun_cards_overflows(self) -> bool:
        try:
            bbox = self._fun_cards_canvas.bbox("all")
            return bool(bbox) and bbox[3] > self._fun_cards_canvas.winfo_height()
        except tk.TclError:
            return False

    def _build_fun_detail(self) -> None:
        detail = tk.Frame(self.canvas, bg="#FFFFFF", highlightthickness=1,
                          highlightbackground=light.BORDER, highlightcolor=light.AQUA)
        self._fun_detail = detail
        self._fun_detail_item = self.canvas.create_window(
            IX0, 338, window=detail, anchor="nw", width=IX1 - IX0, height=360,
            tags=("page",), state="hidden",
        )
        top = tk.Frame(detail, bg="#FFFFFF")
        top.pack(fill="x", padx=10, pady=(8, 4))
        tk.Button(
            top, text="← 返回", relief="flat", bd=0, bg="#FFFFFF", fg=light.AQUA,
            activebackground="#FFFFFF", font=("Microsoft YaHei UI", 12),
            command=self._hide_fun_detail,
        ).pack(side="left")
        self._detail_link_btn = tk.Button(
            top, text="打开视频 ↗", relief="flat", bd=0, bg="#FFFFFF", fg=light.AQUA,
            activebackground="#FFFFFF", font=("Microsoft YaHei UI", 11),
            command=self._open_detail_link,
        )
        self._detail_link_btn.pack(side="right")
        self._detail_tier = tk.Label(top, text="", bg="#FFFFFF", fg=light.CORAL,
                                     font=("Microsoft YaHei UI", 11))
        self._detail_tier.pack(side="right", padx=8)

        # 封面
        self._detail_cover = tk.Label(detail, text="封面", bg="#EEF5F7", fg=light.MUTED,
                                      font=("Microsoft YaHei UI", 11))
        self._detail_cover.pack(fill="x", padx=10)

        # 正文用只读 Text：天然可滚、可选中，长段落不会被裁掉。不显示滚动条，靠滚轮。
        stage = tk.Frame(detail, bg="#FFFFFF")
        stage.pack(fill="both", expand=True, padx=(10, 10), pady=(4, 6))
        self._detail_text = tk.Text(
            stage, wrap="word", relief="flat", bd=0, bg="#FFFFFF", fg=light.TEXT,
            font=("Microsoft YaHei UI", 12), padx=6, pady=4,
            spacing1=2, spacing3=8, insertwidth=0, cursor="arrow",
            highlightthickness=0,
        )
        self._detail_text.pack(side="left", fill="both", expand=True)
        self._detail_text.tag_configure("h1", font=("Microsoft YaHei UI", 15, "bold"),
                                        foreground=light.TEXT, spacing3=6)
        self._detail_text.tag_configure("meta", font=("Microsoft YaHei UI", 10),
                                        foreground=light.MUTED, spacing3=4)
        self._detail_text.tag_configure("label", font=("Microsoft YaHei UI", 10, "bold"),
                                        foreground=light.MUTED, spacing1=8, spacing3=2)
        self._detail_text.tag_configure("body", font=("Microsoft YaHei UI", 12),
                                        foreground=light.TEXT, lmargin1=2, lmargin2=2)
        self._detail_text.tag_configure("quote", font=("Microsoft YaHei UI", 12),
                                        foreground=light.TEXT_SOFT, lmargin1=10, lmargin2=10,
                                        spacing3=8)
        self._detail_text.configure(state="disabled")
        self._detail_canvas = self._detail_text   # 兼容旧引用
        for widget in (detail, stage, self._detail_text):
            widget.bind("<MouseWheel>", self._detail_wheel)
        self._detail_entry: dict[str, Any] = {}

    def _detail_wheel(self, event: tk.Event) -> str:
        try:
            self._detail_text.yview_scroll(int(-event.delta / 120), "units")
        except tk.TclError:
            pass
        return "break"

    def _hide_fun_detail(self) -> None:
        self.canvas.itemconfigure(self._fun_detail_item, state="hidden")

    def _open_detail_link(self) -> None:
        link = str(self._detail_entry.get("link") or "")
        if link:
            webbrowser.open(link)

    def _show_fun_detail(self, entry: dict[str, Any]) -> None:
        self._detail_entry = entry
        self._detail_tier.configure(text=str(entry.get("tier") or ""))
        box = self._detail_text
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.insert("end", str(entry.get("title") or entry.get("bvid") or "") + "\n", "h1")
        meta = []
        if entry.get("up"):
            meta.append(f"UP：{entry['up']}")
        if entry.get("play"):
            meta.append(f"播放 {entry['play']}")
        if entry.get("date"):
            meta.append(str(entry["date"]))
        if meta:
            box.insert("end", " · ".join(meta) + "\n", "meta")
        points = [str(item).strip() for item in (entry.get("points") or []) if str(item).strip()]
        box.insert("end", "内容概要\n", "label")
        box.insert("end", str(entry.get("why") or "（这条没有留下概要）") + "\n", "quote")
        if points:
            for item in points[:3]:
                box.insert("end", "· " + item + "\n", "body")
        thought = _video_thought(str(entry.get("bvid") or ""))
        box.insert("end", "看后感想\n", "label")
        box.insert("end", str(thought or "（它还没看完，等会儿再刷新）") + "\n", "body")
        if entry.get("link"):
            box.insert("end", f"\n{entry['link']}\n", "meta")
        box.configure(state="disabled")
        box.yview_moveto(0.0)
        self.canvas.itemconfigure(self._fun_detail_item, state="normal")
        self.canvas.tag_raise(self._fun_detail_item)
        self._load_cover(str(entry.get("bvid") or ""), self._detail_cover, (400, 104))

    def _apply_cover(self, bvid: str, label: tk.Label, size: tuple[int, int], path: Path) -> None:
        key = f"{bvid}:{size[0]}"
        try:
            image = Image.open(path).convert("RGB")
            image.thumbnail(size, Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(image)
            label.configure(image=photo, text="")
            label.image = photo
            self._fun_card_photos[key] = photo
        except Exception:
            pass

    def _load_cover(self, bvid: str, label: tk.Label, size: tuple[int, int]) -> None:
        if not bvid:
            return
        key = f"{bvid}:{size[0]}"
        cached_photo = self._fun_card_photos.get(key)
        if cached_photo is not None:
            label.configure(image=cached_photo, text="")
            label.image = cached_photo
            return
        cached_path = bili_report.cover_path(bvid)
        if cached_path.is_file() and cached_path.stat().st_size > 500:
            self._apply_cover(bvid, label, size, cached_path)
            return
        label.configure(text="加载中…")
        label.image = None

        def work() -> None:
            path = None
            for attempt in range(3):     # 网络抖一下就重试，别让卡片一直空着
                path = bili_report.fetch_cover(bvid)
                if path:
                    break
                time.sleep(0.6 * (attempt + 1))
            if not path:
                def give_up() -> None:
                    try:
                        if self.win.winfo_exists() and label.winfo_exists():
                            label.configure(text="无封面")
                    except Exception:
                        pass

                try:
                    self.win.after(0, give_up)
                except Exception:
                    pass
                return
            try:
                image = Image.open(path).convert("RGB")
                image.thumbnail(size, Image.Resampling.LANCZOS)
            except Exception:
                return

            def apply() -> None:
                try:
                    if not self.win.winfo_exists() or not label.winfo_exists():
                        return
                    # Tk images must be created on the UI thread.
                    photo = ImageTk.PhotoImage(image)
                    self._fun_card_photos[key] = photo
                    label.configure(image=photo, text="")
                    label.image = photo
                except Exception:
                    pass

            try:
                self.win.after(0, apply)
            except Exception:
                pass

        threading.Thread(target=work, daemon=True, name=f"cover-{bvid}").start()

    def _render_fun_cards(self, entries: list[dict[str, Any]]) -> None:
        inner = self._fun_cards_inner
        for child in inner.winfo_children():
            child.destroy()
        if not entries:
            tk.Label(
                inner, text="今天还没有刷B站报告。\n点上方「刷一轮」开始。",
                bg="#FFFFFF", fg=light.MUTED, font=("Microsoft YaHei UI", 11),
                justify="left", pady=30,
            ).pack(anchor="w", padx=16)
            return
        cols = 2
        for index, entry in enumerate(entries):
            card = tk.Frame(inner, bg="#FFFFFF", highlightthickness=1,
                            highlightbackground=light.BORDER, cursor="hand2",
                            width=198, height=198)
            card.grid(row=index // cols, column=index % cols, padx=4, pady=4, sticky="nsew")
            card.grid_propagate(False)
            # 封面区固定 186×103：图没到之前也占好位置，卡片不会忽高忽低。
            cover_box = tk.Frame(card, bg="#EEF5F7", width=186, height=103, cursor="hand2")
            cover_box.pack(fill="x")
            cover_box.pack_propagate(False)
            cover = tk.Label(cover_box, text="封面", bg="#EEF5F7", fg=light.MUTED,
                             font=("Microsoft YaHei UI", 9), cursor="hand2")
            cover.pack(fill="both", expand=True)
            title = tk.Label(
                card, text=str(entry.get("title") or "")[:54], bg="#FFFFFF", fg=light.TEXT,
                anchor="w", justify="left", wraplength=184, font=("Microsoft YaHei UI", 10),
                cursor="hand2",
            )
            title.pack(fill="x", padx=6, pady=(4, 0))
            tier = str(entry.get("tier") or "")
            meta = tk.Label(
                card, text=f"{date.today().isoformat()} · {tier or '已记录'}",
                bg="#FFFFFF", fg=light.CORAL if "值得" in tier else light.MUTED,
                anchor="w", font=("Microsoft YaHei UI", 9), cursor="hand2",
            )
            meta.pack(fill="x", padx=6, pady=(2, 6))
            for widget in (card, cover_box, cover, title, meta):
                widget.bind("<Button-1>", lambda _e, item=entry: self._show_fun_detail(item))
            self._bind_fun_wheel(card, self._fun_cards_canvas)
            self._load_cover(str(entry.get("bvid") or ""), cover, (186, 103))

    def _load_fun_report(self) -> None:
        try:
            self._fun_report_mtime = self._fun_runner.report_mtime()
        except Exception:
            pass
        text = self._fun_runner.read_report()
        self._fun_report_text = text
        entries = list(reversed(bili_report.parse(text)))
        self._render_fun_cards(entries)
        # The report is append-only; newest items are rendered first.
        self.win.after(80, lambda: self._fun_cards_canvas.yview_moveto(0.0))

    def _open_fun_video(self) -> None:
        self._show_fun_video()

    def _open_fun_settings(self) -> None:
        self.app.open_settings_center()

    def _show_fun_bili(self) -> None:
        self._clear_page()
        self.page = "fun"
        self._fun_mode = "bili"
        self._build_fun_bili()

    def show_fun_video(self) -> None:
        if self.page != "fun":
            self.switch_page("fun", animate=False)
        self._show_fun_video()

    def _show_fun_video(self) -> None:
        self._clear_page()
        self.page = "fun"
        self._fun_mode = "video"
        self._build_fun_video()

    def _build_fun_video(self) -> None:
        X0, X1 = 28, 472
        self._card(X0, 136, X1, 286)
        self._text(44, 162, "看视频", self.f_h2, light.TEXT, anchor="w")
        self._fun_video_status = self._text(
            122, 162, "支持 B站 / YouTube / 本地视频", self.f_tiny, light.FAINT, anchor="w"
        )
        profile_key = video_profiles.normalize(str(self.app.cfg.get("video_profile") or "standard"))
        profile_var = tk.StringVar(value=str(video_profiles.get(profile_key)["label"]))
        profile_box = tk.Menubutton(
            self.canvas, text=f"{profile_var.get()} ▾", anchor="w", relief="flat",
            bg="#FFFFFF", fg=light.TEXT, activebackground=light.AQUA_PALE,
            activeforeground=light.AQUA_DEEP, font=("Microsoft YaHei UI", 10),
            padx=10, pady=4, highlightthickness=1, highlightbackground=light.BORDER,
        )
        profile_menu = tk.Menu(
            profile_box, tearoff=0, bg="#FFFFFF", fg=light.TEXT,
            activebackground=light.AQUA_PALE, activeforeground=light.AQUA_DEEP,
            font=("Microsoft YaHei UI", 10),
        )

        def choose_profile(label: str) -> None:
            profile_var.set(label)
            profile_box.configure(text=f"{label} ▾")
            self.app.cfg.set("video_profile", video_profiles.key_for_label(label))

        for _label in video_profiles.labels():
            profile_menu.add_command(label=_label, command=lambda value=_label: choose_profile(value))
        profile_box.configure(menu=profile_menu)
        self.canvas.create_window(IX1 - 112, 150, window=profile_box, anchor="nw", width=112, height=28, tags=("page",))
        url_var = tk.StringVar()
        entry = tk.Entry(
            self.canvas, textvariable=url_var, relief="flat", bd=0,
            bg="#FFFFFF", fg=light.TEXT, font=("Microsoft YaHei UI", 11),
            highlightthickness=1, highlightbackground=light.BORDER,
            highlightcolor=light.AQUA, insertbackground=light.AQUA_DEEP,
        )
        placeholder = "粘贴 B站 / YouTube 链接，或输入本地视频路径"
        entry.insert(0, placeholder)
        entry.configure(fg=light.TEXT_SOFT)

        def focus_in(_event) -> None:
            if entry.get() == placeholder:
                entry.delete(0, "end")
                entry.configure(fg=light.TEXT)

        def focus_out(_event) -> None:
            if not entry.get().strip():
                entry.insert(0, placeholder)
                entry.configure(fg=light.TEXT_SOFT)

        entry.bind("<FocusIn>", focus_in)
        entry.bind("<FocusOut>", focus_out)
        self.canvas.create_window(IX0, 184, window=entry, anchor="nw", width=IX1 - IX0, height=28, tags=("page",))
        self._button_large(BTN_L[0], 242, BTN_L[1], 276, "返回刷B站", self._show_fun_bili, "fun_back")
        self._button_large(BTN_R[0], 242, BTN_R[1], 276, "生成分镜", lambda: generate(), "fun_gen", primary=True)

        image_label = tk.Label(
            self.canvas, bg="#FFFFFF", text="尚未生成", fg=light.MUTED,
            highlightthickness=1, highlightbackground=light.BORDER,
            cursor="hand2",
        )
        image_item = self.canvas.create_window(
            IX0, 300, window=image_label, anchor="nw", width=200, height=280, tags=("page",)
        )
        body = tk.Text(
            self.canvas, width=30, height=18, wrap="word", relief="flat",
            bg="#FFFFFF", fg=light.TEXT, padx=8, pady=8,
            font=("Microsoft YaHei UI", 11), highlightthickness=1,
            highlightbackground=light.BORDER, highlightcolor=light.AQUA,
        )
        body_item = self.canvas.create_window(
            IX0 + 208, 300, window=body, anchor="nw", width=IX1 - IX0 - 208, height=280, tags=("page",)
        )
        self._fun_video_photo = None
        self._fun_video_original = None
        self._fun_video_expanded = False

        def render_image() -> None:
            if self._fun_video_original is None:
                return
            expanded = bool(self._fun_video_expanded)
            if expanded:
                self.canvas.itemconfigure(body_item, state="hidden")
                self.canvas.itemconfigure(image_item, width=430, height=540)
                self.canvas.coords(image_item, 28, 136)
                self.canvas.tag_raise(image_item)
                image_label.lift()
                size = (420, 530)
            else:
                self.canvas.itemconfigure(body_item, state="normal")
                self.canvas.itemconfigure(image_item, width=210, height=280)
                self.canvas.coords(image_item, 28, 300)
                size = (205, 275)
            image = self._fun_video_original.copy()
            image.thumbnail(size, Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(image, master=self.canvas)
            self._fun_video_photo = photo
            image_label.configure(image=photo, text="")
            self.canvas.itemconfigure(
                self._fun_video_status,
                text="点击分镜图放大 · 再点一次返回" if expanded else "点击分镜图可放大",
                fill=light.MUTED,
            )

        def toggle_image(_event=None) -> None:
            if self._fun_video_original is None:
                return
            self._fun_video_expanded = not self._fun_video_expanded
            render_image()

        image_label.bind("<Button-1>", toggle_image)

        def load(out: Path) -> None:
            text = ""
            evidence = out.with_suffix(".evidence.json")
            if evidence.exists():
                from .video_ui import format_evidence
                text = format_evidence(evidence)
            body.delete("1.0", "end")
            body.insert("end", text or "分镜已生成。")
            try:
                self._fun_video_original = Image.open(out).convert("RGB")
                self._fun_video_expanded = False
                render_image()
            except Exception:
                image_label.configure(text="分镜图加载失败")

        def generate() -> None:
            from .video_ui import _check_input, _run_storyboard

            raw = entry.get().strip()
            if raw == placeholder or not raw:
                self.canvas.itemconfigure(
                    self._fun_video_status, text="请先粘贴视频链接", fill=light.CORAL
                )
                return
            try:
                source = _check_input(raw)
            except ValueError as exc:
                self.canvas.itemconfigure(self._fun_video_status, text=str(exc), fill=light.CORAL)
                return
            profile = video_profiles.key_for_label(profile_var.get())
            self.app.cfg.set("video_profile", profile)
            key = hashlib.sha1(f"{source}|{profile}".encode("utf-8")).hexdigest()[:16]
            out = cache_paths.video_dir() / f"{key}.png"
            out.parent.mkdir(parents=True, exist_ok=True)
            if out.exists():
                load(out)
                return
            self.canvas.itemconfigure(self._fun_video_status, text="正在下载/扫描，请稍候…", fill=light.MUTED)
            self.app.begin_video_work("video", "正在生成分镜，先看几格关键画面。")

            def work() -> None:
                try:
                    _run_storyboard(source, out, profile)
                    self.win.after(0, lambda: load(out))
                except Exception as exc:
                    self.win.after(0, lambda: self.canvas.itemconfigure(
                        self._fun_video_status, text=f"生成失败：{exc}", fill=light.CORAL
                    ))
                finally:
                    self.win.after(0, self.app.end_video_work)

            threading.Thread(target=work, daemon=True, name="pet-fun-storyboard").start()

    def _start_fun_run(self) -> None:
        from tkinter import messagebox
        if time.time() - getattr(self, "_fun_click_at", 0.0) < 3.0:
            self.canvas.itemconfigure(
                self._fun_status_id, text="按钮冷却中，请等 3 秒再点", fill=light.CORAL
            )
            return
        status = self.app.bili_status()
        if not status.get("allowed"):
            messagebox.showwarning("刷B站", str(status.get("reason") or "当前不可运行"), parent=self.win)
            return
        busy = self._fun_runner.running()
        if busy:
            minutes = max(1, int(float(busy.get("age") or 0) / 60))
            self._fun_notice(f"已经有一轮在跑了（{minutes} 分钟前开始），等它结束再点", light.GOLD)
            self.canvas.itemconfigure(self._fun_status_id, text="正在刷，稍等", fill=light.GOLD)
            return
        if not messagebox.askyesno(
            "刷B站",
            "运行一轮只读刷B站？\n不会评论、发弹幕、发私信或自动关注。",
            parent=self.win,
        ):
            return
        self._fun_click_at = time.time()
        runner = self._fun_runner
        guard = self._fun_guard
        runner.clear_result()
        # 拿「提交前报告里已有的一批 BV」当基线：完成后只看增量，
        # 否则同一天的第二轮会把上一轮的条目当成"本轮新增"。
        self._fun_run_state = {
            "started": time.time(), "accepted": False, "marked": False, "phase": "queued",
            "baseline": list(runner.report_bvs()),
            "saw_running": False,
            "report_mtime": runner.report_mtime(),
            "last_change": time.time(),
        }
        current = guard.settings
        self.app.begin_video_work("bili", "正在刷B站：先看画面，再读字幕和简介。")
        try:
            runner.request_run({
                "keywords": current.get("keywords") or [],
                "excludeWords": current.get("exclude_words") or [],
                "perDay": int(current.get("auto_daily_video_limit") or 5),
                "manualMax": int(current.get("manual_per_run_limit") or 3),
                "manualCooldownMin": int(current.get("manual_cooldown_minutes", 0)),
                "peakValley": bool(current.get("auto_enabled")),
                "noon": bool(current.get("auto_noon", True)),
                "night": bool(current.get("auto_night", True)),
                "searchPages": 2,
                "fetchPerRound": 5,
                "reportLevel": "full",
            })
        except Exception as exc:   # noqa: BLE001
            log.warning("刷B站提交失败：%s", exc)
            self._fun_run_state = {"started": 0.0, "accepted": False, "marked": False}
            self._fun_bar(False)
            self.app.end_video_work()
            self._fun_notice(f"提交失败：{exc}", light.CORAL, seconds=20)
            self.canvas.itemconfigure(
                self._fun_status_id, text="这一轮没提交成功", fill=light.CORAL
            )
            return
        self.canvas.itemconfigure(self._fun_status_id, text="已提交，等待插件接单…", fill=light.GOLD)
        self._fun_bar(True)
        self.win.after(2000, self._poll_fun_result)

    def _poll_fun_result(self) -> None:
        if self.page != "fun":
            self._fun_bar(False)
            return
        result = self._fun_runner.result()
        if not result:
            if time.time() - float(self._fun_run_state.get("started") or time.time()) > 180:
                self._fun_bar(False)
                self.app.end_video_work()
                self._fun_live("插件一直没接单：检查 DSH 里的 bili 插件是否在运行，或看 duty.log", light.CORAL)
                return
            self.win.after(2000, self._poll_fun_result)
            return
        inner = result.get("result") or {}
        if not result.get("ok") or inner.get("started") is False:
            self.app.end_video_work()
            self._fun_bar(False)
            self.canvas.itemconfigure(
                self._fun_status_id,
                text=f"未启动：{result.get('error') or inner.get('error') or '插件拒绝运行'}",
                fill=light.CORAL,
            )
            self._fun_live("插件拒绝运行，看看 duty.log 里的原因", light.CORAL)
            return
        if not self._fun_run_state.get("accepted"):
            self._fun_guard.mark_started()
            self.app.bili_guard = BiliGuard()
            self.app.begin_bili_spend()
            self._fun_run_state["accepted"] = True
            self._fun_run_state["phase"] = "running"
        self.canvas.itemconfigure(self._fun_status_id, text="插件已接单，正在刷…", fill=light.AQUA)
        self.win.after(3000, self._poll_fun_report)

    def _ensure_fun_poll(self) -> None:
        """正在跑一轮、又在娱乐页，就保证轮询链是活的（切页回来能接上）。"""
        state = getattr(self, "_fun_run_state", {}) or {}
        if self.page != "fun" or state.get("marked"):
            return
        if not state.get("started"):
            return
        if time.time() - getattr(self, "_fun_poll_at", 0.0) < 2.5:
            return
        self._fun_poll_at = time.time()
        self.win.after(3000, self._poll_fun_report)

    def _poll_fun_report(self) -> None:
        self._fun_poll_at = time.time()

        if self.page != "fun":
            # 人离开这个页了：别丢状态，回到娱乐页时由 _refresh_fun 接着刷新。
            self._fun_bar(True)
            return
        runner = self._fun_runner
        bvs = runner.report_bvs()
        baseline = set(self._fun_run_state.get("baseline") or [])
        new = [bv for bv in bvs if bv not in baseline]
        running = runner.running()
        if running:
            self._fun_run_state["saw_running"] = True
        # 报告一变就刷卡片：不用等整轮结束，边刷边能看到。
        mtime = runner.report_mtime()
        if mtime and mtime != self._fun_run_state.get("report_mtime"):
            self._fun_run_state["report_mtime"] = mtime
            self._fun_run_state["last_change"] = time.time()
            self._load_fun_report()
        started = float(self._fun_run_state.get("started") or time.time())
        elapsed = time.time() - started
        # 收尾判定，三条按优先级：
        #   ① duty.log 里出现了本轮之后的「刷B站结束」——最权威，几秒内就能收；
        #   ② 见过它跑起来、现在锁没了 —— 锁会留到 90 秒后才过期，只能兜底；
        #   ③ 报告已经 30 秒没动 —— 防止插件异常退出时永远转圈。
        finished_at = runner.finished_at()
        if finished_at and finished_at >= started - 60:
            self._fun_run_state["saw_running"] = True
            finished = True
        else:
            seen_running = bool(self._fun_run_state.get("saw_running"))
            finished = seen_running and running is None and elapsed > 5
        last_change = float(self._fun_run_state.get("last_change") or started)
        if time.time() - last_change > 30 and elapsed > 15:
            finished = True
        timed_out = elapsed > 20 * 60
        if (finished or timed_out) and not self._fun_run_state.get("marked"):
            self._fun_run_state["marked"] = True
            if new:
                self._fun_guard.mark_result(len(new), new)
            self.app.bili_guard = BiliGuard()
            self.app.finish_bili_spend()
            summary = (
                f"刷完了：本轮新增 {len(new)} 条，正在整理卡片。"
                if new
                else "刷完了：这一轮没挑到新的（报告已更新）"
            )
            self.app.set_video_activity(summary)
            self.win.after(6000, self.app.end_video_work)
            self._load_fun_report()
            self._fun_bar(False)
            self.canvas.itemconfigure(
                self._fun_status_id,
                text=(f"完成：本轮新增 {len(new)} 条" if new else "完成：本轮没挑到新的"),
                fill=light.MINT if new else light.GOLD,
            )
            self._fun_live(
                f"完成 · 今日报告共 {len(bvs)} 条 · {'卡片已更新' if new else '报告已更新'}",
                light.MINT if new else light.GOLD,
            )
            self._refresh_fun()
            return
        if self._fun_run_state.get("marked"):
            return
        self.canvas.itemconfigure(
            self._fun_status_id,
            text=f"正在刷…（今日报告已 {len(bvs)} 条，新增 {len(new)}）",
            fill=light.AQUA,
        )
        self.win.after(3000, self._poll_fun_report)

    def _build_chat(self) -> None:
        self._card(X0, 136, X1, 182)
        self._ids["chat_mood"] = self._text(
            44, 167, f"{self.app.pet_name} · 发呆中", self.f_h2, light.TEXT, anchor="sw"
        )
        self._ids["chat_metrics"] = self._text(
            456, 167, "", self.f_small, light.FAINT, anchor="se"
        )
        clear_text = self.canvas.create_text(
            456, 148, text="清空", fill=light.FAINT, font=self.f_small,
            anchor="ne", tags=("page", "chat_clear"),
        )
        self.canvas.tag_bind("chat_clear", "<Button-1>", lambda e: self._clear_chat())
        self.canvas.tag_bind(
            "chat_clear", "<Enter>",
            lambda e: self.canvas.itemconfigure(clear_text, fill=light.CORAL))
        self.canvas.tag_bind(
            "chat_clear", "<Leave>",
            lambda e: self.canvas.itemconfigure(clear_text, fill=light.FAINT))

        self._chat_canvas = tk.Canvas(
            self._main_canvas,
            width=484,
            height=398,
            bg="#F6FCFE",
            highlightthickness=0,
            bd=0,
        )
        self._chat_canvas.configure(scrollregion=(0, 0, 484, 1), yscrollincrement=22)
        self._chat_canvas.bind("<MouseWheel>", self._chat_wheel)
        self._main_canvas.create_window(
            8, 190, window=self._chat_canvas, anchor="nw", width=484, height=398,
            tags=("page", "chat_view"),
        )
        self._chat_follow = True

        # 输入
        round_rect(
            self.canvas, X0, 598, X1, 650, 18,
            fill="#FFFFFF", outline=light.BORDER_STRONG, width=1, tags=("page",),
        )
        self.input_entry = tk.Entry(
            self.canvas, bg="#FFFFFF", fg=light.TEXT,
            insertbackground=light.AQUA_DEEP, relief="flat", bd=0,
            highlightthickness=0, font=light.ui(11),
        )
        self.input_entry.bind("<Return>", lambda e: self._send())
        self.input_entry.bind("<Escape>", lambda e: self.hide())
        self.input_entry.bind("<FocusIn>", self._clear_placeholder)
        self.input_entry.bind("<FocusOut>", self._restore_placeholder)
        self._widgets.append(self.input_entry)
        self.canvas.create_window(
            44, 606, window=self.input_entry, anchor="nw", width=332, height=36,
            tags=("page",),
        )
        self._ids["send_bg"] = round_rect(
            self.canvas, 388, 604, 448, 644, 14,
            fill=light.AQUA, outline=light.AQUA, width=1,
            tags=("page", "send_button"),
        )
        self._ids["send_text"] = self.canvas.create_text(
            418, 624, text="发送", fill=light.WHITE, font=self.f_button,
            tags=("page", "send_button"),
        )
        self.canvas.tag_bind("send_button", "<Button-1>", lambda e: self._send())
        self._fit_cursor("send_button")
        self._set_placeholder()

        quick = (
            ("陪我聊聊", "陪我聊两句吧"),
            ("今天吃啥", "今天吃什么好？给我一个简单的生活建议"),
            ("讲个笑话", "讲一个很短、不冷的笑话"),
            ("放松一下", "推荐一个一分钟就能做的放松小练习"),
        )
        for i, (label, prompt) in enumerate(quick):
            x1 = 28 + i * 112
            tag = f"quick_{i}"
            shape = round_rect(
                self.canvas, x1, 660, x1 + 102, 688, 12,
                fill="#FFFFFF", outline=light.BORDER, width=1, tags=("page", tag),
            )
            text = self.canvas.create_text(
                x1 + 51, 674, text=label, fill=light.MUTED, font=self.f_small,
                tags=("page", tag),
            )
            self.canvas.tag_bind(tag, "<Button-1>", lambda e, p=prompt: self._quick(p))
            self.canvas.tag_bind(
                tag, "<Enter>",
                lambda e, s=shape, t=text: (
                    self.canvas.itemconfigure(s, fill=light.AQUA_PALE, outline=light.AQUA),
                    self.canvas.itemconfigure(t, fill=light.AQUA_DEEP),
                    self.canvas.configure(cursor="hand2"),
                ),
            )
            self.canvas.tag_bind(
                tag, "<Leave>",
                lambda e, s=shape, t=text: (
                    self.canvas.itemconfigure(s, fill="#FFFFFF", outline=light.BORDER),
                    self.canvas.itemconfigure(t, fill=light.MUTED),
                    self.canvas.configure(cursor=""),
                ),
            )
        self._update_chat()

    def _chat_messages(self) -> list[tuple[str, str, bool, bool]]:
        app = self.app
        out: list[tuple[str, str, bool, bool]] = []
        for item in app.history[-12:]:
            role = str(item.get("role") or "")
            text = str(item.get("content") or "").strip()
            if role in ("user", "assistant") and text:
                out.append((role, text, False, False))
        if app.busy or app.error_text:
            prompt = str(getattr(app, "last_prompt", "") or "").strip()
            if prompt and not (out and out[-1][0] == "user" and out[-1][1] == prompt):
                out.append(("user", prompt, False, False))
            answer = str(getattr(app, "output", "") or "").strip()
            if answer:
                out.append(("assistant", answer, bool(app.busy), False))
            elif app.busy:
                out.append(("assistant", "正在想…", True, False))
            if app.error_text:
                out.append(("assistant", str(app.error_text), False, True))
        if not out:
            out.append(("assistant", "我在这儿。今天想聊点什么？", False, False))
        return out

    def _chat_wheel(self, event: tk.Event) -> str:
        if self._chat_canvas is None:
            return "break"
        step = -1 if event.delta > 0 else 1
        self._chat_canvas.yview_scroll(step, "units")
        self._clamp_scroll(self._chat_canvas)
        try:
            _first, last = self._chat_canvas.yview()
            self._chat_follow = last >= 0.999
        except tk.TclError:
            pass
        return "break"

    def _clear_chat(self) -> None:
        from tkinter import messagebox

        if not messagebox.askyesno(
            "清空对话",
            "确定清空「对话」页的聊天记录吗？\n（只清这里，不动 QQ 那边的记忆）",
            parent=self.win,
        ):
            return
        try:
            self.app.clear_chat_history()
        except Exception:
            pass
        self._chat_follow = True
        self._draw_chat_messages()

    def _draw_chat_messages(self) -> None:
        if self._chat_canvas is None:
            return
        canvas = self._chat_canvas
        canvas.delete("msg")
        messages = self._chat_messages()
        y = 16
        max_w = 330
        for role, text, streaming, is_error in messages:
            text = re.sub(r"[ \t]+\n", "\n", text.replace("\r", ""))
            text = re.sub(r"\n{2,}", "\n", text).strip()
            body = text + ("  ▍" if streaming and text and not text.endswith("…") else "")
            lines = wrap_pixels(body, self.f_body2, max_w - 30, max_lines=999)
            if not lines:
                lines = [""]
            text_w = max(self.f_body2.measure(line) for line in lines)
            bubble_w = min(max_w, max(120, text_w + 28))
            line_h = int(self.f_body2.metrics("linespace"))
            bubble_h = 24 + len(lines) * line_h
            if role == "user":
                x = 464 - bubble_w
                y1 = y
                self._chat_bubble(
                    x, y1, x + bubble_w, y1 + bubble_h,
                    light.AQUA, light.AQUA, lines, light.WHITE, canvas,
                )
                y = y1 + bubble_h + 14
            else:
                canvas.create_text(
                    20, y, text=self.app.pet_name, fill=light.TEXT_SOFT,
                    font=self.f_h2, anchor="nw", tags=("msg",),
                )
                y1 = y + 21
                fill = light.CORAL_PALE if is_error else "#FFFFFF"
                outline = "#F0C9C1" if is_error else light.BORDER
                self._chat_bubble(
                    x=20, y1=y1, x2=20 + bubble_w, y2=y1 + bubble_h,
                    fill=fill, outline=outline, lines=lines,
                    fg=light.CORAL if is_error else light.TEXT, canvas=canvas,
                )
                y = y1 + bubble_h + 16
        content_h = max(400, y + 10)
        canvas.configure(scrollregion=(0, 0, 484, content_h))
        if self._chat_follow:
            canvas.yview_moveto(1)
        else:
            self._clamp_scroll(canvas)

    def _chat_bubble(self, x, y1, x2, y2, fill, outline, lines, fg, canvas) -> None:
        round_rect(
            canvas, x, y1, x2, y2, 16,
            fill=fill, outline=outline, width=1, tags=("msg",),
        )
        canvas.create_text(
            x + 14, y1 + 12, text="\n".join(lines),
            fill=fg, font=self.f_body2, anchor="nw",
            tags=("msg",),
        )

    def _update_chat(self) -> None:
        if self.page != "chat" or not self._ids:
            return
        app = self.app
        s = app.session
        self._refresh_placeholder_text()
        has_data = bool(s.input_tokens or s.output_tokens or s.requests)
        if app.error_text:
            mood = "卡住了"
            color = light.CORAL
        elif app.busy and app.output.strip():
            mood = "正在说"
            color = light.AQUA_DEEP
        elif app.busy:
            mood = "正在想"
            color = light.AQUA_DEEP
        elif has_data:
            mood = "刚说完"
            color = light.TEXT
        else:
            mood = "发呆中"
            color = light.MUTED
        self._set("chat_mood", f"{app.pet_name} · {mood}", color)
        if has_data or app.busy:
            total = s.input_tokens + s.output_tokens
            speed = s.speed if s.speed else 0
            limit = int(app.cfg.get("context_limit") or 128000)
            pct_raw = (s.last_prompt_tokens / max(1, limit)) * 100
            pct = "<1" if 0 < pct_raw < 1 else str(min(100, round(pct_raw)))
            parts = [
                f"本轮 {format_tokens(total) or '0'} tok",
                f"语速 {format_speed(speed) if speed else '—'} tok/s",
                f"记忆 {pct}%",
            ]
            metrics = " · ".join(parts)
        else:
            metrics = ""
        self._set("chat_metrics", metrics)
        self._draw_chat_messages()
        if not app.busy:
            self.canvas.itemconfigure(self._ids["send_bg"], fill=light.AQUA, outline=light.AQUA)
            self.canvas.itemconfigure(self._ids["send_text"], text="发送", fill=light.WHITE)
        else:
            self.canvas.itemconfigure(self._ids["send_bg"], fill=light.CORAL, outline=light.CORAL)
            self.canvas.itemconfigure(self._ids["send_text"], text="停止", fill=light.WHITE)

    def _build_chat_legacy(self) -> None:
        # 会话条：三个明确指标 + 单独标注的上下文窗口
        self._card(X0, 136, X1, 242)
        self._text(44, 146, "本次会话", self.f_small, light.MUTED)
        metrics = (
            ("tokens", "tokens", 44, "0", light.FAINT),
            ("speed", "速度 tok/s", 176, "—", light.FAINT),
            ("cache", "缓存命中", 308, "—", light.FAINT),
        )
        for key, label, x, value, color in metrics:
            self._text(x, 158, label, self.f_small, light.FAINT)
            self._ids[f"chat_{key}"] = self._text(
                x, 168, value, self.f_value, color
            )
        self._text(44, 210, "上下文窗口", self.f_small, light.MUTED)
        self._ids["chat_context_detail"] = self._text(
            456, 210, "0 / 128k · 0%", self.f_small, light.FAINT, anchor="e"
        )
        self.canvas.create_line(
            44, 228, 456, 228, fill="#E4F1F5", width=6,
            capstyle="round", tags=("page",),
        )
        self._ids["chat_ctx_bar"] = self.canvas.create_line(
            44, 228, 44, 228, fill=light.AQUA, width=6,
            capstyle="round", tags=("page",),
        )

        # 思考
        self._card(X0, 248, X1, 334, fill=light.CARD_CREAM, outline="#F0E2C8")
        self._text(44, 262, "思考过程", self.f_small, light.GOLD)
        self._ids["chat_state"] = self._text(456, 262, "待机", self.f_tiny, light.FAINT, anchor="e")
        self._ids["chat_thought"] = self._text(
            44, 278, "等你问点什么…", self.f_body, light.TEXT_SOFT
        )

        # 回答
        self._card(X0, 344, X1, 590)
        self._text(44, 358, "回答", self.f_small, light.AQUA_DEEP)
        self._ids["chat_question"] = self._text(
            456, 358, "", self.f_tiny, light.FAINT, anchor="e"
        )
        self._ids["chat_output"] = self._text(
            44,
            378,
            "从右下角的小蓝鱼出发，问一个问题。\n回答会在这里实时展开。",
            self.f_body2,
            light.TEXT,
        )

        # 输入
        round_rect(
            self.canvas,
            X0,
            600,
            X1,
            664,
            18,
            fill="#FFFFFF",
            outline=light.BORDER_STRONG,
            width=1,
            tags=("page",),
        )
        self.input_entry = tk.Entry(
            self.canvas,
            bg="#FFFFFF",
            fg=light.TEXT,
            insertbackground=light.AQUA_DEEP,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=light.ui(11),
        )
        self.input_entry.bind("<Return>", lambda e: self._send())
        self.input_entry.bind("<Escape>", lambda e: self.hide())
        self.input_entry.bind("<FocusIn>", self._clear_placeholder)
        self.input_entry.bind("<FocusOut>", self._restore_placeholder)
        self._widgets.append(self.input_entry)
        self.canvas.create_window(
            44, 609, window=self.input_entry, anchor="nw", width=332, height=42, tags=("page",)
        )
        self._ids["send_bg"] = round_rect(
            self.canvas,
            388, 608, 448, 656, 14,
            fill=light.AQUA, outline=light.AQUA, width=1,
            tags=("page", "send_button"),
        )
        self._ids["send_text"] = self.canvas.create_text(
            418, 632, text="发送", fill=light.WHITE, font=self.f_button,
            tags=("page", "send_button"),
        )
        self.canvas.tag_bind("send_button", "<Button-1>", lambda e: self._send())
        self._fit_cursor("send_button")
        self._set_placeholder()

        quick = (
            ("陪我聊聊", "陪我聊两句吧"),
            ("今天吃啥", "今天吃什么好？给我一个简单的生活建议"),
            ("讲个笑话", "讲一个很短、不冷的笑话"),
            ("放松一下", "推荐一个一分钟就能做的放松小练习"),
        )
        for i, (label, prompt) in enumerate(quick):
            x1 = 28 + i * 112
            tag = f"quick_{i}"
            shape = round_rect(
                self.canvas, x1, 676, x1 + 102, 704, 12,
                fill="#FFFFFF", outline=light.BORDER, width=1, tags=("page", tag),
            )
            text = self.canvas.create_text(
                x1 + 51, 690, text=label, fill=light.MUTED, font=self.f_small,
                tags=("page", tag),
            )
            self.canvas.tag_bind(tag, "<Button-1>", lambda e, p=prompt: self._quick(p))
            self.canvas.tag_bind(
                tag, "<Enter>",
                lambda e, s=shape, t=text: (
                    self.canvas.itemconfigure(s, fill=light.AQUA_PALE, outline=light.AQUA),
                    self.canvas.itemconfigure(t, fill=light.AQUA_DEEP),
                    self.canvas.configure(cursor="hand2"),
                ),
            )
            self.canvas.tag_bind(
                tag, "<Leave>",
                lambda e, s=shape, t=text: (
                    self.canvas.itemconfigure(s, fill="#FFFFFF", outline=light.BORDER),
                    self.canvas.itemconfigure(t, fill=light.MUTED),
                    self.canvas.configure(cursor=""),
                ),
            )
        self._update_chat()

    def _input_focused(self) -> bool:
        try:
            return self.input_entry.focus_get() is self.input_entry
        except (AttributeError, tk.TclError):
            return False

    def _set_placeholder(self) -> None:
        if not hasattr(self, "input_entry"):
            return
        if self._input_focused():
            self._placeholder = False
            self.input_entry.delete(0, "end")
            self.input_entry.configure(fg=light.TEXT)
            return
        desired = "演示模式：问我任何问题…" if self.app.demo else "问问小蓝鱼…"
        self.input_entry.delete(0, "end")
        self.input_entry.insert(0, desired)
        self.input_entry.configure(fg=light.FAINT)
        self._placeholder = True

    def _refresh_placeholder_text(self) -> None:
        if not hasattr(self, "input_entry") or not getattr(self, "_placeholder", False):
            return
        if self._input_focused():
            self._placeholder = False
            self.input_entry.delete(0, "end")
            self.input_entry.configure(fg=light.TEXT)
            return
        desired = "演示模式：问我任何问题…" if self.app.demo else "问问小蓝鱼…"
        try:
            current = self.input_entry.get()
            if current != desired:
                self.input_entry.delete(0, "end")
                self.input_entry.insert(0, desired)
                self.input_entry.configure(fg=light.FAINT)
        except tk.TclError:
            pass

    def _clear_placeholder(self, _event=None) -> None:
        if getattr(self, "_placeholder", False):
            self._placeholder = False
            self.input_entry.delete(0, "end")
            self.input_entry.configure(fg=light.TEXT)

    def _restore_placeholder(self, _event=None) -> None:
        if not self._input_focused() and not self.input_entry.get().strip():
            self._set_placeholder()

    def _entry_value(self) -> str:
        if getattr(self, "_placeholder", False):
            return ""
        return self.input_entry.get().strip()

    def _reset_input_after_send(self) -> None:
        try:
            self._placeholder = False
            self.input_entry.delete(0, "end")
            self.input_entry.configure(fg=light.TEXT)
            if not self._input_focused():
                self._set_placeholder()
        except AttributeError:
            pass

    def _send(self) -> None:
        if self.app.busy:
            self.app.cancel_generation()
            return
        text = self._entry_value()
        if not text:
            if getattr(self.app, "error_text", "") and getattr(self.app, "last_prompt", ""):
                self.app.retry_last()
            return
        self._reset_input_after_send()
        self.app.submit_prompt(text)

    def _quick(self, prompt: str) -> None:
        if not self.app.busy:
            self._reset_input_after_send()
            self.app.submit_prompt(prompt)

    def _update_chat_legacy(self) -> None:
        if self.page != "chat" or not self._ids:
            return
        app = self.app
        s = app.session
        self._refresh_placeholder_text()
        self._set(
            "chat_tokens",
            format_tokens(s.input_tokens + s.output_tokens) or "0",
            light.TEXT if s.input_tokens or s.output_tokens else light.FAINT,
        )
        self._set(
            "chat_speed",
            format_speed(s.speed) if s.speed else "—",
            light.GOLD if s.speed else light.FAINT,
        )
        cache_text = (
            f"{s.cache_hit_tokens / s.input_tokens * 100:.0f}%" if s.input_tokens else "—"
        )
        self._set(
            "chat_cache",
            cache_text,
            light.AQUA_DEEP if s.cache_hit_tokens else light.FAINT,
        )
        limit = int(app.cfg.get("context_limit") or 128000)
        ctx = s.last_prompt_tokens
        pct = min(1.0, ctx / max(1, limit))
        self._set(
            "chat_context_detail",
            f"{format_tokens(ctx)} / {format_tokens(limit)} · {pct * 100:.0f}%",
            light.CORAL if pct > 0.85 else (light.AQUA_DEEP if pct > 0 else light.FAINT),
        )
        self.canvas.coords(
            self._ids["chat_ctx_bar"], 44, 228, max(44, 44 + 412 * pct), 228
        )
        self.canvas.itemconfigure(
            self._ids["chat_ctx_bar"], fill=light.CORAL if pct > 0.85 else light.AQUA
        )
        is_error = bool(app.error_text)
        if is_error:
            thought = "连接中断"
            out = app.error_text + "\n\n点右下角“发送”重试上一条问题。"
            color = light.CORAL
            state = "出错"
        else:
            thought_clean = clean_stream(app.thought)
            output_clean = clean_stream(app.output)
            if app.busy and not output_clean:
                thought = "正在连接 DeepSeek…"
            elif thought_clean:
                thought = "\n".join(
                    wrap_pixels(tail_text(thought_clean, 360), self.f_body, 412, max_lines=3, tail=True)
                )
            elif s.requests and not app.busy:
                thought = "当前模型没有返回思考内容。"
            else:
                thought = "等你问点什么…"
            if app.busy and not output_clean:
                out = "等待第一段回答…"
            elif output_clean:
                out = "\n".join(
                    wrap_pixels(tail_text(output_clean, 1200), self.f_body2, 412, max_lines=8, tail=True)
                )
            else:
                out = "从右下角的小蓝鱼出发，问一个问题。\n回答会在这里实时展开。"
            color = light.TEXT
            state = "思考中" if app.busy and not output_clean else ("输出中" if app.busy else "已完成" if s.requests else "待机")
        self._set("chat_thought", thought, light.CORAL if is_error else light.TEXT_SOFT)
        self._set("chat_output", out, color)
        self._set(
            "chat_state",
            state,
            light.CORAL if is_error else (light.AQUA_DEEP if app.busy else light.FAINT),
        )
        self._set("chat_question", f"你问：{theme.clip(app.last_prompt, 32)}" if app.last_prompt else "")
        if not app.busy:
            self.canvas.itemconfigure(self._ids["send_bg"], fill=light.AQUA, outline=light.AQUA)
            self.canvas.itemconfigure(self._ids["send_text"], text="发送", fill=light.WHITE)
        else:
            self.canvas.itemconfigure(self._ids["send_bg"], fill=light.CORAL, outline=light.CORAL)
            self.canvas.itemconfigure(self._ids["send_text"], text="停止", fill=light.WHITE)

    # ------------------------------------------------------------------
    # 设置
    # ------------------------------------------------------------------

    def _build_settings(self) -> None:
        self._draw_settings_header()
        self._ensure_settings_canvas()
        cfg = self.app.cfg
        self._settings_values = {
            "basin_line": float(cfg.get("basin_line") or 0.0),
            "bubble_status_seconds": float(cfg.get("bubble_status_seconds") or 5.0),
            "bubble_chat_seconds": float(cfg.get("bubble_chat_seconds") or 8.0),
            "bubble_event_interval": float(cfg.get("bubble_event_interval") or 90.0),
            "bubble_event_seconds": float(cfg.get("bubble_event_seconds") or 5.0),
        }
        self._settings_sliders = {}
        self._settings_size_items = {}
        self._active_slider: str | None = None
        if self.settings_canvas is not None:
            self.canvas = self.settings_canvas
        self._build_settings_content()
        self.canvas = self._main_canvas
        self._build_settings_footer()

    def _draw_settings_header(self) -> None:
        self.canvas.create_text(
            28, 86, text="←", fill=light.AQUA_DEEP, font=self.f_h2,
            anchor="nw", tags=("page", "back_settings"),
        )
        self._text(56, 84, "设置", self.f_h1, light.TEXT)
        self.canvas.tag_bind("back_settings", "<Button-1>", lambda e: self.switch_page("data"))
        self._fit_cursor("back_settings")

    def _ensure_settings_canvas(self) -> None:
        canvas = tk.Canvas(
            self._main_canvas,
            width=484,
            height=504,
            bg="#F6FCFE",
            highlightthickness=0,
            bd=0,
        )
        self.settings_canvas = canvas
        canvas.configure(scrollregion=(0, 0, 484, 1), yscrollincrement=22)
        canvas.yview_moveto(0)
        canvas.bind("<MouseWheel>", self._settings_wheel)
        self._main_canvas.create_window(
            8, 132, window=canvas, anchor="nw", width=484, height=504,
            tags=("page", "settings_view"),
        )

    def _settings_wheel(self, event: tk.Event) -> str:
        if self.settings_canvas is None:
            return "break"
        step = -1 if event.delta > 0 else 1
        self.settings_canvas.yview_scroll(step, "units")
        self._clamp_scroll(self.settings_canvas)
        return "break"

    @staticmethod
    def _clamp_scroll(canvas: tk.Canvas) -> None:
        try:
            first, last = canvas.yview()
        except tk.TclError:
            return
        if first <= 0:
            canvas.yview_moveto(0)
        elif last >= 1:
            canvas.yview_moveto(1)

    def _build_settings_content_legacy(self) -> None:
        # DSH 联动卡片
        self._card(28, 118, 472, 210, fill="#F4FBFD")
        self._text(44, 132, "DSH 联动", self.f_small, light.MUTED)
        connected = bool(getattr(self.app, "bridge_connected", False))
        name = "等待 DSH 桥接"
        sub = "安装桥接后，自动使用 DSH 登录的 DeepSeek 账号"
        color = light.CORAL if not connected else light.MINT
        if connected:
            acct = getattr(self.app, "bridge_account", None) or {}
            name = acct.get("name") or "DeepSeek 账号已连接"
            sub = "余额、对话和 DSH 用量将共用这个账号"
            color = light.MINT
        self._ids["settings_dsh_name"] = self._text(44, 152, name, self.f_h2, light.TEXT)
        self._ids["settings_dsh_sub"] = self._text(44, 176, sub, self.f_small, light.MUTED)
        self._ids["settings_status_pill"] = round_rect(
            self.canvas, 402, 128, 456, 146, 9,
            fill=light.CARD_MINT if connected else light.CORAL_PALE,
            outline="", tags=("page",),
        )
        self._ids["settings_dsh_dot"] = self.canvas.create_oval(
            408, 133, 418, 143, fill=color, outline="", tags=("page",)
        )
        self._ids["settings_dsh_status"] = self._text(
            452, 137, "在线" if connected else "未连接", self.f_small, color, anchor="e"
        )
        self._ids["settings_install"] = self._text(
            456, 158, "重新安装" if connected else "安装桥接",
            self.f_small, light.AQUA_DEEP, anchor="e",
        )
        self.canvas.addtag_withtag("install_bridge", self._ids["settings_install"])
        self.canvas.tag_bind("install_bridge", "<Button-1>", lambda e: self.app.show_bridge_help())
        self.canvas.tag_bind("install_bridge", "<Enter>", lambda e: self.canvas.configure(cursor="hand2"))
        self.canvas.tag_bind("install_bridge", "<Leave>", lambda e: self.canvas.configure(cursor=""))

        self._ids["pet_name_link"] = self._text(
            44, 190, f"称呼：{self.app.pet_name}  ›", self.f_body, light.AQUA_DEEP
        )
        self._ids["pet_scale_link"] = self._text(
            456, 190, f"大小：{self.app.pet.scale_label}  ›",
            self.f_body, light.AQUA_DEEP, anchor="e",
        )
        self.canvas.addtag_withtag("pet_name", self._ids["pet_name_link"])
        self.canvas.addtag_withtag("pet_scale", self._ids["pet_scale_link"])
        self.canvas.tag_bind("pet_name", "<Button-1>", lambda e: self.app.change_pet_name())
        self.canvas.tag_bind("pet_scale", "<Button-1>", lambda e: self.app.cycle_pet_scale())
        self._fit_cursor("pet_name")
        self._fit_cursor("pet_scale")

        # 数据源
        self._text(28, 226, "对话数据源", self.f_small, light.MUTED)
        self._draw_source_segments(242)

        # API Key / Base URL
        self._text(28, 294, "API KEY（仅 API Key 模式）", self.f_small, light.MUTED)
        round_rect(
            self.canvas, 28, 310, 446, 350, 12,
            fill="#FFFFFF", outline=light.BORDER, width=1, tags=("page",),
        )
        key = tk.Entry(
            self.canvas, bg="#FFFFFF", fg=light.TEXT, insertbackground=light.AQUA_DEEP,
            relief="flat", bd=0, highlightthickness=0, show="•", font=light.ui(11),
        )
        key.insert(0, self.app.cfg.api_key())
        self._widgets.append(key)
        self._settings_entries["key"] = key
        self.canvas.create_window(40, 318, window=key, anchor="nw", width=356, height=24, tags=("page",))
        self._text(456, 332, "显示", self.f_small, light.AQUA_DEEP, anchor="e")
        self.canvas.tag_bind("show_key", "<Button-1>", lambda e: self._toggle_key())
        self.canvas.tag_bind("show_key", "<Enter>", lambda e: self.canvas.configure(cursor="hand2"))
        self.canvas.tag_bind("show_key", "<Leave>", lambda e: self.canvas.configure(cursor=""))
        for item in self.canvas.find_withtag("page"):
            if self.canvas.type(item) == "text" and self.canvas.itemcget(item, "text") == "显示":
                self.canvas.addtag_withtag("show_key", item)

        self._text(28, 360, "BASE URL", self.f_small, light.MUTED)
        round_rect(
            self.canvas, 28, 376, 472, 412, 12,
            fill="#FFFFFF", outline=light.BORDER, width=1, tags=("page",),
        )
        url = tk.Entry(
            self.canvas, bg="#FFFFFF", fg=light.TEXT, insertbackground=light.AQUA_DEEP,
            relief="flat", bd=0, highlightthickness=0, font=light.ui(11),
        )
        url.insert(0, self.app.cfg.base_url())
        self._widgets.append(url)
        self._settings_entries["url"] = url
        self.canvas.create_window(40, 383, window=url, anchor="nw", width=420, height=22, tags=("page",))

        # 模型
        self._text(28, 424, "模型", self.f_small, light.MUTED)
        self._draw_model_segments(440)

        # 开关
        toggles = (
            ("always_on_top", "始终置顶", "关闭后允许被其他窗口盖住"),
            ("sound", "提醒音", "DSH 需要确认或讨论方案时响一声"),
            ("reduce_motion", "减少动画", "降低漂浮和互动频率，更省电"),
            ("auto_start", "开机自动启动", "登录 Windows 后自动叫醒小蓝鱼"),
        )
        for i, (key_name, label, sub) in enumerate(toggles):
            y = 484 + i * 34
            if i:
                self.canvas.create_line(28, y - 8, 472, y - 8, fill="#E7F2F5", width=1, tags=("page",))
            self._text(28, y, label, self.f_body, light.TEXT)
            self._text(28, y + 15, sub, self.f_small, light.FAINT)
            tag = f"toggle_{key_name}"
            light_switch = self._switch(444, y + 2, self._settings_toggles.get(key_name, False), tag)
            self.canvas.tag_bind(tag, "<Button-1>", lambda e, k=key_name: self._toggle(k))
            self._fit_cursor(tag)
        # 快捷操作（向下滚动可见）
        self._card(28, 646, 472, 716)
        self._text(44, 658, "快捷操作", self.f_small, light.TEXT_SOFT)
        actions = (
            ("快速隐藏", 44, 680, self.app.quick_hide_pet),
            ("回到默认位置", 168, 680, self.app.pet.reset_position),
            ("重置本次会话", 332, 680, self.app.reset_session),
            ("打开桥接安装说明", 44, 700, self.app.show_bridge_help),
        )
        for i, (label, x, y, command) in enumerate(actions):
            tag = f"quick_action_{i}"
            item = self._text(x, y, label, self.f_small, light.AQUA_DEEP)
            self.canvas.addtag_withtag(tag, item)
            self.canvas.tag_bind(tag, "<Button-1>", lambda e, c=command: c())
            self._fit_cursor(tag)
        for widget in self._widgets:
            widget.bind("<MouseWheel>", self._settings_wheel, add="+")

    def _build_settings_content(self) -> None:
        C0, C1 = 20, 464

        # DSH 联动
        self._card(C0, 0, C1, 78, fill="#F4FBFD")
        self._text(36, 14, "DSH 联动", self.f_small, light.MUTED)
        connected = bool(getattr(self.app, "bridge_connected", False))
        acct = getattr(self.app, "bridge_account", None) or {}
        name = acct.get("name") or ("DeepSeek 账号已连接" if connected else "等待 DSH 桥接")
        sub = (
            "余额、对话和 DSH 用量共用这个账号"
            if connected
            else "安装桥接后，自动使用 DSH 登录的 DeepSeek 账号"
        )
        color = light.MINT if connected else light.CORAL
        self._ids["settings_dsh_name"] = self._text(36, 30, name, self.f_h2, light.TEXT)
        self._ids["settings_dsh_sub"] = self._text(
            36, 54, sub, self.f_small, light.MUTED, width=330
        )
        self._ids["settings_status_pill"] = round_rect(
            self.canvas, 390, 10, 448, 28, 9,
            fill=light.CARD_MINT if connected else light.CORAL_PALE,
            outline="", tags=("page",),
        )
        self._ids["settings_dsh_dot"] = self.canvas.create_oval(
            396, 15, 406, 25, fill=color, outline="", tags=("page",)
        )
        self._ids["settings_dsh_status"] = self._text(
            444, 19, "在线" if connected else "未连接", self.f_small, color, anchor="e"
        )
        self._ids["settings_install"] = self._text(
            448, 44, "重新安装" if connected else "安装桥接",
            self.f_small, light.AQUA_DEEP, anchor="e",
        )
        self.canvas.addtag_withtag("install_bridge", self._ids["settings_install"])
        self.canvas.tag_bind("install_bridge", "<Button-1>", lambda e: self.app.show_bridge_help())
        self._fit_cursor("install_bridge")

        # 桌宠
        self._card(C0, 88, C1, 256)
        self._text(36, 102, "桌宠", self.f_h2, light.TEXT)
        self._text(36, 126, "称呼", self.f_row, light.MUTED)
        self._ids["settings_name_value"] = self._text(
            100, 126, self.app.pet_name, self.f_row, light.TEXT
        )
        name_link = self._text(448, 126, "修改 ›", self.f_small, light.AQUA_DEEP, anchor="e")
        self.canvas.addtag_withtag("pet_name", name_link)
        self.canvas.tag_bind("pet_name", "<Button-1>", lambda e: self._edit_pet_name())
        self._fit_cursor("pet_name")
        self._sep(36, 448, 148)
        self._text(36, 164, "体型", self.f_row, light.MUTED)
        self._draw_size_segments(250, 156, 448)
        self._sep(36, 448, 194)
        self._text(36, 208, "钢盆线", self.f_row, light.MUTED)
        self._ids["settings_basin_value"] = self._text(
            448, 208, self._basin_text(self._settings_values["basin_line"]),
            self.f_row, light.AQUA_DEEP, anchor="e",
        )
        self._draw_slider(
            "basin_line", 250, 448, 224, 0.0, 10.0, 0.5, "basin"
        )
        self._text(
            36, 236, "低于此余额时抱钢盆；设为 ¥0 可关闭", self.f_small, light.FAINT
        )

        # 提醒与行为
        self._card(C0, 266, C1, 450)
        self._text(36, 276, "提醒与行为", self.f_h2, light.TEXT)
        toggles = (
            ("always_on_top", "始终置顶", "关闭后允许被其他窗口盖住", 298),
            ("sound", "提醒音", "DSH 需要确认或讨论方案时响一声", 336),
            ("reduce_motion", "减少动画", "降低漂浮和互动频率，更省电", 374),
            ("auto_start", "开机自动启动", "登录 Windows 后自动叫醒小蓝鱼", 412),
        )
        for key_name, label, desc, y in toggles:
            self._text(36, y, label, self.f_body, light.TEXT)
            self._text(36, y + 16, desc, self.f_small, light.FAINT)
            tag = f"toggle_{key_name}"
            self._switch(410, y - 2, self._settings_toggles.get(key_name, False), tag)
            self.canvas.tag_bind(tag, "<Button-1>", lambda e, k=key_name: self._toggle(k))
            self._fit_cursor(tag)

        # 气泡
        self._card(C0, 460, C1, 638)
        self._text(36, 474, "气泡", self.f_h2, light.TEXT)
        bubble_rows = (
            ("bubble_status_seconds", "点击后停留", 498, 2.0, 12.0, 0.5),
            ("bubble_chat_seconds", "聊天内容回落", 532, 3.0, 30.0, 1.0),
            ("bubble_event_interval", "事件气泡间隔", 566, 30.0, 300.0, 10.0),
            ("bubble_event_seconds", "事件气泡停留", 600, 3.0, 10.0, 0.5),
        )
        for key_name, label, y, lo, hi, step in bubble_rows:
            self._text(36, y, label, self.f_body, light.MUTED)
            self._ids[f"settings_value_{key_name}"] = self._text(
                448, y, self._seconds_text(self._settings_values[key_name]),
                self.f_body, light.AQUA_DEEP, anchor="e",
            )
            self._draw_slider(key_name, 240, 448, y + 16, lo, hi, step, "seconds")

        # 对话与模型
        self._card(C0, 648, C1, 966)
        self._text(36, 666, "对话与模型", self.f_h2, light.TEXT)
        self._text(36, 692, "数据源", self.f_body, light.MUTED)
        self._draw_source_segments(710)

        self._text(36, 760, "API Key", self.f_body, light.MUTED)
        round_rect(
            self.canvas, 20, 778, 464, 818, 12,
            fill="#FFFFFF", outline=light.BORDER, width=1, tags=("page",),
        )
        key = tk.Entry(
            self.canvas, bg="#FFFFFF", fg=light.TEXT, insertbackground=light.AQUA_DEEP,
            relief="flat", bd=0, highlightthickness=0, show="•", font=light.ui(11),
        )
        key.insert(0, self.app.cfg.api_key())
        self._widgets.append(key)
        self._settings_entries["key"] = key
        self._api_key_window = self.canvas.create_window(
            32, 785, window=key, anchor="nw", width=350, height=24, tags=("page",)
        )
        self._ids["api_key_placeholder"] = self._text(
            36, 792, "DSH 模式无需填写 API Key", self.f_small, light.FAINT
        )
        self.canvas.itemconfigure(self._ids["api_key_placeholder"], state="hidden")
        key_btn = round_rect(
            self.canvas, 396, 782, 454, 812, 9,
            fill=light.AQUA_PALE, outline=light.BORDER, width=1,
            tags=("page", "show_key"),
        )
        self._ids["show_key_bg"] = key_btn
        self._ids["show_key_text"] = self.canvas.create_text(
            425, 797, text="显示", fill=light.AQUA_DEEP, font=self.f_small,
            tags=("page", "show_key"),
        )
        self.canvas.tag_bind("show_key", "<Button-1>", lambda e: self._toggle_key())
        self._fit_cursor("show_key")

        self._text(36, 832, "Base URL", self.f_body, light.MUTED)
        round_rect(
            self.canvas, 20, 850, 464, 890, 12,
            fill="#FFFFFF", outline=light.BORDER, width=1, tags=("page",),
        )
        url = tk.Entry(
            self.canvas, bg="#FFFFFF", fg=light.TEXT, insertbackground=light.AQUA_DEEP,
            relief="flat", bd=0, highlightthickness=0, font=light.ui(11),
        )
        url.insert(0, self.app.cfg.base_url())
        self._widgets.append(url)
        self._settings_entries["url"] = url
        self.canvas.create_window(32, 857, window=url, anchor="nw", width=420, height=24, tags=("page",))

        self._text(36, 900, "模型", self.f_body, light.MUTED)
        self._draw_model_segments(920)

        # 快捷操作
        self._card(C0, 976, C1, 1056)
        self._text(36, 988, "快捷操作", self.f_h2, light.TEXT)
        actions = (
            ("快速隐藏", 36, 1012, self.app.quick_hide_pet),
            ("回到默认位置", 150, 1012, self.app.pet.reset_position),
            ("重置本次会话", 292, 1012, self.app.reset_session),
            ("打开桥接安装说明", 36, 1034, self.app.show_bridge_help),
        )
        for i, (label, x, y, command) in enumerate(actions):
            tag = f"quick_action_{i}"
            item = self._text(x, y, label, self.f_small, light.AQUA_DEEP)
            self.canvas.addtag_withtag(tag, item)
            self.canvas.tag_bind(tag, "<Button-1>", lambda e, c=command: c())
            self._fit_cursor(tag)
        for widget in self._widgets:
            widget.bind("<MouseWheel>", self._settings_wheel, add="+")
        self.canvas.configure(scrollregion=(0, 0, 484, 1058))
        self.canvas.yview_moveto(0)
        self._apply_source_state()

    def _sep(self, x1: int, x2: int, y: int) -> None:
        self.canvas.create_line(x1, y, x2, y, fill="#E7F2F5", width=1, tags=("page",))

    @staticmethod
    def _seconds_text(value: float) -> str:
        if abs(value - round(value)) < 0.01:
            return f"{int(round(value))} 秒"
        return f"{value:g} 秒"

    @staticmethod
    def _basin_text(value: float) -> str:
        return "关闭" if value <= 0 else f"¥{value:.2f}"

    def _draw_size_segments(self, x1: int, y1: int, x2: int) -> None:
        options = ((0.8, "80%"), (1.0, "100%"), (1.25, "125%"))
        gap = 6
        w = (x2 - x1 - gap * 2) // 3
        for i, (value, label) in enumerate(options):
            x = x1 + i * (w + gap)
            selected = abs(self.app.pet.scale - value) < 0.01
            tag = f"size_{str(value).replace('.', '_')}"
            shape = round_rect(
                self.canvas, x, y1, x + w, y1 + 28, 10,
                fill=light.AQUA if selected else "#FFFFFF",
                outline=light.AQUA if selected else light.BORDER,
                width=1, tags=("page", tag),
            )
            text = self.canvas.create_text(
                x + w / 2, y1 + 14, text=label,
                fill=light.WHITE if selected else light.MUTED,
                font=self.f_body, tags=("page", tag),
            )
            self._settings_size_items[value] = (shape, text)
            self.canvas.tag_bind(tag, "<Button-1>", lambda e, v=value: self._set_pet_size(v))
            self.canvas.tag_bind(
                tag, "<Enter>",
                lambda e, v=value: self._paint_size_hover(v),
            )
            self.canvas.tag_bind(tag, "<Leave>", lambda e: self._update_size_segments())
            self._fit_cursor(tag)

    def _paint_size_hover(self, value: float) -> None:
        if abs(self.app.pet.scale - value) < 0.01:
            return
        item = self._settings_size_items.get(value)
        if item:
            canvas = self.settings_canvas or self.canvas
            shape, text = item
            canvas.itemconfigure(shape, fill=light.AQUA_PALE, outline=light.AQUA)
            canvas.itemconfigure(text, fill=light.AQUA_DEEP)

    def _update_size_segments(self, selected_value: float | None = None) -> None:
        selected_value = self.app.pet.scale if selected_value is None else selected_value
        canvas = self.settings_canvas or self.canvas
        for value, (shape, text) in self._settings_size_items.items():
            selected = abs(selected_value - value) < 0.01
            canvas.itemconfigure(
                shape, fill=light.AQUA if selected else "#FFFFFF",
                outline=light.AQUA if selected else light.BORDER,
            )
            canvas.itemconfigure(
                text, fill=light.WHITE if selected else light.MUTED
            )

    def _set_pet_size(self, value: float) -> None:
        self._update_size_segments(value)
        if self._size_job:
            try:
                self.win.after_cancel(self._size_job)
            except tk.TclError:
                pass
        self._size_job = self.win.after(
            35, lambda v=value: self._apply_pet_size(v)
        )

    def _apply_pet_size(self, value: float) -> None:
        self._size_job = None
        self.app.set_pet_scale(value)
        self._update_size_segments(value)

    def _edit_pet_name(self) -> None:
        self.app.change_pet_name()
        item = self._ids.get("settings_name_value")
        if item:
            try:
                canvas = self.settings_canvas or self.canvas
                canvas.itemconfigure(item, text=self.app.pet_name)
            except tk.TclError:
                pass

    def _draw_slider(
        self, key: str, x1: int, x2: int, y: int,
        lo: float, hi: float, step: float, kind: str,
    ) -> None:
        canvas = self.canvas
        value = float(self._settings_values[key])
        frac = (value - lo) / max(1e-6, hi - lo)
        frac = min(1.0, max(0.0, frac))
        knob_x = x1 + (x2 - x1) * frac
        tag = f"slider_{key}"
        track = round_rect(
            canvas, x1, y - 2, x2, y + 6, 4,
            fill="#E2F0F4", outline="", tags=("page", tag),
        )
        fill = canvas.create_line(
            x1, y + 2, max(x1 + 2, knob_x), y + 2,
            fill=light.AQUA, width=8, capstyle="round",
            tags=("page", tag),
        )
        knob = canvas.create_oval(
            knob_x - 8, y - 8, knob_x + 8, y + 8,
            fill="#FFFFFF", outline=light.AQUA, width=2,
            tags=("page", tag),
        )
        self._settings_sliders[key] = {
            "x1": x1, "x2": x2, "y": y, "lo": lo, "hi": hi, "step": step,
            "kind": kind, "track": track, "fill": fill, "knob": knob,
        }

        def set_from_event(event) -> None:
            self._active_slider = key
            x = int(canvas.canvasx(event.x))
            f = min(1.0, max(0.0, (x - x1) / max(1, x2 - x1)))
            raw = lo + f * (hi - lo)
            snapped = lo + round((raw - lo) / step) * step
            snapped = min(hi, max(lo, snapped))
            self._settings_values[key] = snapped
            self._redraw_slider(key)

        def release(_event) -> None:
            self._active_slider = None
            self._paint_slider_state(key)
            value = float(self._settings_values.get(key, 0.0))
            self.app.cfg.set(key, value, save=False)
            if key == "basin_line":
                self.app.compose_pet_message()

        canvas.tag_bind(tag, "<Button-1>", set_from_event)
        canvas.tag_bind(tag, "<B1-Motion>", set_from_event)
        canvas.tag_bind(tag, "<ButtonRelease-1>", release)
        self._fit_cursor(tag)

    def _redraw_slider(self, key: str) -> None:
        ctx = self._settings_sliders.get(key)
        if not ctx:
            return
        canvas = self.settings_canvas or self.canvas
        value = float(self._settings_values[key])
        frac = (value - ctx["lo"]) / max(1e-6, ctx["hi"] - ctx["lo"])
        frac = min(1.0, max(0.0, frac))
        knob_x = ctx["x1"] + (ctx["x2"] - ctx["x1"]) * frac
        canvas.coords(
            ctx["fill"], ctx["x1"], ctx["y"] + 2,
            max(ctx["x1"] + 2, knob_x), ctx["y"] + 2,
        )
        canvas.coords(
            ctx["knob"], knob_x - 8, ctx["y"] - 8, knob_x + 8, ctx["y"] + 8
        )
        if ctx["kind"] == "basin":
            item = self._ids.get("settings_basin_value")
            text = self._basin_text(value)
        else:
            item = self._ids.get(f"settings_value_{key}")
            text = self._seconds_text(value)
        if item:
            canvas.itemconfigure(
                item,
                text=text,
                fill=light.AQUA if self._active_slider == key else light.AQUA_DEEP,
            )
        self._paint_slider_state(key)

    def _paint_slider_state(self, key: str) -> None:
        ctx = self._settings_sliders.get(key)
        if not ctx:
            return
        active = self._active_slider == key
        canvas = self.settings_canvas or self.canvas
        canvas.itemconfigure(
            ctx["knob"],
            fill=light.AQUA if active else "#FFFFFF",
            outline=light.WHITE if active else light.AQUA,
            width=2,
        )
        canvas.itemconfigure(
            ctx["track"], fill="#D7EAF0" if active else "#E2F0F4"
        )

    def _apply_source_state(self) -> None:
        dsh = self._settings_source == "dsh"
        key_entry = self._settings_entries.get("key")
        if key_entry is not None:
            key_entry.configure(state="disabled" if dsh else "normal")
        try:
            canvas = self.settings_canvas or self.canvas
            canvas.itemconfigure(
                getattr(self, "_api_key_window", 0),
                state="hidden" if dsh else "normal",
            )
            canvas.itemconfigure(
                self._ids.get("api_key_placeholder"),
                state="normal" if dsh else "hidden",
            )
            canvas.itemconfigure(
                self._ids.get("show_key_bg"),
                fill=light.AQUA_PALE,
                state="hidden" if dsh else "normal",
            )
            canvas.itemconfigure(
                self._ids.get("show_key_text"),
                text="显示",
                fill=light.AQUA_DEEP,
                state="hidden" if dsh else "normal",
            )
        except tk.TclError:
            pass

    def _build_settings_footer(self) -> None:
        self._text(
            28, 640, "配置保存在本机 · API Key 使用 Windows DPAPI 加密",
            self.f_tiny, light.FAINT,
        )
        self._text(
            472, 640, "滚动查看 ⌄", self.f_tiny, light.AQUA_DEEP, anchor="e"
        )
        self._button_large(BTN_L[0], 654, BTN_L[1], 690, "保存设置", self._save_settings, "save_settings", primary=True)
        self._button_large(BTN_R[0], 654, BTN_R[1], 690, "退出桌宠", self.app.quit, "quit_settings", danger=True)
        self._settings_status = self._text(28, 698, "修改后点“保存设置”。", self.f_tiny, light.FAINT)
        self._draw_source_hint()

    def _draw_source_hint(self) -> None:
        pass

    def _switch(self, x, y, on, tag):
        canvas = self.settings_canvas or self.canvas
        track = round_rect(
            canvas, x, y, x + 38, y + 21, 10.5,
            fill=light.AQUA if on else "#D9E8ED", outline="", tags=("page", tag),
        )
        cx = x + 28 if on else x + 10
        canvas.create_oval(
            cx - 7, y + 3, cx + 7, y + 18, fill="#FFFFFF", outline="", tags=("page", tag)
        )
        return track

    def _toggle(self, key: str) -> None:
        self._settings_toggles[key] = not self._settings_toggles.get(key, False)
        tag = f"toggle_{key}"
        canvas = self.settings_canvas or self.canvas
        canvas.delete(tag)
        keys = ("always_on_top", "sound", "reduce_motion", "auto_start")
        y = 298 + keys.index(key) * 38
        self._switch(410, y - 2, self._settings_toggles[key], tag)
        canvas.tag_bind(tag, "<Button-1>", lambda e, k=key: self._toggle(k))
        self._fit_cursor(tag)

    def _draw_source_segments(self, y: int) -> None:
        options = (("dsh", "DSH 账号"), ("api", "API Key"))
        canvas = self.settings_canvas or self.canvas
        x = 20
        for key, label in options:
            selected = self._settings_source == key
            tag = f"src_{key}"
            shape = round_rect(
                canvas, x, y, x + 214, y + 36, 12,
                fill=light.AQUA if selected else "#FFFFFF",
                outline=light.AQUA if selected else light.BORDER, width=1,
                tags=("page", tag),
            )
            text = canvas.create_text(
                x + 107, y + 18, text=label,
                fill=light.WHITE if selected else light.MUTED,
                font=self.f_body, tags=("page", tag),
            )
            self._settings_source_items[key] = (shape, text)
            canvas.tag_bind(tag, "<Button-1>", lambda e, k=key: self._select_source(k))
            self._fit_cursor(tag)
            x += 226

    def _select_source(self, key: str) -> None:
        self._settings_source = key
        canvas = self.settings_canvas or self.canvas
        for k, (shape, text) in self._settings_source_items.items():
            sel = k == key
            canvas.itemconfigure(shape, fill=light.AQUA if sel else "#FFFFFF", outline=light.AQUA if sel else light.BORDER)
            canvas.itemconfigure(text, fill=light.WHITE if sel else light.MUTED)
        for item in canvas.find_withtag("model_section"):
            canvas.delete(item)
        self._settings_model_items.clear()
        self._draw_model_segments(920)
        self._apply_source_state()

    def _draw_model_segments(self, y: int) -> None:
        canvas = self.settings_canvas or self.canvas
        if self._settings_source == "dsh":
            round_rect(
                canvas, 20, y, 464, y + 34, 11,
                fill=light.AQUA_PALE, outline=light.AQUA, width=1,
                tags=("page", "model_section"),
            )
            canvas.create_text(
                36, y + 17, text="由 DSH 管理 · deepseek-flash",
                fill=light.AQUA_DEEP, font=self.f_body,
                anchor="w", tags=("page", "model_section"),
            )
            return
        options = (("deepseek-reasoner", "Reasoner · 深思考"), ("deepseek-chat", "Chat · 快回答"))
        x = 20
        for key, label in options:
            selected = self._settings_model == key
            tag = f"model_{key}"
            shape = round_rect(
                canvas, x, y, x + 214, y + 34, 11,
                fill=light.AQUA_PALE if selected else "#FFFFFF",
                outline=light.AQUA if selected else light.BORDER, width=1,
                tags=("page", tag, "model_section"),
            )
            text = canvas.create_text(
                x + 107, y + 17, text=label,
                fill=light.AQUA_DEEP if selected else light.MUTED,
                font=self.f_small, tags=("page", tag, "model_section"),
            )
            self._settings_model_items[key] = (shape, text)
            canvas.tag_bind(tag, "<Button-1>", lambda e, k=key: self._select_model(k))
            self._fit_cursor(tag)
            x += 226

    def _select_model(self, key: str) -> None:
        self._settings_model = key
        canvas = self.settings_canvas or self.canvas
        for k, (shape, text) in self._settings_model_items.items():
            sel = k == key
            canvas.itemconfigure(shape, fill=light.AQUA_PALE if sel else "#FFFFFF", outline=light.AQUA if sel else light.BORDER)
            canvas.itemconfigure(text, fill=light.AQUA_DEEP if sel else light.MUTED)

    def _toggle_key(self) -> None:
        key = self._settings_entries.get("key")
        if not key or self._settings_source == "dsh":
            return
        hidden = key.cget("show") != ""
        key.configure(show="" if hidden else "•")
        item = self._ids.get("show_key_text")
        if item:
            canvas = self.settings_canvas or self.canvas
            canvas.itemconfigure(item, text="隐藏" if hidden else "显示")

    def _button_large(self, x1, y1, x2, y2, text, command, tag, *, primary=False, danger=False):
        if danger:
            fill, outline, fg = light.CORAL_PALE, "#F0C9C1", light.CORAL
        elif primary:
            fill, outline, fg = light.AQUA, light.AQUA, light.WHITE
        else:
            fill, outline, fg = "#FFFFFF", light.BORDER, light.TEXT
        shape = round_rect(
            self.canvas, x1, y1, x2, y2, 14,
            fill=fill, outline=outline, width=1, tags=("page", tag),
        )
        label = self.canvas.create_text(
            (x1 + x2) / 2, (y1 + y2) / 2, text=text, fill=fg,
            font=self.f_button, tags=("page", tag),
        )
        self.canvas.tag_bind(tag, "<Button-1>", lambda e: command())
        self._fit_cursor(tag)
        return label

    def _collect_settings(self) -> dict[str, Any]:
        key = str(self._settings_entries["key"].get()).strip()
        url = str(self._settings_entries["url"].get()).strip()
        if not url.startswith(("http://", "https://")):
            raise ValueError("Base URL 需要以 http:// 或 https:// 开头")
        return {
            "api_key": key,
            "base_url": url.rstrip("/"),
            "model": self._settings_model,
            "data_source": self._settings_source,
            "always_on_top": bool(self._settings_toggles["always_on_top"]),
            "sound": bool(self._settings_toggles["sound"]),
            "reduce_motion": bool(self._settings_toggles["reduce_motion"]),
            "auto_start": bool(self._settings_toggles["auto_start"]),
            "basin_line": float(self._settings_values.get("basin_line", 1.0)),
            "bubble_status_seconds": float(self._settings_values.get("bubble_status_seconds", 5.0)),
            "bubble_chat_seconds": float(self._settings_values.get("bubble_chat_seconds", 8.0)),
            "bubble_event_interval": float(self._settings_values.get("bubble_event_interval", 90.0)),
            "bubble_event_seconds": float(self._settings_values.get("bubble_event_seconds", 5.0)),
        }

    def _save_settings(self) -> None:
        try:
            values = self._collect_settings()
        except ValueError as exc:
            self.set_settings_status(str(exc), error=True)
            return
        self.app.apply_settings(values)

    def set_settings_status(self, text: str, *, error: bool = False, color: str | None = None) -> None:
        item = getattr(self, "_settings_status", None)
        if not item:
            return
        try:
            self.canvas.itemconfigure(
                item, text=text,
                fill=light.CORAL if error else (color or light.MINT),
            )
        except tk.TclError:
            pass

    def _toggle_settings(self) -> None:
        self.app.open_settings_center()

    # ------------------------------------------------------------------
    # 状态
    # ------------------------------------------------------------------

    def _update_chrome(self) -> None:
        if not self._alive:
            return
        app = self.app
        bridge = bool(getattr(app, "bridge_connected", False))
        status = getattr(app, "dsh_state", "offline")
        try:
            self.canvas.itemconfigure(
                self._title_id, text=f"DeepSeek {app.pet_name}"
            )
        except tk.TclError:
            pass
        pending_approval = bool(getattr(app, "dsh_pending_approval", False))
        pending_plan = bool(getattr(app, "dsh_pending_plan", False))
        if pending_approval:
            label, color, fg = "等待确认", light.CORAL, light.WHITE
        elif pending_plan:
            label, color, fg = "方案讨论", light.PURPLE, light.WHITE
        elif status == "working":
            label, color, fg = "DSH 工作中", light.AQUA, light.WHITE
        elif app.busy:
            label, color, fg = "思考中", light.AQUA, light.WHITE
        elif bridge:
            label, color, fg = "DSH 已连接", light.AQUA_PALE, light.AQUA_DEEP
        elif app.demo:
            label, color, fg = "演示模式", light.CARD_CREAM, light.GOLD
        else:
            label, color, fg = "API 模式", light.AQUA_PALE, light.AQUA_DEEP
        try:
            self.canvas.itemconfigure(self._status_bg, fill=color, outline=color)
            self.canvas.itemconfigure(self._status_text, text=label, fill=fg)
            if pending_approval:
                sub = "DSH 需要你确认权限"
            elif pending_plan:
                sub = "有一个方案想和你讨论"
            elif app.busy:
                sub = "正在思考，稍等一下"
            elif bridge:
                acct = getattr(app, "bridge_account", None) or {}
                sub = (
                    f"DSH 账号 · {acct.get('name') or '已登录'}"
                    if acct
                    else "DSH 已连接 · 账号未登录"
                )
            elif app.demo:
                sub = "未连接 DSH · 当前为演示"
            else:
                sub = "API Key 模式"
            self.canvas.itemconfigure(self._subtitle_id, text=sub)
            if (
                self.page == "settings"
                and self.settings_canvas is not None
                and "settings_dsh_name" in self._ids
            ):
                sc = self.settings_canvas
                if bridge:
                    acct = getattr(app, "bridge_account", None) or {}
                    name = acct.get("name") or "DSH 已连接，账号未登录"
                    detail = (
                        "余额、对话和 DSH 用量共用这个账号"
                        if acct
                        else "请在 DSH 里完成 DeepSeek 账号登录"
                    )
                    dot = light.MINT if acct else light.GOLD
                    online = "在线" if acct else "未登录"
                    install = "重新安装"
                else:
                    name = "等待 DSH 桥接"
                    detail = "安装桥接后，自动使用 DSH 登录的 DeepSeek 账号"
                    dot = light.CORAL
                    online = "未连接"
                    install = "安装桥接"
                sc.itemconfigure(self._ids["settings_dsh_name"], text=name)
                sc.itemconfigure(self._ids["settings_dsh_sub"], text=detail)
                sc.itemconfigure(self._ids["settings_dsh_dot"], fill=dot)
                sc.itemconfigure(
                    self._ids["settings_dsh_status"], text=online, fill=dot
                )
                sc.itemconfigure(self._ids["settings_install"], text=install)
                pill_fill = (
                    light.CARD_MINT
                    if bridge and self.app.bridge_account
                    else light.CARD_CREAM
                    if bridge
                    else light.CORAL_PALE
                )
                sc.itemconfigure(
                    self._ids["settings_status_pill"], fill=pill_fill
                )
                if "settings_name_value" in self._ids:
                    sc.itemconfigure(
                        self._ids["settings_name_value"], text=app.pet_name
                    )
                if self._settings_size_items:
                    self._update_size_segments()
        except tk.TclError:
            pass

    def refresh_all(self) -> None:
        self._update_chrome()
        if self.page == "data":
            self._update_data()
        elif self.page == "chat":
            self._update_chat()

    def update_live(self) -> None:
        if self.page == "chat":
            self._update_chat()
        elif self.page == "data":
            pass

    def _set(self, key: str, text: str, color: str | None = None) -> None:
        item = self._ids.get(key)
        if not item:
            return
        try:
            self.canvas.itemconfigure(item, text=text)
            if color:
                self.canvas.itemconfigure(item, fill=color)
        except tk.TclError:
            pass

    def show(self, page: str | None = None, *, raise_window: bool = True) -> None:
        if page:
            self.switch_page(page)
        elif self.page == "settings":
            self.switch_page("settings")
        elif self.page == "data":
            self._update_data()
        elif self.page == "chat":
            self._update_chat()
        try:
            self.win.deiconify()
            if raise_window:
                self.win.lift()
            self.win.attributes("-topmost", bool(self.app.cfg.get("always_on_top")))
        except tk.TclError:
            pass
        try:
            self.win.focus_force()
        except tk.TclError:
            pass

    def hide(self) -> None:
        try:
            self.win.withdraw()
        except tk.TclError:
            pass
        self.app.on_dashboard_hidden()

    def is_visible(self) -> bool:
        try:
            return self.win.state() == "normal"
        except tk.TclError:
            return False

    def set_topmost(self, value: bool) -> None:
        try:
            self.win.attributes("-topmost", bool(value))
        except tk.TclError:
            pass

    def sync_topmost_setting(self, value: bool) -> None:
        self._settings_toggles["always_on_top"] = bool(value)
        if self.page != "settings":
            return
        tag = "toggle_always_on_top"
        try:
            canvas = self.settings_canvas or self.canvas
            canvas.delete(tag)
            self._switch(410, 296, bool(value), tag)
            canvas.tag_bind(
                tag, "<Button-1>", lambda e: self._toggle("always_on_top")
            )
            self._fit_cursor(tag)
        except tk.TclError:
            pass

    def apply_settings(self) -> None:
        self.set_topmost(bool(self.app.cfg.get("always_on_top")))
        self.switch_page(self.page)

    def destroy(self) -> None:
        self._alive = False
        if self._size_job:
            try:
                self.win.after_cancel(self._size_job)
            except tk.TclError:
                pass
            self._size_job = None
        for job in (self._tick_job, self._fade_job):
            if job:
                try:
                    self.win.after_cancel(job)
                except tk.TclError:
                    pass
        self._tick_job = None
        self._fade_job = None
        try:
            self.win.destroy()
        except tk.TclError:
            pass

    @staticmethod
    def _cache_pct(day: dict[str, Any]) -> str:
        prompt = int(day.get("prompt_tokens", 0))
        hit = int(day.get("cache_hit_tokens", 0))
        if not prompt:
            return "—"
        return f"{hit / prompt * 100:.0f}%"

def _video_thought(bvid: str) -> str:
    """读 AstrBot 写的看后感想（DSH_HOME/bili-duty/impressions.json）。"""
    if not bvid:
        return ""
    import json as _json
    import os as _os
    home = Path(_os.environ.get("DSH_HOME") or Path.home() / ".dsh")
    path = home / "bili-duty" / "impressions.json"
    try:
        data = _json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    item = data.get(bvid) if isinstance(data, dict) else None
    return str((item or {}).get("text") or "")
