"""新装用户提示相关的测试。"""

import unittest


class OnboardMessageTests(unittest.TestCase):
    def test_astrbot_chat_without_key_explains_where_to_get_it(self) -> None:
        from deepseek_pet.application import PetApp

        class Cfg(dict):
            def get(self, key, default=None):
                return super().get(key, default)

        class Stub:
            cfg = Cfg({"astrbot_api_key": ""})

            def _astrbot_target(self):
                return "http://127.0.0.1:6185", "127.0.0.1", 6185

        with self.assertRaises(RuntimeError) as ctx:
            PetApp.astrbot_chat(Stub(), "你好")
        message = str(ctx.exception)
        self.assertIn("API Key", message)
        self.assertIn("AstrBot 面板", message)

    def test_astrbot_chat_when_not_running_points_to_onboard(self) -> None:
        from deepseek_pet.application import PetApp

        class Cfg(dict):
            def get(self, key, default=None):
                return super().get(key, default)

        class Stub:
            cfg = Cfg({"astrbot_api_key": "k"})

            def _astrbot_target(self):
                return "http://127.0.0.1:6185", "127.0.0.1", 6185

            def astrbot_status(self):
                return {"running": False}

        with self.assertRaises(RuntimeError) as ctx:
            PetApp.astrbot_chat(Stub(), "你好")
        self.assertIn("连不上 AstrBot", str(ctx.exception))
        self.assertIn("一键接入", str(ctx.exception))

    def test_bili_block_reason_is_actionable(self) -> None:
        from deepseek_pet import bili_guard

        source = open(bili_guard.__file__, encoding="utf-8").read() if hasattr(bili_guard, "__file__") else ""
        self.assertIn("先连上 DSH", source)


if __name__ == "__main__":
    unittest.main()
