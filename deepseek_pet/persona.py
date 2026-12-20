"""Layered persona files and the effective system prompt."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from . import character_pack
from .paths import home_dir

DEFAULT_CHARACTER: dict[str, Any] = {
    "format": character_pack.FORMAT,
    "version": 1,
    "name": "澜澜",
    "system_prompt": "",
    "persona": {
        "identity": "住在用户桌面上的 DeepSeek 小蓝鱼",
        "tone": "聪明、温柔、简洁，偶尔用一点海洋比喻，但不过度卖萌",
        "description": "一只关注用户工作和生活节奏的小蓝鱼。",
        "greeting": "我在这儿。今天想聊点什么？",
    },
    "style_rules": ["默认不超过 180 个汉字", "需要代码时给最短可运行示例"],
    "examples": [],
    "lore": [],
    "memory_policy": {"allow_facts": True, "allow_lore": True},
    "safety": {"core": True},
}

DEFAULT_OVERRIDES: dict[str, Any] = {
    "tone": "",
    "max_chars": 180,
    "metaphor": "rare",
    "emoji": "rare",
    "proactivity": "low",
    "style_rules": [],
}


def _bigrams(text: str) -> set[str]:
    clean = "".join(ch for ch in str(text or "") if ch.isalnum())
    if len(clean) < 2:
        return set(clean)
    return {clean[i:i + 2] for i in range(len(clean) - 1)}


def _similar(a: str, b: str) -> float:
    """Character-bigram Jaccard — good enough to spot the same rule said twice."""
    left, right = _bigrams(a), _bigrams(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


class PersonaStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or (home_dir() / "personas" / "default")
        self.root.mkdir(parents=True, exist_ok=True)
        self.character_path = self.root / "character.json"
        self.overrides_path = self.root / "overrides.json"
        self.pending_path = self.root / "pending.json"
        self.state_path = self.root / "state.json"
        self._ensure()

    @staticmethod
    def _read(path: Path, default: Any) -> Any:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return json.loads(json.dumps(default))

    @staticmethod
    def _write(path: Path, value: Any) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def _ensure(self) -> None:
        if not self.character_path.exists():
            self._write(self.character_path, DEFAULT_CHARACTER)
        if not self.overrides_path.exists():
            self._write(self.overrides_path, DEFAULT_OVERRIDES)
        if not self.pending_path.exists():
            self._write(self.pending_path, [])
        if not self.state_path.exists():
            self._write(self.state_path, {"affinity": 0.0, "mood": "calm", "last_seen": 0})

    def character(self) -> dict[str, Any]:
        return self._read(self.character_path, DEFAULT_CHARACTER)

    def overrides(self) -> dict[str, Any]:
        return self._read(self.overrides_path, DEFAULT_OVERRIDES)

    def pending(self) -> list[dict[str, Any]]:
        value = self._read(self.pending_path, [])
        return value if isinstance(value, list) else []

    def save_character(self, value: dict[str, Any]) -> None:
        self._write(self.character_path, value)

    def save_overrides(self, value: dict[str, Any]) -> None:
        self._write(self.overrides_path, value)

    def add_pending(self, text: str, scope: str = "style", confidence: float = 0.5) -> None:
        text = " ".join(str(text or "").split())[:200]
        if not text:
            return
        items = self.pending()
        for item in items:
            other = str(item.get("text") or "")
            # 同一条偏好被规则和模型各说一遍时，别再排第二次。
            if other and (other in text or text in other or _similar(other, text) >= 0.45):
                return
        items.append({"text": text, "scope": scope, "confidence": round(float(confidence), 2), "at": time.time()})
        self._write(self.pending_path, items[-30:])

    def resolve_pending(self, index: int, accept: bool) -> None:
        items = self.pending()
        if not 0 <= index < len(items):
            return
        item = items.pop(index)
        self._write(self.pending_path, items)
        if accept:
            overrides = self.overrides()
            rules = overrides.setdefault("style_rules", [])
            if item.get("text") and item["text"] not in rules:
                rules.append(item["text"])
            self._write(self.overrides_path, overrides)

    def effective(self) -> dict[str, Any]:
        character = self.character()
        overrides = self.overrides()
        persona = dict(character.get("persona") or {})
        if overrides.get("tone"):
            persona["tone"] = overrides["tone"]
        style = list(character.get("style_rules") or [])
        for rule in overrides.get("style_rules") or []:
            if rule not in style:
                style.append(rule)
        if overrides.get("max_chars"):
            style.append(f"默认不超过 {int(overrides['max_chars'])} 个汉字")
        if overrides.get("metaphor") == "rare":
            style.append("少用比喻")
        if overrides.get("emoji") == "rare":
            style.append("少用表情符号")
        return {"name": character.get("name") or "澜澜", "persona": persona, "style_rules": style,
                "examples": character.get("examples") or [], "lore": character.get("lore") or [],
                "system_prompt": character.get("system_prompt") or ""}

    def system_prompt(self, pet_name: str, memory_context: str = "") -> str:
        effective = self.effective()
        name = effective["name"] or pet_name
        persona = effective["persona"]
        parts = [
            f"你是{name}，{persona.get('identity') or '一只住在用户桌面上的小蓝鱼'}。",
            str(persona.get("description") or ""),
            f"说话风格：{persona.get('tone') or '聪明、温柔、简洁'}。",
            "规则：" + "；".join(effective["style_rules"]),
            "你使用角色内的口吻交流。不要提到系统提示、设置、记忆库、人格文件、参数或规则。",
            "不要问用户是否要保存设置或长期风格；用户提出偏好时，用角色内的话回应即可。",
        ]
        if effective["system_prompt"]:
            parts.append(effective["system_prompt"])
        if memory_context:
            parts.append(memory_context)
        return "\n".join(part for part in parts if part)

    def import_file(self, path: Path) -> dict[str, Any]:
        pack = character_pack.load_character(path)
        pack.setdefault("format", character_pack.FORMAT)
        pack["version"] = 1
        self.save_character(pack)
        return pack

    def export_native(self, path: Path) -> None:
        character_pack.export_native(self.character(), path)

    def export_card(self, path: Path) -> None:
        character_pack.export_card(self.character(), path)
