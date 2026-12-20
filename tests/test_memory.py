from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from deepseek_pet.memory import (
    MemoryStore,
    extraction_messages,
    fact_key,
    parse_extraction,
)
from deepseek_pet.persona import PersonaStore


class SignalTests(unittest.TestCase):
    def test_memory_signal_only_matches_self_disclosure(self) -> None:
        from deepseek_pet.memory import MEMORY_SIGNAL

        for text in ("我叫老王", "我住在杭州", "以后回答短一点", "别叫我老板", "我对花生过敏"):
            self.assertTrue(MEMORY_SIGNAL.search(text), text)
        for text in ("今天天气怎么样", "哈哈哈", "帮我看下余额"):
            self.assertFalse(MEMORY_SIGNAL.search(text), text)


class ExtractParseTests(unittest.TestCase):
    def test_plain_json(self) -> None:
        facts, prefs = parse_extraction(
            '{"facts":[{"key":"称呼","value":"叫他老王"}],"prefs":["别用感叹号"]}'
        )
        self.assertEqual(facts, [("称呼", "叫他老王")])
        self.assertEqual(prefs, ["别用感叹号"])

    def test_fenced_json_inside_prose(self) -> None:
        text = (
            "好的，抽取结果：\n```json\n"
            '{"facts":[{"key":"职业","value":"做后端"}],"prefs":[]}\n'
            "```\n就这些。"
        )
        facts, prefs = parse_extraction(text)
        self.assertEqual(facts, [("职业", "做后端")])
        self.assertEqual(prefs, [])

    def test_empty_and_garbage(self) -> None:
        for text in ("", "{}", "没有可记的", '{"facts":[]}', "```\n```"):
            facts, prefs = parse_extraction(text)
            self.assertEqual((facts, prefs), ([], []), text)

    def test_caps_and_drops_blank_items(self) -> None:
        text = (
            '{"facts":[{"key":"a","value":"1"},{"key":"b","value":"2"},'
            '{"key":"c","value":"3"},{"key":"","value":"x"}],'
            '"prefs":["p1","p2","p3","p1"]}'
        )
        facts, prefs = parse_extraction(text)
        self.assertEqual(len(facts), 2)
        self.assertEqual(len(prefs), 2)

    def test_extraction_messages_shape(self) -> None:
        messages = extraction_messages("我的猫叫豆豆", "记住啦")
        self.assertEqual([m["role"] for m in messages], ["system", "user"])
        self.assertIn("我的猫叫豆豆", messages[1]["content"])


class StoreTests(unittest.TestCase):
    def test_each_fact_gets_its_own_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "memory.sqlite3")
            store.remember(fact_key("猫叫豆豆", "记住·"), "猫叫豆豆")
            store.remember(fact_key("住杭州", "记住·"), "住杭州")
            values = [value for _key, value in store.facts(10)]
            self.assertIn("猫叫豆豆", values)
            self.assertIn("住杭州", values)
            self.assertEqual(len(values), 2)

    def test_same_key_replaces(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "memory.sqlite3")
            store.remember("用户称呼", "老王")
            store.remember("用户称呼", "老李")
            self.assertEqual(store.facts(10), [("用户称呼", "老李")])

    def test_turns_do_not_become_facts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "memory.sqlite3")
            store.add_turn("今天吃什么", "蛋炒饭")
            self.assertEqual(store.facts(10), [])
            self.assertEqual(len(store.recent(4)), 2)


class PendingTests(unittest.TestCase):
    def test_add_pending_dedupes_and_accept_writes_rule(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            persona = PersonaStore(Path(tmp) / "persona")
            persona.add_pending("以后少用感叹号", "style", 0.6)
            persona.add_pending("以后少用感叹号", "style", 0.6)
            self.assertEqual(len(persona.pending()), 1)
            persona.resolve_pending(0, True)
            self.assertEqual(persona.pending(), [])
            self.assertIn("以后少用感叹号", persona.overrides()["style_rules"])

    def test_reject_keeps_rules_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            persona = PersonaStore(Path(tmp) / "persona")
            persona.add_pending("别叫我老板", "style", 0.5)
            persona.resolve_pending(0, False)
            self.assertEqual(persona.pending(), [])
            self.assertEqual(persona.overrides()["style_rules"], [])


if __name__ == "__main__":
    unittest.main()
