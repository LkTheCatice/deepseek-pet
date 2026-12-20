"""QR login worker for the pet settings window.

Bilibili's web QR flow returns SESSDATA in the poll response's Set-Cookie
headers.  The high-level bilibili_api helper can report DONE while leaving
Credential empty, so this worker calls the passport endpoints directly.
"""

from __future__ import annotations

import base64
import io
import json
import os
import sys
import time
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

import qrcode

GENERATE = "https://passport.bilibili.com/x/passport-login/web/qrcode/generate?source=main-fe-header"
POLL = "https://passport.bilibili.com/x/passport-login/web/qrcode/poll?qrcode_key={key}"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"


def _headers() -> dict[str, str]:
    return {
        "User-Agent": UA,
        "Referer": "https://www.bilibili.com/",
        "Origin": "https://www.bilibili.com",
    }


def _state_dir(server_path: str) -> Path:
    try:
        return Path(server_path).parent
    except Exception:
        return Path.home() / ".dsh" / "bili-duty"


def _cookie_map(jar: CookieJar) -> dict[str, str]:
    result: dict[str, str] = {}
    for cookie in jar:
        name = str(cookie.name)
        if name:
            result[name] = str(cookie.value or "")
            result[name.lower()] = str(cookie.value or "")
    return result


def _qr_png(url: str) -> str:
    image = qrcode.make(url)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def main() -> None:
    server = sys.argv[1] if len(sys.argv) > 1 else ""
    state = _state_dir(server)
    state.mkdir(parents=True, exist_ok=True)
    jar = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    key = ""
    for line in sys.stdin:
        try:
            cmd = json.loads(line)
        except Exception:
            continue
        action = str(cmd.get("cmd") or "")
        try:
            if action == "start":
                request = urllib.request.Request(GENERATE, headers=_headers())
                with opener.open(request, timeout=20) as response:
                    payload = json.loads(response.read().decode("utf-8", "replace"))
                data = payload.get("data") or {}
                key = str(data.get("qrcode_key") or "")
                url = str(data.get("url") or "")
                if not key or not url:
                    out = {"status": "error", "message": "B站没有返回二维码 key/url"}
                else:
                    out = {
                        "status": "qrcode_ready",
                        "message": "请用 B站 App 扫描二维码（约 180 秒有效）",
                        "qrcode_image": _qr_png(url),
                        "qrcode_url": url,
                        "key": key,
                    }
            elif action == "poll":
                if not key:
                    out = {"status": "no_session", "message": "没有进行中的登录"}
                else:
                    request = urllib.request.Request(POLL.format(key=key), headers=_headers())
                    with opener.open(request, timeout=20) as response:
                        payload = json.loads(response.read().decode("utf-8", "replace"))
                        set_cookies = response.headers.get_all("Set-Cookie") or []
                    data = payload.get("data") or {}
                    code = int(data.get("code") or 0)
                    if code == 0:
                        cookies = _cookie_map(jar)
                        for raw in set_cookies:
                            first = str(raw).split(";", 1)[0]
                            if "=" in first:
                                name, value = first.split("=", 1)
                                cookies[name] = value
                                cookies[name.lower()] = value
                        sessdata = cookies.get("SESSDATA") or cookies.get("sessdata") or ""
                        credential = {
                            "sessdata": sessdata,
                            "bili_jct": cookies.get("bili_jct") or "",
                            "buvid3": cookies.get("buvid3") or "",
                            "dedeuserid": cookies.get("DedeUserID") or cookies.get("dedeuserid") or "",
                        }
                        if not sessdata:
                            out = {
                                "status": "error",
                                "message": "B站确认成功，但响应没有 SESSDATA；请重新扫码",
                            }
                        else:
                            target = state / "bili_credential.json"
                            tmp = target.with_name(target.name + ".tmp")
                            tmp.write_text(json.dumps(credential, ensure_ascii=False), encoding="utf-8")
                            os.replace(tmp, target)
                            out = {
                                "status": "done",
                                "message": "登录成功，凭证已保存",
                                "credential_file": str(target),
                            }
                    elif code == 86101:
                        out = {"status": "waiting", "message": "等待扫码…"}
                    elif code == 86090:
                        out = {"status": "scanning", "message": "已扫码，请在手机上确认登录"}
                    elif code == 86038:
                        out = {"status": "timeout", "message": "二维码已过期，请重新生成"}
                    else:
                        out = {
                            "status": "unknown",
                            "message": f"B站返回状态 {code}: {data.get('message') or ''}",
                        }
            elif action == "credential":
                path = state / "bili_credential.json"
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    ok = bool(str(raw.get("sessdata") or "").strip())
                except Exception:
                    ok = False
                out = {"status": "done" if ok else "no_session"}
            else:
                out = {"status": "error", "message": f"unknown cmd {action}"}
        except Exception as exc:
            out = {"status": "error", "message": f"{type(exc).__name__}: {exc}"}
        print(json.dumps(out, ensure_ascii=False), flush=True)
        time.sleep(0.01)


if __name__ == "__main__":
    main()
