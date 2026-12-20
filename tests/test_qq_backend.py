"""QQ 托管方式：原生 / AstrBot 二选一，且互斥。"""

from __future__ import annotations

import unittest

from deepseek_pet.application import PetApp


class _Cfg(dict):
    def set(self, key, value):  # noqa: D401 - 简化版配置
        self[key] = value


class _Agent:
    def __init__(self) -> None:
        self.stopped = False

    def stop(self) -> None:
        self.stopped = True


class _Stub:
    """只为测 qq_backend / qq_apply / astrbot_send_im 三个方法。"""

    def __init__(self, **cfg) -> None:
        self.cfg = _Cfg(cfg)
        self.qq_agent = None
        self.qq_notice = ""

    def qq_backend(self) -> str:
        return PetApp.qq_backend(self)

    def _qq_cancel_offline(self) -> None:
        pass

    def _qq_refresh_views(self) -> None:
        pass


def backend_of(**cfg) -> str:
    return PetApp.qq_backend(_Stub(**cfg))


class BackendChoiceTests(unittest.TestCase):
    def test_explicit_values(self) -> None:
        self.assertEqual(backend_of(qq_backend="legacy"), "legacy")
        self.assertEqual(backend_of(qq_backend="native"), "legacy")
        self.assertEqual(backend_of(qq_backend="原生"), "legacy")
        self.assertEqual(backend_of(qq_backend="astrbot"), "astrbot")
        self.assertEqual(backend_of(qq_backend="AstrBot"), "astrbot")

    def test_unset_defaults_by_astrbot_key(self) -> None:
        self.assertEqual(backend_of(), "legacy")
        self.assertEqual(backend_of(astrbot_api_key=""), "legacy")
        self.assertEqual(backend_of(astrbot_api_key="sk-x"), "astrbot")

    def test_unknown_value_falls_back(self) -> None:
        self.assertEqual(backend_of(qq_backend="whatever"), "legacy")
        self.assertEqual(backend_of(qq_backend="whatever", astrbot_api_key="sk-x"), "astrbot")


class MutualExclusionTests(unittest.TestCase):
    def test_astrbot_mode_stops_native_agent(self) -> None:
        stub = _Stub(qq_backend="astrbot")
        stub.qq_agent = _Agent()
        PetApp.qq_apply(stub)
        self.assertIsNone(stub.qq_agent)
        self.assertTrue(stub.qq_agent is None)
        self.assertIn("AstrBot", stub.qq_notice)

    def test_astrbot_mode_never_touches_napcat(self) -> None:
        stub = _Stub(qq_backend="astrbot")
        calls = []
        stub.qq_kick_link = lambda: calls.append("kick")
        stub.qq_ensure_napcat = lambda: calls.append("napcat")
        PetApp.qq_apply(stub)
        self.assertEqual(calls, [])

    def test_native_mode_does_not_call_astrbot(self) -> None:
        stub = _Stub(qq_backend="legacy")
        called = []
        stub.astrbot_send_im = lambda *a, **k: called.append("im")
        with self.assertRaises(RuntimeError):
            PetApp.astrbot_send_im(stub, "aiocqhttp:FriendMessage:1", "hi")
        self.assertEqual(called, [])


class NapcatWiringTests(unittest.TestCase):
    """切托管时，NapCat 的 OneBot 反连要指向对应的一端。"""

    def setUp(self) -> None:
        from deepseek_pet import napcat_setup, qq_login

        self.qq_login = qq_login
        self.saved = (qq_login.find_webui_config, qq_login.NapCatClient,
                      qq_login.ensure_reverse_ws, qq_login.disable_ws_client)
        self.calls: list[tuple] = []

        class FakeClient:
            def __init__(self, *a, **k) -> None:
                pass

            def login(self) -> str:
                return "cred"

        qq_login.find_webui_config = lambda root: {"port": 6099, "token": "t", "host": "127.0.0.1"}
        qq_login.NapCatClient = FakeClient
        qq_login.ensure_reverse_ws = lambda client, url, token, name="DeepSeekPet": self.calls.append(
            ("set", name, url, token)) or True
        qq_login.disable_ws_client = lambda client, name: self.calls.append(("off", name)) or True
        self._saved_reachable = PetApp.astrbot_ws_reachable
        PetApp.astrbot_ws_reachable = staticmethod(lambda url, timeout=1.5: True)

    def tearDown(self) -> None:
        (self.qq_login.find_webui_config, self.qq_login.NapCatClient,
         self.qq_login.ensure_reverse_ws, self.qq_login.disable_ws_client) = self.saved
        if hasattr(self, "_saved_reachable"):
            PetApp.astrbot_ws_reachable = self._saved_reachable

    def test_points_napcat_at_astrbot(self) -> None:
        stub = _Stub(qq_backend="astrbot",
                     astrbot_ws_url="ws://127.0.0.1:6199/onebot/v11/ws",
                     astrbot_ws_token="tok")
        ok, msg = PetApp.qq_point_napcat(stub, "astrbot")
        self.assertTrue(ok, msg)
        self.assertIn(("set", "AstrBot", "ws://127.0.0.1:6199/ws", "tok"), self.calls)
        self.assertIn(("off", "DeepSeekPet"), self.calls)

    def test_points_napcat_back_at_pet(self) -> None:
        stub = _Stub(qq_backend="legacy", qq_port=6199, qq_host="127.0.0.1", qq_token="pet-tok")
        stub.qq_config = lambda: type("C", (), {"host": "127.0.0.1", "port": 6199,
                                                "token": "pet-tok"})()
        ok, msg = PetApp.qq_point_napcat(stub, "pet")
        self.assertTrue(ok, msg)
        self.assertIn(("set", "DeepSeekPet", "ws://127.0.0.1:6199", "pet-tok"), self.calls)
        self.assertIn(("off", "AstrBot"), self.calls)

    def test_missing_astrbot_url_is_rejected(self) -> None:
        stub = _Stub(qq_backend="astrbot", astrbot_ws_url="")
        ok, msg = PetApp.qq_point_napcat(stub, "astrbot")
        self.assertFalse(ok)
        self.assertIn("WS 地址", msg)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()

class AstrBotWsUrlTests(unittest.TestCase):
    """AstrBot 的 aiocqhttp 只认 /ws，旧地址要自动纠正（否则 404/405）。"""

    def test_bare_host_gets_ws_path(self) -> None:
        from deepseek_pet.application import PetApp

        self.assertEqual(PetApp.astrbot_ws_url("ws://127.0.0.1:6199"), "ws://127.0.0.1:6199/ws")
        self.assertEqual(PetApp.astrbot_ws_url("ws://127.0.0.1:6199/"), "ws://127.0.0.1:6199/ws")

    def test_legacy_onebot_path_is_rewritten(self) -> None:
        from deepseek_pet.application import PetApp

        self.assertEqual(
            PetApp.astrbot_ws_url("ws://127.0.0.1:6199/onebot/v11/ws"),
            "ws://127.0.0.1:6199/ws",
        )

    def test_ws_path_is_kept(self) -> None:
        from deepseek_pet.application import PetApp

        self.assertEqual(PetApp.astrbot_ws_url("ws://127.0.0.1:6199/ws"), "ws://127.0.0.1:6199/ws")
        self.assertEqual(PetApp.astrbot_ws_url(""), "")

class WsPrecheckTests(unittest.TestCase):
    def setUp(self) -> None:
        from deepseek_pet import qq_login

        self.qq_login = qq_login
        self.saved = (qq_login.find_webui_config, qq_login.NapCatClient,
                      qq_login.ensure_reverse_ws, qq_login.disable_ws_client,
                      PetApp.astrbot_ws_reachable)
        qq_login.find_webui_config = lambda root: {"port": 6099, "token": "t", "host": "127.0.0.1"}

    def tearDown(self) -> None:
        qq_login = self.qq_login
        (qq_login.find_webui_config, qq_login.NapCatClient,
         qq_login.ensure_reverse_ws, qq_login.disable_ws_client,
         PetApp.astrbot_ws_reachable) = self.saved

    def test_refuses_when_astrbot_ws_is_down(self) -> None:
        stub = _Stub(qq_backend="astrbot",
                     astrbot_ws_url="ws://127.0.0.1:6199/ws",
                     astrbot_ws_token="tok")
        PetApp.astrbot_ws_reachable = staticmethod(lambda url, timeout=1.5: False)
        ok, message = PetApp.qq_point_napcat(stub, "astrbot")
        self.assertFalse(ok)
        self.assertIn("没在监听", message)
        self.assertIn("消息平台", message)

    def test_proceeds_when_astrbot_ws_is_up(self) -> None:
        stub = _Stub(qq_backend="astrbot",
                     astrbot_ws_url="ws://127.0.0.1:6199/ws",
                     astrbot_ws_token="tok")
        PetApp.astrbot_ws_reachable = staticmethod(lambda url, timeout=1.5: True)
        called = {}
        self.qq_login.NapCatClient = lambda *a, **k: type("C", (), {
            "login": lambda self: "cred",
            "_call": lambda self, path, body: {},
        })()
        self.qq_login.ensure_reverse_ws = lambda client, url, token, name="x": called.update(
            url=url, name=name) or True
        self.qq_login.disable_ws_client = lambda client, name: True
        ok, message = PetApp.qq_point_napcat(stub, "astrbot")
        self.assertTrue(ok, message)
        self.assertEqual(called.get("url"), "ws://127.0.0.1:6199/ws")

    def test_ws_url_normalisation_still_applies(self) -> None:
        self.assertEqual(PetApp.astrbot_ws_url("ws://127.0.0.1:6199"), "ws://127.0.0.1:6199/ws")
