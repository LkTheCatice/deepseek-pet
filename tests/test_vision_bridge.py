"""看图桥：图片收集、回复体、真实 HTTP 往返。"""

from __future__ import annotations

import base64
import json
import unittest
import urllib.request

from deepseek_pet import vision_bridge


def _payload_with_png() -> dict:
    data = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 32).decode("ascii")
    return {
        "model": "pet-vision",
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": "看看这张"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + data}},
            ],
        }],
    }


class CollectTests(unittest.TestCase):
    def test_data_uri_is_written_to_temp_file(self) -> None:
        paths = vision_bridge._collect_images(_payload_with_png())
        self.assertEqual(len(paths), 1)
        self.assertTrue(paths[0].is_file())
        self.assertEqual(paths[0].read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        paths[0].unlink()

    def test_text_only_yields_nothing(self) -> None:
        payload = {"messages": [{"role": "user", "content": "你好"}]}
        self.assertEqual(vision_bridge._collect_images(payload), [])


class ResponseTests(unittest.TestCase):
    def test_shape(self) -> None:
        body = vision_bridge.build_response("一只橘猫")
        self.assertEqual(body["object"], "chat.completion")
        self.assertEqual(body["choices"][0]["message"]["content"], "一只橘猫")

    def test_empty_text_has_placeholder(self) -> None:
        body = vision_bridge.build_response("")
        self.assertTrue(body["choices"][0]["message"]["content"])


class ServerTests(unittest.TestCase):
    def test_round_trip(self) -> None:
        seen: list[int] = []

        def describe(paths, prompt=None):
            seen.append((len(paths), prompt))
            return "画面里是一只橘猫，趴在床上"

        bridge = vision_bridge.VisionBridge(describe, port=63991)
        ok, message = bridge.start()
        self.assertTrue(ok, message)
        try:
            request = urllib.request.Request(
                "http://127.0.0.1:63991/v1/chat/completions",
                data=json.dumps(_payload_with_png()).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=10) as response:
                body = json.loads(response.read().decode("utf-8"))
            self.assertIn("橘猫", body["choices"][0]["message"]["content"])
            self.assertEqual(seen[0][0], 1)
        finally:
            bridge.stop()

    def test_token_is_enforced(self) -> None:
        bridge = vision_bridge.VisionBridge(lambda paths, prompt=None: "x", port=63992, token="tok")
        ok, _ = bridge.start()
        self.assertTrue(ok)
        try:
            request = urllib.request.Request(
                "http://127.0.0.1:63992/v1/chat/completions",
                data=json.dumps(_payload_with_png()).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(request, timeout=10)
            self.assertEqual(ctx.exception.code, 401)
        finally:
            bridge.stop()


class PromptTests(unittest.TestCase):
    def test_text_part_is_extracted(self) -> None:
        payload = {
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": "  按陪伴小屋的规则转述这张图 "},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}},
                ],
            }]
        }
        self.assertEqual(vision_bridge._extract_prompt(payload), "按陪伴小屋的规则转述这张图")

    def test_string_content_is_used(self) -> None:
        payload = {"messages": [{"role": "user", "content": "描述一下"}]}
        self.assertEqual(vision_bridge._extract_prompt(payload), "描述一下")

    def test_no_text_yields_empty(self) -> None:
        payload = {"messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA"}}]}]}
        self.assertEqual(vision_bridge._extract_prompt(payload), "")


if __name__ == "__main__":
    unittest.main()
