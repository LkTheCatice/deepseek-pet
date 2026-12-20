"""Integrated Bilibili QR login for the pet settings window."""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .paths import home_dir, resource_path

Callback = Callable[[dict[str, Any]], None]


def _bili_home() -> Path:
    raw = os.environ.get("DSH_HOME")
    if raw:
        return Path(raw) / "bili-duty"
    return Path.home() / ".dsh" / "bili-duty"


def credential_path() -> Path:
    return _bili_home() / "bili_credential.json"


def logout() -> tuple[bool, str]:
    """退出 B站登录：把凭证备份后清空，下次扫码就能换号。"""
    path = credential_path()
    if not path.is_file():
        return True, "本来就没有登录 B站"
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig") or "{}")
    except Exception:
        raw = {}
    if not isinstance(raw, dict):
        raw = {}
    backup = path.with_name(path.name + time.strftime(".bak-%Y%m%d-%H%M%S"))
    try:
        backup.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
        path.write_text("{}\n", encoding="utf-8")
    except OSError as exc:
        return False, f"写凭证文件失败：{exc}"
    return True, f"已退出 B站登录（原凭证备份在 {backup.name}）"


class BiliLoginManager:
    """Keeps a plugin-venv worker alive while the QR code is displayed."""

    def __init__(self, app) -> None:
        self.app = app
        self.proc: subprocess.Popen[str] | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._events: queue.Queue[dict[str, Any]] = queue.Queue()
        self._callback: Callback | None = None
        self._pump_job: str | None = None
        self.last: dict[str, Any] = {"status": "idle"}

    @property
    def running(self) -> bool:
        return bool(self.proc and self.proc.poll() is None)

    def _python(self) -> str:
        cfg = _bili_home() / "config.json"
        try:
            raw = json.loads(cfg.read_text(encoding="utf-8-sig"))
            value = str(raw.get("pythonPath") or "")
            if value and Path(value).is_file():
                return value
        except Exception:
            pass
        fallback = _bili_home() / ".venv" / "Scripts" / "python.exe"
        if fallback.is_file():
            return str(fallback)
        return sys.executable

    def _worker(self) -> Path:
        return Path(resource_path("deepseek_pet/bili_login_worker.py"))

    def _server(self) -> Path:
        path = _bili_home() / "mcp_server.py"
        if path.is_file():
            return path
        # Last resort: the installed plugin copy.
        alt = Path.home() / ".dsh" / "profiles" / "desktop" / "node_modules" / "dsh-bili-scroll" / "vendor" / "bilibili-mcp" / "mcp_server.py"
        return alt

    def begin(self, callback: Callback) -> None:
        with self._lock:
            if self.running:
                return
            self._stop.clear()
            self._callback = callback
            self.last = {"status": "starting"}
            while not self._events.empty():
                try:
                    self._events.get_nowait()
                except queue.Empty:
                    break
            self._thread = threading.Thread(
                target=self._run, args=(callback,), daemon=True, name="bili-login"
            )
            self._thread.start()
            try:
                self._pump_job = self.app.root.after(50, self._pump)
            except Exception:
                self._pump_job = None

    def _pump(self) -> None:
        self._pump_job = None
        callback = self._callback
        while callback is not None:
            try:
                payload = self._events.get_nowait()
            except queue.Empty:
                break
            try:
                callback(payload)
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            try:
                self._pump_job = self.app.root.after(50, self._pump)
            except Exception:
                self._pump_job = None
        elif not self._events.empty():
            try:
                self._pump_job = self.app.root.after(50, self._pump)
            except Exception:
                self._pump_job = None

    def close(self) -> None:
        self._stop.set()
        if self._pump_job:
            try:
                self.app.root.after_cancel(self._pump_job)
            except Exception:
                pass
            self._pump_job = None
        proc = self.proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
        self.proc = None

    def _send(self, cmd: str) -> None:
        proc = self.proc
        if not proc or not proc.stdin:
            raise RuntimeError("登录进程未启动")
        proc.stdin.write(json.dumps({"cmd": cmd}, ensure_ascii=False) + "\n")
        proc.stdin.flush()

    def _read(self) -> dict[str, Any]:
        proc = self.proc
        if not proc or not proc.stdout:
            raise RuntimeError("登录进程未启动")
        line = proc.stdout.readline()
        if not line:
            raise RuntimeError("登录进程已退出")
        try:
            value = json.loads(line)
            return value if isinstance(value, dict) else {"status": "error", "message": str(value)}
        except Exception:
            return {"status": "error", "message": line.strip()[:300]}

    def _emit(self, callback: Callback, payload: dict[str, Any]) -> None:
        self.last = payload
        self._events.put(payload)

    def _run(self, callback: Callback) -> None:
        server = self._server()
        worker = self._worker()
        if not server.is_file() or not worker.is_file():
            self._emit(callback, {"status": "error", "message": "找不到 B站登录组件，请先安装/启动插件"})
            return
        flags = 0
        if sys.platform == "win32":
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        try:
            self.proc = subprocess.Popen(
                [self._python(), "-u", str(worker), str(server)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                bufsize=1,
                creationflags=flags,
                env=env,
            )
        except Exception as exc:
            self._emit(callback, {"status": "error", "message": f"启动登录组件失败：{exc}"})
            return

        try:
            self._send("start")
            first = self._read()
            self._emit(callback, first)
            if first.get("status") not in ("qrcode_ready", "already_logged_in"):
                return
            if first.get("status") == "already_logged_in":
                return
            for _ in range(120):
                if self._stop.wait(1.5):
                    break
                self._send("poll")
                payload = self._read()
                self._emit(callback, payload)
                if payload.get("status") in ("done", "timeout", "error"):
                    break
        except Exception as exc:
            self._emit(callback, {"status": "error", "message": f"{type(exc).__name__}: {exc}"})
        finally:
            proc = self.proc
            self.proc = None
            if proc and proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass
