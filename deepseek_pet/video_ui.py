"""Pet-side video storyboard viewer.

It reuses the reviewed storyboard CLI, runs with ASR disabled and no cookies,
and only produces local image/text.  No model call is made by the pet.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, ttk
from urllib.parse import urlparse

from PIL import Image, ImageTk

from . import cache_paths, video_profiles
from .paths import resource_path

ALLOWED_HOSTS = {
    "www.bilibili.com", "bilibili.com", "b23.tv", "www.youtube.com",
    "youtube.com", "youtu.be", "m.youtube.com",
}


def _node() -> str | None:
    candidates = [
        shutil.which("node"),
        r"E:\Nodejs\node.exe",
        r"C:\Program Files\nodejs\node.exe",
        r"C:\Program Files (x86)\nodejs\node.exe",
    ]
    for item in candidates:
        if item and Path(item).is_file():
            return str(item)
    return None


def _check_input(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("请输入 B站/YouTube 链接或本地视频路径")
    parsed = urlparse(value)
    if parsed.scheme in ("http", "https"):
        if parsed.hostname not in ALLOWED_HOSTS:
            raise ValueError("目前只允许 B站 / YouTube 链接")
        if parsed.scheme != "https":
            raise ValueError("只接受 HTTPS 链接")
        return value
    path = Path(value).expanduser()
    if not path.is_file():
        raise ValueError("本地视频不存在")
    return str(path)


def _storyboard_cmd() -> Path:
    root = resource_path("vendor/dsh-video-storyboard")
    return root / "bin" / "storyboard.mjs"


def format_evidence(path: Path) -> str:
    """Render storyboard evidence as a compact, readable index."""
    try:
        import json

        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        try:
            return path.read_text(encoding="utf-8", errors="replace")[:12000]
        except OSError:
            return ""

    def clock(value: object) -> str:
        try:
            total = max(0, int(float(value or 0)))
        except (TypeError, ValueError):
            total = 0
        return f"{total // 60:02d}:{total % 60:02d}"

    lines = [
        "视频分镜",
        f"时长：{clock(data.get('duration'))}",
        f"画面：{data.get('size') or '—'}",
        f"分镜：{data.get('cells_total') or len(data.get('cells') or [])} 格 / "
        f"{len({c.get('sheet', 1) for c in (data.get('cells') or [])})} 张",
        f"切点：{data.get('cuts_total', 0)}",
        "",
    ]
    for cell in data.get("cells") or []:
        try:
            index = int(cell.get("cell") or 0)
        except (TypeError, ValueError):
            continue
        start = clock(cell.get("from"))
        end = clock(cell.get("to"))
        line = f"{index:02d}. {start}–{end}"
        cuts = cell.get("cuts")
        if cuts:
            line += f" · {cuts} 个切点"
        lines.append(line)
        text = " ".join(str(cell.get("text") or "").split())
        if text:
            lines.append(f"    {text[:300]}")
    if len(lines) <= 6:
        lines.append("没有更多可读文本；可点击分镜图查看画面。")
    return "\n".join(lines)


def _run_storyboard(source: str, out: Path, profile: str = "standard") -> str:
    # Remove leftovers from a previous crash, then use a fresh directory so
    # downloaded source video can be deleted as soon as analysis ends.
    for stale in cache_paths.media_dir().glob("dsh-pet-video-*"):
        if stale.is_dir():
            shutil.rmtree(stale, ignore_errors=True)
    node = _node()
    if not node:
        raise RuntimeError("找不到 Node.js，无法运行 storyboard")
    script = _storyboard_cmd()
    if not script.is_file():
        raise RuntimeError("缺少 storyboard 组件")
    env = os.environ.copy()
    env["PATH"] = r"E:\AI\ffmpeg;E:\AI\yt-dlp;" + env.get("PATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    media_dir = tempfile.mkdtemp(prefix="dsh-pet-video-", dir=str(cache_paths.media_dir()))
    env["DSH_VIDEO_MEDIA_DIR"] = media_dir
    env["DSH_VIDEO_CACHE_DIR"] = str(cache_paths.storyboard_cache_dir())
    spec = video_profiles.get(profile)
    cmd = [
        node, str(script), source,
        "--cells", str(spec["cells"]),
        "--scan-height", str(spec["scan_height"]),
        "--transcript", "off",
        "--out", str(out),
    ]
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=300, env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        text = (result.stdout or "") + (("\n" + result.stderr) if result.stderr else "")
        if result.returncode != 0 or not out.exists():
            raise RuntimeError(text.strip()[-2000:] or "storyboard 生成失败")
        return text.strip()
    finally:
        # Downloaded source video lives only for this analysis; keep the
        # storyboard PNG/evidence, delete the temporary media copy.
        shutil.rmtree(media_dir, ignore_errors=True)


def open_video_window(app) -> None:
    existing = getattr(app, "_video_window", None)
    if existing is not None:
        try:
            existing.lift()
            return
        except tk.TclError:
            pass
    win = tk.Toplevel(app.root)
    win.title("看视频 · storyboard")
    win.geometry("760x640")
    win.configure(bg="#FFFDF8")
    app._video_window = win
    app._video_photo = None

    url_var = tk.StringVar()
    status_var = tk.StringVar(value="输入 B站/YouTube 链接，故事板约 1900 token/次；ASR 已关闭")
    ttk.Label(win, text="视频链接").place(x=18, y=14)
    ttk.Entry(win, textvariable=url_var, width=76).place(x=90, y=12)
    ttk.Button(win, text="生成分镜", command=lambda: start()).place(x=650, y=10)
    ttk.Label(win, textvariable=status_var, foreground="#607D8B").place(x=18, y=48)

    image_label = ttk.Label(win, text="尚未生成", anchor="center")
    image_label.place(x=18, y=80, width=430, height=470)
    text = tk.Text(win, width=42, height=30, wrap="word")
    text.place(x=460, y=80, width=280, height=470)

    def load_cached(out: Path) -> None:
        if not out.exists():
            return
        image = Image.open(out).convert("RGB")
        image.thumbnail((420, 460), Image.Resampling.LANCZOS)
        photo = ImageTk.PhotoImage(image, master=win)
        app._video_photo = photo
        image_label.configure(image=photo, text="")
        evidence = out.with_suffix(".evidence.json")
        if evidence.exists():
            text.delete("1.0", "end")
            text.insert("end", evidence.read_text(encoding="utf-8", errors="replace")[:12000])

    def start() -> None:
        try:
            source = _check_input(url_var.get())
        except ValueError as exc:
            messagebox.showerror("看视频", str(exc), parent=win)
            return
        key = hashlib.sha1(source.encode("utf-8")).hexdigest()[:16]
        out = cache_paths.video_dir() / f"{key}.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.exists():
            load_cached(out)
            status_var.set("已读取本地缓存")
            return
        status_var.set("正在下载/扫描，最多几分钟…")
        win.update_idletasks()

        def work() -> None:
            try:
                log = _run_storyboard(source, out)
                win.after(0, lambda: (load_cached(out), status_var.set(log[-500:] or "完成")))
            except Exception as exc:
                win.after(0, lambda: (status_var.set("失败"), messagebox.showerror("看视频", str(exc), parent=win)))

        threading.Thread(target=work, daemon=True, name="pet-storyboard").start()

    def open_source() -> None:
        source = url_var.get().strip()
        if source.startswith(("http://", "https://")):
            webbrowser.open(source)

    ttk.Button(win, text="打开原视频", command=open_source).place(x=18, y=575)
    ttk.Button(win, text="清空", command=lambda: (text.delete("1.0", "end"), image_label.configure(image="", text="尚未生成"))).place(x=120, y=575)
    ttk.Button(win, text="关闭", command=lambda: (setattr(app, "_video_window", None), win.destroy())).place(x=200, y=575)

    def close() -> None:
        app._video_window = None
        win.destroy()

    win.protocol("WM_DELETE_WINDOW", close)
