"""配置、API Key 安全存储与持久化。"""

from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
import sys
import threading
from ctypes import wintypes
from pathlib import Path
from typing import Any

from .paths import data_file

log = logging.getLogger(__name__)

MODELS = ("deepseek-reasoner", "deepseek-chat")

DEFAULTS: dict[str, Any] = {
    "base_url": "https://api.deepseek.com",
    "model": "deepseek-reasoner",
    "data_source": "dsh",
    # 本机中转（AstrBot 用的那个 Anthropic 兼容口，最终落到 DSH 账号）
    "shim_url": "http://127.0.0.1:63661",
    # 对话/总结用哪个引擎：留空=跟随 data_source；可选 dsh / api / shim
    "chat_engine": "",
    "context_limit": 128000,
    "max_tokens": 700,
    "temperature": 0.7,
    "always_on_top": True,
    "sound": True,
    # 每轮对话后用小请求抽一次长期事实 / 风格偏好（见 memory.py）。
    "memory_auto_extract": True,
    # QQ 交流（OneBot v11；NapCat 负责登录小号，见 qq_agent.py）。
    "qq_enabled": False,
    # QQ 谁托管：legacy = 原生（桌宠自建 OneBot 通道，占 6199）；
    #            astrbot = 交给 AstrBot（aiocqhttp / 官方 bot），桌宠不再接 QQ。
    # 两者互斥：选一个就停掉另一个，不会同时说话。
    "qq_backend": "legacy",
    "qq_mode": "reverse",
    "qq_host": "127.0.0.1",
    "qq_port": 6199,
    "qq_token": "",
    "qq_owner": "",
    "qq_pair_code": "",
    "qq_allow_private": True,
    "qq_allow_group": False,
    "qq_groups": [],
    "qq_whitelist": [],
    "qq_reply_strangers": True,
    "qq_group_at_only": True,
    "qq_max_chars": 180,
    "qq_group_max_chars": 90,
    # QQ 回复的采样温度：太低会像客服念稿，太高会跑题。0.4–0.7 比较自然。
    "qq_temperature": 0.55,
    "qq_rate_per_hour": 30,
    "qq_batch_seconds": 5.0,
    "qq_batch_private_seconds": 1.5,
    "qq_group_followup_seconds": 15.0,
    "qq_digest_idle_seconds": 180.0,
    "qq_auto_offline": False,
    "qq_auto_offline_minutes": 60,
    "qq_nicknames": ["澜澜", "小蓝鱼", "大肥鱼"],
    "qq_all_at_reply": False,
    # 看图：本地 OCR 读图里的文字（依赖 rapidocr-onnxruntime，可选）。
    "qq_vision_ocr": True,
    "qq_group_image_always": False,
    "qq_image_max": 2,
    # 梗库：给 QQ 回复加一小段 B 站/群聊梗（data/memes.json 可改）。
    "qq_memes": True,
    # —— AstrBot 联动 ——
    # 打开后桌宠的对话交给 AstrBot（它在 6185 提供 Open API）。
    "astrbot_enabled": False,
    "astrbot_url": "http://127.0.0.1:6185",
    "astrbot_api_key": "",
    "astrbot_username": "pet",
    "astrbot_dir": "D:/AstrBot",
    "astrbot_autostart": False,
    # 把桌宠的人格设定和最近几轮对话一起发给 AstrBot，切过去后说话风格不变。
    "astrbot_sync_persona": True,
    # QQ 交给 AstrBot 时，NapCat 要连的 OneBot WS（AstrBot 的 aiocqhttp 地址）。
    "astrbot_ws_url": "ws://127.0.0.1:6199/ws",
    "astrbot_ws_token": "",
    # 看图：文本模型不看图，所以用 OpenAI 兼容的视觉模型把图描述成文字。
    # 兼容 DashScope（qwen-vl）、智谱 GLM-4V、Gemini 的 OpenAI 口、OneAPI/NewAPI。
    "vision_enabled": False,
    "vision_base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "vision_api_key": "",
    "vision_model": "qwen3.8-flash",
    "vision_prompt": "",
    "vision_max_side": 1024,
    # 把看图能力暴露成本机 OpenAI 兼容接口，AstrBot 之类可以指过来复用同一个 key。
    "vision_bridge_enabled": True,
    "vision_bridge_port": 63662,
    "vision_bridge_token": "",
    "qq_quiet_hours": "",
    "qq_napcat_dir": "D:/DeepSeekPet/napcat",
    "reduce_motion": False,
    "auto_start": False,
    "refresh_minutes": 5,
    "pet_name": "澜澜",
    "pet_scale": 1.0,
    "balance_day": "",
    "balance_start": 0.0,
    "balance_account": "",
    "basin_line": 1.0,
    "bubble_status_seconds": 5.0,
    "bubble_chat_seconds": 8.0,
    "bubble_event_interval": 90.0,
    "bubble_event_seconds": 5.0,
    "pet_x": None,
    "pet_y": None,
    "dashboard_x": None,
    "dashboard_y": None,
    # 元 / 百万 tokens，仅用于本地估算；实际以官方账单为准。
    "price_cache_hit": 0.2,
    "price_input": 2.0,
    "price_output": 3.0,
}


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_ready() -> bool:
    return sys.platform == "win32"


def _protect(raw: bytes) -> bytes:
    if not _dpapi_ready():
        raise OSError("DPAPI only available on Windows")

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    buffer = ctypes.create_string_buffer(raw, len(raw))
    blob_in = _DataBlob(
        len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))
    )
    blob_out = _DataBlob()

    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    ok = crypt32.CryptProtectData(
        ctypes.byref(blob_in),
        "DeepSeekPet API Key",
        None,
        None,
        None,
        0x1,  # CRYPTPROTECT_UI_FORBIDDEN
        ctypes.byref(blob_out),
    )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _unprotect(raw: bytes) -> bytes:
    if not _dpapi_ready():
        raise OSError("DPAPI only available on Windows")

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    buffer = ctypes.create_string_buffer(raw, len(raw))
    blob_in = _DataBlob(
        len(raw), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))
    )
    blob_out = _DataBlob()

    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(blob_in),
        None,
        None,
        None,
        None,
        0x1,
        ctypes.byref(blob_out),
    )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def protect_secret(secret: str) -> str:
    """把 API Key 变成只能由当前 Windows 用户解开的字符串。"""
    if not secret:
        return ""
    raw = secret.encode("utf-8")
    try:
        return "dpapi:" + base64.b64encode(_protect(raw)).decode("ascii")
    except Exception as exc:  # DPAPI 在极少数精简系统上不可用
        log.warning("DPAPI 不可用，API Key 将以本机编码形式保存: %s", exc)
        return "b64:" + base64.b64encode(raw).decode("ascii")


def unprotect_secret(value: str) -> str:
    if not value:
        return ""
    try:
        if value.startswith("dpapi:"):
            raw = base64.b64decode(value[6:])
            return _unprotect(raw).decode("utf-8")
        if value.startswith("b64:"):
            return base64.b64decode(value[4:]).decode("utf-8")
    except Exception as exc:
        log.warning("API Key 解密失败: %s", exc)
    return ""


class Config:
    """线程安全的简单配置对象。"""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else data_file("config.json")
        self._lock = threading.RLock()
        self._data: dict[str, Any] = dict(DEFAULTS)
        self._key_enc = ""
        self.load()

    # ---------- 持久化 ----------

    def load(self) -> None:
        with self._lock:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
                if not isinstance(raw, dict):
                    raise ValueError("config root must be an object")
                for key, default in DEFAULTS.items():
                    value = raw.get(key, default)
                    if isinstance(default, bool):
                        value = bool(value)
                    self._data[key] = value
                self._key_enc = str(raw.get("api_key", "") or "")
            except FileNotFoundError:
                pass
            except Exception as exc:
                log.warning("读取配置失败，使用默认值: %s", exc)

    def save(self) -> None:
        with self._lock:
            payload = dict(self._data)
            payload["api_key"] = self._key_enc
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp, self.path)

    # ---------- 基本读写 ----------

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, DEFAULTS.get(key, default))

    def set(self, key: str, value: Any, *, save: bool = True) -> None:
        with self._lock:
            self._data[key] = value
            if save:
                self.save()

    def update(self, values: dict[str, Any]) -> None:
        with self._lock:
            self._data.update(values)
            self.save()

    # ---------- API Key ----------

    def api_key(self) -> str:
        env = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        if env:
            return env
        with self._lock:
            enc = self._key_enc
        return unprotect_secret(enc)

    def key_source(self) -> str:
        if os.environ.get("DEEPSEEK_API_KEY", "").strip():
            return "env"
        return "config" if self._key_enc else "none"

    def set_api_key(self, key: str, *, save: bool = True) -> None:
        key = key.strip()
        with self._lock:
            self._key_enc = protect_secret(key)
            if save:
                self.save()

    def clear_api_key(self) -> None:
        self.set_api_key("")

    def masked_key(self) -> str:
        key = self.api_key()
        if not key:
            return ""
        if len(key) <= 10:
            return key[:2] + "•" * max(2, len(key) - 2)
        return f"{key[:6]}…{key[-4:]}"

    # ---------- 派生值 ----------

    def base_url(self) -> str:
        return str(self.get("base_url") or DEFAULTS["base_url"]).strip().rstrip("/")

    def chat_url(self) -> str:
        base = self.base_url()
        if base.endswith("/chat/completions"):
            return base
        return base + "/chat/completions"

    def balance_url(self) -> str:
        base = self.base_url()
        if base.endswith("/chat/completions"):
            base = base[: -len("/chat/completions")]
        if base.endswith("/v1"):
            base = base[:-3]
        return base.rstrip("/") + "/user/balance"

    def pricing(self) -> dict[str, float]:
        return {
            "cache_hit": float(self.get("price_cache_hit") or 0.2),
            "input": float(self.get("price_input") or 2.0),
            "output": float(self.get("price_output") or 3.0),
        }


def format_money(value: float | None, currency: str = "CNY") -> str:
    if value is None:
        return "—"
    symbol = {"CNY": "¥", "USD": "$"}.get(currency.upper(), currency + " ")
    if abs(value) >= 1000:
        return f"{symbol}{value:,.2f}"
    return f"{symbol}{value:.2f}"


def format_tokens(value: int | float | None) -> str:
    if value is None:
        return "—"
    value = int(value)
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if value >= 10_000:
        return f"{value / 1000:.1f}K"
    if value >= 1000:
        return f"{value / 1000:.2f}K"
    return str(value)
