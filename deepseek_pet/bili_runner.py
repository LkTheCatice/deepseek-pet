"""Token-authenticated file queue for a read-only Bilibili round.

The DSH Bilibili plugin consumes ``pet-command.json`` only when its own
``pet-token`` matches.  The queue can run a manual round, but has no comment,
DM, or danmaku command.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class BiliRunner:
    def __init__(self) -> None:
        self.home = Path(os.environ.get("USERPROFILE") or Path.home()) / ".dsh" / "bili-duty"
        self.token_path = self.home / "pet-token"
        self.command_path = self.home / "pet-command.json"
        self.result_path = self.home / "pet-result.json"

    def ensure_token(self) -> str:
        self.home.mkdir(parents=True, exist_ok=True)
        try:
            token = self.token_path.read_text(encoding="utf-8").strip()
        except OSError:
            token = ""
        if len(token) < 24:
            token = secrets.token_hex(24)
            self.token_path.write_text(token + "\n", encoding="utf-8")
        return token

    def request_run(self, config: dict[str, Any] | None = None) -> dict[str, Any]:
        token = self.ensure_token()
        payload = {"action": "run", "token": token, "at": time.time()}
        if config:
            payload["config"] = config
        data = json.dumps(payload)
        last: OSError | None = None
        # Windows 下插件/杀软可能正开着 pet-command.json：写入或 os.replace 会拿到
        # EACCES / EPERM。多试几次，并换用「独立临时文件名 + 直接覆写 + 删了重写」三条路。
        for attempt, delay in enumerate((0.0, 0.5, 1.0, 1.5, 2.0, 2.0, 3.0, 3.0)):
            if delay:
                time.sleep(delay)
            try:
                tmp = self.home / f"pet-command.{os.getpid()}.{attempt}.tmp"
                try:
                    tmp.write_text(data, encoding="utf-8")
                    os.replace(tmp, self.command_path)
                    return {"ok": True, "at": payload["at"], "attempt": attempt + 1}
                finally:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
            except OSError as exc:
                last = exc
            try:
                self.command_path.write_text(data, encoding="utf-8")
                return {"ok": True, "at": payload["at"], "direct": True, "attempt": attempt + 1}
            except OSError as exc:
                last = exc
            # 最后一条路：删掉目标再写（有些占用只是「没有共享删除」）
            try:
                self.command_path.unlink(missing_ok=True)
                self.command_path.write_text(data, encoding="utf-8")
                return {"ok": True, "at": payload["at"], "recreated": True, "attempt": attempt + 1}
            except OSError as exc:
                last = exc
        code = getattr(last, "winerror", None) or (last.errno if last else "?")
        # 带上足够的信息，下次出问题时一眼能看出是权限、占用还是目录不可写。
        details = []
        try:
            details.append(f"user={os.environ.get('USERNAME')}")
        except Exception:
            pass
        try:
            details.append(f"dir_writable={os.access(self.home, os.W_OK)}")
            details.append(f"exists={self.command_path.exists()}")
            details.append(f"dir={self.home}")
        except Exception:
            pass
        from .paths import integrity_level

        level = integrity_level()
        details.append(f"integrity={level}")
        if level == "Low":
            hint = (
                "原因：桌宠正以「低完整性」运行（Windows 对放在带低完整性标签的目录里的程序就是这么做的），"
                "这种进程写不进用户目录。把程序文件夹挪到普通目录（例如 D:\\Pet）再启动即可。"
            )
        else:
            hint = (
                "B站插件或杀软可能正占着这个文件：过几秒再点一次「刷一轮」，"
                "还不行就重启 DSH 或把 .dsh\\bili-duty 加进杀软排除。"
            )
        raise OSError(
            f"写不进 {self.command_path}（WinError {code}；{'，'.join(details)}）。{hint}"
        ) from last

    def result(self) -> dict[str, Any] | None:
        try:
            raw = json.loads(self.result_path.read_text(encoding="utf-8-sig"))
        except Exception:
            return None
        return raw if isinstance(raw, dict) else None

    def clear_result(self) -> None:
        try:
            self.result_path.unlink(missing_ok=True)
        except OSError:
            pass

    def report_path(self) -> Path:
        return self.home / "out" / f"{time.strftime('%Y-%m-%d')}.md"

    def running(self) -> dict[str, Any] | None:
        """插件正在跑一轮时会不断刷新 run-lock.json；90 秒没动就算这一轮结束了。"""
        path = self.home / "run-lock.json"
        try:
            stat = path.stat()
        except OSError:
            return None
        age = time.time() - stat.st_mtime
        if age > 90:
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig") or "{}")
        except Exception:
            raw = {}
        if not isinstance(raw, dict):
            raw = {}
        return {"pid": raw.get("pid"), "age": age, "why": raw.get("why") or ""}

    def read_report(self) -> str:
        try:
            return self.report_path().read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def report_mtime(self) -> float:
        """今日报告的修改时间（0 = 还没有报告）。用它判断"报告有没有变过"。"""
        try:
            return self.report_path().stat().st_mtime
        except OSError:
            return 0.0

    def finished_at(self) -> float | None:
        """duty.log 里最后一条「刷B站结束」的 epoch 时间。

        插件跑完会把 run-lock.json 留在原地（不删），所以不能只看锁；
        duty.log 的结束行才是权威信号。日志时间是 UTC（...Z）。
        """
        path = self.home / "duty.log"
        try:
            with path.open("rb") as handle:
                handle.seek(0, os.SEEK_END)
                size = handle.tell()
                handle.seek(max(0, size - 200_000))
                tail = handle.read().decode("utf-8", "replace")
        except OSError:
            return None
        last: float | None = None
        for line in tail.splitlines():
            if "刷B站结束" not in line:
                continue
            stamp = line.split()[0]
            try:
                parsed = datetime.strptime(stamp[:19], "%Y-%m-%dT%H:%M:%S")
            except ValueError:
                continue
            last = parsed.replace(tzinfo=timezone.utc).timestamp()
        return last

    def report_bvs(self) -> list[str]:
        """Return unique BV ids from the cumulative daily report."""
        result: list[str] = []
        for line in self.read_report().splitlines():
            if not line.startswith("### BV"):
                continue
            bv = line[4:].strip().split()[0]
            if bv and bv not in result:
                result.append(bv)
        return result


def count_picked(report: str) -> int:
    """The plugin writes one '### BV号' heading per accepted video."""
    return sum(
        1
        for line in report.splitlines()
        if line.startswith("### BV") and len(line.strip()) > 6
    )
