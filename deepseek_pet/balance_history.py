"""Daily account-balance spend ledger.

The DSH bridge only exposes the current balance, so this ledger starts
recording from the first observation of each day.  It never invents history
for dates seen before the app started.
"""

from __future__ import annotations

import json
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any


class BalanceHistory:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._days: dict[str, dict[str, Any]] = {}
        self._account = ""
        self.load()

    def load(self) -> None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            raw = {}
        days = raw.get("days") if isinstance(raw, dict) else {}
        if isinstance(days, dict):
            for key, row in days.items():
                if isinstance(row, dict):
                    self._days[str(key)] = dict(row)
        self._account = str(raw.get("account") or "") if isinstance(raw, dict) else ""

    def save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = {"account": self._account, "days": self._days}
            self.path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass

    def observe(self, total: float, account: str = "") -> None:
        if total < 0:
            return
        day = date.today().isoformat()
        account = str(account or "")
        with self._lock:
            if self._account and account and account != self._account:
                # A different account has a different balance baseline.
                self._days = {}
            if account:
                self._account = account
            row = self._days.get(day)
            if not isinstance(row, dict):
                self._days[day] = {
                    "open": round(total, 8),
                    "close": round(total, 8),
                    "spent": 0.0,
                }
                self._trim()
                self.save()
                return
            close = float(row.get("close") or total)
            open_ = float(row.get("open") or total)
            spent = float(row.get("spent") or 0.0)
            # A top-up must not erase spend that happened before it.  Keep the
            # accumulator and move the baseline; only a decrease adds spend.
            if total > close + 0.005:
                open_ = total
            else:
                spent += max(0.0, close - total)
            row.update(
                {
                    "open": round(open_, 8),
                    "close": round(total, 8),
                    "spent": round(max(0.0, spent), 8),
                }
            )
            self._trim()
            self.save()

    def _trim(self) -> None:
        keep = (date.today() - timedelta(days=30)).isoformat()
        for key in list(self._days):
            if key < keep:
                self._days.pop(key, None)

    def today_spent(self) -> float:
        with self._lock:
            row = self._days.get(date.today().isoformat()) or {}
            return max(0.0, float(row.get("spent") or 0.0))

    def series(self, days: int = 7) -> list[tuple[str, float]]:
        out: list[tuple[str, float]] = []
        today = date.today()
        with self._lock:
            for offset in range(days - 1, -1, -1):
                key = (today - timedelta(days=offset)).isoformat()
                row = self._days.get(key) or {}
                out.append((key, max(0.0, float(row.get("spent") or 0.0))))
        return out

    def has_day(self, day: str) -> bool:
        with self._lock:
            return day in self._days
