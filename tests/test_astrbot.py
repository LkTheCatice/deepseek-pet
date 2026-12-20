"""AstrBot 联动：SSE 解析、错误处理、配置默认值。"""

from __future__ import annotations

import json
import unittest

from deepseek_pet import astrbot_client


class ParseReplyTests(unittest.TestCase):
    def test_plain_events_are_joined(self) -> None:
        raw = (
            'data: {"type": "session_id", "data": null}\n\n'
            'data: {"type": "plain", "data": "你好，"}\n\n'
            'data: {"type": "plain", "data": "我是澜澜"}\n\n'
            'data: {"type": "end", "data": ""}\n\n'
        )
        self.assertEqual(astrbot_client.parse_reply(raw), "你好，我是澜澜")

    def test_error_event_raises(self) -> None:
        raw = 'data: {"type": "error", "data": "模型不可用"}\n\n'
        with self.assertRaises(RuntimeError):
            astrbot_client.parse_reply(raw)

    def test_garbage_lines_are_ignored(self) -> None:
        self.assertEqual(astrbot_client.parse_reply("not sse\n\ndata: 坏json\n\n"), "")


class ConfigTests(unittest.TestCase):
    def test_defaults(self) -> None:
        from deepseek_pet.config import DEFAULTS

        self.assertFalse(DEFAULTS["astrbot_enabled"])
        self.assertEqual(DEFAULTS["astrbot_url"], "http://127.0.0.1:6185")
        self.assertEqual(DEFAULTS["astrbot_username"], "pet")


class ShimClientTests(unittest.TestCase):
    def test_complete_parses_anthropic_blocks(self) -> None:
        import io
        from unittest.mock import patch

        from deepseek_pet import shim_client

        payload = json.dumps({"content": [{"type": "text", "text": "你好"},
                                          {"type": "text", "text": "呀"}]}).encode()

        class FakeResponse(io.BytesIO):
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with patch("urllib.request.urlopen", return_value=FakeResponse(payload)):
            text = shim_client.complete([{"role": "user", "content": "hi"}], max_tokens=10)
        self.assertEqual(text, "你好呀")

    def test_system_messages_are_hoisted(self) -> None:
        import io
        from unittest.mock import patch

        from deepseek_pet import shim_client

        captured = {}

        class FakeResponse(io.BytesIO):
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(request, timeout=None):
            captured["body"] = json.loads(request.data.decode())
            return FakeResponse(json.dumps({"content": [{"type": "text", "text": "ok"}]}).encode())

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            shim_client.complete([{"role": "system", "content": "你是鱼"},
                                  {"role": "user", "content": "hi"}])
        self.assertEqual(captured["body"]["system"], "你是鱼")
        self.assertEqual(len(captured["body"]["messages"]), 1)


if __name__ == "__main__":
    unittest.main()
