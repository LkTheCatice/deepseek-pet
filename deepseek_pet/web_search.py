"""桌宠侧的联网搜索：面板问“查一下/搜一下”时，桌宠替它查，再把资料塞进消息。

复用 AstrBot 里已配的 AnySearch（provider_settings.websearch_anysearch_key），
没配 key 就走匿名额度；失败静默返回空列表，不影响对话。
"""

import json
import re
import urllib.request
from pathlib import Path

ENDPOINT = "https://api.anysearch.com/v1/search"

SEARCH_HINT = re.compile(
    r"(搜一下|搜搜|搜索一下|搜索|查一下|查查|帮我查|你去查|你去搜|上网查|网上查|最新消息|现在多少钱)")
_NORMALIZE = re.compile(r"^(?:你|帮我|请)?(?:去)?(?:搜一下|搜搜|搜索一下|搜索|查一下|查查|上网查|网上查)")


def _api_keys(base_dir: str | None) -> list[str]:
    root = Path(str(base_dir or "D:/AstrBot"))
    cfg = root / "data" / "cmd_config.json"
    try:
        data = json.loads(cfg.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    keys = ((data.get("provider_settings") or {}).get("websearch_anysearch_key") or [])
    if isinstance(keys, str):
        keys = [keys]
    return [str(key).strip() for key in keys if str(key).strip()]


def looks_like_search(text: str) -> bool:
    return bool(text) and bool(SEARCH_HINT.search(str(text)))


def extract_query(text: str) -> str:
    query = _NORMALIZE.sub("", str(text or "").strip()).strip(" 　，。！？?")
    return query[:80]


def search(query: str, base_dir: str | None = None, timeout: float = 8.0) -> list[dict]:
    if not query.strip():
        return []
    payload = json.dumps({"query": query, "max_results": 5, "format": "json"}).encode()
    headers = {"Content-Type": "application/json"}
    keys = _api_keys(base_dir)
    if keys:
        headers["Authorization"] = f"Bearer {keys[0]}"
    try:
        request = urllib.request.Request(ENDPOINT, data=payload, headers=headers)
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8", "replace"))
    except Exception:
        return []
    if data.get("code") not in (None, 0):
        return []
    body = data.get("data") or data
    results = []
    for item in body.get("results", [])[:5]:
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        results.append({
            "title": str(item.get("title") or "").strip(),
            "url": url,
            "snippet": str(item.get("snippet") or item.get("content") or "").strip()[:220],
        })
    return results


def format_context(query: str, results: list[dict]) -> str:
    if not results:
        return ""
    lines = [f"【刚查到的资料（网络搜索结果，关于「{query}」）】"]
    for index, item in enumerate(results, 1):
        lines.append(f"{index}. {item['title']}（{item['url']}）")
        if item.get("snippet"):
            lines.append(f"   {item['snippet']}")
    lines.append("回答时可以用这些资料，但别整段复述；确定用到哪条就带上链接。资料之外的不许编。")
    return "\n".join(lines)
