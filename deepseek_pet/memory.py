"""Small local memory store: recent dialogue, durable facts, episodes, state."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .paths import home_dir


EXTRACT_SYSTEM = (
    "只抽取以后用得上的信息，输出 JSON："
    '{"facts":[{"key":"≤8字","value":"≤40字"}],"prefs":["一句风格偏好"]}。'
    "只记称呼、身份、长期目标、禁忌、稳定工具偏好、说话方式要求；"
    "不记一次性问题、临时情绪、助手自己的话。没有就给空数组，最多各 2 条。"
)

# 这句话里有没有值得记的东西：没有就别花一次调用。
MEMORY_SIGNAL = re.compile(
    r"(记住|我叫|我是|我在|我做|我住|我喜欢|我不喜欢|我讨厌|我的猫|我的狗|以后|下次|"
    r"别再|不要再|别叫|不要叫|叫我|习惯|偏好|过敏|忌口)"
)


def extraction_messages(prompt: str, answer: str) -> list[dict[str, str]]:
    """A tiny, cheap prompt: one user turn + at most one short answer."""
    user = (
        "主人：\n" + " ".join(str(prompt or "").split())[:800]
        + "\n\n小助手：\n" + " ".join(str(answer or "").split())[:800]
    )
    return [
        {"role": "system", "content": EXTRACT_SYSTEM},
        {"role": "user", "content": user},
    ]


def _json_blob(text: str) -> str:
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        return ""
    return raw[start:end + 1]


def parse_extraction(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Return (facts, prefs) from the model's JSON, tolerant of prose/fences."""
    blob = _json_blob(text)
    if not blob:
        return [], []
    try:
        data = json.loads(blob)
    except json.JSONDecodeError:
        return [], []
    if not isinstance(data, dict):
        return [], []

    facts: list[tuple[str, str]] = []
    for item in list(data.get("facts") or [])[:2]:
        if not isinstance(item, dict):
            continue
        key = " ".join(str(item.get("key") or "").split())[:16]
        value = " ".join(str(item.get("value") or "").split())[:120]
        if key and value:
            facts.append((key, value))

    prefs: list[str] = []
    for item in list(data.get("prefs") or [])[:2]:
        text_value = " ".join(str(item or "").split())[:120]
        if text_value and text_value not in prefs:
            prefs.append(text_value)
    return facts, prefs


def fact_key(text: str, prefix: str = "") -> str:
    """Give every free-form fact its own key so one '记住' can't overwrite another."""
    core = " ".join(str(text or "").split())[:16]
    return f"{prefix}{core}" if core else prefix


class MemoryStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (home_dir() / "memory.sqlite3")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        """Commit on success, and always close — Windows keeps the file locked otherwise."""
        db = self._connect()
        try:
            with db:
                yield db
        finally:
            db.close()

    def _init(self) -> None:
        with self._conn() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL, content TEXT NOT NULL, at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS facts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    key TEXT NOT NULL, value TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'user', at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS episodes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    summary TEXT NOT NULL, tags TEXT NOT NULL DEFAULT '', at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS profile (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                """
            )

    def add_message(self, role: str, content: str) -> None:
        text = " ".join(str(content or "").split())
        if not text:
            return
        with self._conn() as db:
            db.execute("INSERT INTO messages(role, content, at) VALUES (?,?,?)", (role, text[:4000], time.time()))

    def add_turn(self, user: str, assistant: str) -> None:
        self.add_message("user", user)
        self.add_message("assistant", assistant)

    def clear_messages(self) -> None:
        """清空对话记录（保留事实/偏好）。"""
        with self._conn() as db:
            db.execute("DELETE FROM messages")

    def recent(self, limit: int = 8) -> list[dict[str, str]]:
        with self._conn() as db:
            rows = db.execute("SELECT role, content FROM messages ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

    def remember(self, key: str, value: str, source: str = "user") -> None:
        key = " ".join(str(key or "").split())[:80]
        value = " ".join(str(value or "").split())[:1000]
        if not key or not value:
            return
        with self._conn() as db:
            db.execute("DELETE FROM facts WHERE key = ?", (key,))
            db.execute("INSERT INTO facts(key, value, source, at) VALUES (?,?,?,?)", (key, value, source, time.time()))

    def facts(self, limit: int = 12) -> list[tuple[str, str]]:
        with self._conn() as db:
            rows = db.execute("SELECT key, value FROM facts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [(r["key"], r["value"]) for r in rows]

    def delete_fact(self, key: str) -> None:
        with self._conn() as db:
            db.execute("DELETE FROM facts WHERE key = ?", (key,))

    def state(self, key: str, default: str = "") -> str:
        with self._conn() as db:
            row = db.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_state(self, key: str, value: str) -> None:
        with self._conn() as db:
            db.execute("INSERT INTO state(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))

    def prompt_context(self) -> str:
        facts = self.facts(8)
        if not facts:
            return ""
        return "你记得这些关于用户的事（不要逐条复述）：\n" + "\n".join(f"- {k}: {v}" for k, v in facts)
