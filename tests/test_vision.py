"""看图：多模态请求体、回复解析、图片压缩。"""

from __future__ import annotations

import base64
import io
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from deepseek_pet import vision


class PayloadTests(unittest.TestCase):
    def test_text_and_images_are_combined(self) -> None:
        payload = vision.build_payload("qwen-vl-max", ["data:image/jpeg;base64,AAA"], "描述一下")
        content = payload["messages"][0]["content"]
        self.assertEqual(content[0], {"type": "text", "text": "描述一下"})
        self.assertEqual(content[1]["type"], "image_url")
        self.assertEqual(content[1]["image_url"]["url"], "data:image/jpeg;base64,AAA")
        self.assertEqual(payload["model"], "qwen-vl-max")

    def test_empty_prompt_falls_back_to_default(self) -> None:
        payload = vision.build_payload("m", [], "")
        self.assertTrue(payload["messages"][0]["content"][0]["text"].strip())


class ParseTests(unittest.TestCase):
    def test_plain_string_content(self) -> None:
        raw = json.dumps({"choices": [{"message": {"content": " 一只猫 "}}]})
        self.assertEqual(vision.parse_reply(raw), "一只猫")

    def test_list_content(self) -> None:
        raw = json.dumps({"choices": [{"message": {"content": [{"text": "a"}, {"text": "b"}]}}]})
        self.assertEqual(vision.parse_reply(raw), "a b")

    def test_garbage(self) -> None:
        self.assertEqual(vision.parse_reply("not json"), "")
        self.assertEqual(vision.parse_reply("{}"), "")


class EncodeTests(unittest.TestCase):
    def test_image_is_downscaled_and_jpeg(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "big.png"
            Image.new("RGB", (3000, 1500), (10, 120, 200)).save(path)
            uri = vision._encode(path, 1024)
            self.assertIsNotNone(uri)
            assert uri is not None
            self.assertTrue(uri.startswith("data:image/jpeg;base64,"))
            raw = base64.b64decode(uri.split(",", 1)[1])
            with Image.open(io.BytesIO(raw)) as image:
                self.assertLessEqual(max(image.size), 1024)
                self.assertEqual(image.mode, "RGB")

    def test_missing_file(self) -> None:
        self.assertIsNone(vision._encode(Path("nope-does-not-exist.png"), 512))


class ClientTests(unittest.TestCase):
    def test_unavailable_without_key(self) -> None:
        client = vision.VisionClient("https://example.com/v1", "", "qwen-vl-max")
        self.assertFalse(client.available())
        self.assertEqual(client.describe([Path("x.png")]), "")

    def test_unavailable_without_model(self) -> None:
        client = vision.VisionClient("https://example.com/v1", "sk-x", "")
        self.assertFalse(client.available())


if __name__ == "__main__":
    unittest.main()
