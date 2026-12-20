"""本地中转客户端：用 63661 上的 Anthropic 兼容接口拿一段完整回复。

这条链路最终落到 DSH 里登录的 DeepSeek 账号，所以桌宠不需要 sk- key。
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any

DEFAULT_URL = "http://127.0.0.1:63661"
DEFAULT_MODEL = "deepseek-chat"


def complete(messages: list[dict[str, str]], base: str = DEFAULT_URL,
             model: str = DEFAULT_MODEL, max_tokens: int = 700,
             temperature: float = 0.7, timeout: float = 180.0) -> str:
    """把 OpenAI 风格的 messages 发过去，返回纯文本。"""
    system_parts: list[str] = []
    turns: list[dict[str, Any]] = []
    for item in messages or []:
        role = str(item.get("role") or "user")
        content = str(item.get("content") or "")
        if not content:
            continue
        if role == "system":
            system_parts.append(content)
        else:
            turns.append({"role": "assistant" if role == "assistant" else "user",
                          "content": [{"type": "text", "text": content}]})
    body: dict[str, Any] = {
        "model": model,
        "max_tokens": max(64, int(max_tokens)),
        "temperature": max(0.0, min(1.5, float(temperature))),
        "stream": False,
        "messages": turns,
    }
    if system_parts:
        body["system"] = "\n".join(system_parts)
    request = urllib.request.Request(
        str(base or DEFAULT_URL).rstrip("/") + "/v1/messages",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"content-type": "application/json", "anthropic-version": "2023-06-01"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8", "replace"))
    blocks = payload.get("content") or []
    return "".join(str(block.get("text") or "") for block in blocks
                   if isinstance(block, dict) and block.get("type") == "text").strip()


def health(base: str = DEFAULT_URL, timeout: float = 5.0) -> bool:
    try:
        with urllib.request.urlopen(str(base).rstrip("/") + "/health", timeout=timeout) as response:
            return response.status == 200
    except Exception:
        return False
