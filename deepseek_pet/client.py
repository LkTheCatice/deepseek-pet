"""DeepSeek API 客户端：流式对话、思考内容、用量与余额。"""

from __future__ import annotations

import json
import logging
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from typing import Any

log = logging.getLogger(__name__)

USER_AGENT = "DeepSeekPet/1.0 (+desktop pet)"


class APIError(RuntimeError):
    def __init__(
        self, message: str, *, status: int | None = None, code: str = ""
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code

    def __str__(self) -> str:
        return self.message


def friendly_http_error(status: int, detail: str) -> str:
    base = {
        400: "请求格式有误",
        401: "API Key 无效或已过期，请到设置里检查",
        402: "DeepSeek 账户余额不足，请充值后再试",
        403: "该 API Key 没有访问权限",
        404: "接口地址不正确，请检查 Base URL",
        422: "请求参数不被接受，请检查模型名称",
        429: "请求太频繁或达到限流，稍等一会儿再试",
        500: "DeepSeek 服务器开小差了，请稍后重试",
        502: "DeepSeek 网关暂时不可用，请稍后重试",
        503: "DeepSeek 服务繁忙，请稍后重试",
        504: "DeepSeek 响应超时，请稍后重试",
    }.get(status, f"请求失败（HTTP {status}）")
    detail = (detail or "").strip()
    if detail and len(detail) > 180:
        detail = detail[:177] + "..."
    return f"{base}：{detail}" if detail else base


def _decode_error_body(raw: bytes) -> str:
    text = raw.decode("utf-8", "replace").strip()
    try:
        payload = json.loads(text)
        error = payload.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or error.get("type") or "")
        if isinstance(error, str):
            return error
        if isinstance(payload.get("message"), str):
            return payload["message"]
    except Exception:
        pass
    return text


def iter_sse_data(lines: Iterator[str] | Iterator[bytes]) -> Iterator[str]:
    """把 text/event-stream 的 data 行拼成完整事件。"""
    buffer: list[str] = []
    for raw_line in lines:
        if isinstance(raw_line, bytes):
            line = raw_line.decode("utf-8", "replace")
        else:
            line = str(raw_line)
        line = line.rstrip("\r\n")
        if line == "":
            if buffer:
                yield "\n".join(buffer)
                buffer.clear()
            continue
        if line.startswith(":"):
            continue
        if line.startswith("data:"):
            buffer.append(line[5:].lstrip())
    if buffer:
        yield "\n".join(buffer)


class DeepSeekClient:
    def __init__(self, api_key: str, base_url: str, timeout: float = 120.0):
        self.api_key = api_key.strip()
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _url(self, kind: str) -> str:
        if kind == "balance":
            base = self.base_url
            if base.endswith("/chat/completions"):
                base = base[: -len("/chat/completions")]
            if base.endswith("/v1"):
                base = base[:-3]
            return base.rstrip("/") + "/user/balance"
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return self.base_url + "/chat/completions"

    def _request(
        self, url: str, *, payload: dict[str, Any] | None = None
    ) -> urllib.request.Request:
        if not self.api_key:
            raise APIError("还没有配置 API Key，点开设置填入即可")
        if not url.lower().startswith(("https://", "http://")):
            raise APIError("Base URL 需要以 https:// 或 http:// 开头")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream"
            if payload is not None
            else "application/json",
            "User-Agent": USER_AGENT,
        }
        data = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        return urllib.request.Request(url, data=data, headers=headers)

    def _open(
        self, request: urllib.request.Request
    ) -> Any:
        try:
            return urllib.request.urlopen(request, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            detail = _decode_error_body(exc.read())
            raise APIError(
                friendly_http_error(exc.code, detail), status=exc.code
            ) from exc
        except urllib.error.URLError as exc:
            reason = exc.reason
            if isinstance(reason, socket.timeout):
                raise APIError("连接 DeepSeek 超时，请检查网络") from exc
            if isinstance(reason, socket.gaierror):
                raise APIError("无法解析 DeepSeek 域名，请检查网络或代理") from exc
            raise APIError(f"无法连接 DeepSeek：{reason}") from exc
        except TimeoutError as exc:
            raise APIError("连接 DeepSeek 超时，请检查网络") from exc

    # ---------- 流式对话 ----------

    def stream_chat(
        self,
        messages: list[dict[str, str]],
        *,
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 700,
        cancel: threading.Event | None = None,
    ) -> Iterator[dict[str, Any]]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
            "max_tokens": int(max_tokens),
        }
        if model != "deepseek-reasoner":
            payload["temperature"] = float(temperature)
        request = self._request(self._url("chat"), payload=payload)
        response = self._open(request)
        usage: dict[str, Any] | None = None
        finish_reason: str | None = None
        started = time.perf_counter()
        try:
            for data in iter_sse_data(response):
                if cancel is not None and cancel.is_set():
                    break
                if data == "[DONE]":
                    break
                try:
                    event = json.loads(data)
                except json.JSONDecodeError:
                    log.debug("忽略无法解析的 SSE: %r", data[:200])
                    continue

                if isinstance(event.get("error"), dict):
                    err = event["error"]
                    raise APIError(
                        str(err.get("message") or "DeepSeek 返回了错误")
                    )

                if isinstance(event.get("usage"), dict):
                    usage = event["usage"]

                choices = event.get("choices") or []
                if not choices:
                    continue
                choice = choices[0] or {}
                if choice.get("finish_reason"):
                    finish_reason = str(choice["finish_reason"])
                delta = choice.get("delta") or {}
                reasoning = delta.get("reasoning_content")
                content = delta.get("content")
                if reasoning:
                    yield {
                        "type": "reasoning",
                        "text": reasoning,
                        "t": time.perf_counter() - started,
                    }
                if content:
                    yield {
                        "type": "content",
                        "text": content,
                        "t": time.perf_counter() - started,
                    }
            yield {
                "type": "done",
                "usage": usage or {},
                "finish_reason": finish_reason,
                "elapsed": time.perf_counter() - started,
            }
        except (socket.timeout, TimeoutError) as exc:
            raise APIError("接收响应超时，请重试") from exc
        except OSError as exc:
            if cancel is not None and cancel.is_set():
                return
            raise APIError(f"连接中断：{exc}") from exc
        finally:
            try:
                response.close()
            except Exception:
                pass

    # ---------- 余额 ----------

    def balance(self) -> dict[str, Any]:
        request = self._request(self._url("balance"))
        try:
            with self._open(request) as response:
                raw = response.read()
        except APIError:
            raise
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            raise APIError("余额接口返回了无法解析的数据") from exc
        infos = []
        for item in payload.get("balance_infos") or []:
            if not isinstance(item, dict):
                continue
            infos.append(
                {
                    "currency": str(item.get("currency") or "CNY"),
                    "total_balance": float(item.get("total_balance") or 0),
                    "granted_balance": float(item.get("granted_balance") or 0),
                    "topped_up_balance": float(
                        item.get("topped_up_balance") or 0
                    ),
                }
            )
        chosen = next(
            (x for x in infos if x["currency"] == "CNY"),
            infos[0] if infos else {"currency": "CNY", "total_balance": 0.0},
        )
        return {
            "is_available": bool(payload.get("is_available")),
            "balance_infos": infos,
            "currency": chosen.get("currency", "CNY"),
            "total_balance": float(chosen.get("total_balance", 0.0)),
            "granted_balance": float(chosen.get("granted_balance", 0.0)),
            "topped_up_balance": float(chosen.get("topped_up_balance", 0.0)),
            "fetched_at": time.time(),
        }


# ---------------------------------------------------------------------------
# 演示模式
# ---------------------------------------------------------------------------

DEMO_THOUGHT = (
    "先把问题拆成两个部分：它是什么，以及它为什么反直觉。"
    "如果直接抛定义，桌宠的气泡会太长；不如用一个小蓝鱼的比喻，"
    "再补一句“不是超光速通信”，最后给一个能立刻记住的结论。"
)
DEMO_ANSWER = (
    "量子纠缠像一对共享心情的小蓝鱼：无论隔多远，一条转身，"
    "另一条的状态也会随之确定。它不是超光速通信，"
    "而是测量结果之间的关联。"
)
DEMO_USAGE = {
    "prompt_tokens": 186,
    "completion_tokens": 142,
    "total_tokens": 328,
    "prompt_cache_hit_tokens": 128,
    "prompt_cache_miss_tokens": 58,
}
DEMO_BALANCE = {
    "is_available": True,
    "balance_infos": [
        {
            "currency": "CNY",
            "total_balance": 42.18,
            "granted_balance": 2.18,
            "topped_up_balance": 40.0,
        }
    ],
    "currency": "CNY",
    "total_balance": 42.18,
    "granted_balance": 2.18,
    "topped_up_balance": 40.0,
}


def demo_stream(
    prompt: str = "",
    *,
    cancel: threading.Event | None = None,
) -> Iterator[dict[str, Any]]:
    """无需 API Key 也能完整体验界面与动画。"""
    started = time.perf_counter()
    thought = DEMO_THOUGHT
    answer = DEMO_ANSWER
    if "标题" in prompt:
        thought = (
            "标题要有画面感，也要让人一眼知道主题。先想三个方向："
            "治愈、悬疑、技术感，再各给一个短标题。"
        )
        answer = "1. 《海面以下，星光未眠》\n2. 《第 128K 号蓝鲸》\n3. 《把答案交给浪花》"
    elif "代码" in prompt or "Python" in prompt:
        thought = (
            "用户想要一个能马上用的小技巧。选“按出现顺序去重”最实用，"
            "代码要短，并且说明它为什么比 set 更适合。"
        )
        answer = (
            "用 dict.fromkeys 去重且保留顺序：\n"
            "list(dict.fromkeys(['鲸', '鱼', '鲸']))  # ['鲸', '鱼']\n"
            "一行代码，O(n) 复杂度。"
        )
    elif "今天" in prompt:
        thought = "先看一眼窗外……嗯，给一个轻松、可执行的小建议就好。"
        answer = "适合把最难的那件事先做 20 分钟，然后奖励自己一杯热的。慢慢来，比较快。"

    try:
        for char in thought:
            if cancel is not None and cancel.is_set():
                return
            time.sleep(0.018)
            yield {
                "type": "reasoning",
                "text": char,
                "t": time.perf_counter() - started,
            }
        for char in answer:
            if cancel is not None and cancel.is_set():
                return
            time.sleep(0.026)
            yield {
                "type": "content",
                "text": char,
                "t": time.perf_counter() - started,
            }
        yield {
            "type": "done",
            "usage": dict(DEMO_USAGE),
            "finish_reason": "stop",
            "elapsed": time.perf_counter() - started,
        }
    except GeneratorExit:
        return


def demo_balance() -> dict[str, Any]:
    result = dict(DEMO_BALANCE)
    result["balance_infos"] = [dict(item) for item in DEMO_BALANCE["balance_infos"]]
    result["fetched_at"] = time.time()
    return result
