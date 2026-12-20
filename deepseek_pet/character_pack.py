"""Universal character-pack import/export.

Internal shape is the DeepSeek Pet CharacterPack. Imported files are treated as
data only; their fields never become system instructions verbatim.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FORMAT = "deepseek-pet.character"
MAX_BYTES = 2 * 1024 * 1024


def _text(value: Any, limit: int = 4000) -> str:
    return " ".join(str(value or "").split())[:limit]


def _messages(values: Any) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    if not isinstance(values, list):
        return out
    for item in values[:40]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or item.get("from") or "").lower()
        content = item.get("content")
        if isinstance(content, list):
            content = " ".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
        if role in ("human", "user"):
            role = "user"
        elif role in ("gpt", "assistant", "char"):
            role = "assistant"
        else:
            continue
        text = _text(content)
        if text:
            out.append({"role": role, "content": text})
    return out


def _from_card(raw: dict[str, Any]) -> dict[str, Any]:
    data = raw.get("data") if isinstance(raw.get("data"), dict) else raw
    name = _text(data.get("name"), 40) or "澜澜"
    description = _text(data.get("description"), 4000)
    personality = _text(data.get("personality"), 1000)
    scenario = _text(data.get("scenario"), 1000)
    first = _text(data.get("first_mes"), 500)
    example = _text(data.get("mes_example"), 3000)
    examples: list[dict[str, str]] = []
    if example:
        part: list[dict[str, str]] = []
        for line in example.splitlines():
            line = line.strip()
            if line.startswith("{{user}}:"):
                part.append({"role": "user", "content": _text(line[8:])})
            elif line.startswith("{{char}}:"):
                part.append({"role": "assistant", "content": _text(line[8:])})
            elif line in ("<START>", "<END>"):
                if part:
                    examples.append({"messages": part})
                part = []
        if part:
            examples.append({"messages": part})
    lore = []
    book = data.get("character_book")
    if isinstance(book, dict):
        for entry in (book.get("entries") or [])[:40]:
            if isinstance(entry, dict) and entry.get("content"):
                lore.append({"keys": [str(k) for k in (entry.get("keys") or [])][:8], "content": _text(entry["content"], 1000)})
    persona = " ".join(x for x in (description, personality, scenario) if x)
    return {
        "format": FORMAT, "version": 1, "name": name,
        "system_prompt": _text(data.get("system_prompt"), 3000),
        "persona": {"description": persona, "greeting": first},
        "style_rules": [], "examples": examples, "lore": lore,
        "memory_policy": {"allow_facts": True, "allow_lore": True},
        "safety": {"core": True},
    }


def load_character(path: Path) -> dict[str, Any]:
    if path.stat().st_size > MAX_BYTES:
        raise ValueError("角色包超过 2 MB")
    text = path.read_text(encoding="utf-8-sig")
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        # JSONL: one conversation or one message per line.
        messages: list[dict[str, str]] = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if isinstance(obj, dict) and isinstance(obj.get("messages"), list):
                messages.extend(_messages(obj["messages"]))
            elif isinstance(obj, dict) and isinstance(obj.get("conversations"), list):
                messages.extend(_messages(obj["conversations"]))
            elif isinstance(obj, dict):
                messages.extend(_messages([obj]))
        return {
            "format": FORMAT, "version": 1, "name": "导入角色",
            "system_prompt": "", "persona": {}, "style_rules": [],
            "examples": [{"messages": messages}] if messages else [], "lore": [],
            "memory_policy": {"allow_facts": True, "allow_lore": True},
            "safety": {"core": True},
        }
    if not isinstance(raw, dict):
        raise ValueError("角色包必须是 JSON 对象")
    if raw.get("format") == FORMAT:
        return raw
    if raw.get("spec", "").startswith("chara_card"):
        return _from_card(raw)
    if isinstance(raw.get("messages"), list) or isinstance(raw.get("conversations"), list):
        messages = _messages(raw.get("messages") or raw.get("conversations"))
        return {
            "format": FORMAT, "version": 1, "name": "导入角色",
            "system_prompt": "", "persona": {}, "style_rules": [],
            "examples": [{"messages": messages}] if messages else [], "lore": [],
            "memory_policy": {"allow_facts": True, "allow_lore": True},
            "safety": {"core": True},
        }
    raise ValueError("无法识别的角色包格式")


def export_native(pack: dict[str, Any], path: Path) -> None:
    path.write_text(json.dumps(pack, ensure_ascii=False, indent=2), encoding="utf-8")


def export_card(pack: dict[str, Any], path: Path) -> None:
    persona = pack.get("persona") or {}
    examples = pack.get("examples") or []
    lines = ["<START>"]
    for example in examples[:8]:
        for message in example.get("messages", [])[:20]:
            prefix = "{{user}}" if message.get("role") == "user" else "{{char}}"
            lines.append(f"{prefix}: {message.get('content', '')}")
    card = {
        "spec": "chara_card_v2", "spec_version": "2.0",
        "data": {
            "name": pack.get("name") or "澜澜",
            "description": persona.get("description") or "",
            "personality": persona.get("personality") or "",
            "scenario": persona.get("scenario") or "",
            "first_mes": persona.get("greeting") or "",
            "mes_example": "\n".join(lines),
            "system_prompt": pack.get("system_prompt") or "",
            "post_history_instructions": "",
            "character_book": {"entries": pack.get("lore") or []},
        },
    }
    path.write_text(json.dumps(card, ensure_ascii=False, indent=2), encoding="utf-8")
