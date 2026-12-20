"""本地模拟 DeepSeek API，仅用于联调，不参与打包。"""

from __future__ import annotations

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8765

THOUGHT = (
    "让我先确认一下用户真正想看的是什么。他想要一个能放在桌面上的小蓝鱼，"
    "点开之后能看见余额、速度，以及我正在想什么。重点不是堆功能，"
    "而是让这些数字在余光里也能读懂。"
)
ANSWER = (
    "收到！我会把复杂的东西压缩成三层：先给你一句结论，"
    "再补一个能记住的比喻，最后把真正的数据留在面板里。"
    "这样你抬头看一眼，就知道我有没有在认真工作。"
)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/user/balance":
            self._json(
                {
                    "is_available": True,
                    "balance_infos": [
                        {
                            "currency": "CNY",
                            "total_balance": "88.88",
                            "granted_balance": "8.88",
                            "topped_up_balance": "80.00",
                        }
                    ],
                }
            )
        else:
            self._json({"error": {"message": "not found"}}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        if self.path not in ("/chat/completions", "/v1/chat/completions"):
            self._json({"error": {"message": "not found"}}, 404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        for ch in THOUGHT:
            self._write(
                {
                    "choices": [
                        {"index": 0, "delta": {"reasoning_content": ch}}
                    ]
                }
            )
            time.sleep(0.018)
        for ch in ANSWER:
            self._write(
                {"choices": [{"index": 0, "delta": {"content": ch}}]}
            )
            time.sleep(0.022)
        self._write(
            {
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": 204,
                    "completion_tokens": 163,
                    "total_tokens": 367,
                    "prompt_cache_hit_tokens": 128,
                    "prompt_cache_miss_tokens": 76,
                },
            }
        )
        self.wfile.write(b"data: [DONE]\n\n")
        self.wfile.flush()
        self.close_connection = True

    def _write(self, payload):
        line = "data: " + json.dumps(payload, ensure_ascii=False) + "\n\n"
        self.wfile.write(line.encode("utf-8"))
        self.wfile.flush()


if __name__ == "__main__":
    print(f"mock deepseek listening on http://127.0.0.1:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
