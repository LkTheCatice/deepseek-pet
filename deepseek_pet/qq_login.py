"""NapCat WebUI client: QR login, quick login and login status.

NapCat exposes a small HTTP API on its WebUI port (default 6099).  Auth is a
two-step dance we verified against the installed build:

    POST /api/auth/login   {"hash": sha256(token + ".napcat")}
        -> {"data": {"Credential": "..."}}
    every other call:      Authorization: Bearer <Credential>

The QQ login QR endpoint returns a *URL* (`https://txz.qq.com/p?k=...`), so the
picture is drawn locally by `deepseek_pet.qr`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from pathlib import Path
from typing import Any, Callable
from urllib.request import Request, urlopen

from . import qr

log = logging.getLogger(__name__)

DEFAULT_PORT = 6099


class NapCatError(RuntimeError):
    pass


def find_webui_config(root: Path) -> dict[str, Any] | None:
    """Locate napcat/config/webui.json inside an installed NapCat."""
    root = Path(root)
    if not root.exists():
        return None
    patterns = [
        "NapCat.*.Shell/versions/*/resources/app/napcat/config/webui.json",
        "**/resources/app/napcat/config/webui.json",
        "**/napcat/config/webui.json",
    ]
    for pattern in patterns:
        for path in sorted(root.glob(pattern)):
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(data, dict) and data.get("token"):
                return {"port": int(data.get("port") or DEFAULT_PORT),
                        "host": str(data.get("host") or "127.0.0.1"),
                        "token": str(data["token"]), "path": str(path)}
    return None


def hash_token(token: str) -> str:
    return hashlib.sha256((token + ".napcat").encode("utf-8")).hexdigest()


class NapCatClient:
    def __init__(self, port: int = DEFAULT_PORT, token: str = "", host: str = "127.0.0.1") -> None:
        self.port = int(port)
        self.token = token
        self.host = "127.0.0.1" if host in ("::", "0.0.0.0", "") else host
        self.credential = ""

    def _request(self, path: str, payload: dict[str, Any] | None = None, timeout: float = 8.0) -> dict[str, Any]:
        url = f"http://{self.host}:{self.port}{path}"
        data = None
        headers = {"Content-Type": "application/json", "User-Agent": "DeepSeekPet/2.0"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
        if self.credential:
            headers["Authorization"] = f"Bearer {self.credential}"
        request = Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
        try:
            with urlopen(request, timeout=timeout) as response:
                body = response.read().decode("utf-8", "replace")
        except Exception as exc:   # noqa: BLE001 - 网络错误原样带出去
            raise NapCatError(f"连不上 NapCat（{self.host}:{self.port}）：{exc}") from exc
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError as exc:
            raise NapCatError(f"NapCat 返回了非 JSON：{body[:120]}") from exc
        if not isinstance(parsed, dict):
            raise NapCatError("NapCat 返回格式不对")
        return parsed

    def login(self) -> str:
        if not self.token:
            raise NapCatError("没有 WebUI token（还没装好 NapCat，或配置里没写）")
        payload = self._request("/api/auth/login", {"hash": hash_token(self.token)})
        data = payload.get("data") if isinstance(payload.get("data"), dict) else None
        if payload.get("code") != 0 or not data or not data.get("Credential"):
            raise NapCatError(str(payload.get("message") or "登录 NapCat WebUI 失败"))
        self.credential = str(data["Credential"])
        return self.credential

    def _call(self, path: str, payload: dict[str, Any] | None = None) -> Any:
        if not self.credential:
            self.login()
        result = self._request(path, payload)
        if result.get("code") != 0:
            raise NapCatError(str(result.get("message") or path))
        return result.get("data")

    def status(self) -> dict[str, Any]:
        data = self._call("/api/QQLogin/CheckLoginStatus", {})
        return data if isinstance(data, dict) else {}

    def qrcode_url(self) -> str:
        data = self._call("/api/QQLogin/GetQQLoginQrcode", {})
        if isinstance(data, dict):
            return str(data.get("qrcode") or "")
        raise NapCatError("没拿到二维码")

    def refresh_qrcode(self) -> str:
        data = self._call("/api/QQLogin/RefreshQRcode", {})
        if isinstance(data, dict):
            return str(data.get("qrcodeurl") or "")
        return ""

    def quick_login_list(self) -> list[str]:
        data = self._call("/api/QQLogin/GetQuickLoginList", None)
        return [str(x) for x in data] if isinstance(data, list) else []

    def quick_login(self, uin: str) -> None:
        self._call("/api/QQLogin/SetQuickLogin", {"uin": str(uin)})

    def login_info(self) -> dict[str, Any]:
        data = self._call("/api/QQLogin/GetQQLoginInfo", {})
        return data if isinstance(data, dict) else {}

    def logout(self) -> None:
        """NapCat 没有 /Logout 接口（实测 404），只能重启它的 QQ 进程来登出。

        重启后 QQ 处于未登录状态，用户可以扫另一个号；原来的「快速登录」列表还在。
        """
        self._call("/api/QQLogin/RestartNapCat", {})
        self.credential = ""


def kick_reverse_ws(client: NapCatClient, url: str, token: str, name: str = "DeepSeekPet") -> None:
    """Force NapCat to retry *now*: identical config is ignored, so toggle enable."""
    config = client._call("/api/OB11Config/GetConfig", {})
    if not isinstance(config, dict):
        return
    network = config.get("network") or {}
    clients = network.get("websocketClients") if isinstance(network, dict) else None
    if not isinstance(clients, list):
        return
    for entry in clients:
        if isinstance(entry, dict) and entry.get("name") == name:
            entry["enable"] = False
            client._call("/api/OB11Config/SetConfig", {"config": json.dumps(config, ensure_ascii=False)})
            entry["enable"] = True
            entry["url"] = url
            entry["token"] = token
            client._call("/api/OB11Config/SetConfig", {"config": json.dumps(config, ensure_ascii=False)})
            return


def ensure_reverse_ws(client: NapCatClient, url: str, token: str, name: str = "DeepSeekPet") -> bool:
    """Make NapCat dial us back (OneBot v11 reverse WS). Returns True if changed.

    NapCat applies `OB11Config/SetConfig` immediately — verified: the pet
    connected 2 s later, no restart and no logout needed.
    """
    config = client._call("/api/OB11Config/GetConfig", {})
    if not isinstance(config, dict):
        raise NapCatError("拿不到 OneBot 配置")
    network = config.setdefault("network", {})
    if not isinstance(network, dict):
        raise NapCatError("OneBot 配置格式不对")
    clients = network.setdefault("websocketClients", [])
    if not isinstance(clients, list):
        clients = []
        network["websocketClients"] = clients
    entry = {
        "name": name,
        "enable": True,
        "url": url,
        "reportSelfMessage": False,
        "messagePostFormat": "array",
        "token": token,
        "debug": False,
        "heartInterval": 60000,
        "reconnectInterval": 5000,   # 重连快点：桌宠重启后不用干等 30 秒
    }
    kept = [c for c in clients if not (isinstance(c, dict) and c.get("name") == name)]
    changed = True
    for existing in kept:
        if isinstance(existing, dict) and existing.get("url") == url and existing.get("token") == token:
            changed = False
            break
    kept.append(entry)
    clients[:] = kept
    # 即使没变化也重推一次：SetConfig 会让 NapCat 立刻重连（省得等 30 秒重试）。
    client._call("/api/OB11Config/SetConfig", {"config": json.dumps(config, ensure_ascii=False)})
    return changed


def disable_ws_client(client: NapCatClient, name: str) -> bool:
    """把另一个 OneBot WS 客户端关掉（切托管时避免两边抢着连）。"""
    config = client._call("/api/OB11Config/GetConfig", {})
    if not isinstance(config, dict):
        return False
    network = config.get("network")
    if not isinstance(network, dict):
        return False
    clients = network.get("websocketClients")
    if not isinstance(clients, list):
        return False
    changed = False
    for entry in clients:
        if isinstance(entry, dict) and entry.get("name") == name and entry.get("enable"):
            entry["enable"] = False
            changed = True
    if changed:
        client._call("/api/OB11Config/SetConfig",
                     {"config": json.dumps(config, ensure_ascii=False)})
    return changed


class LoginFlow:
    """Drives one QR login attempt and reports progress on a worker thread."""

    def __init__(self, client: NapCatClient,
                 emit: Callable[[str, dict[str, Any]], None],
                 timeout: float = 180.0) -> None:
        self.client = client
        self.emit = emit
        self.timeout = timeout
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def start(self, launch: Callable[[], None] | None = None) -> None:
        self._thread = threading.Thread(target=self._run, args=(launch,), daemon=True, name="qq-login")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self, launch: Callable[[], None] | None) -> None:
        try:
            self.emit("status", {"text": "正在连接 NapCat…"})
            if not self._wait_port(4.0):
                if launch is not None:
                    self.emit("status", {"text": "启动 NapCat…"})
                    launch()
                if not self._wait_port(40.0):
                    self.emit("error", {"text": "NapCat 没有响应（检查它是否起来了、WebUI 端口对不对）"})
                    return
            self.client.login()
            state = self.client.status()
            if state.get("isLogin"):
                self.emit("done", {"uin": self._self_id(), "phase": state.get("loginPhase", "")})
                return
            url = self.client.qrcode_url() or state.get("qrcodeurl") or ""
            if not url:
                url = self.client.refresh_qrcode()
            if not url:
                self.emit("error", {"text": "NapCat 没给出二维码链接"})
                return
            self._emit_qr(url)
            deadline = time.time() + self.timeout
            last_phase = ""
            while time.time() < deadline and not self._stop.is_set():
                time.sleep(1.5)
                state = self.client.status()
                phase = str(state.get("loginPhase") or "")
                if state.get("isLogin"):
                    self.emit("done", {"uin": self._self_id(), "phase": phase})
                    return
                if phase and phase != last_phase:
                    last_phase = phase
                    self.emit("status", {"text": _phase_text(phase), "phase": phase})
                    if phase in ("qrcode_expired", "failed"):
                        fresh = self.client.refresh_qrcode()
                        if fresh:
                            self._emit_qr(fresh)
                elif state.get("loginError"):
                    self.emit("error", {"text": str(state["loginError"])})
                    return
            self.emit("error", {"text": "二维码过期了，点「刷新二维码」再来一次"})
        except NapCatError as exc:
            self.emit("error", {"text": str(exc)})
        except Exception as exc:   # noqa: BLE001
            log.exception("QQ 扫码登录失败")
            self.emit("error", {"text": f"登录出错：{exc}"})

    def _wait_port(self, seconds: float) -> bool:
        deadline = time.time() + seconds
        while time.time() < deadline and not self._stop.is_set():
            try:
                self.client._request("/api/auth/login", {"hash": "probe"}, timeout=2.0)
                return True
            except NapCatError:
                time.sleep(0.6)
        return False

    def _emit_qr(self, url: str) -> None:
        try:
            image = qr.to_png(url, scale=5, border=3)
        except Exception as exc:   # noqa: BLE001
            self.emit("error", {"text": f"二维码生成失败：{exc}"})
            return
        self.emit("qrcode", {"url": url, "image": image})

    def _self_id(self) -> str:
        try:
            info = self.client.login_info()
        except NapCatError:
            return ""
        for key in ("uin", "uid", "user_id"):
            value = info.get(key)
            if value:
                return str(value)
        return ""


def _phase_text(phase: str) -> str:
    return {
        "waiting_qrcode": "等二维码…",
        "qrcode_scanned": "已扫码，请在手机上确认",
        "initializing": "正在登录…",
        "ready": "登录成功",
        "reconnecting": "重连中…",
        "qrcode_expired": "二维码过期，正在刷新",
        "failed": "登录失败，正在刷新",
    }.get(phase, phase or "等待中")
