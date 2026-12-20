"""On-demand local ASR installer for Bilibili transcription.

The runtime lives on D: when available, while the Bilibili plugin keeps its
fixed ``.venv-asr`` / ``.hf-cache`` paths via directory junctions.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .paths import home_dir

Callback = Callable[[dict[str, Any]], None]

MIRRORS = (
    "https://pypi.org/simple",
    "https://mirrors.ustc.edu.cn/pypi/simple",
    "https://mirrors.aliyun.com/pypi/simple",
)
HF_MIRRORS = ("https://hf-mirror.com", "https://huggingface.co")


def _bili_home() -> Path:
    raw = os.environ.get("DSH_HOME")
    return (Path(raw) if raw else Path.home() / ".dsh") / "bili-duty"


def _asr_root() -> Path:
    base = Path("D:/DeepSeekPet/asr") if Path("D:/").exists() else home_dir() / "asr"
    base.mkdir(parents=True, exist_ok=True)
    return base


class AsrInstaller:
    def __init__(self, app) -> None:
        self.app = app
        self.root = _asr_root()
        self.venv = self.root / "venv"
        self.models = self.root / "models"
        self.python = self.venv / "Scripts" / "python.exe"
        self.log_path = self.root / "install.log"
        self.state_path = self.root / "state.json"
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.state: dict[str, Any] = self._load_state()

    def _load_state(self) -> dict[str, Any]:
        try:
            value = json.loads(self.state_path.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except Exception:
            return {}

    def _save(self, **patch: Any) -> None:
        self.state.update(patch)
        self.state["updated_at"] = time.time()
        try:
            self.state_path.write_text(
                json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def ready(self) -> bool:
        local_model = self.models / "faster-whisper-small"
        return self.python.is_file() and (
            (self.models / "hub").is_dir() or (local_model / "model.bin").is_file()
        )

    def status(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "ready": self.ready(),
            "state": dict(self.state),
            "root": str(self.root),
            "log": str(self.log_path),
        }

    def _log(self, text: str) -> None:
        try:
            with self.log_path.open("a", encoding="utf-8") as handle:
                handle.write(text.rstrip() + "\n")
        except OSError:
            pass

    def _emit(self, callback: Callback, status: str, message: str = "") -> None:
        payload = {
            "status": status,
            "message": message,
            "ready": self.ready(),
            "running": self.running,
            "root": str(self.root),
        }
        try:
            self.app.root.after(0, lambda: callback(payload))
        except Exception:
            pass

    def begin(self, callback: Callback) -> None:
        with self._lock:
            if self.running:
                return
            self._thread = threading.Thread(
                target=self._run, args=(callback,), daemon=True, name="asr-install"
            )
            self._thread.start()

    def _run(self, callback: Callback) -> None:
        try:
            self._install(callback)
        except Exception as exc:
            self._log(f"安装失败：{type(exc).__name__}: {exc}")
            self._save(state="error", message=str(exc))
            self._emit(callback, "error", f"{type(exc).__name__}: {exc}")

    def _uv(self) -> str | None:
        for path in (
            _bili_home() / "bin" / "uv.exe",
            shutil.which("uv"),
        ):
            if path and Path(path).is_file():
                return str(path)
        return None

    def _download_modelscope(self, target: Path) -> bool:
        """Fallback when HuggingFace/mirror is unreachable.

        ModelScope serves the same CTranslate2 files from a domestic endpoint;
        the local directory is then passed directly to WhisperModel.
        """
        target.mkdir(parents=True, exist_ok=True)
        repo = "https://www.modelscope.cn/models/Systran/faster-whisper-small"
        files = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")
        try:
            for name in files:
                dest = target / name
                if dest.is_file() and dest.stat().st_size > 100:
                    continue
                url = f"{repo}/resolve/master/{name}"
                self._log(f"下载 {url}")
                request = urllib.request.Request(url, headers={"User-Agent": "DeepSeekPet/2.0"})
                with urllib.request.urlopen(request, timeout=60) as response, dest.open("wb") as out:
                    total = int(response.headers.get("content-length") or 0)
                    done = 0
                    while True:
                        chunk = response.read(1024 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
                        done += len(chunk)
                        if total:
                            self._log(f"  {name}: {done * 100 // total}%")
                if dest.stat().st_size < 100:
                    raise RuntimeError(f"{name} 下载为空")
            self._log(f"ModelScope 模型下载完成：{target}")
            return True
        except Exception as exc:
            self._log(f"ModelScope 下载失败：{type(exc).__name__}: {exc}")
            return False

    def _run_cmd(self, args: list[str], env: dict[str, str] | None = None) -> int:
        self._log("$ " + " ".join(args))
        proc = subprocess.run(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        for line in (proc.stdout or "").splitlines():
            self._log(line)
        return proc.returncode

    def _junction(self, link: Path, target: Path) -> None:
        if link.exists():
            # A real existing venv/cache belongs to the plugin; never destroy it.
            return
        target.mkdir(parents=True, exist_ok=True)
        cmd = ["cmd.exe", "/c", "mklink", "/J", str(link), str(target)]
        if self._run_cmd(cmd) != 0:
            self._log(f"无法建立目录联接：{link} -> {target}")

    def _install(self, callback: Callback) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} 安装本地 ASR ===")
        self._save(state="installing", message="准备目录")
        self._emit(callback, "progress", "准备 D 盘目录…")

        self.venv.parent.mkdir(parents=True, exist_ok=True)
        self.models.mkdir(parents=True, exist_ok=True)
        state = _bili_home()
        state.mkdir(parents=True, exist_ok=True)
        self._junction(state / ".venv-asr", self.venv)
        self._junction(state / ".hf-cache", self.models)

        uv = self._uv()
        if uv:
            self._emit(callback, "progress", "创建独立 Python 环境…")
            if not self.python.is_file():
                code = self._run_cmd(
                    [uv, "venv", "--seed", "--python", sys.executable, str(self.venv)]
                )
                if code != 0 or not self.python.is_file():
                    raise RuntimeError("创建 ASR Python 环境失败，详见安装日志")
        else:
            self._emit(callback, "progress", "创建 venv（没有找到 uv）…")
            if not self.python.is_file():
                self._run_cmd([sys.executable, "-m", "venv", str(self.venv)])
            if not self.python.is_file():
                raise RuntimeError("创建 ASR Python 环境失败")

        self._emit(callback, "progress", "安装 faster-whisper（可能需要几分钟）…")
        packages = ["faster-whisper", "av>=12,<17", "yt-dlp"]
        installed = False
        for mirror in MIRRORS:
            args = (
                [uv, "pip", "install", "--python", str(self.python), "-i", mirror, *packages]
                if uv
                else [str(self.python), "-m", "pip", "install", "-i", mirror, *packages]
            )
            if self._run_cmd(args) == 0:
                installed = True
                break
        if not installed:
            raise RuntimeError("安装 faster-whisper 失败，可能是网络问题")

        self._emit(callback, "progress", "下载 Whisper small 模型（约 500 MB）…")
        model_ok = False
        for hf in HF_MIRRORS:
            env = dict(os.environ)
            env.update(
                {
                    "HF_ENDPOINT": hf,
                    "HF_HOME": str(self.models),
                    "HF_HUB_DISABLE_XET": "1",
                    "PYTHONIOENCODING": "utf-8",
                }
            )
            code = self._run_cmd(
                [
                    str(self.python),
                    "-c",
                    "from faster_whisper import WhisperModel; "
                    "WhisperModel('small', device='cpu', compute_type='int8'); print('model ok')",
                ],
                env=env,
            )
            if code == 0:
                model_ok = True
                break
        local_model = self.models / "faster-whisper-small"
        if not model_ok:
            self._emit(callback, "progress", "HuggingFace 不可达，改从 ModelScope 下载模型…")
            if self._download_modelscope(local_model):
                env = dict(os.environ)
                env["PYTHONIOENCODING"] = "utf-8"
                code = self._run_cmd(
                    [
                        str(self.python),
                        "-c",
                        "from faster_whisper import WhisperModel; "
                        f"WhisperModel({str(local_model)!r}, device='cpu', compute_type='int8'); "
                        "print('model ok')",
                    ],
                    env=env,
                )
                model_ok = code == 0
        if not model_ok:
            raise RuntimeError("下载 Whisper 模型失败（HuggingFace 和 ModelScope 都不可用）")

        # The plugin's asr.py prefers this local directory when present.
        try:
            (self.models / "hub").mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

        # Let the Bilibili plugin actually use it next round.
        cfg = state / "config.json"
        try:
            value = json.loads(cfg.read_text(encoding="utf-8-sig"))
            if isinstance(value, dict):
                value["transcribe"] = True
                value["asrInstalled"] = True
                cfg.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            self._log(f"启用 transcribe 失败：{exc}")

        self._save(state="ready", message="本地 ASR 已就绪")
        self._log("=== 安装完成 ===")
        self._emit(callback, "ready", "本地 ASR 已就绪；下一轮无字幕视频会自动转写。")
