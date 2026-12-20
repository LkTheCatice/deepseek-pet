"""文件位置与资源定位。

数据默认放在 %APPDATA%\\DeepSeekPet。某些受限启动方式拿不到 APPDATA，
或者旧版本曾把数据写在 exe 旁边的 data/ 目录；这里会按顺序寻找可写位置，
并把旧目录里的 config/stats 迁移过来，避免每次启动都像新会话。
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

from . import APP_NAME


def app_dir() -> Path:
    """程序所在目录（源码目录或 exe 目录）。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def resource_path(relative: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", app_dir()))
    return base / relative


def _candidate_homes() -> list[Path]:
    override = os.environ.get("DEEPSEEK_PET_HOME")
    if override:
        return [Path(override).expanduser()]
    paths: list[Path] = []
    # 便携优先：exe 旁边已经有 data\ 就认它，适合「本机包 / 绿色版」；
    # 没有 data\ 才回落到 %APPDATA%，新用户不会莫名其妙写进安装目录。
    portable = app_dir() / "data"
    if portable.is_dir():
        paths.append(portable)
    appdata = os.environ.get("APPDATA")
    if appdata:
        paths.append(Path(appdata) / APP_NAME)
    localappdata = os.environ.get("LOCALAPPDATA")
    if localappdata:
        paths.append(Path(localappdata) / APP_NAME)
    try:
        paths.append(Path.home() / f".{APP_NAME.lower()}")
    except RuntimeError:
        pass
    paths.append(app_dir() / "data")
    # Keep order, remove duplicates.
    seen: set[str] = set()
    result: list[Path] = []
    for path in paths:
        key = str(path).lower()
        if key not in seen:
            seen.add(key)
            result.append(path)
    return result


def home_dir() -> Path:
    candidates = _candidate_homes()
    return candidates[0] if candidates else app_dir() / "data"


def _writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _stats_requests(path: Path) -> int:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        days = raw.get("days")
        if not isinstance(days, dict):
            return 0
        return sum(int((v or {}).get("requests", 0)) for v in days.values())
    except Exception:
        return 0


def _migrate_legacy(target: Path) -> None:
    """Copy config/stats from older locations when the new home is empty."""
    for source in _candidate_homes():
        if source == target:
            continue
        for name in ("config.json", "stats.json"):
            src = source / name
            dst = target / name
            if not src.is_file():
                continue
            if not dst.exists():
                try:
                    shutil.copy2(src, dst)
                except OSError:
                    pass
            elif name == "stats.json" and _stats_requests(src) > _stats_requests(dst):
                # Recover a richer history from an old portable data/ directory.
                try:
                    shutil.copy2(src, dst)
                except OSError:
                    pass


def ensure_home() -> Path:
    override = bool(os.environ.get("DEEPSEEK_PET_HOME"))
    for path in _candidate_homes():
        if _writable(path):
            if not override:
                _migrate_legacy(path)
            return path
    # Last resort: current directory.
    fallback = Path.cwd() / "data"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


def data_file(name: str) -> Path:
    return ensure_home() / name


def asset_path(*parts: str) -> Path:
    return resource_path("assets").joinpath(*parts)


def integrity_level() -> str:
    """当前进程的完整性级别（Low / Medium / High / System）。

    放在「低完整性」目录里的 exe 会被 Windows 以低完整性运行，届时写
    %USERPROFILE%、%TEMP% 这些中完整性位置会直接 EACCES —— 排查这类
    「写不进但目录明明可写」的问题时先看这个值。
    """
    if sys.platform != "win32":
        return "n/a"
    try:
        import ctypes
        from ctypes import wintypes

        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        advapi32.OpenProcessToken.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)
        ]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.GetTokenInformation.argtypes = [
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
            wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
        ]
        advapi32.GetTokenInformation.restype = wintypes.BOOL
        advapi32.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
        advapi32.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
        advapi32.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        advapi32.GetSidSubAuthority.restype = ctypes.POINTER(wintypes.DWORD)

        token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(
            kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)
        ):
            return "unknown"
        try:
            size = wintypes.DWORD(0)
            advapi32.GetTokenInformation(token, 25, None, 0, ctypes.byref(size))
            buf = ctypes.create_string_buffer(size.value)
            if not advapi32.GetTokenInformation(
                token, 25, buf, size, ctypes.byref(size)
            ):
                return "unknown"
            sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
            count = advapi32.GetSidSubAuthorityCount(sid).contents.value
            rid = advapi32.GetSidSubAuthority(sid, count - 1).contents.value
        finally:
            kernel32.CloseHandle(token)
        return {0x1000: "Low", 0x2000: "Medium", 0x3000: "High", 0x4000: "System"}.get(
            rid, hex(rid)
        )
    except Exception:
        return "unknown"
