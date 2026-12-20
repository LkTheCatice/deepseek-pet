"""Loopback test: a fake NapCat speaks OneBot v11 to our reverse-WS server."""

from __future__ import annotations

import json
import socket
import time
import tempfile
import unittest
from pathlib import Path

from deepseek_pet import qq_agent, qq_trust, qq_ws
from deepseek_pet.qq_agent import QQAgent, QQConfig


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for(predicate, timeout: float = 6.0, interval: float = 0.05) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def private_event(uid: str, text: str, self_id: str = "9000") -> str:
    return json.dumps(
        {
            "post_type": "message",
            "message_type": "private",
            "self_id": int(self_id),
            "user_id": int(uid),
            "raw_message": text,
            "message": [{"type": "text", "data": {"text": text}}],
            "sender": {"nickname": f"u{uid}"},
        },
        ensure_ascii=False,
    )


class FakeNapCat:
    """Connects like NapCat and records every action the pet sends."""

    def __init__(self, port: int, token: str) -> None:
        self.frames: list[dict] = []
        self.client = qq_ws.WebSocketClient(
            f"ws://127.0.0.1:{port}", token, self._on_text, lambda: None
        )

    def _on_text(self, text: str) -> None:
        try:
            self.frames.append(json.loads(text))
        except json.JSONDecodeError:
            pass

    def start(self) -> None:
        self.client.start()

    def stop(self) -> None:
        self.client.stop()

    def say(self, payload: str) -> None:
        self.client.send_text(payload)

    def actions(self, name: str) -> list[dict]:
        return [f for f in self.frames if f.get("action") == name]


class QQIntegrationTests(unittest.TestCase):
    def my_group(self, uid: str, text: str, gid: int = 555, at: list[str] | None = None) -> str:
        message = [{"type": "text", "data": {"text": text}}]
        for target in at or []:
            message.insert(0, {"type": "at", "data": {"qq": target}})
        raw = "".join(f"[CQ:at,qq={t}]" for t in (at or [])) + text
        return json.dumps({
            "post_type": "message", "message_type": "group", "self_id": 9000,
            "user_id": int(uid), "group_id": gid, "raw_message": raw, "message": message,
            "sender": {"nickname": f"u{uid}"},
        }, ensure_ascii=False)

    def setUp(self) -> None:
        self.port = free_port()
        self.replies: list[tuple[str, bool]] = []
        self.host_calls: list[tuple[str, str]] = []
        self._tmp = tempfile.TemporaryDirectory()
        trust = qq_trust.TrustStore(Path(self._tmp.name) / "trust.json")

        def reply(prompt: str, history: list[dict], owner: bool, meta: dict | None = None) -> str:
            self.replies.append((prompt, owner))
            return f"收到：{prompt}"

        def host(action: str, arg: str = "") -> str:
            self.host_calls.append((action, arg))
            if action == "status":
                return "余额 ¥3.00；DSH 已连接"
            if action == "bind_owner":
                return "已绑定主人"
            return ""

        self.agent = QQAgent(
            QQConfig(
                enabled=True, mode="reverse", host="127.0.0.1", port=self.port,
                token="secret", owner="1001", allow_private=True,
            ),
            reply,
            host,
            trust=trust,
        )
        self.fake = FakeNapCat(self.port, "secret")

    def tearDown(self) -> None:
        self.fake.stop()
        self.agent.stop()
        self._tmp.cleanup()

    def _connect(self, token: str = "secret") -> FakeNapCat:
        fake = FakeNapCat(self.port, token)
        fake.start()
        self.assertTrue(wait_for(lambda: fake.client.connected), "fake NapCat 没连上")
        self.assertTrue(wait_for(lambda: self.agent.connected), "agent 没识别到连接")
        return fake

    def test_handshake_requires_the_configured_token(self) -> None:
        self.agent.start()
        bad = FakeNapCat(self.port, "wrong")
        bad.start()
        try:
            time.sleep(0.6)
            self.assertFalse(bad.client.connected)
            self.assertFalse(self.agent.connected)
        finally:
            bad.stop()

    def test_owner_private_message_gets_a_reply(self) -> None:
        self.agent.start()
        fake = self._connect()
        try:
            fake.say(private_event("1001", "今天在忙什么？"))
            self.assertTrue(wait_for(lambda: fake.actions("send_private_msg")), "没有发出私聊回复")
            frame = fake.actions("send_private_msg")[0]
            self.assertEqual(frame["params"]["user_id"], 1001)
            self.assertIn("收到：今天在忙什么？", frame["params"]["message"])
            self.assertTrue(self.replies and self.replies[0][1] is True)
        finally:
            fake.stop()

    def test_noise_gets_canned_reply_without_model(self) -> None:
        self.agent.start()
        fake = self._connect()
        try:
            fake.say(private_event("1001", "哈哈"))
            self.assertTrue(wait_for(lambda: fake.actions("send_private_msg")))
            message = fake.actions("send_private_msg")[0]["params"]["message"]
            self.assertIn(message, qq_agent.NOISE_REPLIES)
            self.assertEqual(self.replies, [], "应声句子不该走模型")
        finally:
            fake.stop()

    def test_repeated_same_text_is_ignored(self) -> None:
        self.agent.start()
        fake = self._connect()
        try:
            fake.say(private_event("1001", "刷屏测试"))
            self.assertTrue(wait_for(lambda: fake.actions("send_private_msg")))
            fake.say(private_event("1001", "刷屏测试"))
            time.sleep(0.6)
            self.assertEqual(len(fake.actions("send_private_msg")), 1)
        finally:
            fake.stop()

    def test_group_messages_are_batched_into_one_reply(self) -> None:
        self.agent.cfg.allow_group = True
        self.agent.cfg.group_at_only = False
        self.agent.cfg.batch_seconds = 0.6
        self.agent.start()
        fake = self._connect()
        try:
            for text in ("第一句问题", "第二句补充"):
                fake.say(json.dumps({
                    "post_type": "message", "message_type": "group", "self_id": 9000,
                    "user_id": 1001, "group_id": 555, "raw_message": text,
                    "message": [{"type": "text", "data": {"text": text}}],
                    "sender": {"nickname": "主人"},
                }, ensure_ascii=False))
                time.sleep(0.15)
            self.assertTrue(wait_for(lambda: fake.actions("send_group_msg"), timeout=6))
            time.sleep(0.8)
            replies = fake.actions("send_group_msg")
            self.assertEqual(len(replies), 1, f"应合并成一条，实际 {len(replies)}")
            self.assertIn("第一句问题", replies[0]["params"]["message"])
            self.assertIn("第二句补充", replies[0]["params"]["message"])
        finally:
            fake.stop()

    def test_group_ignores_chatter_then_follows_up_and_lapses(self) -> None:
        self.agent.cfg.allow_group = True
        self.agent.cfg.group_at_only = True
        self.agent.cfg.batch_seconds = 0.2
        self.agent.cfg.group_followup_seconds = 1.2
        self.agent.cfg.nicknames = ["大肥鱼"]
        self.agent.cfg.all_at_reply = False
        self.agent.start()
        fake = self._connect()
        try:
            fake.say(self.my_group("1001", "随便聊聊今天的天气情况"))
            time.sleep(0.6)
            self.assertEqual(fake.actions("send_group_msg"), [], "没点名不该接")

            fake.say(self.my_group("1001", "大肥鱼你在吗"))
            self.assertTrue(wait_for(lambda: fake.actions("send_group_msg")), "点名后应该回")

            count = len(fake.actions("send_group_msg"))
            fake.say(self.my_group("1001", "再问一句别的"))
            self.assertTrue(wait_for(lambda: len(fake.actions("send_group_msg")) > count, timeout=4),
                            "窗口内应继续接话")

            time.sleep(1.6)   # 让窗口过期
            count = len(fake.actions("send_group_msg"))
            fake.say(self.my_group("1001", "窗口过了还说点啥"))
            time.sleep(0.7)
            self.assertEqual(len(fake.actions("send_group_msg")), count, "窗口过期后应继续潜水")
        finally:
            fake.stop()

    def test_blocked_user_gets_silence_and_owner_can_forgive(self) -> None:
        self.agent.trust.add("2002", -60)          # 跌破底线
        self.assertTrue(self.agent.trust.blocked("2002"))
        self.agent.start()
        fake = self._connect()
        try:
            fake.say(private_event("2002", "你好呀，在吗"))
            time.sleep(0.8)
            self.assertEqual(fake.actions("send_private_msg"), [], "低于底线不该再互动")

            fake.say(private_event("1001", "/信赖度 2002"))
            self.assertTrue(wait_for(lambda: fake.actions("send_private_msg")))
            self.assertIn("不再互动", fake.actions("send_private_msg")[0]["params"]["message"])

            fake.say(private_event("1001", "/原谅 2002"))
            self.assertTrue(wait_for(lambda: len(fake.actions("send_private_msg")) >= 2))
            self.assertFalse(self.agent.trust.blocked("2002"))

            fake.say(private_event("2002", "现在能聊了吗"))
            self.assertTrue(wait_for(lambda: len(fake.actions("send_private_msg")) >= 3),
                            "原谅后应该恢复")
        finally:
            fake.stop()

    def test_at_all_is_ignored_unless_named(self) -> None:
        self.agent.cfg.allow_group = True
        self.agent.cfg.group_at_only = True
        self.agent.cfg.batch_seconds = 0.2
        self.agent.cfg.nicknames = ["大肥鱼"]
        self.agent.cfg.all_at_reply = False
        self.agent.start()
        fake = self._connect()
        try:
            fake.say(self.my_group("1001", "所有人集合", at=["all"]))
            time.sleep(0.6)
            self.assertEqual(fake.actions("send_group_msg"), [], "@全体成员 没点名不该接")

            fake.say(self.my_group("1001", "大肥鱼也过来", at=["all"]))
            self.assertTrue(wait_for(lambda: fake.actions("send_group_msg")), "@全体成员+点名 可以回")
        finally:
            fake.stop()

    def test_stranger_blocked_by_whitelist(self) -> None:
        self.agent.cfg.whitelist = ["1001"]
        self.agent.start()
        fake = self._connect()
        try:
            fake.say(private_event("2002", "你好"))
            time.sleep(0.5)
            self.assertEqual(fake.actions("send_private_msg"), [])
        finally:
            fake.stop()

    def test_owner_command_goes_through_host(self) -> None:
        self.agent.start()
        fake = self._connect()
        try:
            fake.say(private_event("1001", "/status"))
            self.assertTrue(wait_for(lambda: fake.actions("send_private_msg")))
            self.assertIn("余额 ¥3.00", fake.actions("send_private_msg")[0]["params"]["message"])
            self.assertIn(("status", ""), self.host_calls)
        finally:
            fake.stop()

    def test_stranger_cannot_use_commands(self) -> None:
        self.agent.start()
        fake = self._connect()
        try:
            fake.say(private_event("2002", "/status"))
            self.assertTrue(wait_for(lambda: fake.actions("send_private_msg")))
            message = fake.actions("send_private_msg")[0]["params"]["message"]
            self.assertIn("只对主人", message)
            self.assertNotIn("余额", message)
        finally:
            fake.stop()

    def test_pair_code_binds_owner(self) -> None:
        self.agent.cfg.owner = ""
        self.agent.start()
        fake = self._connect()
        try:
            fake.say(private_event("3003", f"/认主 {self.agent._pair_code}"))
            self.assertTrue(wait_for(lambda: fake.actions("send_private_msg")))
            self.assertEqual(self.agent.cfg.owner, "3003")
            self.assertIn(("bind_owner", "3003"), self.host_calls)
        finally:
            fake.stop()

    def test_group_messages_ignored_unless_mentioned(self) -> None:
        self.agent.cfg.allow_group = True
        self.agent.cfg.group_at_only = True
        self.agent.start()
        fake = self._connect()
        try:
            group_event = json.dumps(
                {
                    "post_type": "message",
                    "message_type": "group",
                    "self_id": 9000,
                    "user_id": 1001,
                    "group_id": 555,
                    "raw_message": "随便聊聊",
                    "message": [{"type": "text", "data": {"text": "随便聊聊"}}],
                },
                ensure_ascii=False,
            )
            fake.say(group_event)
            time.sleep(0.4)
            self.assertEqual(fake.actions("send_group_msg"), [])
            mentioned = json.dumps(
                {
                    "post_type": "message",
                    "message_type": "group",
                    "self_id": 9000,
                    "user_id": 1001,
                    "group_id": 555,
                    "raw_message": "[CQ:at,qq=9000] 在吗",
                    "message": [
                        {"type": "at", "data": {"qq": "9000"}},
                        {"type": "text", "data": {"text": " 在吗"}},
                    ],
                },
                ensure_ascii=False,
            )
            fake.say(mentioned)
            self.assertTrue(wait_for(lambda: fake.actions("send_group_msg")))
            self.assertEqual(fake.actions("send_group_msg")[0]["params"]["group_id"], 555)
        finally:
            fake.stop()


class FrameTests(unittest.TestCase):
    def test_frame_roundtrip_for_short_and_long_payloads(self) -> None:
        for payload in (b"hi", b"x" * 200, b"y" * 70000):
            frame = qq_ws._encode_frame(payload, qq_ws.OP_TEXT, mask=False)
            self.assertGreater(len(frame), len(payload))
        key = qq_ws._accept_key("dGhlIHNhbXBsZSBub25jZQ==")
        self.assertEqual(key, "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=")


if __name__ == "__main__":
    unittest.main()
