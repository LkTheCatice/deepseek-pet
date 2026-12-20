from __future__ import annotations

import unittest

from deepseek_pet import bili_report

INLINE = """# 刷B站日报 2026-10-30

## 手动触发 · 2026-10-30

### BV1t8nU6zE18
**用了三天我真受不了！iPhone Duo真实使用感受！** / UP：特斯拉老王 / https://www.bilibili.com/video/BV1t8nU6zE18 / 播放 42.7 万 · 4 天前 · 12:45
**档位**：可以看
为什么值得：全片只讲缺点，而且都是能复现的细节。真考虑折叠屏的，这 12 分钟能避掉几个坑。
一句话：吐槽归吐槽，证据比"真香 / 真烂"那套足得多。

看过没进的两条（不算挑中）：
- BV1TMne6tEJk《为什么"巨人僵尸"是 pvz 史上最棒的设计》—— 纯娱乐向。

本轮：只挑 1 条。
"""


class InlineFormatTests(unittest.TestCase):
    def test_title_up_play_date_are_parsed(self) -> None:
        entries = bili_report.parse(INLINE)
        self.assertEqual(len(entries), 1)
        item = entries[0]
        self.assertEqual(item["title"], "用了三天我真受不了！iPhone Duo真实使用感受！")
        self.assertEqual(item["up"], "特斯拉老王")
        self.assertEqual(item["play"], "42.7 万")
        self.assertEqual(item["date"], "4 天前")
        self.assertEqual(item["tier"], "可以看")
        self.assertIn("全片只讲缺点", item["why"])
        self.assertIn("吐槽归吐槽", item["one"])

    def test_tail_is_not_folded_into_why(self) -> None:
        item = bili_report.parse(INLINE)[0]
        self.assertNotIn("看过没进", item["why"])
        self.assertNotIn("本轮：", item["why"])

    def test_legacy_title_line_still_works(self) -> None:
        legacy = """### BV1aaaaaaaaa
标题：老格式的标题
**档位**：值得看
为什么值得：因为好看。
一句话：看它。
"""
        item = bili_report.parse(legacy)[0]
        self.assertEqual(item["title"], "老格式的标题")
        self.assertEqual(item["tier"], "值得看")


if __name__ == "__main__":
    unittest.main()
