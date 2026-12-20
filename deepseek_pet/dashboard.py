"""460×720 的实时仪表盘：余额、速度、思维链、统计与设置。"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from PIL import Image, ImageTk

from . import startup, theme
from .paths import asset_path
from .theme import (
    clean_stream,
    clip,
    format_cost,
    format_money,
    format_seconds,
    format_speed,
    format_tokens,
    round_rect,
    tail_text,
    time_ago,
    ui,
    wrap_pixels,
)

if TYPE_CHECKING:
    from .application import PetApp


W, H = 460, 720
PAD = 26
INNER_R = 434


class PlaceholderEntry(tk.Entry):
    def __init__(
        self,
        master,
        *,
        placeholder: str,
        textvariable: tk.StringVar | None = None,
        **kwargs,
    ) -> None:
        super().__init__(master, **kwargs)
        self.placeholder = placeholder
        self._showing_placeholder = False
        self.bind("<FocusIn>", self._focus_in, add="+")
        self.bind("<FocusOut>", self._focus_out, add="+")
        if not self.get():
            self._show_placeholder()

    def _show_placeholder(self) -> None:
        self._showing_placeholder = True
        self.configure(fg=theme.FAINT)
        self.insert(0, self.placeholder)

    def _focus_in(self, _event=None) -> None:
        if self._showing_placeholder:
            self._showing_placeholder = False
            self.delete(0, "end")
            self.configure(fg=theme.TEXT)

    def _focus_out(self, _event=None) -> None:
        if not self.get().strip():
            self.delete(0, "end")
            self._show_placeholder()

    def value(self) -> str:
        if self._showing_placeholder:
            return ""
        return self.get().strip()

    def set_value(self, value: str) -> None:
        self._showing_placeholder = False
        self.configure(fg=theme.TEXT)
        self.delete(0, "end")
        self.insert(0, value)


class Dashboard:
    def __init__(self, app: "PetApp", root: tk.Tk) -> None:
        self.app = app
        self.root = root
        self.page = "live"
        self._alive = True
        self._photos: dict[str, ImageTk.PhotoImage] = {}
        self._widgets: list[tk.Widget] = []
        self._ids: dict[str, int] = {}
        self._drag: tuple[int, int, int, int] | None = None
        self._dragged = False
        self._pulse = False
        self._settings_model = str(app.cfg.get("model"))
        self._settings_refresh = int(app.cfg.get("refresh_minutes") or 5)
        self._settings_toggles: dict[str, bool] = {}
        self._model_seg_items: dict[str, tuple[int, int]] = {}
        self._refresh_seg_items: dict[str, tuple[int, int]] = {}
        self._setting_entries: dict[str, tk.Widget] = {}
        self._tick_job: str | None = None
        self._fade_job: str | None = None

        self.win = tk.Toplevel(root)
        self.win.title("DeepSeek 小蓝鱼 · 实时面板")
        self.win.overrideredirect(True)
        self.win.configure(bg=theme.CHROMA)
        self.win.attributes("-transparentcolor", theme.CHROMA)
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
            bg=theme.CHROMA,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack(fill="both", expand=True)

        self._init_fonts()
        self._load_photos()
        self._draw_chrome()
        self._bind_window_events()
        self._settings_toggles = {
            "always_on_top": bool(app.cfg.get("always_on_top")),
            "sound": bool(app.cfg.get("sound")),
            "reduce_motion": bool(app.cfg.get("reduce_motion")),
            "auto_start": startup.is_enabled(),
        }
        self.switch_page("live", animate=False)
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

        self.f_title = f(15, "bold")
        self.f_sub = f(9)
        self.f_tab = f(9, "bold")
        self.f_label = f(8)
        self.f_small = f(8)
        self.f_body = f(9)
        self.f_body2 = f(10)
        self.f_value = f(19, "bold")
        self.f_amount = f(28, "bold")
        self.f_num = f(18, "bold", mono=True)
        self.f_num_small = f(9, "normal", mono=True)
        self.f_chart = f(7, "normal", mono=True)
        self.f_h2 = f(13, "bold")
        self.f_button = f(9, "bold")
        self.f_badge = f(7, "bold", mono=True)

    def _load_photos(self) -> None:
        def load(name: str) -> ImageTk.PhotoImage:
            image = Image.open(asset_path("ui", name)).convert("RGBA")
            photo = ImageTk.PhotoImage(image, master=self.win)
            self._photos[name] = photo
            return photo

        load("dashboard_bg.png")
        load("card_balance.png")
        load("card_metrics.png")
        load("card_stream.png")
        icon = Image.open(asset_path("app.png")).convert("RGBA").resize(
            (44, 44), Image.Resampling.LANCZOS
        )
        self._photos["avatar"] = ImageTk.PhotoImage(icon, master=self.win)
        # 预加载其他卡片，供 Canvas 直接引用
        for name in ("stat_small.png",):
            load(name)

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
        return max(16, self.win.winfo_screenheight() - H - 76)

    def _fade_in(self) -> None:
        try:
            self.win.attributes("-alpha", 0.0)
        except tk.TclError:
            return

        def step(alpha: float = 0.0) -> None:
            if not self._alive:
                return
            alpha = min(1.0, alpha + 0.18)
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
        self.canvas.create_image(
            0, 0, image=self._photos["dashboard_bg.png"], anchor="nw", tags=("bg",)
        )
        self.canvas.create_image(
            26, 22, image=self._photos["avatar"], anchor="nw", tags=("drag",)
        )
        self.canvas.create_text(
            78,
            25,
            text="DeepSeek 小蓝鱼",
            fill=theme.TEXT,
            font=self.f_title,
            anchor="nw",
            tags=("drag",),
        )
        self._subtitle_id = self.canvas.create_text(
            79,
            51,
            text="实时状态 · 演示模式",
            fill=theme.MUTED,
            font=self.f_sub,
            anchor="nw",
            tags=("drag",),
        )
        # 状态点
        self._title_dot = self.canvas.create_oval(
            66,
            33,
            74,
            41,
            fill=theme.CYAN,
            outline="",
            tags=("drag",),
        )

        self._window_button(
            384, 26, 24, "—", lambda: self.hide(), "min_button"
        )
        self._window_button(
            414, 26, 24, "×", lambda: self.hide(), "close_button", danger=True
        )

        # 标签页
        self._tab_ids: dict[str, tuple[int, int, int]] = {}
        tabs = (("live", "实时"), ("stats", "统计"), ("settings", "设置"))
        x = PAD
        for key, label in tabs:
            x1, x2 = x, x + 86
            bg = round_rect(
                self.canvas,
                x1,
                76,
                x2,
                106,
                12,
                fill="#0B1B2D",
                outline="#16334C",
                width=1,
                tags=(f"tab_{key}", "chrome"),
            )
            text = self.canvas.create_text(
                (x1 + x2) / 2,
                91,
                text=label,
                fill=theme.MUTED,
                font=self.f_tab,
                tags=(f"tab_{key}", "chrome"),
            )
            self._tab_ids[key] = (bg, text, 0)
            self.canvas.tag_bind(
                f"tab_{key}",
                "<Button-1>",
                lambda e, k=key: self.switch_page(k),
            )
            self.canvas.tag_bind(
                f"tab_{key}",
                "<Enter>",
                lambda e: self.canvas.configure(cursor="hand2"),
            )
            self.canvas.tag_bind(
                f"tab_{key}",
                "<Leave>",
                lambda e: self.canvas.configure(cursor=""),
            )
            x = x2 + 8

        # 模式徽标
        self._mode_bg = round_rect(
            self.canvas,
            342,
            80,
            434,
            102,
            11,
            fill="#102B3D",
            outline="#1C4A60",
            width=1,
            tags=("chrome",),
        )
        self._mode_text = self.canvas.create_text(
            388,
            91,
            text="DEMO",
            fill=theme.CYAN,
            font=self.f_badge,
            tags=("chrome",),
        )
        self.canvas.create_line(
            PAD, 117, INNER_R, 117, fill="#14324A", width=1, tags=("chrome",)
        )

        # 右下角品牌水印
        self.canvas.create_text(
            INNER_R,
            703,
            text="POWERED BY DEEPSEEK API",
            fill="#284B63",
            font=self.f_badge,
            anchor="e",
            tags=("chrome",),
        )

    def _window_button(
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
            8,
            fill="#0C1D30",
            outline="",
            tags=(tag, "chrome"),
        )
        text = self.canvas.create_text(
            x + size / 2,
            y + size / 2 - 1,
            text=glyph,
            fill=theme.MUTED,
            font=self.f_button,
            tags=(tag, "chrome"),
        )
        hover = "#3A1D29" if danger else "#143249"
        self.canvas.tag_bind(tag, "<Button-1>", lambda e: command())
        self.canvas.tag_bind(
            tag,
            "<Enter>",
            lambda e: (
                self.canvas.itemconfigure(shape, fill=hover),
                self.canvas.itemconfigure(
                    text, fill=theme.RED if danger else theme.CYAN
                ),
                self.canvas.configure(cursor="hand2"),
            ),
        )
        self.canvas.tag_bind(
            tag,
            "<Leave>",
            lambda e: (
                self.canvas.itemconfigure(shape, fill="#0C1D30"),
                self.canvas.itemconfigure(text, fill=theme.MUTED),
                self.canvas.configure(cursor=""),
            ),
        )

    def _bind_window_events(self) -> None:
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag_move)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.win.bind("<Escape>", lambda e: self.hide())

    def _press(self, event: tk.Event) -> None:
        # 顶部标题区域可拖动；标签页和按钮区域不触发。
        if event.y < 72 and not (event.x > 374 and event.y < 58):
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

    def _tick(self) -> None:
        if not self._alive:
            return
        self._pulse = not self._pulse
        if self.page == "live" and "stream_dot" in self._ids:
            color = theme.CYAN if self._pulse else theme.CYAN_DEEP
            if self.app.error_text:
                color = theme.RED
            elif not self.app.busy:
                color = theme.MINT if self._pulse else "#2A806C"
            try:
                self.canvas.itemconfigure(self._ids["stream_dot"], fill=color)
            except tk.TclError:
                pass
        self._update_chrome()
        if self.page == "live":
            self.update_live()
        self._tick_job = self.win.after(650, self._tick)

    # ------------------------------------------------------------------
    # 页面切换
    # ------------------------------------------------------------------

    def switch_page(self, page: str, *, animate: bool = True) -> None:
        if page not in ("live", "stats", "settings"):
            return
        self._clear_page()
        self.page = page
        for key, (bg, text, _) in self._tab_ids.items():
            active = key == page
            self.canvas.itemconfigure(
                bg,
                fill="#123A54" if active else "#0B1B2D",
                outline="#2B7898" if active else "#16334C",
            )
            self.canvas.itemconfigure(
                text, fill=theme.CYAN if active else theme.MUTED
            )
        if page == "live":
            self._build_live()
        elif page == "stats":
            self._build_stats()
        else:
            self._build_settings()

    def _clear_page(self) -> None:
        for widget in self._widgets:
            try:
                widget.destroy()
            except tk.TclError:
                pass
        self._widgets.clear()
        self.canvas.delete("page")
        self._ids.clear()
        self._model_seg_items.clear()
        self._refresh_seg_items.clear()
        self._setting_entries.clear()

    # ------------------------------------------------------------------
    # 实时页
    # ------------------------------------------------------------------

    def _build_live(self) -> None:
        self.canvas.create_image(
            26, 124, image=self._photos["card_balance.png"], anchor="nw", tags=("page",)
        )
        self.canvas.create_image(
            26, 238, image=self._photos["card_metrics.png"], anchor="nw", tags=("page",)
        )
        self.canvas.create_image(
            26, 390, image=self._photos["card_stream.png"], anchor="nw", tags=("page",)
        )

        # ---- 余额卡 ----
        self._text(42, 136, "账户余额", self.f_label, theme.MUTED)
        self._ids["balance"] = self._text(
            42, 150, "—", self.f_amount, theme.TEXT
        )
        self._ids["balance_sub"] = self._text(
            43, 190, "正在读取 DeepSeek 账户…", self.f_small, theme.FAINT
        )
        self._refresh_bg = self.canvas.create_oval(
            393,
            136,
            419,
            162,
            fill="#102B40",
            outline="#1D4860",
            width=1,
            tags=("page", "refresh_balance"),
        )
        self._refresh_text = self.canvas.create_text(
            406,
            149,
            text="↻",
            fill=theme.CYAN,
            font=self.f_button,
            tags=("page", "refresh_balance"),
        )
        self.canvas.tag_bind(
            "refresh_balance",
            "<Button-1>",
            lambda e: self.app.refresh_balance(manual=True),
        )
        self.canvas.tag_bind(
            "refresh_balance",
            "<Enter>",
            lambda e: (
                self.canvas.itemconfigure(self._refresh_bg, fill="#17405A"),
                self.canvas.configure(cursor="hand2"),
            ),
        )
        self.canvas.tag_bind(
            "refresh_balance",
            "<Leave>",
            lambda e: (
                self.canvas.itemconfigure(self._refresh_bg, fill="#102B40"),
                self.canvas.configure(cursor=""),
            ),
        )
        self.canvas.create_line(
            306, 140, 306, 207, fill="#17364F", width=1, tags=("page",)
        )
        self._text(322, 136, "今日消耗（估算）", self.f_label, theme.MUTED)
        self._ids["today_cost"] = self._text(
            322, 151, "¥0.00", self.f_value, theme.YELLOW
        )
        self._ids["today_meta"] = self._text(
            322, 183, "0 次请求 · 缓存 —", self.f_small, theme.FAINT
        )
        self._ids["balance_badge"] = self._text(
            42, 207, "", self.f_badge, theme.CYAN, anchor="w"
        )

        # ---- 会话指标 ----
        self._text(42, 250, "本次会话", self.f_label, theme.TEXT_SOFT)
        self._ids["session_cost"] = self._text(
            390, 250, "", self.f_badge, theme.FAINT, anchor="e"
        )
        reset = self._text(
            418, 250, "重置", self.f_small, theme.FAINT, anchor="e"
        )
        self.canvas.addtag_withtag("reset_session", reset)
        self.canvas.tag_bind(
            "reset_session", "<Button-1>", lambda e: self.app.reset_session()
        )
        self.canvas.tag_bind(
            "reset_session",
            "<Enter>",
            lambda e: (
                self.canvas.itemconfigure(reset, fill=theme.CYAN),
                self.canvas.configure(cursor="hand2"),
            ),
        )
        self.canvas.tag_bind(
            "reset_session",
            "<Leave>",
            lambda e: (
                self.canvas.itemconfigure(reset, fill=theme.FAINT),
                self.canvas.configure(cursor=""),
            ),
        )

        cols = (
            ("in", 42, "输入 tokens", theme.CYAN),
            ("out", 136, "输出 tokens", theme.MINT),
            ("speed", 230, "生成速度 tok/s", theme.YELLOW),
            ("ttft", 324, "首字延迟", theme.PURPLE),
        )
        for key, x, label, color in cols:
            self.canvas.create_oval(
                x,
                275,
                x + 5,
                280,
                fill=color,
                outline="",
                tags=("page",),
            )
            self._ids[f"m_{key}"] = self._text(
                x, 286, "—", self.f_num, theme.TEXT
            )
            self._text(x, 312, label, self.f_small, theme.MUTED)
            if key != "ttft":
                self.canvas.create_line(
                    x + 86,
                    272,
                    x + 86,
                    326,
                    fill="#17364F",
                    width=1,
                    tags=("page",),
                )

        # 上下文条
        self._ids["ctx_label"] = self._text(
            26, 356, "上下文用量", self.f_small, theme.MUTED
        )
        self._ids["ctx_value"] = self._text(
            434, 356, "0 / 128K · 0%", self.f_small, theme.FAINT, anchor="e"
        )
        self.canvas.create_line(
            26,
            379,
            434,
            379,
            fill="#132A3E",
            width=7,
            capstyle="round",
            tags=("page",),
        )
        self._ids["ctx_bar"] = self.canvas.create_line(
            26,
            379,
            26,
            379,
            fill=theme.CYAN,
            width=7,
            capstyle="round",
            tags=("page",),
        )

        # ---- 思维链卡片 ----
        self._text(42, 404, "实时思维链", self.f_label, theme.TEXT_SOFT)
        self._ids["stream_dot"] = self.canvas.create_oval(
            30, 408, 36, 414, fill=theme.MINT, outline="", tags=("page",)
        )
        self._ids["stream_state"] = self._text(
            418, 404, "待机", self.f_badge, theme.FAINT, anchor="e"
        )
        self._text(42, 427, "思考", self.f_small, theme.CYAN_DEEP)
        self.canvas.create_line(
            32, 430, 32, 474, fill="#1D5A70", width=2, tags=("page",)
        )
        self._ids["thought"] = self._text(
            42, 442, "等待提问…", self.f_body, theme.MUTED
        )
        self._text(42, 485, "输出", self.f_small, theme.MINT)
        self.canvas.create_line(
            32, 488, 32, 574, fill="#1D5A50", width=2, tags=("page",)
        )
        self._ids["output"] = self._text(
            42,
            500,
            "回答会在这里实时展开。\n问小蓝鱼一个问题吧。",
            self.f_body2,
            theme.TEXT_SOFT,
        )

        # ---- 输入区 ----
        round_rect(
            self.canvas,
            26,
            594,
            434,
            644,
            15,
            fill="#0A1A2B",
            outline="#1C3D57",
            width=1,
            tags=("page",),
        )
        self.input_var = tk.StringVar()
        placeholder = "演示模式 · 问我任何问题…" if self.app.demo else "问问小蓝鱼…"
        self.input_entry = PlaceholderEntry(
            self.canvas,
            textvariable=self.input_var,
            placeholder=placeholder,
            bg="#0A1A2B",
            fg=theme.TEXT,
            insertbackground=theme.CYAN,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=ui(10),
        )
        self.input_entry.bind("<Return>", lambda e: self._send())
        self.input_entry.bind("<Escape>", lambda e: self.hide())
        self._widgets.append(self.input_entry)
        self.canvas.create_window(
            40,
            600,
            window=self.input_entry,
            anchor="nw",
            width=322,
            height=35,
            tags=("page",),
        )
        self._send_bg = round_rect(
            self.canvas,
            380,
            600,
            428,
            638,
            11,
            fill="#174D63",
            outline="#2A7E99",
            width=1,
            tags=("page", "send_button"),
        )
        self._send_text = self.canvas.create_text(
            404,
            619,
            text="发送",
            fill=theme.CYAN,
            font=self.f_button,
            tags=("page", "send_button"),
        )
        self.canvas.tag_bind("send_button", "<Button-1>", lambda e: self._send())
        self.canvas.tag_bind(
            "send_button",
            "<Enter>",
            lambda e: (
                self.canvas.itemconfigure(self._send_bg, fill="#1E6079"),
                self.canvas.configure(cursor="hand2"),
            ),
        )
        self.canvas.tag_bind(
            "send_button",
            "<Leave>",
            lambda e: (
                self.canvas.itemconfigure(self._send_bg, fill="#174D63"),
                self.canvas.configure(cursor=""),
            ),
        )
        # ---- 快捷问题 ----
        quick = (
            ("解释一下", "用一句话解释量子纠缠"),
            ("写标题", "帮我起 5 个适合科幻短片的标题"),
            ("代码技巧", "分享一个实用的 Python 小技巧"),
            ("今天建议", "今天适合做什么？给一个轻松的建议"),
        )
        for i, (label, prompt) in enumerate(quick):
            x1 = 26 + i * 104
            tag = f"quick_{i}"
            shape = round_rect(
                self.canvas,
                x1,
                654,
                x1 + 96,
                682,
                11,
                fill="#0C2033",
                outline="#193B55",
                width=1,
                tags=("page", tag),
            )
            text = self.canvas.create_text(
                x1 + 48,
                668,
                text=label,
                fill=theme.MUTED,
                font=self.f_small,
                tags=("page", tag),
            )
            self.canvas.tag_bind(
                tag,
                "<Button-1>",
                lambda e, p=prompt: self._quick(p),
            )
            self.canvas.tag_bind(
                tag,
                "<Enter>",
                lambda e, s=shape, t=text: (
                    self.canvas.itemconfigure(s, fill="#13344C", outline="#2A6680"),
                    self.canvas.itemconfigure(t, fill=theme.CYAN),
                    self.canvas.configure(cursor="hand2"),
                ),
            )
            self.canvas.tag_bind(
                tag,
                "<Leave>",
                lambda e, s=shape, t=text: (
                    self.canvas.itemconfigure(s, fill="#0C2033", outline="#193B55"),
                    self.canvas.itemconfigure(t, fill=theme.MUTED),
                    self.canvas.configure(cursor=""),
                ),
            )

        self.canvas.create_text(
            26,
            697,
            text="余额与用量来自 DeepSeek API · 费用按设置价格本地估算",
            fill="#345A73",
            font=self.f_badge,
            anchor="w",
            tags=("page",),
        )
        self.update_live()

    def _text(self, x, y, text, font, fill, *, anchor="nw", width=None):
        kwargs: dict[str, Any] = {
            "text": text,
            "fill": fill,
            "font": font,
            "anchor": anchor,
            "tags": ("page",),
        }
        if width:
            kwargs["width"] = width
        return self.canvas.create_text(x, y, **kwargs)

    def _send(self) -> None:
        if self.app.busy:
            self.app.cancel_generation()
            return
        text = self.input_entry.value()
        if not text:
            if self.app.error_text and self.app.last_prompt:
                self.app.retry_last()
            return
        self.input_entry.set_value("")
        self.app.submit_prompt(text)

    def _quick(self, prompt: str) -> None:
        if self.app.busy:
            return
        self.app.submit_prompt(prompt)

    def update_live(self) -> None:
        if not self._alive or self.page != "live" or not self._ids:
            return
        app = self.app
        # 余额
        balance = app.balance
        loading = app.balance_loading
        if balance:
            amount = format_money(balance.get("total_balance"), balance.get("currency", "CNY"))
            available = "可用" if balance.get("is_available", True) else "余额不足"
            source = "演示数据，不产生真实费用" if app.demo else time_ago(balance.get("fetched_at"))
            self._set("balance", amount)
            if app.balance_error:
                self._set("balance_sub", f"{available} · 更新失败，显示上次数据")
                self._set("balance_badge", "", theme.YELLOW)
            else:
                self._set("balance_sub", f"{available} · {source}")
                if app.demo:
                    self._set("balance_badge", "")
                elif not balance.get("is_available", True):
                    self._set("balance_badge", "请及时充值", theme.RED)
                else:
                    self._set("balance_badge", "", theme.CYAN)
        else:
            self._set("balance", "—")
            if app.balance_error:
                self._set("balance_sub", clip(app.balance_error, 30))
                self._set("balance_badge", "", theme.RED)
            elif loading or app.balance_loading:
                self._set("balance_sub", "正在读取 DeepSeek 账户…")
                self._set("balance_badge", "")
            else:
                self._set("balance_sub", "配置 API Key 后读取余额")
                self._set("balance_badge", "未连接", theme.YELLOW)
        today = app.stats.today()
        self._set(
            "today_cost",
            format_cost(float(today.get("cost", 0))),
            theme.YELLOW,
        )
        input_t = int(today.get("prompt_tokens", 0))
        cache_hit = int(today.get("cache_hit_tokens", 0))
        cache_pct = f"{cache_hit / input_t * 100:.0f}%" if input_t else "—"
        self._set(
            "today_meta",
            f"{int(today.get('requests', 0))} 次请求 · 缓存 {cache_pct}",
        )

        # 指标
        session = app.session
        live_out = app.live_output_tokens if app.busy else 0
        live_in = app.live_prompt_tokens if app.busy else 0
        self._set("m_in", format_tokens(session.input_tokens + live_in))
        self._set("m_out", format_tokens(session.output_tokens + live_out))
        speed = app.live_speed if app.busy else session.speed
        speed_text = format_speed(speed)
        if app.busy and speed_text != "—":
            speed_text = "≈" + speed_text
        self._set("m_speed", speed_text)
        self._set("m_ttft", format_seconds(session.ttft))
        self._set(
            "session_cost",
            f"≈{format_cost(session.cost)}" if session.requests else "",
            theme.FAINT,
        )

        # 上下文
        limit = int(app.cfg.get("context_limit") or 128000)
        context = live_in if app.busy else session.last_prompt_tokens
        ratio = min(1.0, context / max(1, limit))
        percent = ratio * 100
        color = theme.CYAN
        if percent >= 85:
            color = theme.RED
        elif percent >= 60:
            color = theme.YELLOW
        self._set("ctx_value", f"{format_tokens(context)} / {format_tokens(limit)} · {percent:.0f}%")
        self._set("ctx_label", "上下文用量", theme.MUTED)
        self.canvas.coords(
            self._ids["ctx_bar"],
            26,
            379,
            max(26, 26 + 408 * ratio),
            379,
        )
        self.canvas.itemconfigure(
            self._ids["ctx_bar"], fill=color if ratio > 0.002 else "#132A3E"
        )

        # 思维链 / 输出
        state = "待机"
        state_color = theme.FAINT
        if app.error_text:
            state = "连接出错"
            state_color = theme.RED
        elif app.busy:
            state = "思考中" if not app.output else "输出中"
            state_color = theme.CYAN if not app.output else theme.MINT
        elif session.requests:
            state = "已完成"
            state_color = theme.MINT
        self._set("stream_state", state, state_color)

        if app.error_text:
            thought_text = "连接中断"
            output_text = app.error_text + "\n输入框留空并点“发送”，可以重试上一次问题。"
            thought_color = theme.RED
            output_color = theme.RED
        else:
            thought_clean = clean_stream(app.thought)
            output_clean = clean_stream(app.output)
            if app.busy and not thought_clean and not output_clean:
                thought_text = "正在连接 DeepSeek…"
            elif thought_clean:
                thought_text = "\n".join(
                    wrap_pixels(
                        clean_stream(tail_text(thought_clean, 240)),
                        self.f_body,
                        376,
                        max_lines=2,
                        tail=True,
                    )
                )
            else:
                thought_text = (
                    "当前模型未返回推理内容。"
                    if session.requests and not app.busy
                    else "等待提问…"
                )
            if app.busy and not output_clean:
                output_text = "等待第一段回答…"
            elif output_clean:
                output_text = "\n".join(
                    wrap_pixels(
                        clean_stream(tail_text(output_clean, 600)),
                        self.f_body2,
                        376,
                        max_lines=4,
                        tail=True,
                    )
                )
            else:
                output_text = "回答会在这里实时展开。\n问小蓝鱼一个问题吧。"
            thought_color = theme.MUTED if not thought_clean else theme.TEXT_SOFT
            output_color = theme.TEXT_SOFT
        self._set("thought", thought_text, thought_color)
        self._set("output", output_text, output_color)

        # 输入 / 发送按钮
        if not app.busy:
            self.input_entry.configure(state="normal")
            self.canvas.itemconfigure(self._send_bg, fill="#174D63", outline="#2A7E99")
            self.canvas.itemconfigure(self._send_text, text="发送", fill=theme.CYAN)
        else:
            self.canvas.itemconfigure(self._send_bg, fill="#4A2130", outline="#7B3548")
            self.canvas.itemconfigure(self._send_text, text="停止", fill="#FFB3BF")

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

    # ------------------------------------------------------------------
    # 统计页
    # ------------------------------------------------------------------

    def _build_stats(self) -> None:
        self._text(26, 126, "用量统计", self.f_h2, theme.TEXT)
        self._text(
            26,
            149,
            "仅记录这台电脑上的真实 API 用量 · 演示不计入",
            self.f_small,
            theme.MUTED,
        )
        agg = self.app.stats.aggregate()
        series = self.app.stats.series(7)
        demo_chart = False
        if self.app.demo and int(agg.get("requests", 0)) == 0:
            series = self._sample_series()
            demo_chart = True
            prompt = sum(int(day.get("prompt_tokens", 0)) for _, day in series)
            completion = sum(int(day.get("completion_tokens", 0)) for _, day in series)
            hit = sum(int(day.get("cache_hit_tokens", 0)) for _, day in series)
            agg = {
                "prompt_tokens": prompt,
                "completion_tokens": completion,
                "cache_hit_tokens": hit,
                "requests": sum(int(day.get("requests", 0)) for _, day in series),
                "speed_avg": 58.6,
            }

        active_days = sum(1 for _, day in series if day.get("requests"))
        cards = (
            (26, 168, "累计 tokens", format_tokens(int(agg.get("prompt_tokens", 0)) + int(agg.get("completion_tokens", 0))), f"输入 {format_tokens(agg.get('prompt_tokens'))} · 输出 {format_tokens(agg.get('completion_tokens'))}", theme.CYAN),
            (238, 168, "累计请求", str(int(agg.get("requests", 0))), f"{active_days} 个活跃日", theme.MINT),
            (26, 246, "平均速度", f"{format_speed(agg.get('speed_avg'))} tok/s" if agg.get("speed_avg") else "—", "按最近请求计算", theme.YELLOW),
            (238, 246, "缓存命中", self._cache_pct(agg), "命中 tokens / 输入 tokens", theme.PURPLE),
        )
        for x, y, label, value, sub, color in cards:
            self.canvas.create_polygon(
                theme.rounded_points(x, y, x + 196, y + 70, 14),
                fill="#0D1F33",
                outline="#193A54",
                width=1,
                tags=("page",),
            )
            self.canvas.create_line(
                x + 14, y + 1, x + 48, y + 1, fill=color, width=2, tags=("page",)
            )
            self._text(x + 14, y + 10, label, self.f_small, theme.MUTED)
            self._text(x + 14, y + 29, value, self.f_value, theme.TEXT)
            self._text(x + 14, y + 54, sub, self.f_badge, theme.FAINT)
        if demo_chart:
            self._pill(354, 177, 66, 16, "演示数据", theme.CYAN)

        # 图表卡片
        self.canvas.create_polygon(
            theme.rounded_points(26, 326, 434, 496, 16),
            fill="#0C1D30",
            outline="#193A54",
            width=1,
            tags=("page",),
        )
        self._text(42, 340, "近 7 天 Token 用量", self.f_body2, theme.TEXT_SOFT)
        total_7 = sum(
            int(day.get("prompt_tokens", 0)) + int(day.get("completion_tokens", 0))
            for _, day in series
        )
        self._text(
            418,
            342,
            f"合计 {format_tokens(total_7)}",
            self.f_small,
            theme.FAINT,
            anchor="e",
        )
        self._draw_chart(series, demo_chart)

        # 最近会话
        self.canvas.create_polygon(
            theme.rounded_points(26, 506, 434, 616, 16),
            fill="#0C1D30",
            outline="#193A54",
            width=1,
            tags=("page",),
        )
        self._text(42, 518, "最近会话", self.f_body2, theme.TEXT_SOFT)
        self._text(
            418, 520, "速度 · tokens · 模型", self.f_badge, theme.FAINT, anchor="e"
        )
        recent = self.app.stats.recent()
        if recent:
            for idx, item in enumerate(recent[:3]):
                y = 544 + idx * 22
                if idx:
                    self.canvas.create_line(
                        42, y - 7, 418, y - 7, fill="#142D43", width=1, tags=("page",)
                    )
                self._text(42, y, item.get("time", "--:--"), self.f_num_small, theme.MUTED)
                self._text(
                    86,
                    y,
                    item.get("model", "deepseek")[:18],
                    self.f_badge,
                    theme.TEXT_SOFT,
                )
                tokens = int(item.get("total_tokens", 0))
                self._text(312, y, format_tokens(tokens), self.f_num_small, theme.CYAN)
                self._text(
                    356,
                    y,
                    f"{format_speed(item.get('speed'))} tok/s",
                    self.f_num_small,
                    theme.YELLOW,
                )
                cost = float(item.get("cost", 0))
                self._text(
                    418,
                    y,
                    format_cost(cost),
                    self.f_num_small,
                    theme.FAINT,
                    anchor="e",
                )
        else:
            self._text(
                42,
                562,
                "还没有会话记录。去实时页问小蓝鱼一个问题吧。",
                self.f_body,
                theme.FAINT,
            )

        self._outline_button(
            26, 628, 198, 664, "导出 CSV", lambda: self.app.export_stats(), "export_button"
        )
        self._outline_button(
            210,
            628,
            434,
            664,
            "清空统计",
            lambda: self.app.clear_stats(),
            "clear_button",
            danger=True,
        )
        self._text(
            26,
            678,
            "费用按 DeepSeek 官方价格本地估算，可能因调价或缓存而变化。",
            self.f_badge,
            theme.FAINT,
        )

    def _sample_series(self) -> list[tuple[str, dict[str, Any]]]:
        values = [8940, 13200, 7600, 18900, 15400, 24300, 17120]
        out = []
        today = date.today()
        for i, value in enumerate(values):
            day = today - timedelta(days=6 - i)
            out.append(
                (
                    day.isoformat(),
                    {
                        "prompt_tokens": value * 2 // 3,
                        "completion_tokens": value // 3,
                        "requests": 2 + i % 4,
                        "cache_hit_tokens": value // 5,
                    },
                )
            )
        return out

    @staticmethod
    def _cache_pct(agg: dict[str, Any]) -> str:
        prompt = int(agg.get("prompt_tokens", 0))
        hit = int(agg.get("cache_hit_tokens", 0))
        if not prompt:
            return "—"
        return f"{hit / prompt * 100:.0f}%"

    def _draw_chart(
        self, series: list[tuple[str, dict[str, Any]]], demo: bool
    ) -> None:
        x_start, x_end = 54, 418
        top, bottom = 388, 460
        values = [
            int(day.get("prompt_tokens", 0)) + int(day.get("completion_tokens", 0))
            for _, day in series
        ]
        max_value = max(values) if values else 0
        for i in range(4):
            y = top + (bottom - top) * i / 3
            self.canvas.create_line(
                42,
                y,
                418,
                y,
                fill="#17324A",
                width=1,
                dash=(2, 6),
                tags=("page",),
            )
        if max_value <= 0:
            self._text(
                230,
                421,
                "暂无用量数据",
                self.f_body,
                theme.FAINT,
                anchor="center",
            )
            return
        step = (x_end - x_start) / 7
        for i, (day_key, day) in enumerate(series):
            value = values[i]
            cx = x_start + step * (i + 0.5)
            bar_w = 23
            height = max(3.0, (bottom - top - 8) * value / max_value)
            x1 = cx - bar_w / 2
            x2 = cx + bar_w / 2
            y1 = bottom - height
            color = theme.CYAN if i == len(series) - 1 else "#2C7A96"
            self.canvas.create_polygon(
                theme.rounded_points(x1, y1, x2, bottom, 6),
                fill=color,
                outline="",
                tags=("page",),
            )
            if value:
                self._text(
                    cx,
                    y1 - 12,
                    format_tokens(value),
                    self.f_chart,
                    theme.TEXT_SOFT if i == len(series) - 1 else theme.FAINT,
                    anchor="center",
                )
            try:
                dt = datetime.strptime(day_key, "%Y-%m-%d")
                label = "一二三四五六日"[dt.weekday()]
            except ValueError:
                label = "?"
            self._text(
                cx,
                469,
                label,
                self.f_badge,
                theme.CYAN if i == len(series) - 1 else theme.FAINT,
                anchor="center",
            )

    def _pill(
        self,
        x: int,
        y: int,
        w: int,
        h: int,
        text: str,
        color: str,
        *,
        bg: str = "#102B3D",
        outline: str = "#1D4A60",
    ) -> None:
        round_rect(
            self.canvas,
            x,
            y,
            x + w,
            y + h,
            h / 2,
            fill=bg,
            outline=outline,
            width=1,
            tags=("page",),
        )
        self._text(x + w / 2, y + h / 2, text, self.f_badge, color, anchor="center")

    def _outline_button(
        self,
        x1,
        y1,
        x2,
        y2,
        text,
        command,
        tag,
        *,
        danger: bool = False,
    ) -> None:
        shape = round_rect(
            self.canvas,
            x1,
            y1,
            x2,
            y2,
            12,
            fill="#0D2033" if not danger else "#211521",
            outline="#234A63" if not danger else "#63313E",
            width=1,
            tags=("page", tag),
        )
        label = self.canvas.create_text(
            (x1 + x2) / 2,
            (y1 + y2) / 2,
            text=text,
            fill=theme.TEXT_SOFT if not danger else theme.RED,
            font=self.f_button,
            tags=("page", tag),
        )
        self.canvas.tag_bind(tag, "<Button-1>", lambda e: command())
        self.canvas.tag_bind(
            tag,
            "<Enter>",
            lambda e: (
                self.canvas.itemconfigure(
                    shape, fill="#17405A" if not danger else "#321E29"
                ),
                self.canvas.configure(cursor="hand2"),
            ),
        )
        self.canvas.tag_bind(
            tag,
            "<Leave>",
            lambda e: (
                self.canvas.itemconfigure(
                    shape, fill="#0D2033" if not danger else "#211521"
                ),
                self.canvas.configure(cursor=""),
            ),
        )
        return label

    # ------------------------------------------------------------------
    # 设置页
    # ------------------------------------------------------------------

    def _build_settings(self) -> None:
        self._text(26, 126, "连接与偏好", self.f_h2, theme.TEXT)
        self._text(
            26, 149, "设置只保存在本机，不会上传到任何第三方。", self.f_small, theme.MUTED
        )

        # API Key
        self._text(26, 174, "API KEY", self.f_badge, theme.MUTED)
        key_status, key_color = self._key_status()
        self._pill(344, 166, 90, 18, key_status, key_color)
        round_rect(
            self.canvas,
            26,
            190,
            404,
            230,
            12,
            fill="#091827",
            outline="#1B3B55",
            width=1,
            tags=("page",),
        )
        self.key_entry = tk.Entry(
            self.canvas,
            bg="#091827",
            fg=theme.TEXT,
            insertbackground=theme.CYAN,
            relief="flat",
            bd=0,
            highlightthickness=0,
            show="•",
            font=ui(9),
        )
        self.key_entry.insert(0, self.app.cfg.api_key())
        self.key_entry.bind("<Return>", lambda e: self._save_settings())
        self._widgets.append(self.key_entry)
        self._setting_entries["key"] = self.key_entry
        self.canvas.create_window(
            38, 197, window=self.key_entry, anchor="nw", width=330, height=26,
            tags=("page",),
        )
        show = self.canvas.create_text(
            418,
            210,
            text="显示",
            fill=theme.CYAN,
            font=self.f_small,
            anchor="e",
            tags=("page", "show_key"),
        )
        self.canvas.tag_bind(
            "show_key",
            "<Button-1>",
            lambda e: self._toggle_key_visibility(show),
        )
        self.canvas.tag_bind(
            "show_key",
            "<Enter>",
            lambda e: self.canvas.configure(cursor="hand2"),
        )
        self.canvas.tag_bind(
            "show_key", "<Leave>", lambda e: self.canvas.configure(cursor="")
        )
        note = (
            "正在使用环境变量 DEEPSEEK_API_KEY（优先于此处）"
            if self.app.cfg.key_source() == "env"
            else "Windows DPAPI 加密保存 · 也可以设置环境变量 DEEPSEEK_API_KEY"
        )
        self._text(26, 236, note, self.f_badge, theme.MUTED)

        # Base URL
        self._text(26, 256, "BASE URL", self.f_badge, theme.MUTED)
        round_rect(
            self.canvas,
            26,
            272,
            434,
            312,
            12,
            fill="#091827",
            outline="#1B3B55",
            width=1,
            tags=("page",),
        )
        self.url_entry = tk.Entry(
            self.canvas,
            bg="#091827",
            fg=theme.TEXT,
            insertbackground=theme.CYAN,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=ui(9),
        )
        self.url_entry.insert(0, self.app.cfg.base_url())
        self._widgets.append(self.url_entry)
        self._setting_entries["url"] = self.url_entry
        self.canvas.create_window(
            38, 279, window=self.url_entry, anchor="nw", width=382, height=26,
            tags=("page",),
        )

        # 模型
        self._text(26, 322, "模型", self.f_badge, theme.MUTED)
        self._draw_model_segments(338)

        # 上下文 / 刷新
        self._text(26, 378, "上下文上限", self.f_badge, theme.MUTED)
        round_rect(
            self.canvas,
            26,
            390,
            166,
            426,
            11,
            fill="#091827",
            outline="#1B3B55",
            width=1,
            tags=("page",),
        )
        ctx_entry = tk.Entry(
            self.canvas,
            bg="#091827",
            fg=theme.TEXT,
            insertbackground=theme.CYAN,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=theme.mono(9),
            justify="right",
        )
        ctx_entry.insert(0, str(self.app.cfg.get("context_limit") or 128000))
        self._widgets.append(ctx_entry)
        self._setting_entries["context"] = ctx_entry
        self.canvas.create_window(
            34, 397, window=ctx_entry, anchor="nw", width=82, height=24,
            tags=("page",),
        )
        self._text(160, 406, "tokens", self.f_badge, theme.FAINT, anchor="e")

        self._text(184, 378, "余额自动刷新", self.f_badge, theme.MUTED)
        self._draw_refresh_segments(390)

        # 开关
        toggles = (
            ("always_on_top", "窗口始终置顶", "让面板和桌宠保持在其他窗口上方"),
            ("sound", "完成时播放提示音", "回答结束后轻轻提醒一声"),
            ("reduce_motion", "减少动画", "降低漂浮和动画频率，更省电"),
            ("auto_start", "开机自动启动", "登录 Windows 后自动叫醒小蓝鱼"),
        )
        for idx, (key, label, sub) in enumerate(toggles):
            y = 438 + idx * 36
            if idx:
                self.canvas.create_line(
                    26, y - 7, 434, y - 7, fill="#132E45", width=1, tags=("page",)
                )
            self._text(26, y, label, self.f_body, theme.TEXT_SOFT)
            self._text(26, y + 15, sub, self.f_badge, theme.FAINT)
            tag = f"toggle_{key}"
            theme.switch(
                self.canvas,
                396,
                y + 2,
                self._settings_toggles.get(key, False),
                tag=tag,
            )
            self.canvas.addtag_withtag("page", tag)
            self.canvas.tag_bind(
                tag,
                "<Button-1>",
                lambda e, k=key: self._toggle_setting(k),
            )
            self.canvas.tag_bind(
                tag,
                "<Enter>",
                lambda e: self.canvas.configure(cursor="hand2"),
            )
            self.canvas.tag_bind(
                tag, "<Leave>", lambda e: self.canvas.configure(cursor="")
            )

        # 操作按钮
        self._primary_button(
            26,
            584,
            300,
            624,
            "保存并连接",
            self._save_settings,
            "save_settings",
        )
        self._outline_button(
            310,
            584,
            434,
            624,
            "测试连接",
            self._test_settings,
            "test_settings",
        )
        self._settings_status = self._text(
            26,
            632,
            "修改后点“保存并连接”生效。",
            self.f_small,
            theme.FAINT,
        )

        self.canvas.create_line(
            26, 650, 434, 650, fill="#14324A", width=1, tags=("page",)
        )
        self._text(
            26, 660, "DeepSeek 小蓝鱼  v1.0", self.f_small, theme.TEXT_SOFT
        )
        self._text(
            26, 676, "本地运行 · 同人桌宠 · 无遥测", self.f_badge, theme.FAINT
        )
        quit_shape = round_rect(
            self.canvas,
            342,
            656,
            434,
            690,
            11,
            fill="#211521",
            outline="#63313E",
            width=1,
            tags=("page", "quit_button"),
        )
        quit_text = self.canvas.create_text(
            388,
            673,
            text="退出桌宠",
            fill=theme.RED,
            font=self.f_small,
            tags=("page", "quit_button"),
        )
        self.canvas.tag_bind("quit_button", "<Button-1>", lambda e: self.app.quit())
        self.canvas.tag_bind(
            "quit_button",
            "<Enter>",
            lambda e: (
                self.canvas.itemconfigure(quit_shape, fill="#321E29"),
                self.canvas.configure(cursor="hand2"),
            ),
        )
        self.canvas.tag_bind(
            "quit_button",
            "<Leave>",
            lambda e: (
                self.canvas.itemconfigure(quit_shape, fill="#211521"),
                self.canvas.configure(cursor=""),
            ),
        )

    def _key_status(self) -> tuple[str, str]:
        source = self.app.cfg.key_source()
        if source == "env":
            return "环境变量", theme.CYAN
        if source == "config":
            return "已加密保存", theme.MINT
        return "未配置", theme.YELLOW

    def _toggle_key_visibility(self, text_item: int) -> None:
        hidden = self.key_entry.cget("show") != ""
        self.key_entry.configure(show="" if hidden else "•")
        self.canvas.itemconfigure(text_item, text="隐藏" if hidden else "显示")

    def _draw_model_segments(self, y: int) -> None:
        options = (
            ("deepseek-reasoner", "Reasoner · 深度思考"),
            ("deepseek-chat", "Chat · 快速回答"),
        )
        x = 26
        for key, label in options:
            selected = key == self._settings_model
            tag = f"model_{key}"
            x2 = x + 198 if key == "deepseek-reasoner" else 434
            shape = round_rect(
                self.canvas,
                x,
                y,
                x2,
                y + 32,
                10,
                fill="#12354D" if selected else "#0B1C2D",
                outline="#2A7F9C" if selected else "#1B3B55",
                width=1,
                tags=("page", tag),
            )
            text = self.canvas.create_text(
                (x + x2) / 2,
                y + 16,
                text=label,
                fill=theme.CYAN if selected else theme.MUTED,
                font=self.f_body,
                tags=("page", tag),
            )
            self._model_seg_items[key] = (shape, text)
            self.canvas.tag_bind(
                tag, "<Button-1>", lambda e, k=key: self._select_model(k)
            )
            self.canvas.tag_bind(
                tag, "<Enter>", lambda e: self.canvas.configure(cursor="hand2")
            )
            self.canvas.tag_bind(
                tag, "<Leave>", lambda e: self.canvas.configure(cursor="")
            )
            x = x2 + 10

    def _select_model(self, key: str) -> None:
        self._settings_model = key
        for k, (shape, text) in self._model_seg_items.items():
            selected = k == key
            self.canvas.itemconfigure(
                shape,
                fill="#12354D" if selected else "#0B1C2D",
                outline="#2A7F9C" if selected else "#1B3B55",
            )
            self.canvas.itemconfigure(
                text, fill=theme.CYAN if selected else theme.MUTED
            )

    def _draw_refresh_segments(self, y: int) -> None:
        options = ((1, "1 分"), (5, "5 分"), (15, "15 分"))
        widths = (80, 80, 80)
        x = 184
        for (value, label), width in zip(options, widths):
            selected = value == self._settings_refresh
            tag = f"refresh_{value}"
            shape = round_rect(
                self.canvas,
                x,
                y,
                x + width,
                y + 32,
                10,
                fill="#12354D" if selected else "#0B1C2D",
                outline="#2A7F9C" if selected else "#1B3B55",
                width=1,
                tags=("page", tag),
            )
            text = self.canvas.create_text(
                x + width / 2,
                y + 16,
                text=label,
                fill=theme.CYAN if selected else theme.MUTED,
                font=self.f_small,
                tags=("page", tag),
            )
            self._refresh_seg_items[str(value)] = (shape, text)
            self.canvas.tag_bind(
                tag, "<Button-1>", lambda e, v=value: self._select_refresh(v)
            )
            self.canvas.tag_bind(
                tag, "<Enter>", lambda e: self.canvas.configure(cursor="hand2")
            )
            self.canvas.tag_bind(
                tag, "<Leave>", lambda e: self.canvas.configure(cursor="")
            )
            x += width + 4

    def _select_refresh(self, value: int) -> None:
        self._settings_refresh = value
        for k, (shape, text) in self._refresh_seg_items.items():
            selected = int(k) == value
            self.canvas.itemconfigure(
                shape,
                fill="#12354D" if selected else "#0B1C2D",
                outline="#2A7F9C" if selected else "#1B3B55",
            )
            self.canvas.itemconfigure(
                text, fill=theme.CYAN if selected else theme.MUTED
            )

    def _toggle_setting(self, key: str) -> None:
        self._settings_toggles[key] = not self._settings_toggles.get(key, False)
        tag = f"toggle_{key}"
        self.canvas.delete(tag)
        # 找到该行 y 重画开关
        keys = ("always_on_top", "sound", "reduce_motion", "auto_start")
        idx = keys.index(key)
        y = 438 + idx * 36
        theme.switch(
            self.canvas,
            396,
            y + 2,
            self._settings_toggles[key],
            tag=tag,
        )
        self.canvas.addtag_withtag("page", tag)
        self.canvas.tag_bind(
            tag,
            "<Button-1>",
            lambda e, k=key: self._toggle_setting(k),
        )
        self.canvas.tag_bind(
            tag, "<Enter>", lambda e: self.canvas.configure(cursor="hand2")
        )
        self.canvas.tag_bind(
            tag, "<Leave>", lambda e: self.canvas.configure(cursor="")
        )

    def _primary_button(
        self, x1, y1, x2, y2, text, command, tag
    ) -> None:
        shape = round_rect(
            self.canvas,
            x1,
            y1,
            x2,
            y2,
            12,
            fill="#155C75",
            outline="#35A9C5",
            width=1,
            tags=("page", tag),
        )
        self.canvas.create_text(
            (x1 + x2) / 2,
            (y1 + y2) / 2,
            text=text,
            fill=theme.WHITE,
            font=self.f_button,
            tags=("page", tag),
        )
        self.canvas.tag_bind(tag, "<Button-1>", lambda e: command())
        self.canvas.tag_bind(
            tag,
            "<Enter>",
            lambda e: (
                self.canvas.itemconfigure(shape, fill="#1B7692"),
                self.canvas.configure(cursor="hand2"),
            ),
        )
        self.canvas.tag_bind(
            tag,
            "<Leave>",
            lambda e: (
                self.canvas.itemconfigure(shape, fill="#155C75"),
                self.canvas.configure(cursor=""),
            ),
        )

    def _collect_settings(self) -> dict[str, Any]:
        key = str(self._setting_entries["key"].get()).strip()
        url = str(self._setting_entries["url"].get()).strip()
        context_raw = str(self._setting_entries["context"].get()).strip()
        if not url.startswith(("http://", "https://")):
            raise ValueError("Base URL 需要以 https:// 或 http:// 开头")
        try:
            context = int(context_raw)
        except ValueError as exc:
            raise ValueError("上下文上限需要是整数") from exc
        if context < 1000 or context > 2_000_000:
            raise ValueError("上下文上限应在 1,000 到 2,000,000 之间")
        return {
            "api_key": key,
            "base_url": url.rstrip("/"),
            "model": self._settings_model,
            "context_limit": context,
            "refresh_minutes": self._settings_refresh,
            "always_on_top": bool(self._settings_toggles["always_on_top"]),
            "sound": bool(self._settings_toggles["sound"]),
            "reduce_motion": bool(self._settings_toggles["reduce_motion"]),
            "auto_start": bool(self._settings_toggles["auto_start"]),
        }

    def _save_settings(self) -> None:
        try:
            values = self._collect_settings()
        except ValueError as exc:
            self.set_settings_status(str(exc), error=True)
            return
        self.app.apply_settings(values)

    def _test_settings(self) -> None:
        try:
            values = self._collect_settings()
        except ValueError as exc:
            self.set_settings_status(str(exc), error=True)
            return
        self.set_settings_status("正在测试连接…", color=theme.CYAN)
        self.app.test_connection(values["api_key"], values["base_url"])

    def set_settings_status(
        self, text: str, *, error: bool = False, color: str | None = None
    ) -> None:
        if not hasattr(self, "_settings_status"):
            return
        try:
            self.canvas.itemconfigure(
                self._settings_status,
                text=text,
                fill=theme.RED if error else (color or theme.MINT),
            )
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # 状态 / 生命周期
    # ------------------------------------------------------------------

    def _update_chrome(self) -> None:
        if not self._alive:
            return
        app = self.app
        if app.demo:
            mode = "DEMO"
            color = theme.CYAN
        elif app.balance_error:
            mode = "ERROR"
            color = theme.RED
        else:
            mode = "LIVE"
            color = theme.MINT
        try:
            self.canvas.itemconfigure(self._mode_text, text=mode, fill=color)
            self.canvas.itemconfigure(self._title_dot, fill=color)
            model = str(app.cfg.get("model") or "deepseek-reasoner")
            subtitle = (
                f"演示模式 · {model}"
                if app.demo
                else f"已连接 API · {model}"
            )
            if app.busy:
                subtitle = "DeepSeek 正在思考…" if not app.output else "DeepSeek 正在输出…"
            self.canvas.itemconfigure(self._subtitle_id, text=subtitle)
        except tk.TclError:
            pass

    def refresh_all(self) -> None:
        self._update_chrome()
        if self.page == "live":
            self.update_live()
        elif self.page == "stats":
            # 有新请求时才重建，避免每帧重建。
            pass

    def show(self, page: str | None = None, *, raise_window: bool = True) -> None:
        if page:
            self.switch_page(page)
        elif self.page in ("stats", "settings"):
            self.switch_page(self.page)
        elif self.page == "live":
            self.update_live()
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

    def apply_settings(self) -> None:
        self.set_topmost(bool(self.app.cfg.get("always_on_top")))
        self.switch_page(self.page)

    def destroy(self) -> None:
        self._alive = False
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
