"""与 DSH 桥接插件通信的本地客户端。"""

from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any


class BridgeError(RuntimeError):
    pass


def dsh_home() -> Path:
    override = os.environ.get("DSH_HOME")
    if override:
        return Path(override).expanduser()
    return Path.home() / ".dsh"


def runtime_file() -> Path:
    return dsh_home() / "pet-bridge" / "runtime.json"


def read_discovery() -> dict[str, Any] | None:
    path = runtime_file()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        port = int(data.get("port") or 0)
        token = str(data.get("token") or "")
        if not (0 < port < 65536) or not token:
            return None
        return {
            "port": port,
            "token": token,
            "pid": data.get("pid"),
            "model": data.get("model") or "deepseek-flash",
            "version": data.get("version"),
        }
    except Exception:
        return None


def _pid_alive(pid: Any) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return True
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    try:
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if handle:
            ctypes.windll.kernel32.CloseHandle(handle)
            return True
        return False
    except Exception:
        return True


class BridgeClient:
    def __init__(self, discovery: dict[str, Any]) -> None:
        self.discovery = discovery
        self.port = int(discovery["port"])
        self.token = str(discovery["token"])
        self.model = str(discovery.get("model") or "deepseek-flash")
        self.base = f"http://127.0.0.1:{self.port}"

    def _request(
        self, path: str, *, payload: dict[str, Any] | None = None
    ) -> urllib.request.Request:
        data = None
        headers = {
            "x-pet-token": self.token,
            "Accept": "text/event-stream" if payload is not None else "application/json",
            "User-Agent": "DeepSeekPet/2.0",
        }
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        return urllib.request.Request(self.base + path, data=data, headers=headers)

    def state(self, timeout: float = 8.0, force: bool = False) -> dict[str, Any]:
        request = self._request("/state?force=1" if force else "/state")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raise BridgeError(f"DSH 桥接返回 HTTP {exc.code}") from exc
        except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
            raise BridgeError("无法连接 DSH 桥接，DSH 可能没有运行") from exc
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise BridgeError("DSH 桥接返回了无法解析的数据") from exc
        if not isinstance(payload, dict):
            raise BridgeError("DSH 桥接返回格式不正确")
        return payload

    def submit_task(self, text: str, timeout: float = 10.0) -> dict[str, Any]:
        """Queue an ordinary follow-up turn on the active DSH session."""
        request = self._request("/task", payload={"text": str(text)[:8000]})
        request.add_header("Accept", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = str(json.loads(exc.read().decode("utf-8")).get("error") or "")
            except Exception:
                pass
            raise BridgeError(f"DSH 排队失败（HTTP {exc.code}）{('：' + detail) if detail else ''}") from exc
        except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
            raise BridgeError("连接 DSH 桥接超时") from exc
        try:
            value = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise BridgeError("DSH 桥接返回了无法解析的数据") from exc
        if not isinstance(value, dict) or not value.get("ok"):
            raise BridgeError(str(value.get("error") if isinstance(value, dict) else "DSH 排队失败"))
        return value

    def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        model: str | None = None,
        max_tokens: int = 700,
        temperature: float = 0.7,
        timeout: float = 180.0,
    ) -> Iterator[dict[str, Any]]:
        payload = {
            "messages": messages,
            "model": model or self.model,
            "max_tokens": int(max_tokens),
            "temperature": float(temperature),
        }
        request = self._request("/chat", payload=payload)
        try:
            response = urllib.request.urlopen(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                body = json.loads(exc.read().decode("utf-8"))
                detail = str(body.get("error") or "")
            except Exception:
                pass
            raise BridgeError(
                f"DSH 账号请求失败（HTTP {exc.code}）" + (f"：{detail}" if detail else "")
            ) from exc
        except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
            raise BridgeError("连接 DSH 桥接超时") from exc
        try:
            for raw_line in response:
                if not raw_line:
                    continue
                line = raw_line.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data:
                    continue
                try:
                    event = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if isinstance(event, dict):
                    yield event
        finally:
            try:
                response.close()
            except Exception:
                pass


def connect(timeout: float = 4.0) -> BridgeClient | None:
    discovery = read_discovery()
    if not discovery:
        return None
    if not _pid_alive(discovery.get("pid")):
        return None
    client = BridgeClient(discovery)
    # 探活，避免读到旧的 runtime.json。
    try:
        client.state(timeout=timeout)
    except Exception:
        return None
    return client
