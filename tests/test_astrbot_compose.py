"""AstrBot 联动：人格/最近对话拼接 + NapCat 指向切换。"""

from __future__ import annotations

import unittest

from deepseek_pet import astrbot_client


class ComposeMessageTests(unittest.TestCase):
    def test_sync_off_returns_prompt(self) -> None:
        messages = [{"role": "system", "content": "你是澜澜"}]
        self.assertEqual(
            astrbot_client.compose_message("在吗", messages, sync=False), "在吗"
        )

    def test_system_and_history_are_prefixed(self) -> None:
        messages = [
            {"role": "system", "content": "你是澜澜，说话简短。"},
            {"role": "user", "content": "今天累"},
            {"role": "assistant", "content": "那早点睡"},
            {"role": "user", "content": "在吗"},
        ]
        text = astrbot_client.compose_message("吃了吗", messages)
        self.assertIn("【设定】你是澜澜", text)
        self.assertIn("【最近的对话】", text)
        self.assertIn("用户：今天累", text)
        self.assertIn("你：那早点睡", text)
        self.assertTrue(text.endswith("【现在】吃了吗"))

    def test_history_is_limited(self) -> None:
        messages = [{"role": "user", "content": f"第{i}句"} for i in range(20)]
        text = astrbot_client.compose_message("现在", messages, history=3)
        self.assertNotIn("第0句", text)
        self.assertIn("第19句", text)

    def test_empty_messages_still_works(self) -> None:
        self.assertEqual(astrbot_client.compose_message("你好", []), "【现在】你好")


if __name__ == "__main__":
    unittest.main()
