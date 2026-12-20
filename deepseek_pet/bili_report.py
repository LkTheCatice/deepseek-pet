"""Parse the Bilibili daily report into structured cards."""

from __future__ import annotations

import json
import os
import re
import urllib.request
from datetime import date
from pathlib import Path
from typing import Any

from . import cache_paths

BV_RE = re.compile(r"\bBV[0-9A-Za-z]{10}\b")
TITLE_RE = re.compile(r"(?:\*\*)?标题(?:\*\*)?\s*[:：]\s*(.+)")
# 现在报告里是这种行内格式：
#   **标题** / UP：某某 / https://... / 播放 42.7 万 · 4 天前 · 12:45
INLINE_TITLE_RE = re.compile(r"^\*\*(.+?)\*\*\s*[/／]")
UP_RE = re.compile(r"UP\s*[：:]\s*([^/／]+)")
PLAY_RE = re.compile(r"播放\s*([\d.]+\s*(?:万|亿)?)")
WHEN_RE = re.compile(r"·\s*([^·]+?(?:前|昨天|今天|小时|分钟))")
ANY_FIELD_RE = re.compile(r"^\s*-?\s*\*\*[^*]+\*\*[：:]")
POINTS_RE = re.compile(r"\*\*关键信息\*\*[：:]\s*(.*)")
DURATION_RE = re.compile(r"\*\*时长\*\*[：:]\s*(.+)")
SECTION_RE = re.compile(r"\*\*分区\*\*[：:]\s*(.+)")
LINK_RE = re.compile(r"https?://(?:www\.)?bilibili\.com/video/(BV[0-9A-Za-z]{10})")
TIER_RE = re.compile(r"(?:\*\*)?档位\*{0,2}\s*[:：]\s*([^\n]+)")
WHY_RE = re.compile(r"为什么(?:值得)?\*{0,2}\s*[:：]\s*(.*)")
ONE_RE = re.compile(r"(?:我的一?句话|一句话)\*{0,2}\s*[:：]\s*(.*)")


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip().strip("* ")


def parse(text: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    why_lines: list[str] = []
    # A "why" paragraph ends at the first blank line: everything after it is
    # the round's tail (小结 / 因无字幕跳过 N 条 / 复核说明), not this video.
    why_closed = False

    def flush() -> None:
        nonlocal current, why_lines, why_closed
        if not current:
            return
        current["why"] = _clean(" ".join(why_lines))
        entries.append(current)
        current, why_lines, why_closed = None, [], False

    for line in (text or "").splitlines():
        stripped = line.strip()
        heading = re.match(r"^#{2,4}\s*(BV[0-9A-Za-z]{10})\b", stripped)
        if heading:
            flush()
            current = {
                "bvid": heading.group(1),
                "title": "",
                "link": f"https://www.bilibili.com/video/{heading.group(1)}",
                "tier": "",
                "why": "",
                "one": "",
                "up": "",
                "play": "",
                "date": "",
                "duration": "",
                "section": "",
                "points": [],
            }
            continue
        if not current:
            continue
        link = LINK_RE.search(stripped)
        if link:
            current["link"] = link.group(0).rstrip("）)")
        title = TITLE_RE.search(stripped)
        if title:
            current["title"] = _clean(title.group(1)).split("｜")[0].strip()
        elif not current["title"]:
            inline = INLINE_TITLE_RE.match(stripped)
            if inline:
                current["title"] = _clean(inline.group(1))
        if not current["up"]:
            up = UP_RE.search(stripped)
            if up:
                current["up"] = _clean(up.group(1)).strip()
        if not current["play"]:
            play = PLAY_RE.search(stripped)
            if play:
                current["play"] = _clean(play.group(1)).strip()
        if not current["date"]:
            when = WHEN_RE.search(stripped)
            if when:
                current["date"] = _clean(when.group(1)).strip()
        duration = DURATION_RE.search(stripped)
        if duration and not current.get("duration"):
            current["duration"] = _clean(duration.group(1))
        section = SECTION_RE.search(stripped)
        if section and not current.get("section"):
            current["section"] = _clean(section.group(1))
        points_head = POINTS_RE.search(stripped)
        if points_head:
            rest = _clean(points_head.group(1))
            current.setdefault("points", [])
            if rest:
                current["points"].append(rest)
            continue
        if stripped.startswith('-') and current.get("points") is not None \
                and len(current.get("points", [])) < 3 and not ANY_FIELD_RE.search(stripped):
            current["points"].append(_clean(stripped.lstrip('- ')))
            continue
        tier = TIER_RE.search(stripped)
        if tier:
            current["tier"] = _clean(tier.group(1)).split("（")[0].strip()
        why = WHY_RE.search(stripped)
        if why:
            rest = _clean(why.group(1))
            if rest:
                why_lines.append(rest)
            why_closed = False
            continue
        one = ONE_RE.search(stripped)
        if one:
            current["one"] = _clean(one.group(1))
            continue
        if not stripped:
            # Blank line = end of this video's paragraph.
            if why_lines:
                why_closed = True
            continue
        if why_lines and not why_closed and not stripped.startswith("- **") and not stripped.startswith("**"):
            # Continuation of the "why" paragraph, before the next bullet.
            if stripped.startswith(("小结", "因无字幕跳过", "一句话总结", "还没发过评论", "⚠️")):
                why_closed = True
            elif not stripped.startswith("###") and not stripped.startswith("---"):
                why_lines.append(_clean(stripped))
    flush()

    seen = set()
    result = []
    for item in entries:
        if item["bvid"] in seen:
            continue
        seen.add(item["bvid"])
        if not item["title"]:
            item["title"] = item["bvid"]
        result.append(item)
    return result


def report_path(day: str | None = None) -> Path:
    home = Path(os.environ.get("DSH_HOME") or Path.home() / ".dsh")
    return home / "bili-duty" / "out" / f"{day or date.today().isoformat()}.md"


def read_today() -> str:
    try:
        return report_path().read_text(encoding="utf-8")
    except OSError:
        return ""


def chat_context(text: str | None = None, limit: int = 4) -> str:
    """Compact recent-video context for the chat prompt.

    Titles and the report's own viewing note are enough for conversation; the
    full why paragraphs are deliberately truncated to keep token cost low.
    """
    entries = parse(text if text is not None else read_today())
    if not entries:
        return ""
    lines = ["[最近刷过的 B站视频]"]
    for entry in list(reversed(entries))[: max(1, int(limit))]:
        title = _clean(str(entry.get("title") or entry.get("bvid") or ""))[:70]
        why = _clean(str(entry.get("why") or ""))[:110]
        tier = _clean(str(entry.get("tier") or ""))[:10]
        link = str(entry.get("link") or "")
        lines.append(f"- {title}｜{tier or '已记录'}｜{link}")
        if why:
            lines.append(f"  看过：{why}")
    lines.append("这些是桌宠今天替用户看过的视频，可作为对话上下文；不要编造未记录的内容。")
    return "\n".join(lines)


def cover_path(bvid: str) -> Path:
    path = cache_paths.root() / "covers"
    path.mkdir(parents=True, exist_ok=True)
    return path / f"{bvid}.jpg"


def fetch_cover(bvid: str) -> Path | None:
    cached = cover_path(bvid)
    if cached.is_file() and cached.stat().st_size > 500:
        return cached
    try:
        api = f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}"
        request = urllib.request.Request(
            api,
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/"},
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            data = json.loads(response.read().decode("utf-8", "replace"))
        pic = str((data.get("data") or {}).get("pic") or "")
        if not pic:
            return None
        if pic.startswith("//"):
            pic = "https:" + pic
        request = urllib.request.Request(
            pic,
            headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/"},
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            raw = response.read()
        if not raw:
            return None
        cached.write_bytes(raw)
        return cached
    except Exception:
        return None
