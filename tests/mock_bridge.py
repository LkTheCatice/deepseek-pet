"""本地模拟 DSH 桥接，仅用于桌宠联调。"""

from __future__ import annotations

import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 58765
TOKEN = "pet-bridge-test-token"

STATE = {
    "ok": True,
    "bridge": "1.0",
    "status": "idle",
    "working": 0,
    "pendingApproval": [],
    "pendingPlan": [],
    "account": {
        "signedIn": True,
        "name": "澜澜",
        "wallets": [{"currency": "CNY", "balance": "12.50"}],
        "bonusWallets": [],
    },
    "model": "deepseek-flash",
}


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

    def _auth(self):
        return self.headers.get("x-pet-token") == TOKEN

    def do_GET(self):
        if not self._auth():
            self._json({"error": "unauthorized"}, 401)
            return
        if self.path == "/health":
            self._json({"ok": True})
        elif self.path.startswith("/state"):
            self._json(STATE)
        elif self.path.startswith("/set"):
            # 仅供测试：/set?status=approval
            from urllib.parse import parse_qs, urlparse

            q = parse_qs(urlparse(self.path).query)
            if q.get("status", [""])[0] == "working":
                STATE["status"] = "working"
                STATE["working"] = 1
                STATE["pendingApproval"] = []
                STATE["pendingPlan"] = []
            elif q.get("status", [""])[0] == "approval":
                STATE["status"] = "approval"
                STATE["pendingApproval"] = [{"id": "a1", "tool": "bash", "reason": "需要写入权限"}]
            elif q.get("status", [""])[0] == "plan":
                STATE["status"] = "plan"
                STATE["pendingApproval"] = []
                STATE["pendingPlan"] = [{"callId": "p1"}]
            elif q.get("status", [""])[0] == "idle":
                STATE["status"] = "idle"
                STATE["pendingApproval"] = []
                STATE["pendingPlan"] = []
            elif q.get("balance"):
                STATE["account"]["wallets"][0]["balance"] = q["balance"][0]
            self._json(STATE)
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        if not self._auth():
            self._json({"error": "unauthorized"}, 401)
            return
        if self.path != "/chat":
            self._json({"error": "not found"}, 404)
            return
        length = int(self.headers.get("Content-Length", "0"))
        _ = self.rfile.read(length)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

        def emit(payload):
            self.wfile.write(
                ("data: " + json.dumps(payload, ensure_ascii=False) + "\n\n").encode(
                    "utf-8"
                )
            )
            self.wfile.flush()

        thought = "先确认一下桥接是否正常工作，再把回答压缩成一段桌宠能说清楚的话。"
        answer = "桥接工作正常。接下来我会用 DSH 登录的账号额度回答，不需要另外填写 API Key。"
        for ch in thought:
            emit({"type": "reasoning", "text": ch})
            time.sleep(0.018)
        for ch in answer:
            emit({"type": "content", "text": ch})
            time.sleep(0.024)
        emit(
            {
                "type": "usage",
                "usage": {
                    "prompt_tokens": 128,
                    "completion_tokens": 96,
                    "total_tokens": 224,
                    "prompt_cache_hit_tokens": 64,
                    "prompt_cache_miss_tokens": 64,
                },
            }
        )
        emit({"type": "done", "finish_reason": "stop"})
        self.close_connection = True


if __name__ == "__main__":
    home = Path(os.environ.get("DSH_HOME", Path.home() / ".dsh"))
    runtime = home / "pet-bridge" / "runtime.json"
    runtime.parent.mkdir(parents=True, exist_ok=True)
    runtime.write_text(
        json.dumps(
            {
                "version": 1,
                "port": PORT,
                "token": TOKEN,
                "pid": os.getpid(),
                "model": "deepseek-flash",
            }
        ),
        encoding="utf-8",
    )
    print(f"mock bridge on http://127.0.0.1:{PORT}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
