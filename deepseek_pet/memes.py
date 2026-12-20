"""B 站/群聊梗库：给 QQ 回复用的「听得懂梗」上下文。

梗放在 data/memes.json（可用设置页或手改），默认内置一批常见梗。
只注入一小段（默认 16 条），避免每轮都烧掉几百 token。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from .paths import data_file

log = logging.getLogger(__name__)

# term: 梗本身；mean: 一句话解释；use: 怎么用（可选）；weight: 越大越优先注入
DEFAULT_MEMES: list[dict[str, Any]] = [
    {"term": "yyds", "mean": "永远的神", "use": "夸人/夸作品", "weight": 3},
    {"term": "破防", "mean": "情绪被戳中，绷不住", "use": "被说中时", "weight": 3},
    {"term": "蚌埠住了", "mean": "绷不住了（谐音）", "use": "想笑又忍不住", "weight": 3},
    {"term": "麻了", "mean": "无奈、无语到麻木", "use": "遇到离谱事", "weight": 3},
    {"term": "离谱", "mean": "太夸张、不合常理", "use": "吐槽", "weight": 3},
    {"term": "好家伙", "mean": "表示惊讶", "use": "看到意外的东西", "weight": 2},
    {"term": "爷青回", "mean": "爷的青春回来了", "use": "看到老东西/老番", "weight": 2},
    {"term": "一键三连", "mean": "点赞、投币、收藏", "use": "夸 UP 主", "weight": 2},
    {"term": "下次一定", "mean": "口头捧场、实际不做", "use": "玩笑式敷衍", "weight": 2},
    {"term": "白嫖", "mean": "只看不投币/不付费", "use": "自嘲", "weight": 2},
    {"term": "前方高能", "mean": "弹幕预警，接下来很刺激", "use": "提醒", "weight": 2},
    {"term": "名场面", "mean": "经典到出圈的片段", "use": "回顾", "weight": 2},
    {"term": "鬼畜", "mean": "剪辑恶搞、重复卡点", "use": "聊二创", "weight": 1},
    {"term": "电子榨菜", "mean": "下饭用的视频", "use": "推荐视频", "weight": 2},
    {"term": "显眼包", "mean": "爱出风头、很抢眼的人", "use": "打趣", "weight": 2},
    {"term": "小丑竟是我自己", "mean": "自嘲白忙一场", "use": "自嘲", "weight": 2},
    {"term": "急了", "mean": "被说破防了", "use": "打趣对方", "weight": 1},
    {"term": "典", "mean": "很典型，常带反讽（典中典）", "use": "吐槽", "weight": 2},
    {"term": "整活", "mean": "搞事情、整花活", "use": "聊内容", "weight": 1},
    {"term": "抽象", "mean": "看不懂的操作/内容", "use": "评价", "weight": 1},
    {"term": "有内味了", "mean": "对味儿了", "use": "认可", "weight": 1},
    {"term": "主打一个", "mean": "主要是……（句式）", "use": "造句", "weight": 1},
    {"term": "没活了", "mean": "没新内容了", "use": "调侃 UP 主", "weight": 1},
    {"term": "建议申遗", "mean": "夸张地夸某内容值得保护", "use": "夸张称赞", "weight": 1},
    {"term": "泰裤辣", "mean": "太酷啦（谐音）", "use": "夸", "weight": 1},
    {"term": "就这？", "mean": "表示不屑/不过如此", "use": "挑衅式玩笑", "weight": 1},
    {"term": "啊这", "mean": "无语、不知道怎么接", "use": "尴尬时", "weight": 1},
    {"term": "你礼貌吗", "mean": "吐槽对方说话不客气", "use": "玩笑式抗议", "weight": 1},
    {"term": "上大分", "mean": "表现特别出色", "use": "夸", "weight": 1},
    {"term": "开香槟", "mean": "提前庆祝，常带反讽", "use": "立 flag", "weight": 1},
]

PROMPT_HEAD = (
    "（你常年混 B 站，下面这些梗你听得懂。合适才接，别硬凑，一条消息最多用一个；"
    "真不懂就直接说不懂，别装。"
)

# 没聊到梗时只给这一句：明确不许主动抛梗。
PASSIVE_NOTE = "（不要主动玩梗：对方没提梗的时候，别自己抛梗词、别拿梗当口头禅。）"

# 单字梗（典、乐、麻）太容易误伤普通词，只在长度 >= 2 时参与匹配。
MIN_MATCH_LEN = 2


def _path() -> Path:
    return data_file("memes.json")


def load() -> list[dict[str, Any]]:
    """读梗库；文件不存在就写一份默认的，读坏了退回默认。"""
    path = _path()
    if not path.exists():
        try:
            path.write_text(
                json.dumps(DEFAULT_MEMES, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            return list(DEFAULT_MEMES)
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        log.warning("梗库读取失败，用默认梗", exc_info=False)
        return list(DEFAULT_MEMES)
    items: list[dict[str, Any]] = []
    for row in raw if isinstance(raw, list) else []:
        if not isinstance(row, dict):
            continue
        term = str(row.get("term") or "").strip()
        if not term:
            continue
        items.append({
            "term": term,
            "mean": str(row.get("mean") or "").strip(),
            "use": str(row.get("use") or "").strip(),
            "weight": int(row.get("weight") or 1),
        })
    return items or list(DEFAULT_MEMES)


def context(limit: int = 16, max_chars: int = 700) -> str:
    """拼一段给模型看的梗表；按权重取前 limit 条。"""
    items = sorted(load(), key=lambda row: -int(row.get("weight") or 1))[:max(1, limit)]
    parts: list[str] = []
    for row in items:
        text = f"{row['term']}={row['mean']}" if row.get("mean") else str(row["term"])
        if row.get("use"):
            text += f"（{row['use']}）"
        parts.append(text)
    body = "｜".join(parts)
    if len(body) > max_chars:
        body = body[:max_chars].rstrip("｜") + "…"
    return f"{PROMPT_HEAD}{body}）"


def hits(text: str, limit: int = 3) -> list[dict[str, Any]]:
    """对方这句话里用到了哪些梗（被动触发用）。"""
    lowered = str(text or "").lower()
    if not lowered:
        return []
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in load():
        term = str(row.get("term") or "")
        if len(term) < MIN_MATCH_LEN:
            continue
        if term.lower() not in lowered:
            continue
        key = term.lower()
        if key in seen:
            continue
        seen.add(key)
        found.append(row)
    # 长词优先：先匹配「蚌埠住了」再匹配「蚌埠」
    found.sort(key=lambda row: -len(str(row.get("term") or "")))
    return found[: max(1, limit)]


def context_for(rows: list[dict[str, Any]], max_chars: int = 400) -> str:
    """对方先用了梗时给模型的提示：只接这一个，别扩展成一串。"""
    parts: list[str] = []
    for row in rows:
        text = f"{row['term']}={row['mean']}" if row.get("mean") else str(row["term"])
        parts.append(text)
    body = "｜".join(parts)
    if len(body) > max_chars:
        body = body[:max_chars].rstrip("｜") + "…"
    return (
        f"（对方刚用了这些梗：{body}。可以自然接一下，最多用一个；"
        "别解释梗、别一次堆好几个，也别把梗当成句子的开头。）"
    )
