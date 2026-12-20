from __future__ import annotations

import unittest

from deepseek_pet import qq_login


class StubClient:
    """Duck-typed NapCatClient: no network, scripted state."""

    def __init__(self, phases: list[dict]) -> None:
        self.phases = phases
        self.calls: list[str] = []

    def login(self) -> str:
        self.calls.append("login")
        return "cred"

    def status(self) -> dict:
        if len(self.phases) > 1:
            return self.phases.pop(0)
        return self.phases[0]

    def qrcode_url(self) -> str:
        return "https://txz.qq.com/p?k=STUBURL&f=1600001604"

    def refresh_qrcode(self) -> str:
        return "https://txz.qq.com/p?k=REFRESHED&f=1600001604"

    def login_info(self) -> dict:
        return {"uin": "841895742"}

    def _request(self, path: str, payload=None, timeout: float = 2.0):
        return {"code": 0, "data": {}}


class FlowTests(unittest.TestCase):
    def test_emits_qr_then_done(self) -> None:
        events: list[tuple[str, dict]] = []
        client = StubClient([
            {"isLogin": False, "loginPhase": "waiting_qrcode"},
            {"isLogin": False, "loginPhase": "qrcode_scanned"},
            {"isLogin": True, "loginPhase": "ready"},
        ])
        flow = qq_login.LoginFlow(client, lambda kind, payload: events.append((kind, payload)))
        flow._wait_port = lambda seconds: True      # 跳过端口探测
        # 把轮询间隔压到 0，测试不用真等 1.5 秒
        import time as _time

        original = _time.sleep
        try:
            flow.timeout = 5
            _time.sleep = lambda s: original(0)
            flow._run(None)
        finally:
            _time.sleep = original

        kinds = [kind for kind, _ in events]
        self.assertIn("qrcode", kinds)
        self.assertEqual(kinds[-1], "done")
        self.assertEqual(events[-1][1].get("uin"), "841895742")
        image = next(payload["image"] for kind, payload in events if kind == "qrcode")
        self.assertGreater(image.size[0], 100)

    def test_reports_error_when_napcat_never_answers(self) -> None:
        events: list[tuple[str, dict]] = []
        flow = qq_login.LoginFlow(StubClient([{"isLogin": False}]), lambda k, p: events.append((k, p)))
        flow._wait_port = lambda seconds: False
        flow._run(None)
        self.assertEqual(events[-1][0], "error")
        self.assertIn("NapCat", events[-1][1]["text"])

    def test_already_logged_in_skips_qr(self) -> None:
        events: list[tuple[str, dict]] = []
        flow = qq_login.LoginFlow(StubClient([{"isLogin": True, "loginPhase": "ready"}]),
                                  lambda k, p: events.append((k, p)))
        flow._wait_port = lambda seconds: True
        flow._run(None)
        self.assertEqual([kind for kind, _ in events], ["status", "done"])


if __name__ == "__main__":
    unittest.main()
