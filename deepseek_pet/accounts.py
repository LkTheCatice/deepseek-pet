"""Account status/capability interfaces shared with DSH.

Only status and capability metadata are exposed.  Credentials never leave the
plugin that owns them.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable

# The pet registers a live getter once it owns a QQ link (see application.qq_status).
_qq_runtime: Callable[[], dict[str, Any]] | None = None


def set_qq_runtime(getter: Callable[[], dict[str, Any]] | None) -> None:
    global _qq_runtime
    _qq_runtime = getter


def _bili_status() -> dict[str, Any]:
    path = Path.home() / ".dsh" / "bili-duty" / "bili_credential.json"
    signed_in = False
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
            signed_in = bool(raw.get("sessdata") or raw.get("SESSDATA"))
        except Exception:
            signed_in = False
    return {
        "available": True,
        "signed_in": signed_in,
        "display_name": None,
        "credential_storage": "bili-duty-plugin",
        "capabilities": [
            "video_info",
            "search",
            "subtitle_read",
            "comments_read",
            "danmaku_read",
            "frames_read",
        ],
        "write_actions": [],
    }


def _qq_status() -> dict[str, Any]:
    """QQ link status only — the QQ credential lives in NapCat, never here."""
    live: dict[str, Any] = {}
    if _qq_runtime is not None:
        try:
            live = _qq_runtime() or {}
        except Exception:
            live = {}
    running = bool(live.get("running"))
    connected = bool(live.get("connected"))
    if not running:
        return {
            "available": True,
            "signed_in": False,
            "display_name": None,
            "transport": "onebot",
            "capabilities": ["onebot_v11"],
            "write_actions": [],
            "reason": "disabled",
        }
    return {
        "available": True,
        "signed_in": connected,
        "display_name": f"{live.get('nickname') or 'QQ'}（{live.get('self_id') or '未知号'}）" if connected else None,
        "transport": "onebot",
        "capabilities": ["private_chat", "group_chat", "owner_commands", "onebot_v11"],
        "write_actions": ["send_message"],
        "reason": "" if connected else "waiting_for_client",
        "owner_bound": bool(live.get("owner")),
    }


def status() -> dict[str, Any]:
    return {
        "updated_at": time.time(),
        "bilibili": _bili_status(),
        "qq": _qq_status(),
    }
