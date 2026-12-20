"""桌面上的小蓝鱼：透明置顶窗口、动画、气泡和拖拽。"""

from __future__ import annotations

import logging
import queue
import time
import tkinter as tk
import tkinter.font as tkfont
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING

from PIL import Image, ImageTk

from . import light, theme
from .art import (
    DEFAULT_INTERVAL_MS,
    MOOD_FRAME_STEP,
    MOOD_FRAMES,
    MOOD_INTERVAL_MS,
    frame_path,
)
from .layered import LayeredWindow
from .theme import round_rect, wrap_pixels

if TYPE_CHECKING:
    from .application import PetApp

log = logging.getLogger(__name__)

PET_W, PET_H = 340, 474
SPRITE_Y = 102
BUBBLE_WIDTH = 320
BASE_SPRITE_W, BASE_SPRITE_H = 320, 360


class PetWindow:
    def __init__(self, app: "PetApp", root: tk.Tk) -> None:
        self.app = app
        self.root = root
        self.mood = "idle"
        self.frame_index = 0
        self.reaction = ""
        self._reaction_until = 0.0
        self._dragging = False
        self._moved = False
        self._press = (0, 0, 0, 0)
        self._alive = True
        self._tick_job: str | None = None
        self._fade_job: str | None = None
        self._message = ("", "", theme.CYAN, False)
        self._bubble_visible = False
        self._bubble_scroll = 0
        self._bubble_lines: list[str] = []
        self._bubble_win: tk.Toplevel | None = None
        self._bubble_canvas: tk.Canvas | None = None
        self._reduce_motion = bool(app.cfg.get("reduce_motion"))
        self.scale = self._normalize_scale(app.cfg.get("pet_scale"))
        self._mini: tk.Toplevel | None = None
        self._mini_photo: ImageTk.PhotoImage | None = None
        self._update_metrics()

        self.win = tk.Toplevel(root)
        self.win.title("DeepSeek 小蓝鱼")
        self.win.overrideredirect(True)
        self.win.configure(bg=theme.CHROMA)
        self.win.attributes("-topmost", bool(app.cfg.get("always_on_top")))

        x, y = self._initial_position()
        self.win.geometry(f"{self.win_w}x{self.win_h}+{x}+{y}")
        self.canvas = tk.Canvas(
            self.win,
            width=self.win_w,
            height=self.win_h,
            bg=theme.CHROMA,
            highlightthickness=0,
            bd=0,
        )
        self._layer: LayeredWindow | None = None
        self._layer_alpha = 0.0
        self._fallback_photo: ImageTk.PhotoImage | None = None
        self._fallback_sprite = None
        try:
            self._layer = LayeredWindow(self.win)
        except Exception:
            self._layer = None
        if self._layer is None:
            # Old fallback: only used if the Win32 layered surface cannot be
            # created for some reason.
            self.win.configure(bg=theme.CHROMA)
            self.win.attributes("-transparentcolor", theme.CHROMA)
            self.canvas.pack(fill="both", expand=True)
            try:
                self.win.attributes("-alpha", 0.0)
            except tk.TclError:
                pass

        self.title_font = tkfont.Font(family=theme.UI_FAMILY, size=11, weight="bold")
        self.body_font = tkfont.Font(family=theme.UI_FAMILY, size=10)
        self.tiny_font = tkfont.Font(family=theme.UI_FAMILY, size=9)
        self.mono_font = tkfont.Font(family=theme.MONO_FAMILY, size=8)

        # Loading a new mood means decoding ~116 large WebP files. Do that off
        # the Tk thread; the first click must never block the UI.
        self._frame_queue: queue.Queue[tuple[int, str, list[Image.Image]]] = queue.Queue()
        self._frame_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="pet-frames")
        self._loading_moods: set[str] = set()
        self._frames_epoch = 0
        self._drain_job: str | None = None
        self._canvas_buf: Image.Image | None = None

        self._load_images()
        self._build_static()
        self._bind_events()
        self._fade_in()
        self._schedule_tick()
        self.win.after(30, self._preload_click_moods)

    # ------------------------------------------------------------------
    # 初始化
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_scale(value) -> float:
        try:
            scale = float(value)
        except (TypeError, ValueError):
            return 1.0
        return scale if scale in (0.8, 1.0, 1.25) else 1.0

    def _update_metrics(self) -> None:
        self.sprite_w = round(BASE_SPRITE_W * self.scale)
        self.sprite_h = round(BASE_SPRITE_H * self.scale)
        self.win_w = max(PET_W, self.sprite_w + 20)
        self.win_h = SPRITE_Y + self.sprite_h + 10
        self.sprite_x = (self.win_w - self.sprite_w) // 2
        self.bubble_x1 = (self.win_w - BUBBLE_WIDTH) // 2
        self.bubble_x2 = self.bubble_x1 + BUBBLE_WIDTH
        self._canvas_buf = None

    @property
    def scale_label(self) -> str:
        return {0.8: "小", 1.0: "标准", 1.25: "大"}.get(self.scale, "标准")

    def _initial_position(self) -> tuple[int, int]:
        sw = self.win.winfo_screenwidth()
        sh = self.win.winfo_screenheight()
        x = self.app.cfg.get("pet_x")
        y = self.app.cfg.get("pet_y")
        if not isinstance(x, int) or not isinstance(y, int):
            x = sw - self.win_w - 28
            y = sh - self.win_h - 68
        x = max(0, min(x, sw - self.win_w))
        y = max(0, min(y, sh - self.win_h - 40))
        return x, y

    def _read_mood(self, mood: str, sprite_w: int, sprite_h: int) -> list[Image.Image]:
        count = MOOD_FRAMES.get(mood, 1)
        frames: list[Image.Image] = []
        for i in range(count):
            image = Image.open(frame_path(mood, i)).convert("RGBA")
            if image.size != (sprite_w, sprite_h):
                image = image.resize((sprite_w, sprite_h), Image.Resampling.LANCZOS)
            frames.append(image)
        return frames

    def _load_mood(self, mood: str) -> None:
        """Synchronous load, only used for the initial idle frame set."""
        if mood in self.frames:
            return
        self.frames[mood] = self._read_mood(mood, self.sprite_w, self.sprite_h)

    def _request_mood(self, mood: str) -> None:
        if mood in self.frames or mood in self._loading_moods:
            return
        self._loading_moods.add(mood)
        epoch = self._frames_epoch
        sprite_w, sprite_h = self.sprite_w, self.sprite_h

        def work() -> None:
            try:
                frames = self._read_mood(mood, sprite_w, sprite_h)
            except Exception:
                log.exception("加载动作帧失败: %s", mood)
                frames = []
            self._frame_queue.put((epoch, mood, frames))

        self._frame_pool.submit(work)
        self._ensure_drain()

    def _preload_click_moods(self) -> None:
        # These are the moods a click can start immediately.
        for mood in ("pat", "poke", "chat", "watch"):
            self._request_mood(mood)

    def _ensure_drain(self) -> None:
        if self._drain_job is None and self._alive:
            self._drain_job = self.win.after(40, self._drain_loaded)

    def _drain_loaded(self) -> None:
        self._drain_job = None
        changed = False
        while True:
            try:
                epoch, mood, frames = self._frame_queue.get_nowait()
            except queue.Empty:
                break
            self._loading_moods.discard(mood)
            if epoch != self._frames_epoch or not frames:
                continue
            self.frames[mood] = frames
            active = self.reaction or self.mood
            if active == mood:
                self.frame_index %= len(frames)
                changed = True
        if changed and self._alive:
            self._show_current_frame()
        if self._loading_moods:
            self._ensure_drain()

    def _load_images(self) -> None:
        self._frames_epoch += 1
        self._loading_moods.clear()
        self.frames: dict[str, list[Image.Image]] = {}
        self._load_mood("idle")

    def _build_static(self) -> None:
        self.sprite = None
        self._show_current_frame()

    def _bind_events(self) -> None:
        self.win.bind("<ButtonPress-1>", self._on_press)
        self.win.bind("<B1-Motion>", self._on_drag)
        self.win.bind("<ButtonRelease-1>", self._on_release)
        self.win.bind("<Enter>", lambda e: self.win.configure(cursor="hand2"))
        self.win.bind("<Leave>", lambda e: self.win.configure(cursor=""))
        self.win.bind("<Button-3>", self._on_context)
        self.win.bind("<Escape>", lambda e: None)

    def _show_current_frame(self) -> None:
        active = self.reaction or self.mood
        if active not in self.frames:
            active = "idle"
        frames = self.frames.get(active) or self.frames["idle"]
        index = self.frame_index % max(1, len(frames))
        frame = frames[index]
        if self._layer is not None:
            if self._canvas_buf is None or self._canvas_buf.size != (self.win_w, self.win_h):
                self._canvas_buf = Image.new("RGBA", (self.win_w, self.win_h), (0, 0, 0, 0))
            canvas = self._canvas_buf
            canvas.paste((0, 0, 0, 0), (0, 0, self.win_w, self.win_h))
            canvas.alpha_composite(frame, (self.sprite_x, SPRITE_Y))
            self._layer.update(canvas, self._layer_alpha)
            return
        # Fallback path: Tk's old binary/transparent-colour sprite.
        from .art import _harden_alpha

        photo = ImageTk.PhotoImage(_harden_alpha(frame), master=self.win)
        self._fallback_photo = photo
        if self._fallback_sprite is None:
            self._fallback_sprite = self.canvas.create_image(
                self.sprite_x, SPRITE_Y, image=photo, anchor="nw",
                tags=("sprite", "clickable"),
            )
        else:
            self.canvas.itemconfigure(self._fallback_sprite, image=photo)

    def _fade_in(self) -> None:
        if self._layer is None:
            def step(alpha: float = 0.0) -> None:
                if not self._alive:
                    return
                alpha = min(1.0, alpha + 0.16)
                try:
                    self.win.attributes("-alpha", alpha)
                except tk.TclError:
                    return
                if alpha < 1.0:
                    self._fade_job = self.win.after(24, lambda: step(alpha))
                else:
                    self._fade_job = None

            step()
            return

        def step(alpha: float = 0.0) -> None:
            if not self._alive:
                return
            self._layer_alpha = min(1.0, alpha + 0.16)
            self._show_current_frame()
            if self._layer_alpha < 1.0:
                self._fade_job = self.win.after(24, lambda: step(self._layer_alpha))
            else:
                self._fade_job = None

        step()

    # ------------------------------------------------------------------
    # 交互
    # ------------------------------------------------------------------

    def _on_press(self, event: tk.Event) -> None:
        self._dragging = True
        self._moved = False
        self._press = (
            event.x_root,
            event.y_root,
            self.win.winfo_x(),
            self.win.winfo_y(),
        )

    def _on_drag(self, event: tk.Event) -> None:
        if not self._dragging:
            return
        sx, sy, wx, wy = self._press
        dx, dy = event.x_root - sx, event.y_root - sy
        if abs(dx) + abs(dy) > 5:
            self._moved = True
        self.win.geometry(f"+{wx + dx}+{wy + dy}")
        self._show_current_frame()
        if self._bubble_visible:
            self._draw_bubble()

    def _on_release(self, event: tk.Event) -> None:
        self._dragging = False
        if self._moved:
            self._save_position()
            return
        if event.y < SPRITE_Y:
            self.app.open_dashboard()
            return
        if event.y < SPRITE_Y + self.sprite_h * 0.72:
            self.app.pat_pet()
            return
        self.app.poke_pet()
        # Let the poke wave finish before constructing the dashboard; otherwise
        # panel creation competes with the animation and looks like a stutter.
        frames = self.frames.get("poke", [])
        delay = 380
        if frames:
            step = MOOD_FRAME_STEP.get("poke", 1)
            shown = (len(frames) + step - 1) // step
            delay = max(delay, shown * MOOD_INTERVAL_MS.get("poke", DEFAULT_INTERVAL_MS) + 100)
        self.win.after(delay, self.app.open_dashboard)

    def _open_bili(self) -> None:
        self.app.open_dashboard("fun")

    def _open_settings(self) -> None:
        self.app.open_settings_center()

    def _open_video(self) -> None:
        self.app.open_dashboard("fun")
        if self.app.dashboard is not None:
            self.app.dashboard.show_fun_video()

    def _on_context(self, event: tk.Event) -> None:
        self._menu_font = tkfont.Font(
            family=theme.UI_FAMILY, size=11
        )
        menu = tk.Menu(
            self.win,
            tearoff=0,
            bg="#FFFDF8",
            fg=light.TEXT,
            activebackground=light.AQUA_PALE,
            activeforeground=light.AQUA_DEEP,
            bd=0,
            font=self._menu_font,
        )
        menu.add_command(label="打开实时面板", command=self.app.open_dashboard)
        menu.add_command(label="设置…", command=self._open_settings)
        menu.add_command(
            label="刷新余额", command=lambda: self.app.refresh_balance(manual=True)
        )
        menu.add_command(label="快速隐藏（点小图标恢复）", command=self.quick_hide)
        menu.add_command(label="回到默认位置", command=self.reset_position)
        menu.add_separator()
        menu.add_command(label="退出小蓝鱼", command=self.app.quit)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _save_position(self) -> None:
        x, y = self.win.winfo_x(), self.win.winfo_y()
        self.app.cfg.set("pet_x", x, save=False)
        self.app.cfg.set("pet_y", y, save=False)
        self.app.cfg.save()

    def reset_position(self) -> None:
        sw = self.win.winfo_screenwidth()
        sh = self.win.winfo_screenheight()
        self.win.geometry(f"+{sw - self.win_w - 28}+{sh - self.win_h - 68}")
        self._save_position()
        if self._bubble_visible:
            self._draw_bubble()

    def set_topmost(self, value: bool) -> None:
        try:
            self.win.attributes("-topmost", bool(value))
        except tk.TclError:
            pass
        if self._mini is not None:
            try:
                self._mini.attributes("-topmost", True)
            except tk.TclError:
                pass
        if self._bubble_win is not None:
            try:
                self._bubble_win.attributes("-topmost", bool(value))
            except tk.TclError:
                pass

    def set_scale(self, scale: float) -> None:
        scale = self._normalize_scale(scale)
        if abs(scale - self.scale) < 0.01:
            return
        old_x, old_y = self.win.winfo_x(), self.win.winfo_y()
        old_w, old_h = self.win_w, self.win_h
        self.scale = scale
        self._update_metrics()
        self._load_images()
        self.canvas.configure(width=self.win_w, height=self.win_h)
        active = self.reaction or self.mood
        if active not in MOOD_FRAMES:
            active = "idle"
        self._request_mood(active)
        sw = self.win.winfo_screenwidth()
        sh = self.win.winfo_screenheight()
        x = round(old_x + old_w / 2 - self.win_w / 2)
        y = old_y + old_h - self.win_h
        x = max(0, min(x, sw - self.win_w))
        y = max(0, min(y, sh - self.win_h - 40))
        self.win.geometry(f"{self.win_w}x{self.win_h}+{x}+{y}")
        self._show_current_frame()
        self._draw_bubble()
        self._save_position()

    def quick_hide(self) -> None:
        if not self._alive or not self.win.winfo_viewable():
            self.restore()
            return
        self.win.withdraw()
        if self._bubble_win is not None:
            try:
                self._bubble_win.withdraw()
            except tk.TclError:
                pass
        if self._mini is not None:
            return
        sw = self.win.winfo_screenwidth()
        sh = self.win.winfo_screenheight()
        self._mini = tk.Toplevel(self.root)
        self._mini.title("DeepSeek 小蓝鱼（已隐藏）")
        self._mini.overrideredirect(True)
        self._mini.configure(bg=light.CHROMA)
        try:
            self._mini.attributes("-transparentcolor", light.CHROMA)
            self._mini.attributes("-topmost", True)
        except tk.TclError:
            pass
        self._mini.geometry(f"48x48+{sw - 66}+{sh - 112}")
        canvas = tk.Canvas(
            self._mini, width=48, height=48, bg=light.CHROMA,
            highlightthickness=0, bd=0,
        )
        canvas.pack()
        try:
            from .paths import asset_path

            icon = Image.open(asset_path("app.png")).convert("RGBA")
            icon = icon.resize((42, 42), Image.LANCZOS)
            self._mini_photo = ImageTk.PhotoImage(icon, master=self._mini)
            canvas.create_image(3, 3, image=self._mini_photo, anchor="nw")
        except Exception:
            canvas.create_oval(8, 8, 40, 40, fill=light.AQUA, outline="")
            canvas.create_text(24, 24, text="鱼", fill=light.WHITE, font=self.title_font)
        canvas.configure(cursor="hand2")
        canvas.bind("<Button-1>", lambda e: self.restore())
        self._mini.bind("<Button-1>", lambda e: self.restore())

    def restore(self) -> None:
        if self._mini is not None:
            try:
                self._mini.destroy()
            except tk.TclError:
                pass
            self._mini = None
            self._mini_photo = None
        self.win.deiconify()
        self.win.lift()
        try:
            self.win.attributes("-topmost", bool(self.app.cfg.get("always_on_top")))
        except tk.TclError:
            pass
        self._draw_bubble()

    def show(self) -> None:
        self.win.deiconify()
        try:
            self.win.attributes("-topmost", bool(self.app.cfg.get("always_on_top")))
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # 状态与气泡
    # ------------------------------------------------------------------

    def set_mood(self, mood: str) -> None:
        if mood not in MOOD_FRAMES:
            mood = "idle"
        if mood != self.mood:
            self.mood = mood
            self.frame_index = 0
        self._request_mood(mood)

    def set_message(self, title: str, body: str, accent: str | None = None, demo: bool = False) -> None:
        self._message = (title, body, accent or theme.CYAN, demo)

    def show_message(
        self, title: str, body: str, accent: str | None = None,
        demo: bool = False, *, reset_scroll: bool = True,
    ) -> None:
        self._message = (title, body, accent or theme.CYAN, demo)
        if not self.win.winfo_viewable():
            self._bubble_visible = False
            if self._bubble_win is not None:
                try:
                    self._bubble_win.withdraw()
                except tk.TclError:
                    pass
            return
        self._bubble_visible = True
        if reset_scroll:
            self._bubble_scroll = 0
        self._ensure_bubble_window()
        self._draw_bubble()

    def hide_message(self) -> None:
        self._bubble_visible = False
        self._bubble_scroll = 0
        if self._bubble_win is not None:
            try:
                self._bubble_win.withdraw()
            except tk.TclError:
                pass

    def _ensure_bubble_window(self) -> None:
        if self._bubble_win is not None:
            return
        win = tk.Toplevel(self.win)
        win.overrideredirect(True)
        win.configure(bg=theme.CHROMA)
        try:
            win.attributes("-transparentcolor", theme.CHROMA)
            win.attributes("-topmost", bool(self.app.cfg.get("always_on_top")))
        except tk.TclError:
            pass
        canvas = tk.Canvas(
            win, width=BUBBLE_WIDTH, height=60, bg=theme.CHROMA,
            highlightthickness=0, bd=0,
        )
        canvas.pack(fill="both", expand=True)
        canvas.bind("<MouseWheel>", self._bubble_wheel)
        canvas.bind("<Button-1>", lambda e: None)
        self._bubble_win = win
        self._bubble_canvas = canvas

    def _bubble_wheel(self, event: tk.Event) -> str:
        if not self._bubble_visible:
            return "break"
        max_scroll = max(0, len(self._bubble_lines) - self._bubble_visible_lines())
        if max_scroll <= 0:
            return "break"
        step = -2 if event.delta > 0 else 2
        self._bubble_scroll = max(0, min(max_scroll, self._bubble_scroll + step))
        self._draw_bubble()
        return "break"

    @staticmethod
    def _bubble_visible_lines() -> int:
        return 13

    def set_reaction(self, kind: str, duration: float = 1.35) -> None:
        if kind not in ("pat", "poke"):
            return
        self.reaction = kind
        self._reaction_until = time.monotonic() + duration
        self.frame_index = 0

    def refresh_message(self) -> None:
        self.app.compose_pet_message()

    def _draw_bubble_legacy(self) -> None:
        if not self._alive:
            return
        self.canvas.delete("bubble")
        title, body, accent, demo = self._message
        accent = {
            theme.CYAN: light.AQUA,
            theme.MINT: light.MINT,
            theme.RED: light.CORAL,
            theme.YELLOW: light.GOLD,
            theme.PURPLE: light.PURPLE,
        }.get(accent, accent)
        inner_w = self.bubble_x2 - self.bubble_x1 - 30
        body_lines = wrap_pixels(body, self.body_font, inner_w, max_lines=2)
        if body and not body_lines:
            body_lines = [""]
        title_h = 23
        line_h = 17
        height = 18 + title_h + len(body_lines) * line_h + 8
        if not body_lines:
            height = 46
        y1 = 8
        y2 = y1 + height
        round_rect(
            self.canvas,
            self.bubble_x1,
            y1,
            self.bubble_x2,
            y2,
            16,
            fill="#FFFDF8",
            outline="#B9DDE7",
            width=1,
            tags=("bubble", "clickable"),
        )
        # 小尾巴
        tail = (self.bubble_x1 + self.bubble_x2) // 2
        self.canvas.create_polygon(
            tail - 10,
            y2 - 1,
            tail + 10,
            y2 - 1,
            tail,
            y2 + 10,
            fill="#FFFDF8",
            outline="#B9DDE7",
            width=1,
            tags=("bubble", "clickable"),
        )
        self.canvas.create_line(
            tail - 8,
            y2 - 1,
            tail + 10,
            y2 - 1,
            fill="#FFFDF8",
            width=2,
            tags=("bubble",),
        )
        # 状态点
        self.canvas.create_oval(
            self.bubble_x1 + 15,
            y1 + 16,
            self.bubble_x1 + 22,
            y1 + 23,
            fill=accent,
            outline="",
            tags=("bubble", "clickable"),
        )
        self.canvas.create_text(
            self.bubble_x1 + 29,
            y1 + 12,
            text=title,
            fill=light.TEXT,
            font=self.title_font,
            anchor="nw",
            tags=("bubble", "clickable"),
        )
        if demo:
            badge_w = 44
            round_rect(
                self.canvas,
                self.bubble_x2 - badge_w - 12,
                y1 + 10,
                self.bubble_x2 - 12,
                y1 + 25,
                7,
                fill="#FFF3DC",
                outline="#E7C98A",
                width=1,
                tags=("bubble", "clickable"),
            )
            self.canvas.create_text(
                self.bubble_x2 - 12 - badge_w / 2,
                y1 + 17.5,
                text="DEMO",
                fill="#A57622",
                font=self.mono_font,
                tags=("bubble", "clickable"),
            )
        if body_lines:
            self.canvas.create_text(
                self.bubble_x1 + 15,
                y1 + 39,
                text="\n".join(body_lines),
                fill=light.TEXT_SOFT,
                font=self.body_font,
                anchor="nw",
                width=inner_w,
                tags=("bubble", "clickable"),
            )
        self.canvas.tag_raise("sprite")
        self.canvas.tag_raise("bubble")

    def _draw_bubble(self) -> None:
        if not self._alive:
            return
        self.canvas.delete("bubble")
        if not self._bubble_visible:
            self.hide_message()
            return
        if self._bubble_win is None or self._bubble_canvas is None:
            self._ensure_bubble_window()
        if self._bubble_win is None or self._bubble_canvas is None:
            return
        title, body, accent, demo = self._message
        accent = {
            theme.CYAN: light.AQUA,
            theme.MINT: light.MINT,
            theme.RED: light.CORAL,
            theme.YELLOW: light.GOLD,
            theme.PURPLE: light.PURPLE,
        }.get(accent, accent)
        inner_w = BUBBLE_WIDTH - 30
        lines = wrap_pixels(body, self.body_font, inner_w, max_lines=99)
        self._bubble_lines = lines
        max_lines = self._bubble_visible_lines()
        total_lines = len(lines)
        visible_count = min(max_lines, total_lines) if total_lines else 0
        body_h = visible_count * 17
        h = 48 if not body else min(300, 42 + body_h + 12)
        if total_lines > max_lines:
            h = 300
        w = BUBBLE_WIDTH
        self._bubble_canvas.configure(width=w, height=h)
        self._bubble_win.geometry(f"{w}x{h}+0+0")
        canvas = self._bubble_canvas
        canvas.delete("all")
        bubble_bottom = h - 10
        round_rect(
            canvas, 0, 0, w - 1, bubble_bottom, 16,
            fill="#FFFDF8", outline="#B9DDE7", width=1,
        )
        tail = w // 2
        canvas.create_polygon(
            tail - 10, bubble_bottom - 1,
            tail + 10, bubble_bottom - 1,
            tail, bubble_bottom + 10,
            fill="#FFFDF8", outline="#B9DDE7", width=1,
        )
        canvas.create_line(
            tail - 8, bubble_bottom - 1, tail + 8, bubble_bottom - 1,
            fill="#FFFDF8", width=2,
        )
        canvas.create_oval(15, 16, 22, 23, fill=accent, outline="")
        canvas.create_text(
            29, 12, text=title, fill=light.TEXT, font=self.title_font, anchor="nw",
        )
        if demo:
            badge_w = 44
            round_rect(
                canvas, w - badge_w - 12, 10, w - 12, 25, 7,
                fill="#FFF3DC", outline="#E7C98A", width=1,
            )
            canvas.create_text(
                w - 12 - badge_w / 2, 17.5, text="DEMO",
                fill="#A57622", font=self.mono_font,
            )
        if visible_count:
            start = min(self._bubble_scroll, max(0, total_lines - max_lines))
            shown = lines[start:start + max_lines]
            canvas.create_text(
                w // 2, 39, text="\n".join(shown),
                fill=light.TEXT_SOFT, font=self.body_font,
                anchor="n", width=inner_w, justify="left",
            )
            if total_lines > max_lines:
                track_top, track_bottom = 42, h - 26
                canvas.create_line(
                    w - 6, track_top, w - 6, track_bottom,
                    fill="#E3F0F3", width=3,
                )
                track_h = max(12, track_bottom - track_top)
                thumb_h = max(14, int(track_h * max_lines / total_lines))
                max_start = max(1, total_lines - max_lines)
                thumb_y = track_top + int(
                    (track_h - thumb_h) * min(1.0, start / max_start)
                )
                canvas.create_line(
                    w - 6, thumb_y, w - 6, thumb_y + thumb_h,
                    fill=light.AQUA, width=3,
                )
                canvas.create_text(
                    w - 12, h - 24,
                    text="滚轮",
                    fill=light.FAINT, font=self.tiny_font, anchor="ne",
                )
        # place above the sprite
        px = self.win.winfo_x()
        py = self.win.winfo_y()
        bx = px + (self.win_w - w) // 2
        by = py + SPRITE_Y - h - 10
        sw = self._bubble_win.winfo_screenwidth()
        sh = self._bubble_win.winfo_screenheight()
        bx = max(4, min(bx, sw - w - 4))
        by = max(4, min(by, sh - h - 4))
        self._bubble_win.geometry(f"{w}x{h}+{bx}+{by}")
        try:
            self._bubble_win.deiconify()
            self._bubble_win.lift()
            self._bubble_win.attributes("-topmost", bool(self.app.cfg.get("always_on_top")))
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # 动画
    # ------------------------------------------------------------------

    def _schedule_tick(self, active: str = "") -> None:
        if not self._alive:
            return
        interval = 500 if self._reduce_motion else MOOD_INTERVAL_MS.get(
            active, DEFAULT_INTERVAL_MS
        )
        self._tick_job = self.win.after(interval, self._tick)

    def _tick(self) -> None:
        if not self._alive:
            return
        self._reduce_motion = bool(self.app.cfg.get("reduce_motion"))
        if self._reduce_motion:
            active = self.reaction or self.mood
            if active not in self.frames:
                active = "idle"
            self.frame_index = 0
            self._show_current_frame()
            self._schedule_tick(active)
            return

        if self.reaction and time.monotonic() < self._reaction_until:
            active = self.reaction
        else:
            self.reaction = ""
            active = self.mood
        if active not in self.frames:
            # Never decode 100+ frames on the Tk thread during a click.
            self._request_mood(active)
        count = len(self.frames.get(active, self.frames["idle"]))
        step = MOOD_FRAME_STEP.get(active, 1)
        self.frame_index = (self.frame_index + step) % count
        self._show_current_frame()
        self._schedule_tick(active)

    def apply_settings(self) -> None:
        self.set_topmost(bool(self.app.cfg.get("always_on_top")))
        scale = self._normalize_scale(self.app.cfg.get("pet_scale"))
        if abs(scale - self.scale) > 0.01:
            self.set_scale(scale)
        self._reduce_motion = bool(self.app.cfg.get("reduce_motion"))

    def destroy(self) -> None:
        self._alive = False
        if self._bubble_win is not None:
            try:
                self._bubble_win.destroy()
            except tk.TclError:
                pass
            self._bubble_win = None
            self._bubble_canvas = None
        if self._mini is not None:
            try:
                self._mini.destroy()
            except tk.TclError:
                pass
            self._mini = None
        for job in (self._tick_job, self._fade_job, self._drain_job):
            if job:
                try:
                    self.win.after_cancel(job)
                except tk.TclError:
                    pass
        self._tick_job = None
        self._fade_job = None
        self._drain_job = None
        try:
            self._frame_pool.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass
        if self._layer is not None:
            try:
                self._layer.close()
            except Exception:
                pass
        try:
            self._save_position()
        except Exception:
            pass
        try:
            self.win.destroy()
        except tk.TclError:
            pass
