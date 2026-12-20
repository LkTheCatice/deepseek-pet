"""看图：用「视觉模型」把图片变成一段文字描述，再喂给现在这个文本模型。

deepseek-chat 本身不看图，所以这里走 OpenAI 兼容的 `/chat/completions`：
把图片压成 JPEG data URI 发过去，拿回一句画面描述。
支持 DashScope（qwen-vl）、智谱 GLM-4V、Gemini 的 OpenAI 兼容口、OneAPI/NewAPI 等。
"""

from __future__ import annotations

import base64
import io
import json
import logging
import urllib.error
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)

DEFAULT_PROMPT = (
    "用两三句中文描述这张图片：画面里有什么、在做什么、有没有文字或界面元素；"
    "如果是表情包或梗图，说明它想表达的情绪或梗。不要编造看不清的细节。"
)
# 太长没用还费 token：长边压到 1024 再发。
DEFAULT_MAX_SIDE = 1024
DEFAULT_TIMEOUT = 45.0


def _encode(path: Path, max_side: int) -> str | None:
    """把图片读成 data URI。压到 max_side 以内、转 JPEG，失败返回 None。"""
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    try:
        from PIL import Image

        with Image.open(io.BytesIO(raw)) as image:
            image = image.convert("RGB")
            longest = max(image.size)
            if longest > max_side:
                scale = max_side / float(longest)
                size = (max(1, int(image.width * scale)), max(1, int(image.height * scale)))
                image = image.resize(size, Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=85)
        payload = buffer.getvalue()
    except Exception:  # noqa: BLE001 - 不是图片就走原始字节
        payload = raw
        if len(payload) > 4_000_000:
            return None
    mime = "image/jpeg"
    if payload[:3] == b"\xff\xd8\xff":
        mime = "image/jpeg"
    elif payload[:8] == b"\x89PNG\r\n\x1a\n":
        mime = "image/png"
    return f"data:{mime};base64," + base64.b64encode(payload).decode("ascii")


def build_payload(model: str, images: list[str], prompt: str,
                  max_tokens: int = 320) -> dict:
    """组一次多模态请求体（单独抽出来方便测试）。"""
    content: list[dict] = [{"type": "text", "text": prompt or DEFAULT_PROMPT}]
    for data_uri in images:
        content.append({"type": "image_url", "image_url": {"url": data_uri}})
    return {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "max_tokens": max_tokens,
        "temperature": 0.2,
    }


def parse_reply(raw: str) -> str:
    """从 OpenAI 风格的回复里取第一段文本。"""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return ""
    choices = payload.get("choices") or []
    if not choices:
        return ""
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = [str(item.get("text") or "") for item in content if isinstance(item, dict)]
        return " ".join(part for part in parts if part).strip()
    return ""


class VisionClient:
    """一个极简的视觉客户端；配置不全就 available() 为 False。"""

    def __init__(self, base_url: str, api_key: str, model: str,
                 prompt: str = "", max_side: int = DEFAULT_MAX_SIDE,
                 timeout: float = DEFAULT_TIMEOUT) -> None:
        self.base_url = str(base_url or "").strip().rstrip("/")
        self.api_key = str(api_key or "").strip()
        self.model = str(model or "").strip()
        self.prompt = str(prompt or "").strip() or DEFAULT_PROMPT
        self.max_side = max(256, int(max_side or DEFAULT_MAX_SIDE))
        self.timeout = float(timeout or DEFAULT_TIMEOUT)

    def available(self) -> bool:
        return bool(self.base_url and self.api_key and self.model)

    def describe(self, paths: list[Path], prompt: str | None = None) -> str:
        """把几张图一起发过去，回一段描述；失败返回空串。

        `prompt` 给了就用调用方的要求（比如陪伴小屋的转述规则），
        没给才用桌宠自己的默认提示词。
        """
        if not self.available() or not paths:
            return ""
        instruction = str(prompt or "").strip() or self.prompt
        uris: list[str] = []
        for path in paths[:2]:
            uri = _encode(Path(path), self.max_side)
            if uri:
                uris.append(uri)
        if not uris:
            return ""
        body = json.dumps(
            build_payload(self.model, uris, instruction), ensure_ascii=False
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "replace")[:200]
            except Exception:  # noqa: BLE001
                pass
            log.warning("看图失败（HTTP %s）：%s", exc.code, detail or exc.reason)
            return ""
        except Exception as exc:  # noqa: BLE001
            log.warning("看图失败：%s", exc)
            return ""
        text = parse_reply(raw)
        return text[:600]
