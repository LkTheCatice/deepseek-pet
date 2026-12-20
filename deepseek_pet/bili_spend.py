"""Separate entertainment spend ledger.

The account only exposes one total balance.  A Bilibili round is bracketed by
a before/after balance snapshot; the positive delta is recorded as entertainment
spend, leaving the ordinary balance history untouched.  If other DSH work runs
during the same window the number is a conservative upper bound.
"""

from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path
from typing import Any

from .paths import data_file


class BiliSpendLedger:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or data_file("bili_spend.json")
        self.data: dict[str, Any] = {"date": date.today().isoformat(), "events": [], "pending": None}
        self.load()

    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except Exception:
            raw = {}
        if isinstance(raw, dict):
            today = date.today().isoformat()
            if raw.get("date") == today:
                self.data = {
                    "date": today,
                    "events": list(raw.get("events") or []),
                    "pending": raw.get("pending"),
                }
            else:
                self.data = {"date": today, "events": [], "pending": None}

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass

    def _roll(self) -> None:
        today = date.today().isoformat()
        if self.data.get("date") != today:
            self.data = {"date": today, "events": [], "pending": None}

    def begin(self, balance: float | None, source: str = "manual") -> None:
        self._roll()
        if balance is None:
            return
        self.data["pending"] = {
            "before": float(balance),
            "at": time.time(),
            "source": "auto" if source == "auto" else "manual",
        }
        self.save()

    def finish(self, balance: float | None) -> float:
        self._roll()
        pending = self.data.get("pending")
        if not isinstance(pending, dict) or balance is None:
            return 0.0
        before = float(pending.get("before") or 0.0)
        delta = max(0.0, before - float(balance))
        self.data["events"].append(
            {
                "at": time.time(),
                "start": pending.get("at"),
                "source": "auto" if pending.get("source") == "auto" else "manual",
                "before": round(before, 8),
                "after": round(float(balance), 8),
                "spent": round(delta, 8),
            }
        )
        self.data["events"] = self.data["events"][-100:]
        self.data["pending"] = None
        self.save()
        return delta

    def cancel(self) -> None:
        self._roll()
        self.data["pending"] = None
        self.save()

    def clear_today(self) -> None:
        """Reset today's entertainment statistics, not the account balance."""
        self.data = {"date": date.today().isoformat(), "events": [], "pending": None}
        self.save()

    def pending(self) -> dict[str, Any] | None:
        value = self.data.get("pending")
        return value if isinstance(value, dict) else None

    def today_spent(self, source: str | None = None) -> float:
        self._roll()
        rows = self.data.get("events") or []
        if source in ("manual", "auto"):
            rows = [e for e in rows if (e.get("source") or "manual") == source]
        return sum(max(0.0, float(e.get("spent") or 0)) for e in rows)

    def remaining(self, daily_budget: float) -> float:
        return max(0.0, float(daily_budget) - self.today_spent())
