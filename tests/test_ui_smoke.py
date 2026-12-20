"""一个不进入 mainloop 的 Tk 冒烟测试。"""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

import tkinter as tk

from deepseek_pet import theme
from deepseek_pet.application import PetApp


class UISmokeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="uitest-", dir=Path.cwd())
        os.environ["DEEPSEEK_PET_HOME"] = self.tmp
        os.environ["DSH_HOME"] = self.tmp
        os.environ["DEEPSEEK_PET_ALLOW_MULTI"] = "1"
        self.root = tk.Tk()
        self.root.withdraw()
        theme.init_fonts(self.root)
        self.app = PetApp(self.root)
        self.app.open_dashboard()
        self.pump()

    def tearDown(self):
        try:
            self.app.quit()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass
        for key in ("DEEPSEEK_PET_HOME", "DSH_HOME", "DEEPSEEK_PET_ALLOW_MULTI"):
            os.environ.pop(key, None)

    def pump(self, n=6):
        for _ in range(n):
            self.root.update_idletasks()
            self.root.update()

    def test_pages_build(self):
        dash = self.app.dashboard
        self.assertIsNotNone(dash)
        self.pump()
        for page in ("data", "chat", "settings"):
            dash.switch_page(page)
            self.pump()
            self.assertEqual(dash.page, page)

    def test_settings_save_roundtrip(self):
        dash = self.app.dashboard
        dash.switch_page("settings")
        self.pump()
        dash._settings_entries["key"].delete(0, "end")
        dash._settings_entries["url"].delete(0, "end")
        dash._settings_entries["url"].insert(0, "https://example.com/v1")
        dash._settings_model = "deepseek-chat"
        dash._settings_source = "api"
        with mock.patch(
            "deepseek_pet.application.startup.set_enabled", return_value=(True, "")
        ):
            dash._save_settings()
        self.pump(12)
        self.assertEqual(self.app.cfg.get("context_limit"), 128000)
        self.assertEqual(self.app.cfg.get("model"), "deepseek-chat")
        self.assertEqual(self.app.cfg.get("data_source"), "api")
        self.assertEqual(self.app.cfg.base_url(), "https://example.com/v1")
        self.assertTrue(self.app.demo)

    def test_chat_page_uses_chat_animation(self):
        self.app.open_dashboard("chat")
        self.pump()
        self.assertEqual(self.app.pet.mood, "chat")
        self.app.dashboard.hide()
        self.pump()
        self.assertEqual(self.app.pet.mood, "idle")

    def test_bridge_usage_ledger_is_imported_once(self):
        before_day = self.app.stats.today()
        before = int(before_day.get("prompt_tokens", 0)) + int(before_day.get("completion_tokens", 0))
        usage = {
            "updatedAt": 123,
            "events": [
                {
                    "id": "s:1:1",
                    "at": int(datetime.now().timestamp() * 1000),
                    "model": "deepseek-flash",
                    "prompt_tokens": 40,
                    "completion_tokens": 10,
                    "total_tokens": 50,
                    "prompt_cache_hit_tokens": 5,
                    "prompt_cache_miss_tokens": 35,
                    "speed": 20.0,
                    "duration": 0.5,
                }
            ],
        }
        self.assertEqual(self.app._ingest_bridge_usage(usage), 1)
        self.assertEqual(self.app._ingest_bridge_usage(usage), 0)
        after_day = self.app.stats.today()
        after = int(after_day.get("prompt_tokens", 0)) + int(after_day.get("completion_tokens", 0))
        self.assertEqual(after, before + 50)

    def test_chat_suppresses_dsh_done_animation_and_sound(self):
        from unittest.mock import patch

        self.app.open_dashboard("chat")
        self.pump()
        self.app.dsh_state = "working"
        self.app._update_pet_state()
        self.app.compose_pet_message()
        self.assertEqual(self.app.pet.mood, "chat")
        self.app.dsh_state = "idle"
        self.app.last_done_at = 0.0
        with patch.object(self.app, "_play_finish_sound") as finish_sound:
            self.app._transition_event((True, False, False, False))
        finish_sound.assert_not_called()
        self.assertEqual(self.app.pet.mood, "chat")
        self.assertEqual(self.app.last_done_at, 0.0)

    def test_chat_placeholder_clears_before_typing(self):
        dash = self.app.dashboard
        dash.switch_page("chat")
        self.pump()
        entry = dash.input_entry
        dash._set_placeholder()
        self.assertTrue(dash._placeholder)
        self.assertTrue(entry.get().strip())
        entry.focus_force()
        self.pump()
        dash._clear_placeholder()
        self.assertFalse(dash._placeholder)
        self.assertEqual(entry.get(), "")
        entry.insert(0, "你好")
        self.assertEqual(dash._entry_value(), "你好")

    def test_size_buttons_and_sliders_use_settings_canvas(self):
        dash = self.app.dashboard
        dash.switch_page("settings")
        self.pump()
        dash._set_pet_size(0.8)
        time.sleep(0.06)
        self.pump(8)
        self.assertAlmostEqual(self.app.pet.scale, 0.8)
        dash._settings_values["basin_line"] = 3.5
        dash._redraw_slider("basin_line")
        self.assertAlmostEqual(dash._settings_values["basin_line"], 3.5)
        self.assertEqual(
            dash.settings_canvas.itemcget(dash._ids["settings_basin_value"], "text"),
            "¥3.50",
        )

    def test_new_settings_values_roundtrip(self):
        dash = self.app.dashboard
        dash.switch_page("settings")
        self.pump()
        dash._settings_values["basin_line"] = 2.5
        dash._settings_values["bubble_status_seconds"] = 6.0
        dash._settings_values["bubble_chat_seconds"] = 12.0
        dash._settings_values["bubble_event_interval"] = 120.0
        dash._settings_values["bubble_event_seconds"] = 4.0
        with mock.patch(
            "deepseek_pet.application.startup.set_enabled", return_value=(True, "")
        ):
            dash._save_settings()
        self.pump(12)
        self.assertAlmostEqual(self.app.cfg.get("basin_line"), 2.5)
        self.assertAlmostEqual(self.app.cfg.get("bubble_status_seconds"), 6.0)
        self.assertAlmostEqual(self.app.cfg.get("bubble_chat_seconds"), 12.0)
        self.assertAlmostEqual(self.app.cfg.get("bubble_event_interval"), 120.0)
        self.assertAlmostEqual(self.app.cfg.get("bubble_event_seconds"), 4.0)

    def test_composer_retry_without_text_is_safe(self):
        dash = self.app.dashboard
        dash.switch_page("chat")
        self.pump()
        self.app.error_text = "网络错误"
        self.app.last_prompt = "上一次的问题"
        with mock.patch.object(self.app, "retry_last") as retry:
            dash._send()
        retry.assert_called_once()

    def test_balance_demo_and_reset(self):
        self.app.refresh_balance()
        time.sleep(0.4)
        self.pump(15)
        self.assertTrue(self.app.balance)
        self.app.session.input_tokens = 12
        self.app.session.output_tokens = 34
        self.app.reset_session()
        self.pump()
        self.assertEqual(self.app.session.total_tokens, 0)

    def test_pet_reactions(self):
        self.app.pat_pet()
        self.assertEqual(self.app.pet.reaction, "pat")
        self.pump()
        self.app.poke_pet()
        self.assertEqual(self.app.pet.reaction, "poke")

    def test_pet_scale_and_topmost(self):
        self.app.set_pet_scale(1.25)
        self.pump()
        self.assertEqual(self.app.pet.scale, 1.25)
        self.assertGreater(self.app.pet.win_w, 340)
        self.app.set_topmost(False)
        self.assertFalse(self.app.cfg.get("always_on_top"))
        self.app.set_topmost(True)
        self.assertTrue(self.app.cfg.get("always_on_top"))
        self.app.set_pet_scale(1.0)

    def test_external_work_never_reuses_old_answer(self):
        self.app.output = "很久以前的笑话：你信水吗？"
        self.app.thought = "旧思考"
        self.app.busy = False
        self.app.dsh_state = "working"
        self.app.compose_pet_message()
        title, body, _accent, _demo = self.app.pet._message
        self.assertIn("随流水思考", title)
        self.assertNotIn("你信水吗", body)

    def test_bubble_starts_hidden_and_click_shows_it(self):
        self.assertFalse(self.app.pet._bubble_visible)
        self.app.show_status_bubble()
        self.pump()
        self.assertTrue(self.app.pet._bubble_visible)
        self.assertEqual(self.app._bubble_mode, "status")
        self.app._hide_bubble()
        self.assertFalse(self.app.pet._bubble_visible)

    def test_long_chat_bubble_scrolls_without_truncating_state(self):
        self.app._show_chat_bubble("澜澜 · 回答", "很长的内容。" * 120)
        # show_message 是同步绘制的；pump 之后应用会按"当前输出"重绘气泡
        # （没有流式输出时会变成「正在想…」），所以先断言行数再 pump。
        self.assertTrue(self.app.pet._bubble_visible)
        self.assertGreater(len(self.app.pet._bubble_lines), 13)
        before = self.app.pet._bubble_scroll
        self.app.pet._bubble_wheel(type("E", (), {"delta": -120})())
        self.assertGreaterEqual(self.app.pet._bubble_scroll, before)
        self.pump()
        self.app._hide_bubble()

    def test_work_start_triggers_event_bubble_once(self):
        self.app._bubble_snapshot = (False, False, False, False)
        self.app.dsh_state = "working"
        self.app._transition_event(self.app._bubble_snapshot)
        self.pump()
        self.assertEqual(self.app._bubble_mode, "event")
        self.assertTrue(self.app.pet._bubble_visible)

    def test_event_lines_do_not_repeat_immediately(self):
        lines = [self.app._pick_event_line("idle") for _ in range(8)]
        self.assertGreater(len(set(lines)), 1)
        self.assertTrue(all(a != b for a, b in zip(lines, lines[1:])))

    def test_pet_name_reaches_bubble(self):
        self.app.cfg.set("pet_name", "小蓝")
        self.app.compose_pet_message()
        self.app.dashboard.refresh_all()
        self.pump()
        title, _body, _accent, _demo = self.app.pet._message
        self.assertIn("小蓝", title)
        heading = self.app.dashboard.canvas.itemcget(
            self.app.dashboard._title_id, "text"
        )
        self.assertIn("小蓝", heading)


if __name__ == "__main__":
    unittest.main()
