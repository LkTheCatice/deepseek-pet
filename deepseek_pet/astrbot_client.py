"""AstrBot 联动：通过 AstrBot 的 Open API（/api/v1）跟它说话、发消息。

桌宠本身不做记忆和人格时，把对话交给 AstrBot；
QQ 侧也可以由 AstrBot 的 aiocqhttp + 插件接管，桌宠只负责界面和工具。
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Any

log = logging.getLogger(__name__)


def _url(base: str, path: str) -> str:
    return str(base or "").rstrip("/") + path


def _request(base: str, path: str, api_key: str, payload: dict | None = None,
             timeout: float = 20.0, method: str | None = None) -> str:
    data = None
    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(_url(base, path), data=data, headers=headers,
                                     method=method or ("POST" if data is not None else "GET"))
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8", "replace")


def parse_reply(raw: str) -> str:
    """把 /api/v1/chat 的 SSE 流拼成一段文字。"""
    parts: list[str] = []
    for line in str(raw or "").splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            event = json.loads(payload)
        except json.JSONDecodeError:
            continue
        kind = str(event.get("type") or "")
        if kind == "plain" and isinstance(event.get("data"), str):
            parts.append(event["data"])
        elif kind == "error":
            raise RuntimeError(str(event.get("data") or "AstrBot 返回错误"))
    return "".join(parts).strip()


def chat(base: str, api_key: str, message: str, session_id: str = "pet",
         username: str = "pet", timeout: float = 120.0) -> str:
    """走 AstrBot 的 WebChat 管线回一句话（单轮流式，最后一次性返回）。"""
    raw = _request(
        base,
        "/api/v1/chat",
        api_key,
        {"message": message, "session_id": session_id, "username": username},
        timeout=timeout,
    )
    return parse_reply(raw)


def health(base: str, api_key: str, timeout: float = 8.0) -> dict[str, Any]:
    """轻量连通性检查：能列出绑定的机器人就算通。"""
    raw = _request(base, "/api/v1/im/bots", api_key, timeout=timeout)
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return {"ok": False, "error": "返回不是 JSON"}
    if str(payload.get("status")) != "ok":
        return {"ok": False, "error": str(payload.get("message") or "未知错误")}
    bots = payload.get("data") or []
    return {"ok": True, "bots": bots, "count": len(bots) if isinstance(bots, list) else 0}


def send_im(base: str, api_key: str, umo: str, message: str, timeout: float = 30.0) -> None:
    """让 AstrBot 往某个会话发消息（umo 形如 aiocqhttp:FriendMessage:12345）。"""
    _request(base, "/api/v1/im/messages", api_key,
             {"umo": umo, "message": message}, timeout=timeout)


def compose_message(prompt: str, messages: list[dict[str, str]] | None = None,
                    *, sync: bool = True, history: int = 6,
                    system_limit: int = 1200, line_limit: int = 300) -> str:
    """把「人格设定 + 最近几轮对话 + 这一句」拼成 AstrBot 的一条输入。

    AstrBot 的 WebChat 接口只收一段文本，它自己不带桌宠的人格和记忆；
    不拼进去的话，切过去以后说话风格会突然变成另一个人。
    """
    text = str(prompt or "").strip()
    if not sync:
        return text
    messages = messages or []
    parts: list[str] = []
    system = ""
    for item in messages:
        if str(item.get("role")) == "system":
            system = str(item.get("content") or "").strip()
            break
    if system:
        parts.append("【设定】" + system[:system_limit])
    turns = [m for m in messages if str(m.get("role")) in ("user", "assistant")]
    if turns and history > 0:
        lines = []
        for item in turns[-history:]:
            who = "用户" if str(item.get("role")) == "user" else "你"
            content = " ".join(str(item.get("content") or "").split())[:line_limit]
            if content:
                lines.append(f"{who}：{content}")
        if lines:
            parts.append("【最近的对话】\n" + "\n".join(lines))
    parts.append("【现在】" + text)
    return "\n\n".join(parts)

