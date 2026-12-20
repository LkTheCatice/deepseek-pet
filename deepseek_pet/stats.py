"""本地用量统计。"""

from __future__ import annotations

import csv
import json
import logging
import os
import threading
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .paths import data_file

log = logging.getLogger(__name__)


def _empty_day() -> dict[str, Any]:
    return {
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "cache_hit_tokens": 0,
        "cache_miss_tokens": 0,
        "requests": 0,
        "cost": 0.0,
        "duration": 0.0,
    }


class Stats:
    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else data_file("stats.json")
        self._lock = threading.RLock()
        self._days: dict[str, dict[str, Any]] = {}
        self._recent: list[dict[str, Any]] = []
        self.load()

    def load(self) -> None:
        with self._lock:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                days = raw.get("days", {})
                recent = raw.get("recent", [])
                if isinstance(days, dict):
                    self._days = {
                        str(k): {**_empty_day(), **v}
                        for k, v in days.items()
                        if isinstance(v, dict)
                    }
                if isinstance(recent, list):
                    self._recent = [x for x in recent if isinstance(x, dict)][-16:]
            except FileNotFoundError:
                pass
            except Exception as exc:
                log.warning("读取统计失败: %s", exc)

    def save(self) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            payload = {"days": self._days, "recent": self._recent[-16:]}
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp, self.path)

    # ---------- 记录 ----------

    @staticmethod
    def estimate_cost(
        usage: dict[str, Any], pricing: dict[str, float]
    ) -> float:
        prompt = int(usage.get("prompt_tokens") or 0)
        completion = int(usage.get("completion_tokens") or 0)
        hit = int(usage.get("prompt_cache_hit_tokens") or 0)
        miss = usage.get("prompt_cache_miss_tokens")
        if miss is None:
            miss = max(0, prompt - hit)
        miss = int(miss)
        return (
            hit * pricing.get("cache_hit", 0.0)
            + miss * pricing.get("input", 0.0)
            + completion * pricing.get("output", 0.0)
        ) / 1_000_000

    def record(
        self,
        usage: dict[str, Any],
        *,
        model: str,
        speed: float,
        ttft: float | None,
        duration: float,
        pricing: dict[str, float],
        persist: bool = True,
        at: datetime | None = None,
        entry_id: str | None = None,
    ) -> dict[str, Any]:
        prompt = int(usage.get("prompt_tokens") or 0)
        completion = int(usage.get("completion_tokens") or 0)
        hit = int(usage.get("prompt_cache_hit_tokens") or 0)
        miss_raw = usage.get("prompt_cache_miss_tokens")
        miss = int(miss_raw) if miss_raw is not None else max(0, prompt - hit)
        cost = self.estimate_cost(usage, pricing)
        now = at or datetime.now()
        day_key = now.date().isoformat()
        entry = {
            "time": now.strftime("%H:%M"),
            "date": day_key,
            "model": model,
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "cache_hit_tokens": hit,
            "total_tokens": prompt + completion,
            "speed": round(float(speed), 1),
            "ttft": round(float(ttft), 2) if ttft is not None else None,
            "duration": round(float(duration), 2),
            "cost": round(cost, 6),
            "id": entry_id,
        }
        with self._lock:
            day = self._days.setdefault(day_key, _empty_day())
            day["prompt_tokens"] += prompt
            day["completion_tokens"] += completion
            day["cache_hit_tokens"] += hit
            day["cache_miss_tokens"] += miss
            day["requests"] += 1
            day["cost"] = round(float(day.get("cost", 0.0)) + cost, 6)
            day["duration"] = round(
                float(day.get("duration", 0.0)) + duration, 3
            )
            self._recent.append(entry)
            self._recent = self._recent[-16:]
            if persist:
                self.save()
        return entry

    # ---------- 查询 ----------

    def today(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._days.get(date.today().isoformat(), _empty_day()))

    def series(self, days: int = 7) -> list[tuple[str, dict[str, Any]]]:
        result: list[tuple[str, dict[str, Any]]] = []
        today = date.today()
        with self._lock:
            for offset in range(days - 1, -1, -1):
                day = today - timedelta(days=offset)
                key = day.isoformat()
                result.append(
                    (key, dict(self._days.get(key, _empty_day())))
                )
        return result

    def recent(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(item) for item in reversed(self._recent[-8:])]

    def aggregate(self) -> dict[str, Any]:
        total = _empty_day()
        with self._lock:
            for day in self._days.values():
                for key in total:
                    total[key] += day.get(key, 0)
            total["speed_avg"] = 0.0
            speeds = [
                item.get("speed", 0.0)
                for item in self._recent
                if item.get("speed")
            ]
            if speeds:
                total["speed_avg"] = sum(speeds) / len(speeds)
        return total

    def clear(self) -> None:
        with self._lock:
            self._days = {}
            self._recent = []
            self.save()

    def export_csv(self, path: Path) -> None:
        with self._lock:
            rows: list[dict[str, Any]] = []
            for day_key, day in sorted(self._days.items()):
                rows.append(
                    {
                        "date": day_key,
                        "prompt_tokens": day["prompt_tokens"],
                        "completion_tokens": day["completion_tokens"],
                        "cache_hit_tokens": day["cache_hit_tokens"],
                        "requests": day["requests"],
                        "cost_cny": round(float(day["cost"]), 6),
                    }
                )
        with path.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=[
                    "date",
                    "prompt_tokens",
                    "completion_tokens",
                    "cache_hit_tokens",
                    "requests",
                    "cost_cny",
                ],
            )
            writer.writeheader()
            writer.writerows(rows)
