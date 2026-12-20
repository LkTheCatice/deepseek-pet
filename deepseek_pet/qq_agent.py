"""OneBot v11 adapter: the pet's QQ 交流 feature.

Architecture mirrors the tutorial the user pointed at (AstrBot + NapCat), with
the pet playing the "brain" role:

    QQ 客户端（NapCat，登录小号） --OneBot v11 WebSocket--> 本模块
                                                         |-- 人设 / 记忆 / 模型
                                                         `-- DSH 转发、刷B站
"""

from __future__ import annotations

import json
import logging
import random
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from . import qq_media
from . import qq_vision
from . import qq_ws
from . import qq_trust

log = logging.getLogger(__name__)

DEFAULTS: dict[str, Any] = {
    "enabled": False,
    "mode": "reverse",          # reverse: NapCat 连我们；forward: 我们连 NapCat
    "host": "127.0.0.1",
    "port": 6199,
    "token": "",
    "owner": "",                # 主人 QQ 号
    "pair_code": "",            # 未设主人时，用它认主
    "allow_private": True,
    "allow_group": False,
    "groups": [],
    "whitelist": [],
    "reply_strangers": True,
    "group_at_only": True,
    "max_chars": 180,
    "group_max_chars": 90,       # 群里默认更短：人多、刷得快，长段子像刷屏
    "rate_per_hour": 30,
    "batch_seconds": 5.0,        # 群里攒 5 秒再统一回
    "private_batch_seconds": 1.5,
    "group_followup_seconds": 15.0,   # 回过一次后，这段时间内不用点名也接话
    "digest_idle_seconds": 180.0,     # 聊完这么久，整理一句「最近聊了什么」
    "nicknames": ["澜澜", "小蓝鱼", "大肥鱼"],
    "all_at_reply": False,       # @全体成员 默认不回，除非同时点了名
    "quiet_hours": "",
    "persona_extra": "",
    # 看图：本地 OCR 读图里的文字；表情包读不出字时只说明"发了张图"。
    "vision_ocr": True,
    "group_image_always": False,    # 群里任何图都看（默认关，避免抢话）
    "image_max": 2,                 # 一条消息最多看几张
}

COMMANDS = {
    "/help": "帮助",
    "/帮助": "帮助",
    "/status": "状态",
    "/状态": "状态",
    "/memory": "记忆",
    "/记忆": "记忆",
    "/reset": "重置上下文",
    "/重置": "重置上下文",
    "/mute": "静音",
    "/静音": "静音",
    "/unmute": "恢复",
    "/恢复": "恢复",
    "/dive": "潜水",
    "/潜水": "潜水",
    "/surface": "上岸",
    "/上岸": "上岸",
    "/dsh": "交给 DSH",
    "/bili": "刷B站",
    "/forget": "忘掉一条",
    "/忘掉": "忘掉一条",
    "/whoami": "我是谁",
    "/原谅": "原谅",
    "/trust": "信赖度",
    "/信赖度": "信赖度",
    "/认主": "认主",
    "/bind": "认主",
}

HELP_TEXT = (
    "可用指令：\n"
    "/status 状态（余额、DSH、今日消耗）\n"
    "/memory 看我记住了什么\n"
    "/forget <关键词> 忘掉一条记忆\n"
    "/dsh <任务> 把任务交给 DSH\n"
    "/bili 让桌宠刷一轮 B站\n"
    "/reset 清空这段对话的上下文\n"
    "/mute /unmute 静音或恢复\n"
    "/潜水 [分钟] 这段时间完全不说话（默认 30 分钟），/上岸 叫醒\n"
    "/whoami 看当前身份"
)

# 只是在应声、没有实际信息量的句子：不叫模型，回一句短的（或干脆不理）。
NOISE_RE = re.compile(
    r"^(?:"
    r"哈+|呵+|嘿+|嘻+|嗯+|哦+|噢+|啊+|呃+|额+|哎+|唉+|"
    r"h{2,}|6{2,}|牛+|好+|行+|对+|是+|收到|"
    r"ok+|在吗|在么|在不在|早|早安|晚安|"
    r"谢谢|谢了|笑死|草+|艹+|卧槽|"
    r"[。，！？、~～\.\!\?,\s]+|"
    r"[\U0001F300-\U0001FAFF\u2600-\u27BF]+"
    r")$",
    re.IGNORECASE,
)
RATE_LIMIT_REPLY = "诶呀，今天跟你聊了好多呀，我先喘口气歇一会儿，晚点再来找你～"
NOISE_REPLIES = ("嗯", "在的", "哈哈，我在", "怎么了", "嗯？")

# 明确在让桌宠看图的说法：只有这些才值得回"图里没读出字"。
IMAGE_ASK_RE = re.compile(
    r"看图|看下|看一下|看看|瞧|这张|这个图|那张|截图|图里|识别|认一下|什么图|啥图|图是|图呢|图吗"
)

DEFAULT_QUIET_MINUTES = 30.0
QUIET_NOTICE = "好，我去潜水了。要叫我就发 /上岸。"
SURFACE_NOTICE = "我浮上来了。"
GROUP_STATUS_REPLY = "余额、用量这些别在群里念；私聊我发 /status。"
# 同一条话（尤其是模板话）不要连着刷：这是「潜水后还在不停回同一句」的直接原因。
REPEAT_WINDOW_SECONDS = 600.0

# 主人说一句「潜水 / 闭嘴 / 安静点」，就该真的闭嘴，而不是回一句「好」然后继续说。
QUIET_INTENT_RE = re.compile(
    r"(?:你|你先|先|快去|去|给我)?"
    r"(?:潜水|安静点|安静一下|安静|闭嘴|别说话|别回了|别回|歇一会|歇着|休息一下|休息|睡吧|别吵)"
)
WAKE_INTENT_RE = re.compile(r"上岸|浮上来|回来吧|醒醒|别潜水了|可以说话了|继续聊")
QUIET_MINUTES_RE = re.compile(r"(\d{1,3})\s*(?:分钟|分|min)?", re.IGNORECASE)


def quiet_intent(text: str) -> float:
    """被要求「潜水」吗？返回分钟数（0 表示不是这个意思）。

    只在很短、没有反问语气的句子里生效：像「你会潜水吗」这种问句不算。
    """
    compact = "".join(str(text or "").split())
    if not compact or len(compact) > 14:
        return 0.0
    if compact.endswith(("吗", "么", "？", "?", "呢")):
        return 0.0
    if not QUIET_INTENT_RE.search(compact):
        return 0.0
    found = QUIET_MINUTES_RE.search(compact)
    minutes = float(found.group(1)) if found else DEFAULT_QUIET_MINUTES
    return max(1.0, min(24 * 60.0, minutes))


def wake_intent(text: str) -> bool:
    compact = "".join(str(text or "").split())
    return bool(compact) and len(compact) <= 14 and bool(WAKE_INTENT_RE.search(compact))


# 「可以」「行」「棒」「不要」这种短词是在回答上一条，不是在应声。
# 以前 len<=2 一律当噪声，于是"可以"被回一句"嗯？"，要求根本传不进去。
SHORT_ANSWER_RE = re.compile(
    r"^(?:"
    r"可以(?:的|呀|啊|滴|der)?|可可|"
    r"行(?:的|呀|啊)?|"
    r"好(?:的|嘞|吧|呀|啊)?|"
    r"对(?:的|呀)?|是(?:的)?|"
    r"不是|不要|不用|不行|算了|"
    r"继续|接着(?:来|说)?|再来|停(?:下)?|结束|"
    r"棒|不错|厉害|牛|绝了|"
    r"懂了|明白|知道了|"
    r"ok(?:ay)?|yes|no|y|n"
    r")[!！。.~～…]*$",
    re.IGNORECASE,
)


def is_short_answer(text: str) -> bool:
    """「可以」「行」「棒」这类带意图的短词。"""
    compact = "".join(str(text or "").split())
    return bool(compact) and bool(SHORT_ANSWER_RE.match(compact))


def is_noise(text: str) -> bool:
    """True for messages that carry no content worth a model call."""
    compact = "".join(str(text or "").split())
    if not compact:
        return True
    if is_short_answer(compact):
        # 短词也是话：交给模型（带着上文），别再拿随机模板回「嗯？」。
        return False
    if len(compact) <= 2:
        return True
    if len(compact) > 12:
        return False
    return bool(NOISE_RE.match(compact))


def _as_list(value: Any) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    text = str(value or "").strip()
    if not text:
        return []
    for sep in ("，", ",", "、", ";", "；", " ", "\n"):
        text = text.replace(sep, ",")
    return [part.strip() for part in text.split(",") if part.strip()]


@dataclass
class QQConfig:
    enabled: bool = False
    mode: str = "reverse"
    host: str = "127.0.0.1"
    port: int = 6199
    token: str = ""
    owner: str = ""
    pair_code: str = ""
    allow_private: bool = True
    allow_group: bool = False
    groups: list[str] = field(default_factory=list)
    whitelist: list[str] = field(default_factory=list)
    reply_strangers: bool = True
    group_at_only: bool = True
    max_chars: int = 180
    group_max_chars: int = 90
    rate_per_hour: int = 30
    batch_seconds: float = 5.0
    private_batch_seconds: float = 1.5
    group_followup_seconds: float = 15.0
    digest_idle_seconds: float = 180.0
    nicknames: list[str] = field(default_factory=lambda: ["澜澜", "小蓝鱼", "大肥鱼"])
    all_at_reply: bool = False
    quiet_hours: str = ""
    persona_extra: str = ""
    vision_ocr: bool = True
    group_image_always: bool = False
    image_max: int = 2

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "QQConfig":
        data = dict(DEFAULTS)
        data.update({k: v for k, v in (raw or {}).items() if k in DEFAULTS})
        data["enabled"] = bool(data["enabled"])
        data["mode"] = "forward" if str(data["mode"]).lower() == "forward" else "reverse"
        data["port"] = max(1, min(65535, int(data["port"] or 6199)))
        data["owner"] = "".join(ch for ch in str(data["owner"]) if ch.isdigit())
        data["groups"] = _as_list(data["groups"])
        data["whitelist"] = _as_list(data["whitelist"])
        data["allow_private"] = bool(data["allow_private"])
        data["allow_group"] = bool(data["allow_group"])
        data["reply_strangers"] = bool(data["reply_strangers"])
        data["group_at_only"] = bool(data["group_at_only"])
        data["max_chars"] = max(40, min(1000, int(data["max_chars"] or 180)))
        data["group_max_chars"] = max(30, min(1000, int(data["group_max_chars"] or 90)))
        data["rate_per_hour"] = max(0, min(500, int(data["rate_per_hour"] or 0)))
        data["batch_seconds"] = max(0.0, min(30.0, float(data["batch_seconds"] or 0)))
        data["private_batch_seconds"] = max(0.0, min(15.0, float(data["private_batch_seconds"] or 0)))
        data["group_followup_seconds"] = max(0.0, min(1800.0, float(data["group_followup_seconds"] or 0)))
        data["digest_idle_seconds"] = max(30.0, min(3600.0, float(data["digest_idle_seconds"] or 180)))
        data["nicknames"] = _as_list(data["nicknames"]) or ["澜澜"]
        data["all_at_reply"] = bool(data["all_at_reply"])
        data["vision_ocr"] = bool(data["vision_ocr"])
        data["group_image_always"] = bool(data["group_image_always"])
        data["image_max"] = max(1, min(4, int(data["image_max"] or 2)))
        data["quiet_hours"] = str(data["quiet_hours"] or "").strip()
        return cls(**data)


def parse_event(raw: str) -> dict[str, Any] | None:
    try:
        event = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return None
    return event if isinstance(event, dict) else None


def extract_images(event: dict[str, Any]) -> list[dict[str, Any]]:
    """消息里的图片 / 表情包段（表情包走 mface 或 sub_type=1 的 image）。"""
    message = event.get("message")
    found: list[dict[str, Any]] = []
    if isinstance(message, list):
        for seg in message:
            if not isinstance(seg, dict):
                continue
            kind = seg.get("type")
            if kind not in ("image", "mface"):
                continue
            data = seg.get("data") if isinstance(seg.get("data"), dict) else {}
            found.append({"type": kind, "data": dict(data)})
    return found


def is_sticker(segment: dict[str, Any]) -> bool:
    if segment.get("type") == "mface":
        return True
    data = segment.get("data") if isinstance(segment.get("data"), dict) else {}
    try:
        if int(data.get("sub_type") or 0) == 1:
            return True
    except (TypeError, ValueError):
        pass
    summary = str(data.get("summary") or "")
    return "表情" in summary


def extract_text(event: dict[str, Any]) -> str:
    """Plain text of a message event (CQ codes stripped when only raw is given)."""
    message = event.get("message")
    if isinstance(message, list):
        parts: list[str] = []
        for seg in message:
            if not isinstance(seg, dict):
                continue
            if seg.get("type") == "text":
                parts.append(str((seg.get("data") or {}).get("text") or ""))
        if parts:
            return "".join(parts).strip()
    raw = event.get("raw_message")
    if isinstance(raw, str) and raw:
        return _strip_cq(raw).strip()
    return ""


def _strip_cq(text: str) -> str:
    """Drop [CQ:type,key=value] blocks without pulling in a regex."""
    cleaned: list[str] = []
    i = 0
    while i < len(text):
        if text.startswith("[CQ:", i):
            end = text.find("]", i)
            if end != -1:
                i = end + 1
                continue
        cleaned.append(text[i])
        i += 1
    return "".join(cleaned)


def at_targets(event: dict[str, Any]) -> set[str]:
    """QQ numbers this message @-mentions."""
    found: set[str] = set()
    message = event.get("message")
    if isinstance(message, list):
        for seg in message:
            if isinstance(seg, dict) and seg.get("type") == "at":
                qq = str((seg.get("data") or {}).get("qq") or "")
                if qq:
                    found.add(qq)
    raw = str(event.get("raw_message") or "")
    for part in raw.split("[CQ:at,qq=")[1:]:
        qq = part.split("]", 1)[0].split(",", 1)[0].strip()
        if qq:
            found.add(qq)
    return found


def chunk_text(text: str, limit: int) -> list[str]:
    text = " ".join(str(text or "").split())
    if not text:
        return []
    limit = max(20, int(limit or 180))
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    rest = text
    while rest and len(chunks) < 3:
        if len(rest) <= limit:
            chunks.append(rest)
            break
        cut = max(rest.rfind("。", 0, limit), rest.rfind("！", 0, limit),
                  rest.rfind("？", 0, limit), rest.rfind("\n", 0, limit))
        if cut < limit // 3:
            cut = limit
        chunks.append(rest[:cut + 1].strip())
        rest = rest[cut + 1:].strip()
    if rest and len(chunks) < 3:
        chunks.append(rest)
    return [c for c in chunks if c]


def in_quiet_hours(spec: str, now: time.struct_time | None = None) -> bool:
    text = str(spec or "").strip()
    if "-" not in text:
        return False
    start_text, _, end_text = text.partition("-")
    try:
        sh, sm = [int(x) for x in start_text.strip().split(":")]
        eh, em = [int(x) for x in end_text.strip().split(":")]
    except (ValueError, TypeError):
        return False
    current = now or time.localtime()
    minutes = current.tm_hour * 60 + current.tm_min
    start, end = sh * 60 + sm, eh * 60 + em
    if start == end:
        return False
    if start < end:
        return start <= minutes < end
    return minutes >= start or minutes < end   # 跨午夜，例如 01:00-07:00


class QQAgent:
    """Owns the transport, the permission rules and the reply loop for QQ."""

    def __init__(
        self,
        cfg: QQConfig,
        reply: Callable[..., str],
        host: Callable[..., Any] | None = None,
        notify: Callable[[str, str], None] | None = None,
        trust: "qq_trust.TrustStore | None" = None,
        summarize: Callable[[list[dict[str, str]], dict[str, Any]], str] | None = None,
        describe_vision: Callable[[list[Path]], str] | None = None,
    ) -> None:
        self.cfg = cfg
        self._reply = reply
        self._describe_vision = describe_vision
        self.host = host
        self.notify = notify or (lambda text, kind="info": None)
        self.server: qq_ws.WebSocketServer | None = None
        self.client: qq_ws.WebSocketClient | None = None
        self.self_id = ""
        self.nickname = ""
        self.muted = False
        self.started_at = 0.0
        self.last_error = ""
        self.received = 0
        self.replied = 0
        self.ignored = 0
        self._sessions: dict[str, list[dict[str, str]]] = {}
        self._session_at: dict[str, float] = {}
        self._rate: dict[str, list[float]] = {}
        self._busy: set[str] = set()
        self._lock = threading.Lock()
        self._pair_code = cfg.pair_code or f"{random.randint(0, 999999):06d}"
        self._stopping = False
        self._pending: dict[str, dict[str, Any]] = {}
        self._buffers: dict[str, list[dict[str, Any]]] = {}
        self._timers: dict[str, threading.Timer] = {}
        self._batch_lock = threading.Lock()
        self._last_seen: dict[str, tuple[str, float]] = {}
        self.trust = trust or qq_trust.TrustStore()
        self.summarize = summarize
        self._group_window: dict[str, float] = {}
        self._owner_seen: dict[str, float] = {}
        self._chat_meta: dict[str, dict[str, Any]] = {}
        self._last_activity: dict[str, float] = {}
        self._digested_at: dict[str, float] = {}
        # 房间级状态：群里按「这个群」算，私聊按「这个人」算。
        self._quiet_until: dict[str, float] = {}
        self._last_sent: dict[str, tuple[str, float]] = {}
        self._rate_notice_at: dict[str, float] = {}

    # ---------- lifecycle ----------

    @property
    def running(self) -> bool:
        if self.server is not None and self.server.running:
            return True
        if self.client is not None:
            return True
        return False

    @property
    def connected(self) -> bool:
        if self.server is not None and self.server.client_count > 0:
            return True
        if self.client is not None and self.client.connected:
            return True
        return False

    def start(self) -> dict[str, Any]:
        if self.running:
            return {"ok": True, "already": True}
        self._stopping = False
        self.started_at = time.time()
        if self.cfg.enabled and self.cfg.mode == "forward":
            url = f"ws://{self.cfg.host}:{self.cfg.port}"
            self.client = qq_ws.WebSocketClient(
                url, self.cfg.token, self._on_raw, self._on_client_close
            )
            self.client.start()
            return {"ok": True, "mode": "forward", "url": url}
        self.server = qq_ws.WebSocketServer(
            self.cfg.host, self.cfg.port, self.cfg.token,
            self._on_open, self._on_raw_for, self._on_close,
        )
        ok = self.server.start()
        if not ok:
            self.last_error = self.server.error
            self.server = None
            return {"ok": False, "error": self.last_error}
        self._start_digest_watcher()
        log.info("QQ 看图：%s", "OCR 可用（本地）" if qq_vision.available() else "OCR 不可用（没装 rapidocr）")
        return {"ok": True, "mode": "reverse", "port": self.cfg.port}

    def _start_digest_watcher(self) -> None:
        if self.summarize is None:
            return

        def loop() -> None:
            while not self._stopping:
                time.sleep(15.0)
                try:
                    self._digest_idle()
                except Exception:
                    log.debug("QQ 会话整理失败", exc_info=True)

        threading.Thread(target=loop, daemon=True, name="qq-digest").start()

    def _digest_idle(self, now: float | None = None) -> int:
        """聊完静置一段时间后，把「最近聊了什么」压成一句话存进那个人的档案。"""
        if self.summarize is None:
            return 0
        now = time.time() if now is None else now
        made = 0
        for chat_key, history in list(self._sessions.items()):
            last = self._last_activity.get(chat_key, 0.0)
            if not last or now - last < self.cfg.digest_idle_seconds:
                continue
            if len(history) < 4:      # 一两句话的对话不值得再花一次调用
                continue
            if self._digested_at.get(chat_key, 0.0) >= last:
                continue
            meta = self._chat_meta.get(chat_key) or {}
            try:
                text = self.summarize(history, meta)
            except Exception:
                log.debug("整理会话失败", exc_info=True)
                continue
            if text:
                uid = str(meta.get("uid") or "")
                if uid:
                    self.trust.set_digest(uid, text)
                self._digested_at[chat_key] = now
                made += 1
        return made

    def stop(self) -> None:
        self._stopping = True
        with self._batch_lock:
            for timer in self._timers.values():
                timer.cancel()
            self._timers.clear()
            self._buffers.clear()
        if self.server is not None:
            self.server.stop()
            self.server = None
        if self.client is not None:
            self.client.stop()
            self.client = None
        self.self_id = ""
        self.nickname = ""

    def status(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "connected": self.connected,
            "mode": self.cfg.mode,
            "port": self.cfg.port,
            "self_id": self.self_id,
            "nickname": self.nickname,
            "owner": self.cfg.owner,
            "pair_code": self._pair_code,
            "muted": self.muted,
            "quiet": self.quiet_rooms,
            "received": self.received,
            "replied": self.replied,
            "ignored": self.ignored,
            "error": self.last_error or (self.server.error if self.server else ""),
        }

    # ---------- transport callbacks ----------

    def _on_open(self, ws: qq_ws.WebSocket, headers: dict[str, str]) -> None:
        self.self_id = str(headers.get("x-self-id") or "").strip()
        if self.self_id:
            self._call_action("get_login_info", {})
        self.notify(f"QQ 已连接（{self.self_id or '未知账号'}）", "ok")
        log.info("QQ OneBot 连接建立 self_id=%s", self.self_id)

    def _on_close(self, ws: qq_ws.WebSocket) -> None:
        if not self._stopping:
            self.notify("QQ 连接断开，等待 NapCat 重连", "warn")
        log.info("QQ OneBot 连接关闭")

    def _on_client_close(self) -> None:
        if not self._stopping:
            self.notify("QQ 连接断开，正在重试", "warn")

    def _on_raw_for(self, ws: qq_ws.WebSocket, text: str) -> None:
        self._on_raw(text)

    def _on_raw(self, text: str) -> None:
        event = parse_event(text)
        if not event:
            return
        echo = str(event.get("echo") or "")
        if echo and echo in self._pending:
            slot = self._pending[echo]
            slot["data"] = event.get("data")
            slot["error"] = event.get("message") or ""
            slot["event"].set()
            return
        if echo.startswith("pet-send-") and isinstance(event.get("data"), dict):
            return
        # NapCat 对 get_login_info 之类的回包：顺手把昵称记下来，UI 上好看一点。
        if "echo" in event and isinstance(event.get("data"), dict):
            data = event["data"]
            if data.get("nickname") and data.get("user_id"):
                self.nickname = str(data["nickname"])
                self.self_id = str(data["user_id"])
            return
        try:
            self.handle_event(event)
        except Exception:
            log.exception("处理 QQ 事件失败")

    def request(self, action: str, params: dict[str, Any] | None = None, timeout: float = 8.0) -> Any:
        """Call an OneBot action and wait for the matching echo response."""
        if not self.connected:
            raise ConnectionError("QQ 还没连上 NapCat")
        echo = f"pet-{int(time.time() * 1000)}-{random.randint(100, 999)}"
        slot: dict[str, Any] = {"event": threading.Event(), "data": None, "error": ""}
        with self._lock:
            self._pending[echo] = slot
        try:
            payload = qq_ws.dumps({"action": action, "params": params or {}, "echo": echo})
            sent = (self.server.broadcast(payload) > 0) if self.server is not None else (
                self.client.send_text(payload) if self.client is not None else False
            )
            if not sent:
                raise ConnectionError("发不出去：没有可用的 QQ 连接")
            if not slot["event"].wait(timeout):
                raise TimeoutError(f"NapCat 没回 {action}")
            if slot.get("error"):
                raise RuntimeError(str(slot["error"]))
            return slot["data"]
        finally:
            with self._lock:
                self._pending.pop(echo, None)

    def contacts(self, timeout: float = 8.0) -> dict[str, list[dict[str, Any]]]:
        """Friends and groups the logged-in QQ can see."""
        friends: list[dict[str, Any]] = []
        groups: list[dict[str, Any]] = []
        try:
            raw = self.request("get_friend_list", {}, timeout) or []
            for item in raw if isinstance(raw, list) else []:
                if isinstance(item, dict) and item.get("user_id"):
                    uid = str(item.get("user_id"))
                    if uid and uid == str(self.self_id):
                        continue          # 自己（或同号的另一处登录）不算好友
                    friends.append({
                        "id": uid,
                        "name": str(item.get("remark") or item.get("nickname") or uid),
                        "nick": str(item.get("nickname") or ""),
                    })
        except Exception as exc:
            log.info("取好友列表失败：%s", exc)
        try:
            raw = self.request("get_group_list", {}, timeout) or []
            for item in raw if isinstance(raw, list) else []:
                if isinstance(item, dict) and item.get("group_id"):
                    groups.append({
                        "id": str(item.get("group_id")),
                        "name": str(item.get("group_name") or item.get("group_id")),
                        "count": int(item.get("member_count") or 0),
                    })
        except Exception as exc:
            log.info("取群列表失败：%s", exc)
        return {"friends": friends, "groups": groups}

    def send_to(self, kind: str, target: str, text: str) -> bool:
        """Owner-triggered outbound message (kind = private|group)."""
        if not text:
            return False
        if kind == "group":
            return self._send("send_group_msg", {
                "group_id": int(target) if str(target).isdigit() else target,
                "message": text,
            })
        return self._send("send_private_msg", {
            "user_id": int(target) if str(target).isdigit() else target,
            "message": text,
        })

    def _send(self, action: str, params: dict[str, Any]) -> bool:
        payload = qq_ws.dumps({"action": action, "params": params, "echo": f"pet-send-{time.time_ns()}"})
        if self.server is not None:
            return self.server.broadcast(payload) > 0
        if self.client is not None:
            return self.client.send_text(payload)
        return False

    def _call_action(self, action: str, params: dict[str, Any]) -> bool:
        return self._send(action, params)

    # ---------- 图片 ----------

    def _images_relevant(self, is_group: bool, addressed: bool, in_window: bool) -> bool:
        """这张图该不该看：私聊都看；群里只在"正在跟它说话"时看。"""
        if not is_group:
            return True
        return bool(addressed or in_window or self.cfg.group_image_always)

    def describe_images(self, segments: list[dict[str, Any]]) -> str:
        """看图：先读图里的文字（本地 OCR），再让视觉模型描述画面。

        文本模型本身不看图，所以两步都折算成文字塞进上下文。
        两样都拿不到才返回空串（当作"没看见内容"）。
        """
        if not segments:
            return ""
        notes: list[str] = []
        images: list[tuple[int, str, Path]] = []
        limit = max(1, int(self.cfg.image_max or 2))
        for index, segment in enumerate(segments[:limit], start=1):
            sticker = is_sticker(segment)
            label = "表情包" if sticker else "图"
            path = qq_media.load_image(segment, self.request if self.connected else None)
            if path is None:
                notes.append(f"第{index}张{label}没取到")
                continue
            if self.cfg.vision_ocr:
                text = qq_vision.ocr_text(path)
                if text:
                    notes.append(f"第{index}张{label}里的文字：{text}")
            images.append((index, label, path))
        if images and self._describe_vision is not None:
            try:
                described = self._describe_vision([path for _i, _l, path in images])
            except Exception:  # noqa: BLE001 - 看图失败不该拖垮回复
                described = ""
            if described:
                labels = "、".join(f"第{i}张{label}" for i, label, _p in images)
                notes.append(f"{labels}的画面：{described}")
        if not notes:
            return ""
        return "（对方发了图：" + "；".join(notes) + "）"

    # ---------- permission ----------

    def is_owner(self, uid: str) -> bool:
        return bool(self.cfg.owner) and str(uid) == str(self.cfg.owner)

    def _allowed_user(self, uid: str) -> bool:
        """私聊白名单：填了名单就只回名单上的人（主人永远例外）。"""
        if self.is_owner(uid):
            return True
        if self.cfg.whitelist and str(uid) not in self.cfg.whitelist:
            return False
        return True

    def _rate_ok(self, uid: str) -> bool:
        limit = self.cfg.rate_per_hour
        if limit <= 0:
            return True
        now = time.time()
        with self._lock:
            stamps = [t for t in self._rate.get(uid, []) if now - t < 3600]
            if len(stamps) >= limit:
                self._rate[uid] = stamps
                return False
            stamps.append(now)
            self._rate[uid] = stamps
        return True

    def _rate_limited_notice(self, room: str, uid: str, group_id: str, is_group: bool) -> None:
        """被限流时最多提醒一次。

        以前每条超限消息都回同一句「我先喘口气」，群里看着就是卡在复读机里。
        """
        now = time.time()
        if now - self._rate_notice_at.get(room, 0.0) < REPEAT_WINDOW_SECONDS:
            return
        self._rate_notice_at[room] = now
        self._emit(uid, group_id, is_group, RATE_LIMIT_REPLY)

    # ---------- 潜水（安静一会儿） ----------

    def _quiet_remaining(self, room: str) -> float:
        """这个房间还要潜水多少秒。"""
        until = self._quiet_until.get(room, 0.0)
        if not until:
            return 0.0
        left = until - time.time()
        if left <= 0:
            self._quiet_until.pop(room, None)
            return 0.0
        return left

    def quiet_for(self, room: str, minutes: float) -> None:
        self._quiet_until[room] = time.time() + max(1.0, float(minutes)) * 60.0

    def wake(self, room: str) -> None:
        self._quiet_until.pop(room, None)

    @property
    def quiet_rooms(self) -> dict[str, float]:
        """{房间: 剩余秒数}，给状态面板看。"""
        now = time.time()
        return {
            room: round(until - now, 1)
            for room, until in list(self._quiet_until.items())
            if until > now
        }

    # ---------- event handling ----------

    def handle_event(self, event: dict[str, Any]) -> None:
        post_type = str(event.get("post_type") or "")
        if post_type == "meta_event":
            if event.get("meta_event_type") == "lifecycle":
                self.self_id = str(event.get("self_id") or self.self_id)
            return
        if post_type != "message":
            return
        self.received += 1
        uid = str(event.get("user_id") or "")
        self_id = str(event.get("self_id") or self.self_id)
        if self_id and not self.self_id:
            # 没拿到 X-Self-ID 的客户端也能靠事件里的 self_id 补上。
            self.self_id = self_id
        if self_id and uid == self_id:
            return  # 自己发的不回

        message_type = str(event.get("message_type") or "private")
        group_id = str(event.get("group_id") or "")
        text = extract_text(event)
        images = extract_images(event)
        if not text and not images:
            return
        image_only = not text
        if not text:
            # 只发图/表情包，也得让它知道"对方发了东西"。
            text = "（发来一张图）"
        is_group = message_type == "group"
        owner = self.is_owner(uid)
        if is_group:
            if not self.cfg.allow_group:
                self.ignored += 1
                return
            if self.cfg.groups and group_id not in self.cfg.groups:
                self.ignored += 1
                return
            # 只有被 @ / 被叫名字才回；回过一次之后的「延续窗口」是唯一的例外，
            # 窗口很短（默认 15 秒），够接一轮话，不够让它跟着群聊一直插嘴。
            ats = at_targets(event)
            own_command = bool(owner and self._match_command(text))
            addressed = self._addressed(event, text)
            in_window = time.time() < self._group_window.get(group_id, 0.0)
            images_ok = bool(images) and self._images_relevant(True, addressed, in_window)
            if (self.cfg.group_at_only and not addressed and not in_window
                    and not own_command and not images_ok):
                # 没点名、也不在「刚聊过」的窗口里 ⇒ 潜水，省 token。
                self.ignored += 1
                return
            if "all" in ats and not self.cfg.all_at_reply and not self._named(text):
                # @全体成员 不点名就不接（除非配置里放开）。
                self.ignored += 1
                return
            if addressed and self.cfg.group_followup_seconds > 0:
                # 窗口只在「被 @ / 被叫名字」时开：从这一刻起 15 秒内算在跟它说话。
                # 它自己的回复不续期 —— 续期只能靠别人再 @ 一次。
                self._group_window[group_id] = time.time() + self.cfg.group_followup_seconds
        elif not self.cfg.allow_private:
            self.ignored += 1
            return
        else:
            images_ok = bool(images)

        room = f"g{group_id}" if is_group else f"p{uid}"
        chat_key = f"g{group_id}:{uid}" if is_group else f"p{uid}"
        if owner and is_group:
            self._owner_seen[group_id] = time.time()
        if not owner and self._blocked(uid):
            # 跌破底线：不再和这个人互动（一句话都不回）。
            self.ignored += 1
            return
        # 白名单只管私聊对象；群聊放不放行看「允许的群号」。
        # 之前这里对群消息也套私聊白名单，于是群白名单里只有一个号、
        # 其他群成员 @ 上来全被当成陌生人挡掉 —— 白名单加了群也像没加。
        if not owner and not is_group and not self._allowed_user(uid):
            self.ignored += 1
            return

        if images and not images_ok:
            # 群里的图，没在跟它说话就不看（省 OCR、也免得抢话）。
            images = []

        quiet = self._quiet_remaining(room)
        command = self._match_command(text)
        if command:
            if command == "认主":
                # 认主必须发生在「还没有主人」时，且要报出桌宠里显示的配对码。
                reply = self._run_command(command, text, event, room=room)
                if reply:
                    self._emit(uid, group_id, is_group, reply)
                    self.replied += 1
                return
            if not owner:
                if quiet <= 0:
                    self._emit(uid, group_id, is_group, "这条指令只对主人开放。")
                self.ignored += 1
                return
            reply = self._run_command(command, text, event, room=room)
            if reply:
                self._emit(uid, group_id, is_group, reply)
                self.replied += 1
            return

        # 主人用大白话说「潜水 / 闭嘴 / 安静点」也要真的闭嘴；
        # 不然模型嘴上答应「好我去潜水」，这边照旧继续回，就成了复读机。
        if owner:
            minutes = quiet_intent(text)
            if minutes > 0:
                self.quiet_for(room, minutes)
                self._emit(uid, group_id, is_group, QUIET_NOTICE)
                self.replied += 1
                return
        if quiet > 0:
            if owner and wake_intent(text):
                self.wake(room)
                self._emit(uid, group_id, is_group, SURFACE_NOTICE)
                self.replied += 1
                return
            # 潜水期间一句都不说：不套模板、不刷「我还在歇着」。
            self.ignored += 1
            return

        if not owner and self.muted:
            self.ignored += 1
            return
        if not owner and not self.cfg.reply_strangers:
            self.ignored += 1
            return
        if not owner and in_quiet_hours(self.cfg.quiet_hours):
            self.ignored += 1
            return
        if not self._rate_ok(uid):
            self.trust.add(uid, qq_trust.event_delta("rate_limited"), owner=owner)
            self._rate_limited_notice(room, uid, group_id, is_group)
            self.ignored += 1
            return

        if self._is_spam(chat_key, text):
            self.trust.add(uid, qq_trust.event_delta("spam"), owner=owner)
            self.ignored += 1
            return
        if qq_trust.looks_like_prying(text) and not owner:
            self.trust.add(uid, qq_trust.event_delta("pry"), owner=owner)
        if qq_trust.looks_like_attack(text) and not owner:
            self.trust.add(uid, qq_trust.event_delta("attack"), owner=owner)
        if is_noise(text) and not images:
            # 只是应声/表情：不叫模型，省 token。
            self.trust.add(uid, qq_trust.event_delta("noise"), owner=owner)
            if is_group and not (self_id and self_id in at_targets(event)) and not self._named(text):
                self.ignored += 1
                return
            self._emit(uid, group_id, is_group, random.choice(NOISE_REPLIES))
            self.replied += 1
            return

        self.trust.add(uid, qq_trust.event_delta("message", text), owner=owner)

        # 攒一小会儿再统一回：群里 5 秒、私聊 1.5 秒（见 QQConfig.batch_seconds）。
        self._queue_for_reply(chat_key, {
            "uid": uid,
            "gid": group_id,
            "is_group": is_group,
            "owner": owner,
            "name": str((event.get("sender") or {}).get("card") or
                        (event.get("sender") or {}).get("nickname") or uid),
            "text": text,
            "images": images,
            "image_only": image_only,
        })

    def _named(self, text: str) -> bool:
        lowered = str(text or "").lower()
        return any(nick and nick.lower() in lowered for nick in self.cfg.nicknames)

    def _addressed(self, event: dict[str, Any], text: str) -> bool:
        """被点名了吗：@ 它、或正文里出现约定的昵称。"""
        ats = at_targets(event)
        if self.self_id and self.self_id in ats:
            return True
        return self._named(text)

    def _owner_present(self, group_id: str) -> bool:
        seen = self._owner_seen.get(group_id, 0.0)
        return bool(seen) and (time.time() - seen) < 600.0

    def _blocked(self, uid: str) -> bool:
        try:
            return self.trust.blocked(uid)
        except Exception:
            return False

    def _is_spam(self, chat_key: str, text: str, window: float = 30.0) -> bool:
        now = time.time()
        with self._lock:
            last = self._last_seen.get(chat_key)
            self._last_seen[chat_key] = (text, now)
        return bool(last and last[0] == text and now - last[1] < window)

    def _queue_for_reply(self, chat_key: str, entry: dict[str, Any]) -> None:
        delay = self.cfg.batch_seconds if entry["is_group"] else self.cfg.private_batch_seconds
        with self._batch_lock:
            self._buffers.setdefault(chat_key, []).append(entry)
            if chat_key in self._timers:
                return
            if delay > 0:
                timer = threading.Timer(delay, self._flush_reply, args=(chat_key,))
                timer.daemon = True
                self._timers[chat_key] = timer
                timer.start()
                return
        self._flush_reply(chat_key)

    def _flush_reply(self, chat_key: str) -> None:
        with self._batch_lock:
            entries = self._buffers.pop(chat_key, [])
            self._timers.pop(chat_key, None)
        if not entries:
            return
        first = entries[0]
        uid, group_id = first["uid"], first["gid"]
        is_group, owner = bool(first["is_group"]), bool(first["owner"])
        room = f"g{group_id}" if is_group else f"p{uid}"
        if not owner and self.muted:
            self.ignored += len(entries)
            return
        if not owner and not self.cfg.reply_strangers:
            self.ignored += len(entries)
            return
        if not owner and in_quiet_hours(self.cfg.quiet_hours):
            self.ignored += len(entries)
            return
        if self._quiet_remaining(room) > 0:
            # 攒消息的这几秒里刚被叫去潜水：这条也不发。
            self.ignored += len(entries)
            return

        for entry in entries:
            if not entry.get("images"):
                continue
            # OCR 在这条攒批线程里做：不挡收消息，也不会拖慢别的会话。
            note = self.describe_images(entry["images"])
            if note:
                entry["image_note"] = note
                continue
            if entry.get("image_only"):
                # 只发了个图/表情包、又没读出字：当作没看见，别回"我看不出来"。
                self.ignored += len(entries)
                return
            if IMAGE_ASK_RE.search(str(entry.get("text") or "")):
                # 明确让看了，就老实说图里没字（省得它瞎猜内容）。
                entry["image_note"] = "（对方发了图，但图里没读出文字，可能是表情包或纯画面）"
            else:
                # 只是随手配了张图：无视图片，按文字聊。
                entry["images"] = []

        text = self._compose_batch(entries)
        score = self.trust.score(uid, owner)
        meta = {
            "uid": uid,
            "trust": score,
            "tier": qq_trust.tier_of(score),
            "owner": owner,
            "owner_present": self._owner_present(group_id) if is_group else False,
            "is_group": is_group,
            "gid": group_id,
        }
        with self._lock:
            if chat_key in self._busy:
                self.ignored += len(entries)
                return
            self._busy.add(chat_key)
            history = list(self._sessions.get(chat_key, []))
        try:
            answer = self._reply(text, history, owner, meta)
        except Exception as exc:
            log.exception("QQ 回复失败")
            self._emit(uid, group_id, is_group, f"（我这边出了点问题：{exc}）")
            answer = ""
        finally:
            with self._lock:
                self._busy.discard(chat_key)

        answer = (answer or "").strip()
        if not answer:
            self.ignored += len(entries)
            return
        limit = self.cfg.group_max_chars if is_group else self.cfg.max_chars
        for chunk in chunk_text(answer, limit):
            self._emit(uid, group_id, is_group, chunk)
        # 注意：这里不续窗口。续期只在被 @ 时发生，否则会一句接一句停不下来。
        with self._lock:
            history.append({"role": "user", "content": text[:600]})
            history.append({"role": "assistant", "content": answer[:1200]})
            self._sessions[chat_key] = history[-8:]
            self._session_at[chat_key] = time.time()
        self._chat_meta[chat_key] = meta
        self._last_activity[chat_key] = time.time()
        self.replied += 1

    @staticmethod
    def _compose_batch(entries: list[dict[str, Any]]) -> str:
        if len(entries) == 1:
            entry = entries[0]
            note = str(entry.get("image_note") or "")
            text = str(entry["text"])
            return f"{note}\n{text}" if note else text
        lines = []
        for entry in entries[-8:]:
            note = str(entry.get("image_note") or "")
            body = str(entry["text"])[:200] + (f"（{note}）" if note else "")
            lines.append(f"{entry['name']}：{body}")
        return "（连着几条消息）\n" + "\n".join(lines)

    def _match_command(self, text: str) -> str:
        lowered = text.strip()
        for prefix, name in COMMANDS.items():
            if lowered == prefix or lowered.startswith(prefix + " "):
                return name
        return ""

    def _run_command(self, name: str, text: str, event: dict[str, Any],
                     room: str = "") -> str:
        uid = str(event.get("user_id") or "")
        group_id = str(event.get("group_id") or "")
        is_group = str(event.get("message_type") or "") == "group"
        room = room or (f"g{group_id}" if is_group else f"p{uid}")
        arg = text.strip()
        for prefix in COMMANDS:
            if arg.startswith(prefix):
                arg = arg[len(prefix):].strip()
                break
        if name == "帮助":
            return HELP_TEXT
        if name == "潜水":
            found = QUIET_MINUTES_RE.search(arg)
            minutes = float(found.group(1)) if found else DEFAULT_QUIET_MINUTES
            minutes = max(1.0, min(24 * 60.0, minutes))
            self.quiet_for(room, minutes)
            return f"好，我潜水 {int(minutes)} 分钟。要叫我就发 /上岸。"
        if name == "上岸":
            remaining = self._quiet_remaining(room)
            self.wake(room)
            if remaining > 0:
                return SURFACE_NOTICE
            return "我本来就没在潜水。"
        if name == "我是谁":
            return f"你是主人（{uid}）。" if self.is_owner(uid) else f"你的 QQ 是 {uid}，不是主人。"
        if name == "信赖度":
            target = arg or uid
            score = self.trust.score(target, owner=self.is_owner(target))
            blocked = self.trust.blocked(target, owner=self.is_owner(target))
            return (f"{target}：{score:.1f} 分（{qq_trust.tier_of(score)}）"
                    + ("，已低于底线、不再互动" if blocked else ""))
        if name == "原谅":
            if not arg.isdigit():
                return "用法：/原谅 <QQ号>（把对方的信赖度恢复到初始值）"
            self.trust.reset(arg)
            return f"{arg} 的信赖度已恢复，愿意再聊了。"
        if name == "认主":
            if self.cfg.owner:
                return f"已经有主人了（{self.cfg.owner}）。要换主人得在桌宠设置里改。"
            if not arg or arg != self._pair_code:
                return "配对码不对。打开桌宠「设置 → 娱乐 → QQ 交流」，那里有六位配对码。"
            self.cfg.owner = uid
            self._host_text("bind_owner", "", uid)
            return f"认下了，以后我把 {uid} 当主人。发 /help 看能让我做什么。"
        if name == "状态":
            if is_group:
                # 群里念余额等于当众报账，别人也能看见。
                return GROUP_STATUS_REPLY
            return self._host_text("status", "（还没有状态）")
        if name == "记忆":
            return self._host_text("memory", "（还没有记住什么）")
        if name == "重置上下文":
            for key in list(self._sessions):
                if key.endswith(f":{uid}") or key == f"p{uid}":
                    self._sessions.pop(key, None)
            return "这段对话的上下文清空了。"
        if name == "静音":
            self.muted = True
            return "好，别人找我我会先不理；你说话我还答。"
        if name == "恢复":
            self.muted = False
            return "恢复啦。"
        if name == "忘掉一条":
            if not arg:
                return "要忘掉哪条？用 /forget 关键词。"
            return self._host_text("forget", f"没找到包含「{arg}」的记忆。", arg)
        if name == "交给 DSH":
            if not arg:
                return "要交什么任务？例如 /dsh 帮我把周报整理一下。"
            return self._host_text("dsh", "DSH 现在不可用。", arg)
        if name == "刷B站":
            return self._host_text("bili", "刷B站现在不可用。")
        return ""

    def _host_text(self, action: str, fallback: str, arg: str = "") -> str:
        if self.host is None:
            return fallback
        try:
            value = self.host(action, arg) if arg else self.host(action)
        except Exception as exc:
            log.exception("QQ 指令调用宿主失败")
            return f"（宿主出错了：{exc}）"
        return str(value or fallback)

    def _emit(self, uid: str, group_id: str, is_group: bool, text: str) -> bool:
        """发一条回复；同房间 10 分钟内一字不差的重复话直接丢掉。"""
        if not text:
            return False
        room = f"g{group_id}" if is_group else f"p{uid}"
        now = time.time()
        last = self._last_sent.get(room)
        if last and last[0] == text and now - last[1] < REPEAT_WINDOW_SECONDS:
            log.debug("QQ 跳过重复回复（%s）", room)
            return False
        self._last_sent[room] = (text, now)
        self._send_text(uid, group_id, is_group, text)
        return True

    def _send_text(self, uid: str, group_id: str, is_group: bool, text: str) -> None:
        if not text:
            return
        if is_group and group_id:
            self._send("send_group_msg", {"group_id": int(group_id) if group_id.isdigit() else group_id,
                                          "message": text})
        else:
            self._send("send_private_msg", {"user_id": int(uid) if uid.isdigit() else uid,
                                            "message": text})
