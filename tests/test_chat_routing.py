"""对话委托给 AstrBot 时，不能被 shim / DSH 抢走。"""

import queue
import threading
import unittest

from deepseek_pet import shim_client
from deepseek_pet.application import PetApp


class _Cfg(dict):
    def get(self, key, default=None):
        return super().get(key, default)


class _Stub:
    def __init__(self, cfg: dict, reply: str = "来自 AstrBot") -> None:
        self.cfg = _Cfg(cfg)
        self.queue: queue.Queue = queue.Queue()
        self.reply = reply

    def astrbot_chat(self, message: str, timeout: float = 120.0) -> str:
        self.last_message = message
        return self.reply

    def _chat_engine(self) -> str:
        return str(self.cfg.get("chat_engine") or "api")


class ChatRoutingTests(unittest.TestCase):
    def _run(self, cfg: dict, use_astrbot: bool) -> list[dict]:
        stub = _Stub(cfg)
        called: list[str] = []
        original = shim_client.complete

        def fake_shim(*args, **kwargs):
            called.append("shim")
            return "来自本机中转"

        shim_client.complete = fake_shim
        try:
            PetApp._stream_worker(
                stub, "run-1", "你好", [{"role": "user", "content": "你好"}],
                "deepseek-chat", 0.7, 700, "key", "base", False, False,
                threading.Event(), use_astrbot,
            )
        finally:
            shim_client.complete = original
        events = []
        while not stub.queue.empty():
            events.append(stub.queue.get_nowait())
        self.assertFalse(called, "开着 AstrBot 时不该再走本机中转")
        return events

    def test_astrbot_wins_over_shim(self) -> None:
        events = self._run({"chat_engine": "shim", "astrbot_sync_persona": True}, True)
        text = "".join(e.get("text", "") for e in events if e.get("type") == "content")
        self.assertEqual(text, "来自 AstrBot")
        self.assertTrue(any(e.get("type") == "done" for e in events))

    def test_shim_still_used_when_astrbot_off(self) -> None:
        stub = _Stub({"chat_engine": "shim"}, reply="x")
        original = shim_client.complete
        shim_client.complete = lambda *a, **k: "来自本机中转"
        try:
            PetApp._stream_worker(
                stub, "run-2", "你好", [{"role": "user", "content": "你好"}],
                "deepseek-chat", 0.7, 700, "key", "base", False, False,
                threading.Event(), False,
            )
        finally:
            shim_client.complete = original
        events = []
        while not stub.queue.empty():
            events.append(stub.queue.get_nowait())
        text = "".join(e.get("text", "") for e in events if e.get("type") == "content")
        self.assertEqual(text, "来自本机中转")


if __name__ == "__main__":
    unittest.main()
