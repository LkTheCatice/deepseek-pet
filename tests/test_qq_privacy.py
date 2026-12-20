from __future__ import annotations

import unittest

from deepseek_pet import qq_privacy


class ScrubTests(unittest.TestCase):
    def test_phone_is_masked(self) -> None:
        out = qq_privacy.scrub("我电话 13812345678，随时打")
        self.assertNotIn("13812345678", out)
        self.assertIn("不便说", out)

    def test_id_card_and_email_and_card(self) -> None:
        text = "身份证 110101199003071234，邮箱 a.b@example.com，卡 6222021234567890123"
        out = qq_privacy.scrub(text)
        self.assertNotIn("110101199003071234", out)
        self.assertNotIn("a.b@example.com", out)
        self.assertNotIn("6222021234567890123", out)

    def test_password_and_address(self) -> None:
        out = qq_privacy.scrub("密码 abc123，住址是杭州西湖区文三路100号")
        self.assertNotIn("abc123", out)
        self.assertNotIn("文三路100号", out)

    def test_plain_talk_is_untouched(self) -> None:
        text = "今天天气不错，要不要出去走走？"
        self.assertEqual(qq_privacy.scrub(text), text)
        self.assertFalse(qq_privacy.has_pii(text))

    def test_has_pii_flags(self) -> None:
        self.assertTrue(qq_privacy.has_pii("打 13900001111"))
        self.assertFalse(qq_privacy.has_pii("我在杭州"))


class FactFilterTests(unittest.TestCase):
    def test_sensitive_keys_are_dropped(self) -> None:
        facts = [("余额", "12.5"), ("喜好", "猫"), ("电话", "13800000000"),
                 ("住址", "杭州"), ("职业", "后端")]
        kept = dict(qq_privacy.safe_facts(facts))
        self.assertEqual(set(kept), {"喜好", "职业"})

    def test_value_with_pii_is_dropped(self) -> None:
        kept = qq_privacy.safe_facts([("备注", "他手机 13700001111")])
        self.assertEqual(kept, [])


if __name__ == "__main__":
    unittest.main()
