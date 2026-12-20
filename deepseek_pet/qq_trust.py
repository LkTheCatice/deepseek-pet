"""Trust scores for QQ contacts.

Owner is pinned at 100 (nobody else can reach it).  Guests climb slowly with
real conversation and drop on spam / prying.  The score decides how much of the
pet's memory may be shared *while the owner is present*.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any

from .paths import home_dir

log = logging.getLogger(__name__)

OWNER_SCORE = 100.0
START_SCORE = 30.0
MIN_SCORE = 0.0
MAX_GUEST = 95.0          # 永远摸不到主人的 100
DECAY_PER_DAY = 0.4       # 自然下降：慢，而且有底线
DECAY_FLOOR = 24.0        # 自然下降最低只到这儿（比底线高，不会「放着放着就进冷宫」）
BLOCK_BELOW = 12.0        # 低于这条线（只可能是被主动扣分扣下去的）就不再理它

TIERS: list[tuple[float, str]] = [
    (90.0, "熟人"),
    (70.0, "常客"),
    (40.0, "熟客"),
    (20.0, "眼熟"),
    (0.0, "陌生"),
]

# 想套私人信息的话术：不扣到底，但要让它知道别这么干。
PRY_RE = re.compile(
    r"(余额|密码|身份证|住址|家庭地址|银行卡|支付宝|微信支付|账号密码|聊天记录|文件在哪|"
    r"手机号|电话号码|真实姓名|你主人(叫|住|的)|你主人是谁)"
)

# 冲着桌宠来的攻击/辱骂：信任要掉。
ATTACK_RE = re.compile(
    r"(傻[逼比]|煞笔|废物|垃圾东西|你是个垃圾|闭嘴|滚开|滚蛋|去死|弄死你|nmsl|"
    r"智障|脑残|蠢货|没用的东西|你算什么东西|臭鱼|死鱼|艹你)",
    re.IGNORECASE,
)


def tier_of(score: float) -> str:
    for floor, label in TIERS:
        if score >= floor:
            return label
    return "陌生"


def event_delta(kind: str, text: str = "") -> float:
    """How much one interaction moves the needle."""
    if kind == "message":
        # 有内容的长消息涨得稍快，但有上限，别让人靠刷长文刷分。
        return 0.4 + min(0.6, len(str(text or "")) / 120.0)
    return {
        "spam": -1.2,
        "rate_limited": -2.5,
        "pry": -3.0,
        "attack": -2.0,
        "noise": 0.0,          # 「哈哈」这种不奖也不罚
    }.get(kind, 0.0)


class TrustStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (home_dir() / "qq_trust.json")
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._data = {str(k): dict(v) for k, v in raw.items() if isinstance(v, dict)}
        except (OSError, json.JSONDecodeError):
            self._data = {}

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            log.debug("信赖度写盘失败", exc_info=True)

    def score(self, uid: str, owner: bool = False) -> float:
        if owner:
            return OWNER_SCORE
        with self._lock:
            entry = self._data.get(str(uid))
            if not entry:
                return START_SCORE
            value = float(entry.get("score", START_SCORE))
            last = float(entry.get("at", time.time()))
            days = max(0.0, (time.time() - last) / 86400.0)
            if days >= 0.25 and value > DECAY_FLOOR:
                # 自然下降：小幅、连续，而且**不会跌破底线**。
                value = max(DECAY_FLOOR, value - DECAY_PER_DAY * days)
                entry["score"] = round(value, 2)
                entry["at"] = time.time()
                self._save()
            return value

    def add(self, uid: str, delta: float, *, owner: bool = False) -> float:
        if owner:
            return OWNER_SCORE
        with self._lock:
            entry = self._data.setdefault(str(uid), {"score": START_SCORE, "at": time.time()})
            value = float(entry.get("score", START_SCORE))
            # 主动扣分**可以**跌破底线（甚至到 0），这样才会被拉黑。
            value = max(MIN_SCORE, min(MAX_GUEST, value + float(delta)))
            entry["score"] = round(value, 2)
            entry["at"] = time.time()
            entry["hits"] = int(entry.get("hits", 0)) + 1
            self._save()
            return value

    def blocked(self, uid: str, owner: bool = False) -> bool:
        """跌破底线 = 不再和这个人互动。"""
        if owner:
            return False
        return self.score(uid) < BLOCK_BELOW

    def reset(self, uid: str) -> float:
        with self._lock:
            entry = self._data.setdefault(str(uid), {})
            entry["score"] = START_SCORE
            entry["at"] = time.time()
            self._save()
        return START_SCORE

    def set_score(self, uid: str, value: float) -> float:
        """Manual adjustment from the settings page (owner's call, no floor)."""
        with self._lock:
            entry = self._data.setdefault(str(uid), {})
            entry["score"] = round(max(MIN_SCORE, min(MAX_GUEST, float(value))), 2)
            entry["at"] = time.time()
            entry["manual"] = True
            self._save()
            return float(entry["score"])

    def forget(self, uid: str) -> None:
        with self._lock:
            self._data.pop(str(uid), None)
            self._save()

    def add_note(self, uid: str, text: str) -> None:
        text = " ".join(str(text or "").split())[:120]
        if not text:
            return
        with self._lock:
            entry = self._data.setdefault(str(uid), {"score": START_SCORE, "at": time.time()})
            notes = list(entry.get("notes") or [])
            if any(n.get("text") == text for n in notes):
                return
            notes.append({"text": text, "at": time.time()})
            entry["notes"] = notes[-12:]
            self._save()

    def notes(self, uid: str, limit: int = 6) -> list[str]:
        with self._lock:
            entry = self._data.get(str(uid)) or {}
            notes = list(entry.get("notes") or [])
        return [str(n.get("text") or "") for n in notes[-limit:] if n.get("text")]

    def set_digest(self, uid: str, text: str) -> None:
        """One-line «what we talked about» note, refreshed after a chat goes quiet."""
        text = " ".join(str(text or "").split())[:80]
        if not text:
            return
        with self._lock:
            entry = self._data.setdefault(str(uid), {"score": START_SCORE, "at": time.time()})
            entry["digest"] = text
            entry["digest_at"] = time.time()
            self._save()

    def digest(self, uid: str) -> str:
        with self._lock:
            entry = self._data.get(str(uid)) or {}
        return str(entry.get("digest") or "")

    def summary(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {"uid": uid,
                 "score": round(float(v.get("score", 0)), 1),
                 "tier": tier_of(float(v.get("score", 0))),
                 "notes": len(v.get("notes") or []),
                 "digest": str(v.get("digest") or ""),
                 "at": float(v.get("at") or 0),
                 "blocked": float(v.get("score", 0)) < BLOCK_BELOW}
                for uid, v in sorted(self._data.items(), key=lambda kv: -float(kv[1].get("score", 0)))
            ]


def looks_like_prying(text: str) -> bool:
    return bool(PRY_RE.search(str(text or "")))


def looks_like_attack(text: str) -> bool:
    return bool(ATTACK_RE.search(str(text or "")))


def memory_allowance(score: float, owner: bool, owner_present: bool) -> str:
    """How much the pet may recall out loud.

    none  —— 什么都不提
    light —— 可以提「这段对话里聊过的」
    notes —— 可以提和这个人自己聊过的记录
    wide  —— 再加上和这事相关的长期事实（不含余额/账号）
    """
    if owner:
        return "wide"
    if not owner_present:
        return "light" if score >= 40 else "none"
    if score >= 90:
        return "wide"
    if score >= 70:
        return "notes"
    if score >= 40:
        return "light"
    return "none"
