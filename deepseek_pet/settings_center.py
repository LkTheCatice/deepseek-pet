"""Unified settings center.

One window, nine categories.  Advanced feature consoles (Bilibili run/report,
storyboard viewer) are opened from inside the relevant category instead of
being separate top-level entries from the pet menu.
"""

from __future__ import annotations

import base64
import io
import os
import queue
import subprocess
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import TYPE_CHECKING, Callable

from PIL import Image, ImageTk

from . import __version__, accounts, cache_paths, napcat_setup, qq_login, video_profiles
from .bili_guard import BiliGuard
from .paths import home_dir
from .persona import PersonaStore
from .qq_ui import QQContactsDialog, QQTrustDialog

if TYPE_CHECKING:
    from .application import PetApp

BG = "#F5FAFC"
CARD = "#FFFFFF"
CONTROL_W = 240   # 右侧控件列的统一宽度：左边缘对齐，右边不忽长忽短
TEXT = "#243C45"
MUTED = "#718891"
ACCENT = "#0E8FA8"
BORDER = "#DCEAEF"

class Switch(tk.Canvas):
    """Small game-settings style toggle."""

    def __init__(self, parent: tk.Widget, variable: tk.BooleanVar) -> None:
        super().__init__(
            parent, width=48, height=26, bg=CARD, highlightthickness=0,
            bd=0, cursor="hand2",
        )
        self.variable = variable
        self.bind("<Button-1>", self._toggle)
        self.variable.trace_add("write", lambda *_args: self._draw())
        self._draw()

    def _toggle(self, _event=None) -> None:
        self.variable.set(not bool(self.variable.get()))

    def _draw(self) -> None:
        self.delete("all")
        on = bool(self.variable.get())
        track = ACCENT if on else "#D9E7EC"
        self.create_oval(2, 4, 22, 24, fill=track, outline=track)
        self.create_oval(26, 4, 46, 24, fill=track, outline=track)
        self.create_rectangle(12, 4, 36, 24, fill=track, outline=track)
        x = 28 if on else 4
        self.create_oval(x, 6, x + 18, 22, fill="#FFFFFF", outline="#FFFFFF")


CATEGORIES = [
    ("general", "常规", "启动、接入 AstrBot、版本"),
    ("appearance", "外观与无障碍", "名字、大小、动画、气泡"),
    ("sound", "声音与通知", "提醒音与提示"),
    ("chat", "对话与记忆", "由 AstrBot 代理；这里只留桌宠这边的少量设置"),
    ("models", "AstrBot 与模型", "AstrBot 连接、视觉模型、DSH / API"),
    ("fun", "娱乐", "刷B站、看视频、QQ"),
    ("data", "数据与统计", "余额、消耗、价格"),
    ("advanced", "隐私与高级", "数据目录、诊断、重置"),
]


def open_settings_center(app: "PetApp") -> None:
    existing = getattr(app, "_settings_window", None)
    if existing is not None:
        try:
            existing.lift()
            return
        except tk.TclError:
            pass
    SettingsCenter(app)


class SettingsCenter:
    def __init__(self, app: "PetApp") -> None:
        self.app = app
        self.win = tk.Toplevel(app.root)
        self.win.title("设置")
        self.win.geometry("960x760")
        self.win.minsize(820, 620)
        self.win.configure(bg=BG)
        app._settings_window = self.win
        app._settings_center = self
        self._memory_fill = None
        for name, size in (
            ("TkDefaultFont", 11),
            ("TkTextFont", 11),
            ("TkMenuFont", 11),
            ("TkHeadingFont", 11),
        ):
            try:
                tkfont.nametofont(name).configure(size=size)
            except tk.TclError:
                pass
        self._style()
        self._build()
        self.show("general")

    def _style(self) -> None:
        style = ttk.Style(self.win)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=TEXT)
        style.configure("Muted.TLabel", background=BG, foreground=MUTED)
        style.configure("Card.TLabel", background=CARD, foreground=TEXT)
        style.configure("CardMuted.TLabel", background=CARD, foreground=MUTED)
        style.configure("Title.TLabel", background=BG, foreground=TEXT,
                        font=("Microsoft YaHei UI", 18, "bold"))
        style.configure("TCheckbutton", background=CARD, foreground=TEXT)

    def _build(self) -> None:
        shell = tk.Frame(self.win, bg=BG)
        shell.pack(fill="both", expand=True)

        sidebar = tk.Frame(shell, bg="#EAF4F7", width=215)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        tk.Label(sidebar, text="设置", bg="#EAF4F7", fg=TEXT,
                 font=("Microsoft YaHei UI", 20, "bold"), anchor="w").pack(
            fill="x", padx=18, pady=(18, 4))
        tk.Label(sidebar, text="桌宠与娱乐", bg="#EAF4F7", fg=MUTED,
                 font=("Microsoft YaHei UI", 12), anchor="w").pack(fill="x", padx=18, pady=(0, 14))
        self.nav: dict[str, tk.Button] = {}
        for key, label, _desc in CATEGORIES:
            button = tk.Button(
                sidebar, text=label, anchor="w", bd=0, relief="flat",
                bg="#EAF4F7", fg=TEXT, activebackground="#D7EEF3",
                activeforeground=ACCENT, font=("Microsoft YaHei UI", 11),
                padx=18, pady=9, cursor="hand2",
                command=lambda k=key: self.show(k),
            )
            button.pack(fill="x", padx=8, pady=2)
            self.nav[key] = button

        body = tk.Frame(shell, bg=BG)
        body.pack(side="left", fill="both", expand=True, padx=14, pady=12)
        self.title = tk.Label(body, text="", bg=BG, fg=TEXT,
                              font=("Microsoft YaHei UI", 18, "bold"), anchor="w")
        self.title.pack(fill="x")
        self.subtitle = tk.Label(body, text="", bg=BG, fg=MUTED,
                                 font=("Microsoft YaHei UI", 11), anchor="w")
        self.subtitle.pack(fill="x", pady=(2, 10))
        self.content_canvas = tk.Canvas(body, bg=BG, highlightthickness=0)
        self.content_scroll = ttk.Scrollbar(body, orient="vertical", command=self.content_canvas.yview)
        self.content_canvas.configure(yscrollcommand=self.content_scroll.set)
        self.content_scroll.pack(side="right", fill="y")
        self.content_canvas.pack(side="left", fill="both", expand=True)
        self.content = tk.Frame(self.content_canvas, bg=BG)
        self._content_window = self.content_canvas.create_window(
            (0, 0), window=self.content, anchor="nw"
        )
        self.content.bind(
            "<Configure>",
            lambda _e: self.content_canvas.configure(scrollregion=self.content_canvas.bbox("all")),
        )
        self.content_canvas.bind(
            "<Configure>",
            lambda e: self.content_canvas.itemconfigure(self._content_window, width=e.width),
        )
        self.content_canvas.bind_all("<MouseWheel>", self._scroll, add="+")

        footer = tk.Frame(self.win, bg=BG)
        footer.pack(fill="x", padx=20, pady=(0, 12))
        tk.Label(footer, text="设置保存在本机；需要重启的功能会单独提示。",
                 bg=BG, fg=MUTED, font=("Microsoft YaHei UI", 11)).pack(side="left")
        ttk.Button(footer, text="关闭", command=self.close).pack(side="right")

    def show(self, key: str) -> None:
        # 换页会把旧控件销毁，记忆页 / QQ 页的回调要一起清掉，免得对着死 widget 刷新。
        self._memory_fill = None
        self._qq_refresh = None
        self._qq_alive = False
        for name, button in self.nav.items():
            button.configure(bg="#D7EEF3" if name == key else "#EAF4F7",
                             fg=ACCENT if name == key else TEXT)
        meta = next(item for item in CATEGORIES if item[0] == key)
        self.title.configure(text=meta[1])
        self.subtitle.configure(text=meta[2])
        for child in self.content.winfo_children():
            child.destroy()
        page = tk.Frame(self.content, bg=BG)
        page.pack(fill="both", expand=True)
        builder = getattr(self, f"page_{key}")
        builder(page)
        self.content_canvas.yview_moveto(0)

    def _scroll(self, event: tk.Event) -> None:
        try:
            self.content_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
        except tk.TclError:
            pass

    # ---------- building blocks ----------

    def card(self, parent: tk.Widget, title: str, desc: str = "") -> tk.Frame:
        outer = tk.Frame(parent, bg=CARD, highlightbackground=BORDER,
                         highlightthickness=1, bd=0)
        outer.pack(fill="x", pady=(0, 10))
        head = tk.Frame(outer, bg=CARD)
        head.pack(fill="x", padx=16, pady=(12, 4))
        tk.Label(head, text=title, bg=CARD, fg=TEXT,
                 font=("Microsoft YaHei UI", 13, "bold"), anchor="w").pack(fill="x")
        if desc:
            tk.Label(head, text=desc, bg=CARD, fg=MUTED, anchor="w",
                     font=("Microsoft YaHei UI", 11), justify="left",
                     wraplength=620).pack(fill="x", pady=(2, 0))
        return outer

    def row(self, parent: tk.Widget, title: str, desc: str,
            control_factory: Callable[[tk.Widget], tk.Widget]) -> None:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x", padx=16, pady=6)
        row.grid_columnconfigure(0, weight=1)
        row.grid_columnconfigure(1, minsize=CONTROL_W, weight=0)
        left = tk.Frame(row, bg=CARD)
        left.grid(row=0, column=0, sticky="w")
        tk.Label(left, text=title, bg=CARD, fg=TEXT, anchor="w",
                 font=("Microsoft YaHei UI", 12)).pack(fill="x")
        if desc:
            tk.Label(left, text=desc, bg=CARD, fg=MUTED, anchor="w",
                     font=("Microsoft YaHei UI", 11), wraplength=500,
                     justify="left").pack(fill="x")
        # 固定宽度的容器：不管里面是 8 个字的端口框还是 26 个字的 Token 框，
        # 左边缘都对齐在同一列上，右边也不会忽长忽短。
        holder = tk.Frame(row, bg=CARD, width=CONTROL_W, height=30)
        holder.grid(row=0, column=1, sticky="w", padx=(16, 0))
        holder.pack_propagate(False)
        control = control_factory(holder)
        if isinstance(control, Switch):
            control.pack(side="left")
        else:
            control.pack(side="left", fill="x", expand=True)

    def check(self, parent: tk.Widget, title: str, desc: str, variable: tk.BooleanVar) -> None:
        self.row(parent, title, desc, lambda row: Switch(row, variable))

    def entry(self, parent: tk.Widget, title: str, desc: str, variable: tk.StringVar,
              width: int = 24) -> None:
        self.row(parent, title, desc,
                 lambda row: ttk.Entry(
                     row, textvariable=variable, width=width,
                     font=("Microsoft YaHei UI", 11),
                 ))

    def save_button(self, page: tk.Widget, command: Callable[[], None], label: str = "保存本页") -> None:
        box = tk.Frame(page, bg=BG)
        box.pack(fill="x", pady=(4, 10))
        ttk.Button(box, text=label, command=command).pack(side="right")

    # ---------- pages ----------

    def page_general(self, page: tk.Frame) -> None:
        auto = tk.BooleanVar(value=self.app.cfg.get("auto_start") or False)
        card = self.card(page, "启动与关闭", "控制桌宠是否随 Windows 启动。")
        self.check(card, "开机自动启动", "登录 Windows 后自动启动桌宠。", auto)
        info = self.card(page, "版本", "当前运行版本与组件来源。")
        self.row(info, "DeepSeek 小蓝鱼", "桌宠外壳与娱乐功能的本地版本。",
                 lambda row: tk.Label(row, text=__version__, bg=CARD, fg=MUTED))

        def save() -> None:
            from . import startup
            ok, error = startup.set_enabled(bool(auto.get()))
            if not ok:
                messagebox.showerror("设置", error or "开机启动设置失败", parent=self.win)
                return
            self.app.cfg.set("auto_start", bool(auto.get()))
            messagebox.showinfo("设置", "已保存。", parent=self.win)

        self.save_button(page, save)

    def page_appearance(self, page: tk.Frame) -> None:
        name = tk.StringVar(value=str(self.app.cfg.get("pet_name") or "澜澜"))
        scale = tk.StringVar(value=str(self.app.cfg.get("pet_scale") or 1.0))
        top = tk.BooleanVar(value=bool(self.app.cfg.get("always_on_top")))
        motion = tk.BooleanVar(value=bool(self.app.cfg.get("reduce_motion")))
        c = self.card(page, "桌宠外观", "名字、大小与窗口行为。")
        self.entry(c, "桌宠名字", "显示在气泡和面板里的称呼。", name, 18)
        self.row(c, "桌宠大小", "0.8 / 1.0 / 1.25；只影响桌宠窗口，不改变素材。",
                 lambda row: ttk.Combobox(row, textvariable=scale, values=("0.8", "1.0", "1.25"), width=8, state="readonly"))
        self.check(c, "始终置顶", "关闭后允许被其他窗口盖住。", top)
        self.check(c, "减少动画", "降低漂浮和互动频率，更省电。", motion)

        b = self.card(page, "气泡", "桌宠气泡的停留与频率，单位秒。")
        bubble = {}
        for key, title, desc in (
            ("bubble_status_seconds", "点击后停留", "点一下桌宠后气泡保留多久。"),
            ("bubble_chat_seconds", "聊天内容回落", "对话内容显示多久后回到状态。"),
            ("bubble_event_interval", "事件气泡间隔", "两次事件提醒的最小间隔。"),
            ("bubble_event_seconds", "事件气泡停留", "事件气泡显示时长。"),
        ):
            var = tk.StringVar(value=str(self.app.cfg.get(key)))
            bubble[key] = var
            self.entry(b, title, desc, var, 10)

        def save() -> None:
            n = " ".join(name.get().split())[:12] or "澜澜"
            self.app.cfg.set("pet_name", n)
            try:
                self.app.set_pet_scale(float(scale.get()))
            except ValueError:
                pass
            self.app.set_topmost(bool(top.get()))
            self.app.cfg.set("reduce_motion", bool(motion.get()))
            for key, var in bubble.items():
                try:
                    self.app.cfg.set(key, max(0.5, float(var.get())))
                except ValueError:
                    pass
            self.app.compose_pet_message()
            messagebox.showinfo("设置", "外观设置已保存。", parent=self.win)

        self.save_button(page, save)

    def page_sound(self, page: tk.Frame) -> None:
        sound = tk.BooleanVar(value=bool(self.app.cfg.get("sound")))
        c = self.card(page, "提醒音", "DSH 需要确认或讨论方案时响一声。")
        self.check(c, "启用提醒音", "关闭后不播放系统提示音。", sound)

        def save() -> None:
            self.app.cfg.set("sound", bool(sound.get()))
            messagebox.showinfo("设置", "声音设置已保存。", parent=self.win)

        self.save_button(page, save)

    def page_dsh(self, page: tk.Frame) -> None:
        cfg = self.app.cfg
        source = tk.StringVar(value=str(cfg.get("data_source") or "dsh"))
        model = tk.StringVar(value=str(cfg.get("model") or "deepseek-chat"))
        base = tk.StringVar(value=cfg.base_url())
        key = tk.StringVar(value="")
        context = tk.StringVar(value=str(cfg.get("context_limit") or 128000))
        max_tokens = tk.StringVar(value=str(cfg.get("max_tokens") or 700))
        temp = tk.StringVar(value=str(cfg.get("temperature") or 0.7))
        refresh = tk.StringVar(value=str(cfg.get("refresh_minutes") or 5))

        c = self.card(page, "数据源", "dsh：走本机桥接；api：直连 DeepSeek；shim：走本机中转（和 AstrBot 同一个模型）。")
        self.row(c, "当前数据源", "DSH 优先用于余额、状态和刷B站联动；shim 走 63661 中转。",
                 lambda row: ttk.Combobox(row, textvariable=source, values=("dsh", "api", "shim"), state="readonly", width=10))
        shim_url = tk.StringVar(value=str(cfg.get("shim_url") or "http://127.0.0.1:63661"))
        self.entry(c, "中转地址", "数据源选 shim 时用它，默认 http://127.0.0.1:63661。", shim_url, 30)
        engine_var = tk.StringVar(value=str(cfg.get("chat_engine") or ""))
        self.row(c, "对话用哪个模型", "留空=跟随数据源。想只把对话换成新模型、余额仍走 DSH 时选 shim。",
                 lambda row: ttk.Combobox(row, textvariable=engine_var, values=("", "dsh", "api", "shim"),
                                          state="readonly", width=10))
        self.entry(c, "API Base URL", "仅在 API 模式下使用。", base, 34)
        self.entry(c, "API Key", "留空表示不修改；使用 Windows DPAPI 保存。", key, 34)
        self.entry(c, "模型", "例如 deepseek-chat 或 deepseek-reasoner。", model, 24)

        p = self.card(page, "生成参数", "影响输出长度、随机性和上下文预算。")
        self.entry(p, "上下文上限", "用于面板显示和上下文估算。", context, 10)
        self.entry(p, "最大输出", "单次回答的最大 token 数。", max_tokens, 10)
        self.entry(p, "温度", "0–2，越大越发散。", temp, 8)
        self.entry(p, "余额刷新间隔（分钟）", "API 模式下的余额刷新周期。", refresh, 8)

        # ---- 看图：文本模型不看图，用视觉模型把图描述成文字 ----
        v = self.card(
            page, "看图（视觉模型）",
            "QQ 里收到的图和表情包，先由这个视觉模型描述成文字，再交给对话模型。"
            "任何 OpenAI 兼容的视觉接口都行（DashScope qwen-vl / 智谱 GLM-4V / Gemini / OneAPI）。",
        )
        vision_on = tk.BooleanVar(value=bool(cfg.get("vision_enabled", False)))
        self.check(v, "启用看图", "关掉时只做本地 OCR（只能读图里的文字）。", vision_on)
        vision_base = tk.StringVar(value=str(cfg.get("vision_base_url") or "https://dashscope.aliyuncs.com/compatible-mode/v1"))
        vision_key = tk.StringVar(value=str(cfg.get("vision_api_key") or ""))
        vision_model = tk.StringVar(value=str(cfg.get("vision_model") or "qwen3.8-flash"))
        vision_prompt = tk.StringVar(value=str(cfg.get("vision_prompt") or ""))
        self.entry(v, "接口地址", "到 /v1 为止，程序会自己拼 /chat/completions。", vision_base, 44)
        self.entry(v, "API Key", "视觉模型这一家的 key（可能和对话模型不是同一个）。", vision_key, 34)
        self.entry(v, "模型名", "性价比首选 qwen3.8-flash；要更强用 qwen3.7-plus / qwen3.8-max；智谱用 glm-4v-plus。", vision_model, 26)
        self.entry(v, "提示词（可空）", "留空用默认：描述画面 + 文字 + 表情包想表达的情绪。", vision_prompt, 40)
        vbox = tk.Frame(v, bg=CARD)
        vbox.pack(fill="x", padx=16, pady=(2, 10))
        vstate = tk.StringVar(value="")

        def test_vision() -> None:
            cfg.update({
                "vision_enabled": bool(vision_on.get()),
                "vision_base_url": vision_base.get().strip(),
                "vision_api_key": vision_key.get().strip(),
                "vision_model": vision_model.get().strip(),
                "vision_prompt": vision_prompt.get().strip(),
            })
            vstate.set("正在试…")
            self.win.update_idletasks()

            def work() -> None:
                ok, msg = self.app.vision_test()

                def done() -> None:
                    vstate.set(("✅ " if ok else "❌ ") + msg)

                try:
                    self.win.after(0, done)
                except Exception:
                    pass

            import threading

            threading.Thread(target=work, daemon=True, name="vision-test").start()

        ttk.Button(vbox, text="试一下", command=test_vision).pack(side="left")
        tk.Label(vbox, textvariable=vstate, bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 11)).pack(side="left", padx=10)
        bridge_on = tk.BooleanVar(value=bool(cfg.get("vision_bridge_enabled", True)))
        bridge_port = tk.StringVar(value=str(cfg.get("vision_bridge_port") or 63662))
        self.check(v, "开本机看图接口",
                   "在 127.0.0.1 上开一个 OpenAI 兼容接口，AstrBot 之类指过来就能复用这个视觉模型。",
                   bridge_on)
        self.entry(v, "看图接口端口", "默认 63662；AstrBot 里填 http://127.0.0.1:63662/v1。",
                   bridge_port, 8)
        bridge_now = getattr(self.app, "vision_bridge", None)
        tk.Label(v, text=("现在：" + bridge_now.url + " 在跑" if getattr(bridge_now, "running", False)
                          else "现在：接口没开（视觉模型没配好时也不会开）"),
                 bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 11), anchor="w",
                 justify="left", wraplength=600).pack(fill="x", padx=16, pady=(0, 8))

        status = tk.Label(page, text="", bg=BG, fg=MUTED, anchor="w")
        status.pack(fill="x", pady=(0, 8))
        if getattr(self.app, "bridge_connected", False):
            status.configure(text=f"DSH 桥接已连接 · 端口 {getattr(self.app, 'bridge_client', None) and self.app.bridge_client.port}")
        else:
            status.configure(text="DSH 桥接未连接；DSH 模式下会显示未同步。")

        def save() -> None:
            try:
                cfg.update({
                    "data_source": source.get(),
                    "base_url": base.get().strip() or "https://api.deepseek.com",
                    "model": model.get().strip() or "deepseek-chat",
                    "context_limit": max(1000, int(context.get())),
                    "max_tokens": max(1, int(max_tokens.get())),
                    "temperature": max(0.0, min(2.0, float(temp.get()))),
                    "refresh_minutes": max(1, int(refresh.get())),
                    "shim_url": shim_url.get().strip() or "http://127.0.0.1:63661",
                    "chat_engine": engine_var.get().strip(),
                    "vision_enabled": bool(vision_on.get()),
                    "vision_base_url": vision_base.get().strip(),
                    "vision_api_key": vision_key.get().strip(),
                    "vision_model": vision_model.get().strip(),
                    "vision_prompt": vision_prompt.get().strip(),
                    "vision_bridge_enabled": bool(bridge_on.get()),
                    "vision_bridge_port": max(1024, min(65535, int(bridge_port.get() or 63662))),
                })
                if key.get().strip():
                    cfg.set_api_key(key.get().strip())
            except ValueError:
                messagebox.showerror("设置", "数字参数格式不正确", parent=self.win)
                return
            self.app.demo = not bool(cfg.api_key())
            try:
                self.app.vision_bridge_apply()
            except Exception:
                pass
            self.app.refresh_balance(manual=True)
            self.app.compose_pet_message()
            messagebox.showinfo("设置", "DSH 与模型设置已保存。", parent=self.win)

        self.save_button(page, save)

    def page_astrbot(self, page: tk.Frame) -> None:
        cfg = self.app.cfg
        enabled = tk.BooleanVar(value=bool(cfg.get("astrbot_enabled", False)))
        url = tk.StringVar(value=str(cfg.get("astrbot_url") or "http://127.0.0.1:6185"))
        api_key = tk.StringVar(value=str(cfg.get("astrbot_api_key") or ""))
        user = tk.StringVar(value=str(cfg.get("astrbot_username") or "pet"))
        root = tk.StringVar(value=str(cfg.get("astrbot_dir") or "D:/AstrBot"))

        onboard = self.card(
            page, "接入 AstrBot",
            "QQ 与对话都交给 AstrBot（本机另一套机器人框架）。第一次用：先下载安装，再点「一键接入」。",
        )
        onboard_state = tk.StringVar(value="正在检查…")
        tk.Label(onboard, textvariable=onboard_state, bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 11), anchor="w", justify="left",
                 wraplength=700).pack(fill="x", padx=16, pady=(0, 6))

        def refresh_onboard() -> None:
            try:
                info = self.app.astrbot_status()
            except Exception as exc:  # noqa: BLE001
                onboard_state.set(f"检查失败：{exc}")
                return
            root = Path(str(self.app.cfg.get("astrbot_dir") or "D:/AstrBot"))
            has_exe = (root / "venv312" / "Scripts" / "astrbot.exe").is_file()
            onboard_state.set("｜".join([
                f"安装目录：{root}" + ("（已装）" if has_exe else "（没找到 venv312）"),
                "状态：" + ("在运行" if info.get("running") else "没在运行"),
                "QQ 绑定：" + ("NapCat 已指向 AstrBot" if self.app.qq_link_ok() else "还没接上"),
            ]))

        self.entry(onboard, "安装目录", "含 venv312 的 AstrBot 根目录；下载解压后填这里。", root, 30)

        def open_download() -> None:
            import webbrowser

            webbrowser.open("https://astrbot.app/")

        def run_onboard() -> None:
            self.app.cfg.set("astrbot_dir", root.get().strip() or "D:/AstrBot")
            onboard_state.set("正在接入：写配置 → 启动 AstrBot → 把 NapCat 指过去…")

            def work() -> None:
                ok, message = self.app.astrbot_onboard()

                def done() -> None:
                    onboard_state.set(message)
                    if ok:
                        messagebox.showinfo("接入 AstrBot", message, parent=self.win)

                try:
                    self.win.after(0, done)
                except Exception:
                    pass

            import threading

            threading.Thread(target=work, daemon=True, name="astrbot-onboard").start()

        row = tk.Frame(onboard, bg=CARD)
        row.pack(fill="x", padx=16, pady=(0, 10))
        ttk.Button(row, text="下载 AstrBot", command=open_download).pack(side="left")
        ttk.Button(row, text="一键接入", command=run_onboard).pack(side="left", padx=8)
        ttk.Button(row, text="刷新状态", command=refresh_onboard).pack(side="left")
        refresh_onboard()


        conn = self.card(
            page, "连接",
            "AstrBot 是本机另一套机器人框架（默认 6185 面板）。接上以后，"
            "桌宠的对话可以交给它，QQ 那边也可以由它的插件接管。",
        )
        self.check(conn, "对话交给 AstrBot", "关掉时仍走 DSH / API。", enabled)
        sync_persona = tk.BooleanVar(value=bool(cfg.get("astrbot_sync_persona", True)))
        self.check(conn, "人格与最近对话一起发过去",
                   "打开后，桌宠的人设和最近几轮会拼在消息前面，切过去说话风格不变。",
                   sync_persona)
        self.entry(conn, "面板地址", "默认 http://127.0.0.1:6185。", url, 32)
        self.entry(conn, "API Key", "AstrBot 面板 → API Keys 里创建，勾上 chat 和 im。", api_key, 34)
        self.entry(conn, "对话用户名", "AstrBot 里给桌宠用的 WebChat 身份名。", user, 18)
        bridge = tk.BooleanVar(value=bool(cfg.get("astrbot_bridge_enabled", False)))
        bridge_qq = tk.StringVar(value=str(cfg.get("astrbot_bridge_qq") or ""))
        self.check(conn, "把 QQ 最近对话带给面板",
                   "打开后，桌宠「对话」页会先读 QQ 私聊最近几轮，作为上下文（只读，不写回 QQ）。",
                   bridge)
        self.entry(conn, "桥接 QQ 号", "要读取的 QQ 号（你自己的号）。留空则不同步。", bridge_qq, 18)
        web_search = tk.BooleanVar(value=bool(cfg.get("astrbot_web_search_enabled", True)))
        self.check(conn, "让面板能联网查资料",
                   "问「查一下/搜一下」时，桌宠会先用 AstrBot 里配的搜索接口查一遍，再把资料附给模型。",
                   web_search)

        status = tk.StringVar(value="正在检查…")
        box = tk.Frame(page, bg=BG)
        box.pack(fill="x", pady=(0, 8))
        tk.Label(box, textvariable=status, bg=BG, fg=MUTED,
                 font=("Microsoft YaHei UI", 10), anchor="w", justify="left",
                 wraplength=760).pack(fill="x", padx=4)

        def refresh() -> None:
            info = self.app.astrbot_status()
            state = "运行中" if info.get("running") else "未运行"
            status.set(f"{state} · {info.get('url')}（端口 {info.get('port')}）")

        def test() -> None:
            self.app.cfg.update({"astrbot_url": url.get().strip(),
                                 "astrbot_api_key": api_key.get().strip(),
                                 "astrbot_username": user.get().strip() or "pet"})
            ok, msg = self.app.astrbot_test()
            messagebox.showinfo("AstrBot", msg, parent=self.win)
            refresh()

        def start() -> None:
            self.app.cfg.update({"astrbot_dir": root.get().strip() or "D:/AstrBot"})
            ok, msg = self.app.astrbot_start()
            messagebox.showinfo("AstrBot", msg, parent=self.win)
            try:
                self.win.after(1500, refresh)
            except tk.TclError:
                pass

        def stop() -> None:
            ok, msg = self.app.astrbot_stop()
            messagebox.showinfo("AstrBot", msg, parent=self.win)
            try:
                self.win.after(800, refresh)
            except tk.TclError:
                pass

        actions = tk.Frame(page, bg=BG)
        actions.pack(fill="x", pady=(0, 8))
        ttk.Button(actions, text="测试连接", command=test).pack(side="left")
        ttk.Button(actions, text="启动 AstrBot", command=start).pack(side="left", padx=6)
        ttk.Button(actions, text="停止", command=stop).pack(side="left")
        ttk.Button(actions, text="打开面板", command=self.app.astrbot_open_panel).pack(side="left", padx=6)
        ttk.Button(actions, text="刷新状态", command=refresh).pack(side="left")

        hint = tk.Label(
            page,
            text=(
                "说明：AstrBot 的聊天接口要它自己配好模型提供商（面板 → 服务提供商）。\n"
                "QQ 侧如果交给 AstrBot，它的 aiocqhttp 默认也用 6199，和桌宠的 QQ 通道冲突，"
                "两个只能留一个或错开端口。"
            ),
            bg=BG, fg=MUTED, font=("Microsoft YaHei UI", 10),
            anchor="w", justify="left", wraplength=760,
        )
        hint.pack(fill="x", pady=(0, 8))

        def save() -> None:
            cfg.update({
                "astrbot_enabled": bool(enabled.get()),
                "astrbot_url": url.get().strip() or "http://127.0.0.1:6185",
                "astrbot_api_key": api_key.get().strip(),
                "astrbot_username": user.get().strip() or "pet",
                "astrbot_dir": root.get().strip() or "D:/AstrBot",
            "astrbot_sync_persona": bool(sync_persona.get()),
            })
            messagebox.showinfo("设置", "AstrBot 联动设置已保存。", parent=self.win)

        self.save_button(page, save)
        refresh()

    def page_fun(self, page: tk.Frame) -> None:
        notebook = ttk.Notebook(page)
        notebook.pack(fill="both", expand=True)
        bili = tk.Frame(notebook, bg=BG)
        video = tk.Frame(notebook, bg=BG)
        notebook.add(bili, text=" 刷B站 ")
        notebook.add(video, text=" 看视频 ")

        guard = BiliGuard()
        settings = guard.settings
        values = {}

        # ---- B站账号：二维码在设置里生成，不依赖 DSH 的 Web 会话 ----
        account_card = self.card(bili, "B站账号", "手机扫码登录；只读刷B站，不发送评论/弹幕/私信。")
        account_status = tk.StringVar(value="")
        account_label = tk.Label(
            account_card, textvariable=account_status, bg=CARD, fg=TEXT,
            font=("Microsoft YaHei UI", 11), anchor="w",
        )
        account_label.pack(fill="x", padx=16, pady=(0, 4))
        login_hint = tk.Label(
            account_card,
            text="手机 B站 → 我的 → 扫一扫；确认时选「记住我 / 长期」。二维码约 180 秒有效。",
            bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 11), anchor="w",
            justify="left", wraplength=760,
        )
        login_hint.pack(fill="x", padx=16, pady=(0, 6))
        qr_label = tk.Label(account_card, bg=CARD)
        self._bili_qr_photo = None
        login_row = tk.Frame(account_card, bg=CARD)
        login_row.pack(fill="x", padx=16, pady=(0, 10))
        login_button = ttk.Button(login_row, text="扫码登录 / 重新生成二维码")
        login_button.pack(side="left")

        def bili_logout_clicked() -> None:
            info = accounts.status().get("bilibili") or {}
            if not info.get("signed_in"):
                messagebox.showinfo("B站", "现在本来就没登录。", parent=self.win)
                return
            if not messagebox.askyesno(
                "退出 B站登录",
                "退出后凭证会被备份并清空，下一轮刷B站会要求重新扫码。\n"
                "想换号的话：退出 → 扫码登录 → 用另一个账号扫。\n\n确定退出？",
                parent=self.win,
            ):
                return
            ok, message = self.app.bili_logout()
            set_account_status()
            if ok:
                account_status.set(message)
                messagebox.showinfo("B站", message + "\n\n如果 DSH 正在运行，它可能还握着旧会话，必要时重启 DSH。", parent=self.win)
            else:
                messagebox.showerror("B站", message, parent=self.win)

        logout_button = ttk.Button(login_row, text="退出登录", command=bili_logout_clicked)
        logout_button.pack(side="left", padx=6)

        def set_account_status() -> None:
            info = accounts.status().get("bilibili") or {}
            if info.get("signed_in"):
                account_status.set("已登录 B站（凭证由插件保存；接口只返回状态）")
                account_label.configure(fg=ACCENT)
            else:
                account_status.set("未登录 B站；扫码后下一轮刷B站会自动使用该账号")
                account_label.configure(fg=MUTED)

        def on_login_result(result: dict) -> None:
            try:
                if not self.win.winfo_exists() or not account_status.get():
                    return
            except Exception:
                return
            status = str(result.get("status") or "")
            message = str(result.get("message") or "")
            if status == "qrcode_ready":
                data = str(result.get("qrcode_image") or "")
                try:
                    raw = base64.b64decode(data.split(",", 1)[-1])
                    image = Image.open(io.BytesIO(raw))
                    image.thumbnail((220, 220), Image.Resampling.LANCZOS)
                    self._bili_qr_photo = ImageTk.PhotoImage(image)
                    qr_label.configure(image=self._bili_qr_photo, text="")
                    qr_label.pack(padx=16, pady=(0, 6))
                except Exception as exc:
                    login_hint.configure(text=f"二维码图片解码失败：{exc}", fg="#B65C5C")
                    return
                account_status.set("等待扫码…")
                login_hint.configure(text="用手机 B站 扫上方二维码；确认时选「记住我 / 长期」。", fg=ACCENT)
            elif status == "scanning":
                account_status.set("已扫码，请在手机上确认登录")
            elif status == "confirming":
                account_status.set("已确认，正在写入凭证…")
            elif status == "done":
                qr_label.pack_forget()
                self._bili_qr_photo = None
                account_status.set("登录成功，凭证已保存")
                login_hint.configure(text="已绑定 B站账号；刷B站会使用该账号读取字幕、评论和画面。", fg=ACCENT)
                set_account_status()
            elif status == "already_logged_in":
                account_status.set("B站已经登录，无需重复扫码")
                set_account_status()
            elif status == "timeout":
                account_status.set("二维码已过期，请重新生成")
                login_hint.configure(text="二维码约 180 秒有效；点击下方按钮重新生成。", fg="#B65C5C")
            elif status in ("error", "no_session", "unknown"):
                account_status.set(f"登录失败：{message or status}")
                login_hint.configure(text="请检查 B站插件依赖和网络后重试。", fg="#B65C5C")
            else:
                account_status.set(message or status)

        def start_login() -> None:
            login_button.configure(state="disabled")
            account_status.set("正在生成二维码…")
            qr_label.pack_forget()
            self._bili_qr_photo = None

            def done(result: dict) -> None:
                on_login_result(result)
                if str(result.get("status") or "") in ("done", "timeout", "error", "already_logged_in"):
                    login_button.configure(state="normal")

            self.app.bili_login.begin(done)

        login_button.configure(command=start_login)
        set_account_status()

        asr_card = self.card(
            bili, "本地转写（ASR）",
            "无字幕视频用本地 faster-whisper 转写；音频不离开本机。",
        )
        asr_state = tk.StringVar(value="")
        asr_label = tk.Label(
            asr_card, textvariable=asr_state, bg=CARD, fg=TEXT,
            font=("Microsoft YaHei UI", 11), anchor="w", justify="left", wraplength=760,
        )
        asr_label.pack(fill="x", padx=16, pady=(0, 4))
        asr_hint = tk.Label(
            asr_card,
            text="约需 1–1.5GB 磁盘；首次下载依赖 + small 模型，CPU int8 运行。",
            bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 10), anchor="w",
        )
        asr_hint.pack(fill="x", padx=16, pady=(0, 4))
        asr_row = tk.Frame(asr_card, bg=CARD)
        asr_row.pack(fill="x", padx=16, pady=(0, 10))
        asr_button = ttk.Button(asr_row, text="安装本地转写")
        asr_button.pack(side="left")

        def refresh_asr() -> None:
            info = self.app.asr_install.status()
            if info["ready"]:
                asr_state.set(f"已就绪 · {info['root']}")
                asr_label.configure(fg=ACCENT)
                asr_button.configure(state="normal", text="已安装 / 重新检查")
            elif info["running"]:
                asr_state.set(str(info["state"].get("message") or "正在安装…"))
                asr_label.configure(fg=ACCENT)
                asr_button.configure(state="disabled", text="安装中…")
            else:
                asr_state.set("未安装；安装后可转写无字幕视频")
                asr_label.configure(fg=MUTED)
                asr_button.configure(state="normal", text="安装本地转写")

        def on_asr(result: dict) -> None:
            try:
                if not self.win.winfo_exists():
                    return
            except Exception:
                return
            status = str(result.get("status") or "")
            if status == "ready":
                asr_state.set("本地 ASR 已就绪；下一轮无字幕视频会自动转写。")
                asr_label.configure(fg=ACCENT)
                asr_button.configure(state="normal", text="已安装 / 重新检查")
                asr_hint.configure(text=f"安装位置：{result.get('root') or ''}", fg=MUTED)
            elif status == "error":
                asr_state.set(f"安装失败：{result.get('message') or '未知错误'}")
                asr_label.configure(fg="#B65C5C")
                asr_button.configure(state="normal", text="重试安装")
                asr_hint.configure(text=f"详细日志在 {Path(self.app.cfg.home_dir) / 'asr' / 'install.log'}", fg=MUTED)
            else:
                asr_state.set(str(result.get("message") or "正在安装…"))
                asr_button.configure(state="disabled", text="安装中…")

        def start_asr() -> None:
            asr_button.configure(state="disabled", text="安装中…")
            asr_state.set("准备安装…")
            self.app.asr_install.begin(on_asr)

        asr_button.configure(command=start_asr)
        refresh_asr()

        def make_profile_box(variable: tk.StringVar):
            def build(row: tk.Widget) -> tk.Widget:
                return ttk.Combobox(
                    row, textvariable=variable, values=video_profiles.labels(),
                    state="readonly", width=8,
                )
            return build
        c = self.card(bili, "余额保护", "余额未同步、低于最低线或预算不足时，刷一轮会被拒绝。")
        for key, title, desc, width in (
            ("min_balance", "最低余额线（元）", "低于这个值，手动和自动都不运行。", 8),
            ("reserve", "保留余额（元）", "永远不花掉这部分余额。", 8),
            ("min_run_budget", "单次最少可用（元）", "剩余预算低于此值则拒绝。", 8),
            ("max_balance_age", "余额最大过期（秒）", "超过这个时间未同步则不运行。", 8),
        ):
            var = tk.StringVar(value=str(settings.get(key)))
            values[key] = var
            self.entry(c, title, desc, var, width)

        manual = self.card(bili, "手动刷", "手动轮数不限；每次只挑几条，仍受预算约束。")
        for key, title, desc in (
            ("manual_per_run_limit", "每轮最多挑", "一次手动运行最多挑几条；轮数不限。"),
            ("manual_budget", "手动娱乐预算（元）", "手动轮单独使用的每日余额预算。"),
            ("manual_cooldown_minutes", "两次间隔（分钟）", "0 表示不冷却；按钮另有 3 秒防连点。"),
        ):
            var = tk.StringVar(value=str(settings.get(key)))
            values[key] = var
            self.entry(manual, title, desc, var, 8)
        manual_profile_var = tk.StringVar(
            value=str(video_profiles.get(str(settings.get("manual_profile") or "standard"))["label"])
        )
        self.row(
            manual, "手动分析档位", "默认标准；最高下载 720p。",
            make_profile_box(manual_profile_var),
        )

        auto = self.card(bili, "自动刷", "自动轮使用独立预算和视频额度，不得与手动额度混用。")
        auto_enabled = tk.BooleanVar(value=bool(settings.get("auto_enabled")))
        self.check(auto, "启用自动刷B站", "由 B站插件按峰谷窗口自动运行。", auto_enabled)
        for key, title, desc in (
            ("auto_daily_video_limit", "每日自动视频上限", "自动轮每天最多记录的视频数。"),
            ("auto_per_run_limit", "每轮自动最多挑", "自动轮单次最多挑几条。"),
            ("auto_budget", "自动娱乐预算（元）", "自动轮单独使用的每日余额预算。"),
        ):
            var = tk.StringVar(value=str(settings.get(key)))
            values[key] = var
            self.entry(auto, title, desc, var, 8)
        auto_profile_var = tk.StringVar(
            value=str(video_profiles.get(str(settings.get("auto_profile") or "saver"))["label"])
        )
        self.row(auto, "自动分析档位", "默认省流；自动轮最高下载 720p。", make_profile_box(auto_profile_var))
        auto_noon = tk.BooleanVar(value=bool(settings.get("auto_noon")))
        auto_night = tk.BooleanVar(value=bool(settings.get("auto_night")))
        self.check(auto, "午间窗口", "12:00–14:00 允许自动运行。", auto_noon)
        self.check(auto, "夜间窗口", "18:00–次日 09:00 允许自动运行。", auto_night)

        text_card = self.card(bili, "关键词与排除词", "每行一条。关键词为空时不会运行。")
        kw = tk.Text(text_card, height=4, wrap="word", relief="flat", bg="#FBFDFE")
        kw.pack(fill="x", padx=16, pady=(0, 8))
        kw.insert("1.0", "\n".join(settings.get("keywords") or []))
        ex = tk.Text(text_card, height=3, wrap="word", relief="flat", bg="#FBFDFE")
        ex.pack(fill="x", padx=16, pady=(0, 10))
        ex.insert("1.0", "\n".join(settings.get("exclude_words") or []))

        locked = self.card(bili, "安全锁定", "评论、弹幕和私信始终关闭；自动刷只影响只读浏览。")
        self.row(locked, "评论 / 弹幕 / 私信", "刷B站只读，不提供发送入口。",
                 lambda row: tk.Label(row, text="已锁定", bg=CARD, fg="#B65C5C"))

        actions = tk.Frame(bili, bg=BG)
        actions.pack(fill="x", pady=(0, 8))
        ttk.Button(actions, text="保存刷B站设置", command=lambda: save_bili()).pack(side="right")
        ttk.Button(actions, text="打开娱乐面板…", command=lambda: self.app.open_dashboard("fun")).pack(side="left")

        v = self.card(video, "看视频", "复用 storyboard：一张分镜图 + 时间码文本。")
        self.row(v, "ASR", "固定关闭，不上传音频。",
                 lambda row: tk.Label(row, text="关闭", bg=CARD, fg=MUTED))
        self.row(v, "Cookies", "默认不读取，先使用匿名可用清晰度。",
                 lambda row: tk.Label(row, text="未配置", bg=CARD, fg=MUTED))
        profile_key = video_profiles.normalize(str(self.app.cfg.get("video_profile") or "standard"))
        profile_var = tk.StringVar(value=str(video_profiles.get(profile_key)["label"]))
        profile_box = None

        def make_profile(row):
            nonlocal profile_box
            profile_box = ttk.Combobox(
                row, textvariable=profile_var, values=video_profiles.labels(),
                state="readonly", width=8,
            )
            profile_box.bind(
                "<<ComboboxSelected>>",
                lambda _e: self.app.cfg.set(
                    "video_profile", video_profiles.key_for_label(profile_var.get())
                ),
            )
            return profile_box

        self.row(v, "分析档位", "极省 / 省流 / 标准 / 深入；最高视频下载 720p。", make_profile)
        self.row(v, "输出缓存", "缓存已迁移到 D 盘；同一链接会复用本地分镜。",
                 lambda row: tk.Label(row, text=str(cache_paths.video_dir()), bg=CARD, fg=MUTED))

        def save_bili() -> None:
            new = dict(guard.settings)
            for key, var in values.items():
                try:
                    new[key] = (
                        float(var.get())
                        if key in {"min_balance", "reserve", "manual_budget", "auto_budget", "min_run_budget"}
                        else int(var.get())
                    )
                except ValueError:
                    messagebox.showerror("设置", f"{key} 不是有效数字", parent=self.win)
                    return
            new["keywords"] = [x.strip() for x in kw.get("1.0", "end").splitlines() if x.strip()]
            new["exclude_words"] = [x.strip() for x in ex.get("1.0", "end").splitlines() if x.strip()]
            new["auto_enabled"] = bool(auto_enabled.get())
            new["auto_noon"] = bool(auto_noon.get())
            new["auto_night"] = bool(auto_night.get())
            new["manual_profile"] = video_profiles.key_for_label(manual_profile_var.get())
            new["auto_profile"] = video_profiles.key_for_label(auto_profile_var.get())
            guard.save_settings(new)
            self.app.bili_guard = BiliGuard()
            messagebox.showinfo("设置", "刷B站设置已保存。", parent=self.win)

        ttk.Button(
            video, text="在娱乐面板打开看视频…",
            command=lambda: (self.app.open_dashboard("fun"), self.app.dashboard.show_fun_video()),
        ).pack(anchor="w", padx=16, pady=8)

        qq = tk.Frame(notebook, bg=BG)
        notebook.add(qq, text=" QQ 交流 ")
        self._build_qq_page(qq)

    def _build_qq_page(self, page: tk.Frame) -> None:
        cfg = self.app.cfg
        enabled = tk.BooleanVar(value=bool(cfg.get("qq_enabled")))
        mode_var = tk.StringVar(
            value="正向 WS（我们去连 NapCat）" if str(cfg.get("qq_mode") or "reverse") == "forward"
            else "反向 WS（NapCat 连我们）"
        )
        host_var = tk.StringVar(value=str(cfg.get("qq_host") or "127.0.0.1"))
        port_var = tk.StringVar(value=str(cfg.get("qq_port") or 6199))
        token_var = tk.StringVar(value=str(cfg.get("qq_token") or ""))
        owner_var = tk.StringVar(value=str(cfg.get("qq_owner") or ""))
        allow_private = tk.BooleanVar(value=bool(cfg.get("qq_allow_private", True)))
        allow_group = tk.BooleanVar(value=bool(cfg.get("qq_allow_group", False)))
        at_only = tk.BooleanVar(value=bool(cfg.get("qq_group_at_only", True)))
        reply_strangers = tk.BooleanVar(value=bool(cfg.get("qq_reply_strangers", True)))
        groups_var = tk.StringVar(value="，".join(cfg.get("qq_groups") or []))
        white_var = tk.StringVar(value="，".join(cfg.get("qq_whitelist") or []))
        max_chars_var = tk.StringVar(value=str(cfg.get("qq_max_chars") or 180))
        group_max_var = tk.StringVar(value=str(cfg.get("qq_group_max_chars") or 90))
        temp_var = tk.StringVar(value=str(cfg.get("qq_temperature") or 0.55))
        rate_var = tk.StringVar(value=str(cfg.get("qq_rate_per_hour") or 30))
        nick_var = tk.StringVar(value="，".join(cfg.get("qq_nicknames") or []))
        batch_var = tk.StringVar(value=str(cfg.get("qq_batch_seconds") or 5))
        follow_var = tk.StringVar(value=str(cfg.get("qq_group_followup_seconds") or 15))
        quiet_var = tk.StringVar(value=str(cfg.get("qq_quiet_hours") or ""))
        napcat_dir = Path(str(cfg.get("qq_napcat_dir") or napcat_setup.DEFAULT_DIR))

        napcat = self.card(
            page, "NapCat（QQ 登录端）",
            "NapCat 负责登录 QQ 小号；这里只从官方发布页下载、校验 sha256、解压，"
            "安装器仍然由你点一下（它会自己装一个 QQ）。",
        )
        napcat_state = tk.StringVar(value="正在检查…")
        tk.Label(napcat, textvariable=napcat_state, bg=CARD, fg=TEXT,
                 font=("Microsoft YaHei UI", 11), anchor="w", justify="left",
                 wraplength=760).pack(fill="x", padx=16, pady=(0, 4))
        napcat_progress = tk.StringVar(value="")
        tk.Label(napcat, textvariable=napcat_progress, bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 10), anchor="w", justify="left",
                 wraplength=760).pack(fill="x", padx=16, pady=(0, 6))

        napcat_row = tk.Frame(napcat, bg=CARD)
        napcat_row.pack(fill="x", padx=16, pady=(0, 10))
        download_btn = ttk.Button(napcat_row, text="一键下载并解压")
        download_btn.pack(side="left")
        run_btn = ttk.Button(napcat_row, text="运行安装器", state="disabled")
        run_btn.pack(side="left", padx=6)
        shell_btn = ttk.Button(napcat_row, text="启动 NapCat（扫码登录）", state="disabled")
        shell_btn.pack(side="left")
        open_btn = ttk.Button(napcat_row, text="打开目录", state="disabled")
        open_btn.pack(side="left", padx=6)
        ttk.Button(
            napcat_row, text="打开发布页",
            command=lambda: webbrowser.open(napcat_setup.PAGE),
        ).pack(side="left")

        def napcat_found(info: dict) -> None:
            if info.get("found"):
                if info.get("installed"):
                    napcat_state.set(f"已安装：{info.get('dir')}")
                    napcat_progress.set("点「启动 NapCat」会开一个黑框并出二维码；用手机 QQ 扫码登录小号，黑框别关。")
                else:
                    napcat_state.set(f"已找到安装包：{info.get('dir')}（还没装完）")
                    napcat_progress.set("点「运行安装器」把 QQ 和 NapCat 装好。")
                run_btn.configure(state="normal" if info.get("installer") else "disabled")
                shell_btn.configure(state="normal" if info.get("shell") else "disabled")
                open_btn.configure(state="normal")
            else:
                napcat_state.set(f"未检测到。默认装到 {napcat_dir}")
                napcat_progress.set("")
                run_btn.configure(state="disabled")
                shell_btn.configure(state="disabled")
                open_btn.configure(state="normal" if napcat_dir.exists() else "disabled")

        def refresh_napcat() -> None:
            try:
                info = napcat_setup.detect([napcat_dir])
            except Exception as exc:
                napcat_state.set(f"检查失败：{exc}")
                return
            napcat_found(info)

        def ui(call: Callable[[], None]) -> None:
            try:
                if self.win.winfo_exists():
                    self.win.after(0, call)
            except tk.TclError:
                pass

        def do_download() -> None:
            download_btn.configure(state="disabled")
            napcat_progress.set("正在查最新版本…")

            def progress(done: int, total: int, note: str) -> None:
                if total:
                    percent = int(done * 100 / total)
                    text = f"{note} {percent}%（{done // 1024} KB / {total // 1024} KB）"
                else:
                    text = note
                ui(lambda: napcat_progress.set(text))

            def work() -> None:
                try:
                    result = napcat_setup.install(napcat_dir, progress)
                    napcat_setup.clear_download(napcat_dir)
                except Exception as exc:   # noqa: BLE001 - 直接给用户看原因
                    message = str(exc)
                    ui(lambda: (napcat_progress.set(f"失败：{message}"),
                                download_btn.configure(state="normal")))
                    return
                def done() -> None:
                    download_btn.configure(state="normal")
                    napcat_progress.set(
                        f"已就绪：{result.get('dir')}（{result.get('tag') or ''}）"
                        + ("；安装器已存在，直接点「运行安装器」" if result.get("already") else "")
                    )
                    refresh_napcat()
                ui(done)

            threading.Thread(target=work, daemon=True, name="napcat-install").start()

        download_btn.configure(command=do_download)

        def run_installer() -> None:
            info = napcat_setup.detect([napcat_dir])
            target = info.get("installer") or ""
            if not target:
                messagebox.showinfo("NapCat", "没找到安装器，先点「一键下载并解压」。", parent=self.win)
                return
            try:
                napcat_setup.launch_installer(Path(target))
            except Exception as exc:   # noqa: BLE001
                messagebox.showerror("NapCat", f"启动失败：{exc}", parent=self.win)

        run_btn.configure(command=run_installer)

        def run_shell() -> None:
            info = napcat_setup.detect([napcat_dir])
            target = info.get("shell") or ""
            if not target:
                messagebox.showinfo("NapCat", "还没装好，先点「运行安装器」。", parent=self.win)
                return
            try:
                napcat_setup.launch_shell(Path(target))
                napcat_progress.set("已启动：黑框里出二维码后用手机 QQ 扫码登录小号。")
            except Exception as exc:   # noqa: BLE001
                messagebox.showerror("NapCat", f"启动失败：{exc}", parent=self.win)

        shell_btn.configure(command=run_shell)
        open_btn.configure(
            command=lambda: napcat_setup.open_path(
                Path(napcat_setup.detect([napcat_dir]).get("dir") or napcat_dir)
            )
        )
        refresh_napcat()

        # ---- QQ 扫码登录（走路 NapCat 的 WebUI 接口，二维码本地绘制）----
        login = self.card(
            page, "QQ 登录",
            "用手机 QQ 扫这里的二维码登录小号；NapCat 没起来的话会先帮你起。",
        )
        login_state = tk.StringVar(value="")
        tk.Label(login, textvariable=login_state, bg=CARD, fg=TEXT,
                 font=("Microsoft YaHei UI", 11), anchor="w", justify="left",
                 wraplength=760).pack(fill="x", padx=16, pady=(0, 6))
        qr_label = tk.Label(login, bg=CARD)
        self._qq_qr_photo = None
        qr_label.pack(padx=16, pady=(0, 6))

        login_row = tk.Frame(login, bg=CARD)
        login_row.pack(fill="x", padx=16, pady=(0, 6))
        login_btn = ttk.Button(login_row, text="启动 NapCat 并出二维码")
        login_btn.pack(side="left")
        refresh_btn = ttk.Button(login_row, text="刷新二维码", state="disabled")
        refresh_btn.pack(side="left", padx=6)
        quick_btn = ttk.Button(login_row, text="快速登录…")
        quick_btn.pack(side="left")
        logout_qq_btn = ttk.Button(login_row, text="退出登录", command=self._qq_logout_clicked)
        logout_qq_btn.pack(side="left", padx=6)

        social_row = tk.Frame(login, bg=CARD)
        social_row.pack(fill="x", padx=16, pady=(0, 10))
        contacts_btn = ttk.Button(social_row, text="选择要交流的人 / 群…")
        contacts_btn.pack(side="left")

        # ---- 会话选择 ----
        def open_contacts() -> None:
            self._qq_contacts = QQContactsDialog(self.app)

        def open_trust() -> None:
            self._qq_trust = QQTrustDialog(self.app)

        contacts_btn.configure(command=open_contacts)
        trust_btn = ttk.Button(social_row, text="管理信赖度…", command=open_trust)
        trust_btn.pack(side="left", padx=6)

        def napcat_webui() -> dict:
            info = qq_login.find_webui_config(napcat_dir)
            if info is None:
                raise qq_login.NapCatError(
                    f"没找到 NapCat 的 webui.json（{napcat_dir}）。先点上面的「一键下载并解压」/「运行安装器」。"
                )
            return info

        def ensure_napcat(seconds: float = 45.0) -> tuple[bool, str]:
            """NapCat 没在跑就先把它拉起来 —— 用户不用自己去找那个黑框。"""
            info = qq_login.find_webui_config(napcat_dir)
            if info is None:
                return False, "没找到 NapCat 的 webui.json（先安装 NapCat）"

            def probe() -> bool:
                try:
                    qq_login.NapCatClient(
                        info["port"], info["token"], info["host"]
                    )._request("/api/auth/login", {"hash": "probe"}, timeout=2.0)
                    return True
                except Exception:
                    return False

            if probe():
                return True, "NapCat 已在运行"
            detected = napcat_setup.detect([napcat_dir])
            shell = detected.get("shell") or ""
            if not shell:
                return False, "没找到 NapCat 的启动脚本（先安装 NapCat）"
            try:
                napcat_setup.launch_shell(Path(shell))
                login_state.set("正在启动 NapCat（会开一个黑框，别关它）…")
            except Exception as exc:  # noqa: BLE001
                return False, f"启动 NapCat 失败：{exc}"
            deadline = time.time() + seconds
            while time.time() < deadline:
                if probe():
                    return True, "NapCat 已启动"
                time.sleep(0.8)
            return False, "NapCat 没起来（看看那个黑框里的报错）"

        # 工作线程不碰 Tk：把回调丢进队列，主线程轮询执行。
        ui_queue: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self._qq_ui_queue = ui_queue
        self._qq_alive = True

        def ui(call: Callable[[], None]) -> None:
            ui_queue.put(call)

        def drain_ui() -> None:
            if not getattr(self, "_qq_alive", False):
                return
            for _ in range(20):
                try:
                    callback = ui_queue.get_nowait()
                except queue.Empty:
                    break
                try:
                    callback()
                except Exception:   # noqa: BLE001 - 单个回调出错不该停掉刷新
                    pass
            try:
                if self.win.winfo_exists():
                    self.win.after(120, drain_ui)
            except tk.TclError:
                pass

        try:
            self.win.after(120, drain_ui)
        except tk.TclError:
            pass

        def show_qr(image) -> None:
            try:
                photo = ImageTk.PhotoImage(image)
            except Exception as exc:   # noqa: BLE001
                login_state.set(f"二维码显示失败：{exc}")
                return
            self._qq_qr_photo = photo
            qr_label.configure(image=photo, text="")
            qr_label.pack(padx=16, pady=(0, 6))

        def wire_link() -> None:
            """登录成功后把 OneBot 反连配置写进 NapCat，省掉手动配 WS。"""
            try:
                webui = napcat_webui()
            except qq_login.NapCatError:
                return
            # 必须用 qq_config()：它会补齐缺失的 token（空 token 两边对不上就会 401）。
            effective = self.app.qq_config()
            port = int(effective.port)
            token = str(effective.token)
            try:
                client = qq_login.NapCatClient(webui["port"], webui["token"], webui["host"])
                client.login()
                changed = qq_login.ensure_reverse_ws(client, f"ws://127.0.0.1:{port}", token)
            except Exception as exc:   # noqa: BLE001
                message = str(exc)

                def fail() -> None:
                    login_state.set(f"{login_state.get()}｜自动配置连接失败：{message}")

                ui(fail)
                return

            def after() -> None:
                try:
                    self.app.qq_apply()
                except Exception:
                    pass
                if str(token_var.get()).strip() != token:
                    token_var.set(token)
                if changed:
                    login_state.set(f"{login_state.get()}｜已自动写入 OneBot 连接配置")

            ui(after)

        def on_event(kind: str, payload: dict) -> None:
            if kind == "qrcode":
                def apply() -> None:
                    login_state.set("用手机 QQ 扫码登录**小号**（不是大号）；确认后这里会自动更新。")
                    show_qr(payload.get("image"))
                ui(apply)
            elif kind == "status":
                text = str(payload.get("text") or "")
                ui(lambda: login_state.set(text))
            elif kind == "done":
                uin = str(payload.get("uin") or "")

                def done() -> None:
                    qr_label.pack_forget()
                    self._qq_qr_photo = None
                    login_state.set(f"已登录 QQ {uin or ''}".strip())
                    refresh_btn.configure(state="disabled")
                    login_btn.configure(state="normal")
                ui(done)
                # 登录成功就顺手把 OneBot 反连配置推进 NapCat，省掉手动配 WS 那一步。
                threading.Thread(target=wire_link, daemon=True, name="qq-wire").start()
            elif kind == "error":
                text = str(payload.get("text") or "")

                def fail() -> None:
                    login_state.set(f"登录失败：{text}")
                    login_btn.configure(state="normal")
                ui(fail)

        def start_login() -> None:
            try:
                webui = napcat_webui()
            except qq_login.NapCatError as exc:
                login_state.set(str(exc))
                return
            old = getattr(self, "_qq_flow", None)
            if old is not None:
                try:
                    old.stop()
                except Exception:
                    pass
            login_btn.configure(state="disabled")
            refresh_btn.configure(state="normal")
            login_state.set("正在连接 NapCat…")
            qr_label.pack_forget()
            client = qq_login.NapCatClient(webui["port"], webui["token"], webui["host"])
            info = napcat_setup.detect([napcat_dir])
            shell = info.get("shell") or ""

            def launch() -> None:
                if shell:
                    try:
                        napcat_setup.launch_shell(Path(shell))
                    except Exception:
                        pass

            self._qq_flow = qq_login.LoginFlow(client, on_event)
            self._qq_flow.start(launch=launch)
            # 按钮别一直灰着：5 秒后恢复，方便重试（旧的流程会自己停）。
            try:
                self.win.after(5000, lambda: login_btn.configure(state="normal"))
            except tk.TclError:
                pass

        login_btn.configure(command=start_login)

        def refresh_qr() -> None:
            try:
                webui = napcat_webui()
            except qq_login.NapCatError as exc:
                login_state.set(str(exc))
                return
            login_state.set("正在刷新二维码…")
            refresh_btn.configure(state="disabled")

            def work() -> None:
                try:
                    ok, message = ensure_napcat()
                    if not ok:
                        raise qq_login.NapCatError(message)
                    client = qq_login.NapCatClient(webui["port"], webui["token"], webui["host"])
                    client.login()
                    url = client.refresh_qrcode()
                    if not url:
                        raise qq_login.NapCatError("NapCat 没返回新二维码")
                    from . import qr as qr_mod

                    ui(lambda: show_qr(qr_mod.to_png(url, scale=5, border=3)))
                    ui(lambda: login_state.set("新二维码，请用手机 QQ 扫。"))
                except Exception as exc:   # noqa: BLE001
                    message = str(exc)
                    ui(lambda: login_state.set(f"刷新失败：{message}"))
                finally:
                    ui(lambda: refresh_btn.configure(state="normal"))
                    ui(lambda: login_btn.configure(state="normal"))

            threading.Thread(target=work, daemon=True, name="qq-qr-refresh").start()

        refresh_btn.configure(command=refresh_qr)

        def quick_login() -> None:
            try:
                webui = napcat_webui()
            except qq_login.NapCatError as exc:
                login_state.set(str(exc))
                return
            login_state.set("正在查最近登录过的号…")

            def work() -> None:
                try:
                    client = qq_login.NapCatClient(webui["port"], webui["token"], webui["host"])
                    client.login()
                    uins = client.quick_login_list()
                except Exception as exc:   # noqa: BLE001
                    message = str(exc)
                    ui(lambda: login_state.set(f"查询失败：{message}"))
                    return
                if not uins:
                    ui(lambda: login_state.set("没有可快速登录的号，请扫码登录一次。"))
                    return
                target = uins[0]
                if len(uins) > 1:
                    picked = simpledialog.askstring("快速登录", "选一个号：" + "、".join(uins), parent=self.win)
                    target = (picked or "").strip() or uins[0]
                try:
                    client.quick_login(target)
                    ui(lambda: login_state.set(f"已请求快速登录 {target}，稍等几秒…"))
                except Exception as exc:   # noqa: BLE001
                    message = str(exc)
                    ui(lambda: login_state.set(f"快速登录失败：{message}（这个号可能需要重新扫码）"))

            threading.Thread(target=work, daemon=True, name="qq-quick").start()

        quick_btn.configure(command=quick_login)

        def probe_login_state() -> None:
            try:
                webui = napcat_webui()
            except qq_login.NapCatError:
                return

            def work() -> None:
                try:
                    client = qq_login.NapCatClient(webui["port"], webui["token"], webui["host"])
                    client.login()
                    state = client.status()
                except Exception:
                    return
                if state.get("isLogin"):
                    uin = ""
                    try:
                        info = client.login_info()
                        uin = str(info.get("uin") or "")
                    except Exception:
                        pass
                    ui(lambda: login_state.set(f"已登录 QQ {uin}".strip()))
                    wire_link()
                else:
                    phase = str(state.get("loginPhase") or "")
                    text = "未登录" if not phase else qq_login._phase_text(phase)
                    ui(lambda: login_state.set(f"未登录（{text}）。点「启动 NapCat 并出二维码」，"
                                               f"用手机 QQ 扫小号。"))

            threading.Thread(target=work, daemon=True, name="qq-probe").start()

        probe_login_state()

        conn = self.card(
            page, "AstrBot 接管 QQ",
            "QQ 已经交给 AstrBot（NapCat 提供 OneBot v11 连接）。"
            "群白名单、被点名才回、看图、记忆这些都在陪伴小屋那边设置。",
        )
        ws_url = tk.StringVar(value=str(cfg.get("astrbot_ws_url") or "ws://127.0.0.1:6199/ws"))
        ws_token = tk.StringVar(value=str(cfg.get("astrbot_ws_token") or ""))
        self.entry(conn, "AstrBot 的 WS 地址",
                   "AstrBot 面板 → 消息平台 → aiocqhttp；它只认 /ws 这个路径。", ws_url, 40)
        self.entry(conn, "AstrBot WS Token", "和 AstrBot 的 ws_reverse_token 一致。", ws_token, 22)
        wire_box = tk.Frame(conn, bg=CARD)
        wire_box.pack(fill="x", padx=16, pady=(2, 10))

        def wire() -> None:
            cfg.update({
                "astrbot_ws_url": ws_url.get().strip() or "ws://127.0.0.1:6199/ws",
                "astrbot_ws_token": ws_token.get().strip(),
            })
            ok, msg = self.app.qq_point_napcat("astrbot")
            messagebox.showinfo("QQ 通道", msg, parent=self.win)
            refresh_status()

        ttk.Button(wire_box, text="让 NapCat 连 AstrBot", command=wire).pack(side="left")
        tk.Label(wire_box, text="点完立刻生效，NapCat 自己重连。",
                 bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 10)).pack(side="left", padx=8)

        astr = self.card(
            page, "AstrBot 连接",
            "桌宠这边只负责把 NapCat 指过去、看状态；聊天与记忆全在陪伴小屋。",
        )
        astr_enabled = tk.BooleanVar(value=bool(cfg.get("astrbot_enabled", False)))
        astr_url = tk.StringVar(value=str(cfg.get("astrbot_url") or "http://127.0.0.1:6185"))
        astr_key = tk.StringVar(value=str(cfg.get("astrbot_api_key") or ""))
        self.check(astr, "面板对话也交给 AstrBot",
                   "打开后，桌宠面板里的对话走 AstrBot，并带上人设和最近几轮。", astr_enabled)
        self.entry(astr, "面板地址", "默认 http://127.0.0.1:6185。", astr_url, 32)
        self.entry(astr, "API Key", "AstrBot 面板 → API Keys（勾 chat）。", astr_key, 34)

        status_card = self.card(page, "状态", "NapCat 与 AstrBot 是否在跑。")
        status_text = tk.StringVar(value="未启动")
        tk.Label(status_card, textvariable=status_text, bg=CARD, fg=TEXT,
                 font=("Microsoft YaHei UI", 11), anchor="w", justify="left",
                 wraplength=760).pack(fill="x", padx=16, pady=(0, 8))

        def refresh_status() -> None:
            lines = []
            try:
                webui = qq_login.find_webui_config(napcat_dir)
                napcat_ok = False
                if webui is not None:
                    try:
                        qq_login.NapCatClient(
                            webui["port"], webui["token"], webui["host"]
                        )._request("/api/auth/login", {"hash": "probe"}, timeout=1.5)
                        napcat_ok = True
                    except Exception:
                        napcat_ok = False
                lines.append("NapCat：在跑" if napcat_ok else "NapCat：没在跑（点上面「启动」）")
            except Exception:
                lines.append("NapCat：状态未知")
            try:
                snap = self.app.astrbot_snapshot()
                running = snap.get("running")
                bots = snap.get("bots") or {}
                if running is None:
                    lines.append("AstrBot：检查中…")
                elif not running:
                    lines.append("AstrBot：没在运行（6185 连不上）")
                elif bots.get("ok"):
                    names = bots.get("bots") or []
                    lines.append("AstrBot：在运行｜绑定的机器人：" +
                                 ("、".join(str(n) for n in names[:3]) or "无"))
                else:
                    lines.append(f"AstrBot：在运行｜{bots.get('error') or '状态未知'}")
            except Exception:
                lines.append("AstrBot：状态未知")
            status_text.set("\n".join(lines))

        refresh_status()
        self._qq_refresh = refresh_status

        hint = tk.Label(
            page,
            text=(
                "顺序：① 启动 NapCat 并扫码登录小号 → ② 点「让 NapCat 连 AstrBot」→ "
                "③ 到 AstrBot 面板确认 aiocqhttp 已连接 → ④ 群白名单在陪伴小屋「关系与权限 → 群聊」里加。"
            ),
            bg=BG, fg=MUTED, font=("Microsoft YaHei UI", 10), anchor="w", justify="left",
            wraplength=760,
        )
        hint.pack(fill="x", pady=(0, 6))

        actions = tk.Frame(page, bg=BG)
        actions.pack(fill="x", pady=(0, 10))

        def save_qq() -> None:
            cfg.update({
                "astrbot_ws_url": ws_url.get().strip() or "ws://127.0.0.1:6199/ws",
                "astrbot_ws_token": ws_token.get().strip(),
                "astrbot_enabled": bool(astr_enabled.get()),
                "astrbot_url": astr_url.get().strip() or "http://127.0.0.1:6185",
                "astrbot_api_key": astr_key.get().strip(),
            })
            try:
                self.app.qq_apply()
            except Exception:
                pass
            refresh_status()
            messagebox.showinfo("设置", "已保存：QQ 由 AstrBot 接管。", parent=self.win)

        ttk.Button(actions, text="保存", command=save_qq).pack(side="right")
        ttk.Button(actions, text="刷新状态", command=refresh_status).pack(side="left")

    def refresh_qq(self) -> None:
        callback = getattr(self, "_qq_refresh", None)
        if callable(callback):
            try:
                callback()
            except tk.TclError:
                self._qq_refresh = None

    def _qq_logout_clicked(self) -> None:
        """退出 NapCat 的 QQ 登录（换号用）。"""
        if not messagebox.askyesno(
            "退出 QQ 登录",
            "会重启 NapCat 的 QQ 进程：当前小号下线，桌宠的 QQ 连接也会断开。\n"
            "之后点「启动 NapCat 并出二维码」用另一个号扫就行。\n\n确定退出？",
            parent=self.win,
        ):
            return
        self.app.qq_logout()
        self.refresh_qq()

    def _tabbed(self, page: tk.Frame, pages: list[tuple[str, Callable[[tk.Frame], None]]]) -> None:
        nb = ttk.Notebook(page)
        nb.pack(fill="both", expand=True)
        for label, builder in pages:
            frame = tk.Frame(nb, bg=BG)
            nb.add(frame, text=f" {label} ")
            builder(frame)

    def page_chat(self, page: tk.Frame) -> None:
        info = self.card(
            page, "对话与记忆由 AstrBot 代理",
            "桌宠不再自己跑对话模型：人设、语气、记忆、关系都放在 AstrBot 的陪伴小屋里。"
            "这里只留一个名字，用来在气泡里称呼它。",
        )
        box = tk.Frame(info, bg=CARD)
        box.pack(fill="x", padx=16, pady=(0, 10))
        ttk.Button(box, text="打开陪伴小屋",
                   command=getattr(self.app, "_open_companion", lambda: None)).pack(side="left")
        ttk.Button(box, text="去 AstrBot 连接设置",
                   command=lambda: self.show("models")).pack(side="left", padx=8)

        persona = PersonaStore()
        name = tk.StringVar(value=str(persona.effective().get("name") or "澜澜"))
        card = self.card(page, "角色名称", "只影响桌宠这边怎么称呼它。")
        self.entry(card, "角色名称", "角色自己的名字。", name, 18)

        def save() -> None:
            try:
                character = persona.character()
                character["name"] = name.get().strip()[:40] or "澜澜"
                persona.save_character(character)
            except Exception as exc:  # noqa: BLE001
                messagebox.showerror("保存失败", f"{type(exc).__name__}: {exc}", parent=self.win)
                return
            try:
                self.app.pet.refresh_message()
            except Exception:
                pass
            messagebox.showinfo("设置", "已保存。", parent=self.win)

        self.save_button(page, save)

    def page_models(self, page: tk.Frame) -> None:
        info = self.card(
            page, "模型都在 AstrBot 那边",
            "QQ 与面板对话都走 AstrBot；桌宠这边只保留它的视觉模型（看图桥），"
            "以及直连 API / DSH 的备用配置。",
        )
        box = tk.Frame(info, bg=CARD)
        box.pack(fill="x", padx=16, pady=(0, 10))
        ttk.Button(box, text="打开 AstrBot 面板",
                   command=self.app.astrbot_open_panel).pack(side="left")
        ttk.Button(box, text="刷新连接状态", command=lambda: self.show("models")).pack(side="left", padx=8)
        self._tabbed(page, [
            ("AstrBot 连接", self.page_astrbot),
            ("视觉与备用模型", self.page_dsh),
        ])

    def page_data(self, page: tk.Frame) -> None:
        app = self.app
        c = self.card(page, "当前余额", "数据来自 DSH 桥接或 API 余额接口。")
        balance = app._current_account_total()
        self.row(c, "DSH 余额", "当前账户可用余额。",
                 lambda row: tk.Label(row, text=f"¥{balance:.4f}" if balance is not None else "未同步", bg=CARD, fg=ACCENT))
        total_spent = app.balance_history.today_spent()
        manual_spent = app.bili_spend.today_spent("manual")
        auto_spent = app.bili_spend.today_spent("auto")
        manual_budget = float(app.bili_guard.settings.get("manual_budget") or 0.0)
        auto_budget = float(app.bili_guard.settings.get("auto_budget") or 0.0)
        self.row(c, "手动娱乐消耗", "手动轮前后的余额差。",
                 lambda row: tk.Label(row, text=f"¥{manual_spent:.2f}", bg=CARD, fg=ACCENT))
        self.row(c, "手动娱乐余额", "手动娱乐预算扣除已用部分。",
                 lambda row: tk.Label(row, text=f"¥{max(0.0, manual_budget - manual_spent):.2f}", bg=CARD, fg=ACCENT))
        self.row(c, "自动娱乐消耗", "自动轮前后的余额差。",
                 lambda row: tk.Label(row, text=f"¥{auto_spent:.2f}", bg=CARD, fg=TEXT))
        self.row(c, "自动娱乐余额", "自动娱乐预算扣除已用部分。",
                 lambda row: tk.Label(row, text=f"¥{max(0.0, auto_budget - auto_spent):.2f}", bg=CARD, fg=TEXT))
        self.row(c, "其他 DSH 消耗", "总余额变化中扣除娱乐部分后的估算值。",
                 lambda row: tk.Label(row, text=f"¥{max(0.0, total_spent - manual_spent - auto_spent):.2f}", bg=CARD, fg=TEXT))
        self.row(c, "今日总消耗", "按账户余额变化记录，用于对账。",
                 lambda row: tk.Label(row, text=f"¥{total_spent:.2f}", bg=CARD, fg=MUTED))

        reset = tk.Frame(page, bg=BG)
        reset.pack(fill="x", pady=(0, 10))
        ttk.Button(reset, text="重置今日娱乐消耗…", command=lambda: reset_spend()).pack(side="left")
        ttk.Button(reset, text="重置今日娱乐额度…", command=lambda: reset_quota()).pack(side="left", padx=8)

        def reset_quota() -> None:
            if not messagebox.askyesno(
                "重置今日娱乐额度",
                "清空今日手动/自动视频计数和轮数，保留已看过记录。\n继续？",
                parent=self.win,
            ):
                return
            self.app.reset_bili_quota_today()
            self.show("data")
            messagebox.showinfo("设置", "今日娱乐额度计数已重置。", parent=self.win)

        def reset_spend() -> None:
            if not messagebox.askyesno(
                "重置今日娱乐消耗",
                "只清空娱乐独立账本，不修改 DSH 实际余额和历史总账。\n继续？",
                parent=self.win,
            ):
                return
            self.app.reset_bili_spend_today()
            self.show("data")
            messagebox.showinfo("设置", "今日娱乐消耗已重置。", parent=self.win)

        p = self.card(page, "价格估算", "元 / 百万 token，仅用于本地估算。")
        price_vars = {}
        for key, title in (("price_cache_hit", "缓存命中"), ("price_input", "未缓存输入"), ("price_output", "输出")):
            var = tk.StringVar(value=str(app.cfg.get(key)))
            price_vars[key] = var
            self.entry(p, title, "元 / 百万 token。", var, 8)

        ttk.Button(page, text="打开数据页", command=lambda: app.open_dashboard()).pack(anchor="w", pady=6)
        self.save_button(page, lambda: save_prices())

        def save_prices() -> None:
            try:
                app.cfg.update({key: max(0.0, float(var.get())) for key, var in price_vars.items()})
            except ValueError:
                messagebox.showerror("设置", "价格格式不正确", parent=self.win)
                return
            if app.dashboard:
                app.dashboard.refresh_all()
            messagebox.showinfo("设置", "价格设置已保存。", parent=self.win)

    def page_advanced(self, page: tk.Frame) -> None:
        app = self.app
        c = self.card(page, "本地数据", "设置、记忆、余额和缓存都在本机。")
        self.row(c, "数据目录", str(home_dir()),
                 lambda row: ttk.Button(row, text="打开", command=lambda: open_folder(home_dir())))
        self.row(c, "日志", "pet.log 用于排查启动和运行问题。",
                 lambda row: ttk.Button(row, text="打开", command=lambda: open_folder(home_dir())))

        account_info = accounts.status()
        d = self.card(page, "账号接口", "只向 DSH 暴露状态与能力，不暴露任何凭证。")
        bili = account_info["bilibili"]
        self.row(
            d, "B站账号",
            "登录由 B站插件管理；DSH 只能读取登录状态。",
            lambda row: tk.Label(
                row,
                text="已登录" if bili.get("signed_in") else "未登录",
                bg=CARD,
                fg=ACCENT if bili.get("signed_in") else MUTED,
            ),
        )
        self.row(
            d, "QQ账号",
            "后续 OneBot / OAuth 适配器预留；当前不保存密码。",
            lambda row: tk.Label(
                row,
                text="未接入" if not account_info["qq"].get("available") else "可用",
                bg=CARD,
                fg=MUTED,
            ),
        )

        sec = self.card(page, "安全", "敏感信息只保存在本机。")
        self.row(sec, "API Key", "使用 Windows DPAPI 加密。",
                 lambda row: tk.Label(row, text="本机加密", bg=CARD, fg=MUTED))
        self.row(sec, "B站登录凭证", "由 B站插件管理；刷B站仍只读。",
                 lambda row: tk.Label(row, text="不对外暴露", bg=CARD, fg=MUTED))

        x = self.card(page, "重置", "清除本地设置前会再次确认。")
        ttk.Button(x, text="恢复默认设置…", command=lambda: reset()).pack(anchor="w", padx=16, pady=(0, 12))

        def open_folder(path: Path) -> None:
            try:
                os.startfile(str(path))
            except OSError as exc:
                messagebox.showerror("打开失败", str(exc), parent=self.win)

        def reset() -> None:
            if not messagebox.askyesno("恢复默认", "恢复默认设置？记忆、B站报告和缓存不会删除。", parent=self.win):
                return
            from .config import DEFAULTS
            app.cfg.update({k: v for k, v in DEFAULTS.items() if k not in {"pet_x", "pet_y", "dashboard_x", "dashboard_y"}})
            app.cfg.save()
            app.compose_pet_message()
            messagebox.showinfo("设置", "默认设置已恢复，部分外观需重启。", parent=self.win)

    def close(self) -> None:
        self.app._settings_window = None
        try:
            self.win.unbind_all("<MouseWheel>")
        except tk.TclError:
            pass
        self.win.destroy()
