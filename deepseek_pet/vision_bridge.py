"""本地「看图」桥：把桌宠的视觉模型包装成一个 OpenAI 兼容接口。

AstrBot 需要一个能看图的 provider；它只认 OpenAI 风格的 /v1/chat/completions。
桌宠已经有视觉模型配置了，这里在本机 127.0.0.1 上开一个小服务，
AstrBot 指过来就能复用同一份 key —— 不用在两个地方各配一次。
"""

from __future__ import annotations

import base64
import json
import logging
import tempfile
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

MODEL_ID = "pet-vision"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 63662


def _extract_prompt(payload: dict) -> str:
    """从 OpenAI 风格的 messages 里取第一段文字，当作这次看图的指令。"""
    for message in payload.get("messages") or []:
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        if isinstance(content, str) and content.strip():
            return content.strip()
        if not isinstance(content, list):
            continue
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                value = str(part.get("text") or "").strip()
                if value:
                    return value
    return ""


def _collect_images(payload: dict) -> list[Path]:
    """从 OpenAI 风格的 messages 里挑出图片，落到临时文件。"""
    paths: list[Path] = []
    messages = payload.get("messages") or []
    for message in messages:
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            if not isinstance(part, dict) or part.get("type") != "image_url":
                continue
            url = str((part.get("image_url") or {}).get("url") or "")
            if not url:
                continue
            data = b""
            if url.startswith("data:"):
                try:
                    data = base64.b64decode(url.split(",", 1)[1])
                except Exception:  # noqa: BLE001
                    continue
            elif url.startswith(("http://", "https://")):
                try:
                    request = urllib.request.Request(url, headers={"User-Agent": "DeepSeekPet"})
                    with urllib.request.urlopen(request, timeout=10) as response:
                        data = response.read(6_000_000)
                except Exception:  # noqa: BLE001
                    continue
            if not data:
                continue
            suffix = ".png" if data[:8] == b"\x89PNG\r\n\x1a\n" else ".jpg"
            handle = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
            try:
                handle.write(data)
            finally:
                handle.close()
            paths.append(Path(handle.name))
    return paths


def build_response(text: str, model: str = MODEL_ID) -> dict:
    return {
        "id": "chatcmpl-pet-vision",
        "object": "chat.completion",
        "created": 0,
        "model": model,
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": text or "（没看清这张图）"},
            "finish_reason": "stop",
        }],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }


class _Handler(BaseHTTPRequestHandler):
    server_version = "DeepSeekPetVision/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003 - 静音
        return

    # ---- 工具 ----
    def _reply(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def _authorized(self) -> bool:
        token = getattr(self.server, "pet_token", "")
        if not token:
            return True
        header = str(self.headers.get("Authorization") or "")
        return header.strip() == f"Bearer {token}"

    # ---- 路由 ----
    def do_GET(self) -> None:  # noqa: N802
        if self.path.rstrip("/").endswith("/models"):
            if not self._authorized():
                self._reply(401, {"error": "unauthorized"})
                return
            self._reply(200, {"object": "list", "data": [
                {"id": MODEL_ID, "object": "model", "owned_by": "deepseek-pet"}
            ]})
            return
        if self.path in ("/", "/health"):
            self._reply(200, {"ok": True, "model": MODEL_ID})
            return
        self._reply(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._reply(404, {"error": "not found"})
            return
        if not self._authorized():
            self._reply(401, {"error": "unauthorized"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > 30_000_000:
            self._reply(400, {"error": "bad body"})
            return
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8", "replace"))
        except json.JSONDecodeError:
            self._reply(400, {"error": "bad json"})
            return
        describe: Callable[..., str] = getattr(self.server, "pet_describe")
        images = _collect_images(payload)
        if not images:
            self._reply(200, build_response("（这条消息里没有图片）"))
            return
        prompt = _extract_prompt(payload)
        try:
            text = describe(images, prompt)
        except Exception as exc:  # noqa: BLE001
            log.warning("看图桥：调用视觉模型失败：%s", exc)
            text = ""
        finally:
            for path in images:
                try:
                    path.unlink()
                except OSError:
                    pass
        self._reply(200, build_response(text))


class VisionBridge:
    """把 describe() 暴露成 http://127.0.0.1:port/v1/chat/completions。"""

    def __init__(self, describe: Callable[[list[Path]], str],
                 host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                 token: str = "") -> None:
        self.describe = describe
        self.host = host or DEFAULT_HOST
        self.port = int(port or DEFAULT_PORT)
        self.token = str(token or "")
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._server is not None

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/v1"

    def start(self) -> tuple[bool, str]:
        if self._server is not None:
            return True, "已经在跑了"
        try:
            server = ThreadingHTTPServer((self.host, self.port), _Handler)
        except OSError as exc:
            return False, f"端口 {self.port} 起不来：{exc}"
        server.pet_describe = self.describe                      # type: ignore[attr-defined]
        server.pet_token = self.token                            # type: ignore[attr-defined]
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True,
                                  name="vision-bridge")
        thread.start()
        self._server, self._thread = server, thread
        return True, f"看图桥已启动：{self.url}"

    def stop(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:  # noqa: BLE001
                pass
        self._thread = None
