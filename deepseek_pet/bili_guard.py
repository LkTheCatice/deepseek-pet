"""Balance-aware hard limits for Bilibili browsing.

Manual and automatic rounds have separate budgets, video quotas and per-run
caps.  The guard never talks to the plugin directly; it only exposes a
decision that the pet and the file-trigger queue both honor.
"""

from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path
from typing import Any

from . import video_profiles
from .paths import home_dir

DEFAULTS: dict[str, Any] = {
    "enabled": True,
    # Shared balance protection.
    "min_balance": 5.0,
    "reserve": 2.0,
    "min_run_budget": 0.20,
    "max_balance_age": 60,
    # Manual rounds.
    "manual_daily_video_limit": 10,
    "manual_per_run_limit": 3,
    "manual_budget": 3.0,
    "manual_cooldown_minutes": 0,
    "manual_profile": "standard",
    # Automatic rounds.
    "auto_enabled": False,
    "auto_daily_video_limit": 5,
    "auto_per_run_limit": 5,
    "auto_budget": 3.0,
    "auto_profile": "saver",
    "auto_noon": True,
    "auto_night": True,
    "min_duration": 60,
    "max_duration": 1800,
    "keywords": [],
    "exclude_words": [],
    "allow_comments": False,
    "allow_danmaku": False,
}

HARD_LIMITS = {
    "manual_daily_video_limit": (1, 10),
    "manual_per_run_limit": (1, 3),
    "auto_daily_video_limit": (1, 20),
    "auto_per_run_limit": (1, 5),
    "manual_cooldown_minutes": (0, 24 * 60),
    "max_balance_age": (5, 300),
}


def _clamp(settings: dict[str, Any]) -> dict[str, Any]:
    source = dict(settings or {})
    # Migrate the old single manual/auto-agnostic settings.
    if "manual_daily_video_limit" not in source and "daily_video_limit" in source:
        source["manual_daily_video_limit"] = source["daily_video_limit"]
    if "manual_per_run_limit" not in source and "per_run_limit" in source:
        source["manual_per_run_limit"] = source["per_run_limit"]
    if "manual_budget" not in source and "daily_budget" in source:
        source["manual_budget"] = source["daily_budget"]
    if "manual_cooldown_minutes" not in source and "cooldown_minutes" in source:
        source["manual_cooldown_minutes"] = source["cooldown_minutes"]

    result = dict(DEFAULTS)
    result.update({k: v for k, v in source.items() if k in DEFAULTS})
    for key, (low, high) in HARD_LIMITS.items():
        try:
            value = int(result[key])
        except (TypeError, ValueError):
            value = int(DEFAULTS[key])
        result[key] = max(low, min(high, value))
    for key in ("min_balance", "reserve", "manual_budget", "auto_budget", "min_run_budget"):
        try:
            result[key] = max(0.0, float(result[key]))
        except (TypeError, ValueError):
            result[key] = float(DEFAULTS[key])
    for key in ("enabled", "auto_enabled", "auto_noon", "auto_night"):
        result[key] = bool(result[key])
    result["manual_profile"] = video_profiles.normalize(str(result.get("manual_profile") or "standard"))
    result["auto_profile"] = video_profiles.normalize(str(result.get("auto_profile") or "saver"))
    result["allow_comments"] = False
    result["allow_danmaku"] = False
    result["keywords"] = [str(x).strip() for x in (result.get("keywords") or []) if str(x).strip()][:20]
    result["exclude_words"] = [str(x).strip() for x in (result.get("exclude_words") or []) if str(x).strip()][:40]
    return result


class BiliGuard:
    def __init__(self, root: Path | None = None) -> None:
        base = root or home_dir()
        self.path = base / "bili_settings.json"
        self.usage_path = base / "bili_usage.json"
        self.settings = self._load_settings()
        self.usage = self._load_usage()

    def _load_settings(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except Exception:
            raw = {}
        settings = _clamp(raw if isinstance(raw, dict) else {})
        self.save_settings(settings)
        return settings

    def _load_usage(self) -> dict[str, Any]:
        try:
            raw = json.loads(self.usage_path.read_text(encoding="utf-8-sig"))
        except Exception:
            raw = {}
        today = date.today().isoformat()
        if not isinstance(raw, dict) or raw.get("date") != today:
            return self._empty_usage()
        return {
            "date": today,
            "runs": list(raw.get("runs") or [])[-50:],
            "manual_videos": int(raw.get("manual_videos", raw.get("videos", 0)) or 0),
            "auto_videos": int(raw.get("auto_videos") or 0),
            "manual_runs": int(raw.get("manual_runs") or 0),
            "auto_runs": int(raw.get("auto_runs") or 0),
            "last_manual_run": float(raw.get("last_manual_run", raw.get("last_run", 0)) or 0.0),
            "last_auto_run": float(raw.get("last_auto_run") or 0.0),
            "seen": list(raw.get("seen") or [])[-500:],
        }

    @staticmethod
    def _empty_usage() -> dict[str, Any]:
        return {
            "date": date.today().isoformat(),
            "runs": [],
            "manual_videos": 0,
            "auto_videos": 0,
            "manual_runs": 0,
            "auto_runs": 0,
            "last_manual_run": 0.0,
            "last_auto_run": 0.0,
            "seen": [],
        }

    def save_settings(self, value: dict[str, Any] | None = None) -> None:
        self.settings = _clamp(value if value is not None else self.settings)
        try:
            self.path.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            # A packaged/read-only launch must still show the pet; settings
            # simply remain in-memory for this run.
            pass

    def save_usage(self) -> None:
        try:
            self.usage_path.write_text(json.dumps(self.usage, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _roll_day(self) -> None:
        if self.usage.get("date") != date.today().isoformat():
            self.usage = self._empty_usage()

    def _limits(self, source: str) -> tuple[int, int, float, float]:
        if source == "auto":
            return (
                int(self.settings["auto_daily_video_limit"]),
                int(self.settings["auto_per_run_limit"]),
                float(self.settings["auto_budget"]),
                0.0,
            )
        return (
            int(self.settings["manual_daily_video_limit"]),
            int(self.settings["manual_per_run_limit"]),
            float(self.settings["manual_budget"]),
            float(self.settings["manual_cooldown_minutes"]),
        )

    def evaluate(
        self,
        balance: float | None,
        balance_age: float,
        today_spent: float,
        now: float | None = None,
        source: str = "manual",
    ) -> dict[str, Any]:
        self._roll_day()
        now = time.time() if now is None else now
        s = self.settings
        u = self.usage
        if not s["enabled"]:
            return self._blocked("刷B站已关闭")
        if source == "auto" and not s["auto_enabled"]:
            return self._blocked("自动刷B站未启用")
        if balance is None or balance_age > s["max_balance_age"]:
            return self._blocked("余额还没同步，暂不可刷：先连上 DSH（设置 → 数据与统计）或等一会儿再试")
        if float(balance) < s["min_balance"]:
            return self._blocked(f"余额低于最低线 ¥{s['min_balance']:.2f}")

        daily_limit, per_run, budget, cooldown = self._limits(source)
        videos = u["auto_videos"] if source == "auto" else u["manual_videos"]
        remaining_budget = min(
            max(0.0, budget - float(today_spent)),
            max(0.0, float(balance) - s["reserve"]),
        )
        if remaining_budget < s["min_run_budget"]:
            return self._blocked(f"{'自动' if source == 'auto' else '手动'}娱乐余额不足")
        # Manual rounds are unlimited; the per-round cap and daily budget still
        # apply. Only the auto lane keeps a daily video quota.
        if source == "auto" and videos >= daily_limit:
            return self._blocked("今天自动视频数已达上限")
        if source == "manual" and cooldown > 0:
            last = float(u.get("last_manual_run") or 0.0)
            if last and now - last < cooldown * 60:
                wait = int((cooldown * 60 - (now - last)) // 60) + 1
                return self._blocked(f"冷却中，还需约 {wait} 分钟")
        if not s["keywords"]:
            return self._blocked("请先填写关键词")
        return {
            "allowed": True,
            "reason": "",
            "source": source,
            "remaining_budget": round(remaining_budget, 4),
            "videos_left": (None if source == "manual" else daily_limit - videos),
            "per_run_limit": per_run,
            "daily_limit": (0 if source == "manual" else daily_limit),
            "unlimited_rounds": source == "manual",
            "budget": budget,
        }

    @staticmethod
    def _blocked(reason: str) -> dict[str, Any]:
        return {"allowed": False, "reason": reason}

    def mark_started(self, now: float | None = None, source: str = "manual") -> None:
        self._roll_day()
        now = time.time() if now is None else now
        self.usage["runs"].append(now)
        if source == "auto":
            self.usage["auto_runs"] += 1
            self.usage["last_auto_run"] = now
        else:
            self.usage["manual_runs"] += 1
            self.usage["last_manual_run"] = now
        self.save_usage()

    def mark_result(self, picked: int, seen: list[str] | None = None, source: str = "manual") -> None:
        self._roll_day()
        daily_limit, _, _, _ = self._limits(source)
        key = "auto_videos" if source == "auto" else "manual_videos"
        picked = max(0, int(picked))
        if source == "auto":
            self.usage[key] = min(daily_limit, self.usage[key] + picked)
        else:
            # Manual rounds are unlimited; counting must not clamp at the
            # legacy manual_daily_video_limit value.
            self.usage[key] += picked
        if seen:
            current = set(self.usage.get("seen") or [])
            current.update(str(x) for x in seen if x)
            self.usage["seen"] = list(current)[-500:]
        self.save_usage()

    def reset_usage_today(self, keep_seen: bool = True) -> None:
        self._roll_day()
        seen = list(self.usage.get("seen") or []) if keep_seen else []
        self.usage = self._empty_usage()
        self.usage["seen"] = seen
        self.save_usage()

    def status(self) -> dict[str, Any]:
        self._roll_day()
        s = self.settings
        u = self.usage
        return {
            "settings": s,
            "videos": u["manual_videos"],
            "videos_left": None,
            "manual_limit": 0,
            "auto_videos": u["auto_videos"],
            "auto_videos_left": max(0, int(s["auto_daily_video_limit"]) - u["auto_videos"]),
            "manual_runs": u["manual_runs"],
            "auto_runs": u["auto_runs"],
            "last_run": u["last_manual_run"],
            "last_auto_run": u["last_auto_run"],
            "seen": len(u.get("seen") or []),
        }
