"""原生提示里不该再有余额/用量/人设残留（聊天交给 AstrBot 了）。"""

import unittest

from deepseek_pet import application
from deepseek_pet.application import PetApp


class _Persona:
    def effective(self):
        return {"name": "缪斯克鱼"}


class _Memory:
    def prompt_context(self):
        return ""

    def recent(self, count):
        return []


class _Stub:
    persona = _Persona()
    memory = _Memory()
    bridge_connected = True
    pet_name = "澜澜"

    def _mentions_video(self, prompt):
        return False


class PromptResidueTests(unittest.TestCase):
    def test_no_billing_block_in_chat_prompt(self) -> None:
        messages = PetApp._chat_messages(_Stub(), "陪我聊两句吧")
        content = messages[-1]["content"]
        for word in ("余额", "token", "DSH", "今天用了"):
            self.assertNotIn(word, content)

    def test_system_prompt_is_minimal(self) -> None:
        system = PetApp._chat_messages(_Stub(), "你好")[0]["content"]
        self.assertIn("缪斯克鱼", system)
        for leftover in ("说话风格：", "风格规则", "identity", "tone"):
            self.assertNotIn(leftover, system)

    def test_status_brief_is_gone(self) -> None:
        self.assertFalse(hasattr(PetApp, "_status_brief"))
        self.assertFalse(hasattr(application, "_asks_account"))
        self.assertFalse(hasattr(application, "ACCOUNT_ASK_RE"))


if __name__ == "__main__":
    unittest.main()
