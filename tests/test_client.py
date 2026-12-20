from __future__ import annotations

import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from deepseek_pet.client import (
    APIError,
    DeepSeekClient,
    iter_sse_data,
)


class _Handler(BaseHTTPRequestHandler):
    last_body: dict = {}
    last_auth: str | None = None
    status = 200

    def log_message(self, *args):
        pass

    def _send_json(self, payload: dict, status: int = 200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", "0"))
        _Handler.last_body = json.loads(self.rfile.read(n).decode("utf-8"))
        _Handler.last_auth = self.headers.get("Authorization")
        if self.status != 200:
            self._send_json(
                {"error": {"message": "authentication failed"}}, self.status
            )
            return
        chunks = [
            {"choices": [{"delta": {"reasoning_content": "先想"}}]},
            {"choices": [{"delta": {"reasoning_content": "一下"}}]},
            {"choices": [{"delta": {"content": "你好"}}]},
            {"choices": [{"delta": {"content": "呀"}}]},
            {
                "choices": [{"delta": {}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 12,
                    "completion_tokens": 4,
                    "total_tokens": 16,
                    "prompt_cache_hit_tokens": 8,
                    "prompt_cache_miss_tokens": 4,
                },
            },
        ]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for chunk in chunks:
            self.wfile.write(
                ("data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n").encode(
                    "utf-8"
                )
            )
            self.wfile.flush()
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()

    def do_GET(self):
        if self.path == "/user/balance":
            self._send_json(
                {
                    "is_available": True,
                    "balance_infos": [
                        {
                            "currency": "CNY",
                            "total_balance": "42.18",
                            "granted_balance": "2.18",
                            "topped_up_balance": "40.00",
                        }
                    ],
                }
            )
        else:
            self._send_json({"error": "not found"}, 404)


class ClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        _Handler.status = 200

    def test_iter_sse_data_handles_bytes_and_multiline(self):
        lines = [
            b": keepalive\n",
            b"data: {\"a\":\n",
            b"data: 1}\n",
            b"\n",
            b"data: [DONE]\n",
            b"\n",
        ]
        self.assertEqual(
            list(iter_sse_data(iter(lines))), ['{"a":\n1}', "[DONE]"]
        )

    def test_stream_chat_collects_reasoning_content_and_usage(self):
        client = DeepSeekClient("sk-test", self.base)
        events = list(
            client.stream_chat(
                [{"role": "user", "content": "hi"}],
                model="deepseek-reasoner",
                temperature=0.7,
            )
        )
        reasoning = "".join(
            e["text"] for e in events if e["type"] == "reasoning"
        )
        content = "".join(e["text"] for e in events if e["type"] == "content")
        self.assertEqual(reasoning, "先想一下")
        self.assertEqual(content, "你好呀")
        done = [e for e in events if e["type"] == "done"][0]
        self.assertEqual(done["usage"]["completion_tokens"], 4)
        self.assertEqual(_Handler.last_auth, "Bearer sk-test")
        self.assertTrue(_Handler.last_body["stream"])
        self.assertNotIn("temperature", _Handler.last_body)

    def test_chat_model_sends_temperature(self):
        client = DeepSeekClient("sk-test", self.base)
        list(
            client.stream_chat(
                [{"role": "user", "content": "hi"}],
                model="deepseek-chat",
                temperature=0.3,
            )
        )
        self.assertEqual(_Handler.last_body["temperature"], 0.3)

    def test_balance(self):
        client = DeepSeekClient("sk-test", self.base + "/v1")
        result = client.balance()
        self.assertEqual(result["currency"], "CNY")
        self.assertAlmostEqual(result["total_balance"], 42.18)
        self.assertTrue(result["is_available"])

    def test_http_error_is_friendly(self):
        _Handler.status = 401
        client = DeepSeekClient("bad", self.base)
        with self.assertRaises(APIError) as ctx:
            list(
                client.stream_chat(
                    [{"role": "user", "content": "hi"}],
                    model="deepseek-chat",
                )
            )
        self.assertIn("API Key", str(ctx.exception))
        self.assertEqual(ctx.exception.status, 401)


if __name__ == "__main__":
    unittest.main()
