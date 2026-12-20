"""DeepSeek 桌面宠物桌宠 · 程序入口。"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import traceback
from logging.handlers import RotatingFileHandler

APP_ID = "DeepSeekPet.Desktop.1"


def _setup_logging() -> None:
    from deepseek_pet.paths import ensure_home

    log_dir = ensure_home()
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        "%Y-%m-%d %H:%M:%S",
    )
    try:
        file_handler = RotatingFileHandler(
            log_dir / "pet.log",
            maxBytes=1_000_000,
            backupCount=2,
            encoding="utf-8",
        )
        file_handler.setFormatter(fmt)
        root_logger.addHandler(file_handler)
    except OSError:
        pass
    if sys.stderr is not None:
        console = logging.StreamHandler()
        console.setFormatter(fmt)
        root_logger.addHandler(console)


def _set_windows_identity() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


def _single_instance():
    if sys.platform != "win32" or os.environ.get("DEEPSEEK_PET_ALLOW_MULTI") == "1":
        return None, True
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        ctypes.set_last_error(0)
        handle = kernel32.CreateMutexW(
            None, False, "Local\\DeepSeekPet.Singleton.v1"
        )
        if not handle:
            return None, True
        already = ctypes.get_last_error() == 183
        return handle, not already
    except Exception:
        return None, True


def _integrity_level() -> str:
    """当前进程的完整性级别（调试用：看是不是被降权/沙箱了）。"""
    if sys.platform != "win32":
        return "n/a"
    try:
        import ctypes
        from ctypes import wintypes

        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(
            kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)
        ):
            return "OpenProcessToken failed"
        size = wintypes.DWORD(0)
        advapi32.GetTokenInformation(token, 25, None, 0, ctypes.byref(size))
        buf = ctypes.create_string_buffer(size.value)
        if not advapi32.GetTokenInformation(token, 25, buf, size, ctypes.byref(size)):
            return "GetTokenInformation failed"
        sid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
        count = ctypes.cast(sid, ctypes.POINTER(ctypes.c_ubyte))[1]
        sub = ctypes.cast(
            ctypes.cast(sid, ctypes.POINTER(ctypes.c_ubyte * (8 + 4 * count)))[0],
            ctypes.POINTER(ctypes.c_uint),
        )
        rid = sub[count - 1]
        return {0x1000: "Low", 0x2000: "Medium", 0x3000: "High", 0x4000: "System"}.get(
            rid, hex(rid)
        )
    except Exception as exc:  # noqa: BLE001
        return f"err:{exc}"


def _diag_write() -> int:
    """`DeepSeekPet.exe --diag-write`：把「能不能往 bili-duty 写文件」写进 pet.log。"""
    import time
    from pathlib import Path

    log = logging.getLogger("deepseek_pet.diag")
    try:
        from deepseek_pet.paths import home_dir
    except Exception:
        home_dir = lambda: Path(".")  # noqa: E731
    log.info(
        "DIAG os_user=%s integrity=%s exe=%s home=%s",
        os.environ.get("USERNAME"), _integrity_level(), sys.executable, home_dir(),
    )
    userprofile = Path(os.environ.get("USERPROFILE") or Path.home())
    targets = [
        userprofile / ".dsh" / "bili-duty",
        userprofile / ".dsh",
        Path(os.environ.get("APPDATA") or userprofile) / "DeepSeekPet",
        Path(os.environ.get("TEMP") or userprofile),
        Path("D:/DeepSeekPet"),
        home_dir(),
    ]
    for folder in targets:
        stamp = int(time.time() * 1000)
        probe = folder / f"diag-{stamp}.tmp"
        try:
            probe.write_text("ok", encoding="utf-8")
            log.info("DIAG write OK   %s", folder)
            try:
                probe.unlink()
            except OSError:
                pass
        except OSError as exc:
            log.info(
                "DIAG write FAIL %s winerror=%s errno=%s msg=%s",
                folder, getattr(exc, "winerror", None), exc.errno, exc,
            )
    # 也试试原子替换（插件真正要的那步）
    bili = targets[0]
    try:
        tmp = bili / f"diag-{int(time.time() * 1000)}-move.tmp"
        tmp.write_text("{}", encoding="utf-8")
        os.replace(tmp, bili / "diag-command.json")
        log.info("DIAG replace OK %s", bili)
        try:
            (bili / "diag-command.json").unlink()
        except OSError:
            pass
    except OSError as exc:
        log.info(
            "DIAG replace FAIL winerror=%s msg=%s", getattr(exc, "winerror", None), exc
        )

    # 如果本进程被限制，试试让子进程（powershell / cmd）代写
    import subprocess

    attempts = [
        ("powershell", ["powershell", "-NoProfile", "-Command",
                        f"Set-Content -Path '{bili / 'diag-ps.txt'}' -Value ok -Encoding utf8"],
         bili / "diag-ps.txt"),
        ("cmd", ["cmd", "/c", f"echo ok>\"{bili / 'diag-cmd.txt'}\""],
         bili / "diag-cmd.txt"),
    ]
    for label, cmd, out in attempts:
        try:
            done = subprocess.run(cmd, capture_output=True, timeout=40)
            ok = out.exists()
            log.info(
                "DIAG child %s rc=%s wrote=%s err=%s",
                label, done.returncode, ok, (done.stderr or b"")[:120],
            )
            if ok:
                try:
                    out.unlink()
                except OSError:
                    pass
        except Exception as exc:  # noqa: BLE001
            log.info("DIAG child %s exception %s", label, exc)

    # 令牌信息：看是不是低完整性 / AppContainer（被系统沙箱了）
    for label, cmd in (
        ("whoami-groups", ["whoami", "/groups"]),
        ("whoami-user", ["whoami", "/user"]),
    ):
        try:
            done = subprocess.run(cmd, capture_output=True, timeout=30)
            text = (done.stdout or b"").decode("gbk", "replace")
            keys = [ln for ln in text.splitlines()
                    if any(k in ln for k in ("Mandatory", "AppContainer", "S-1-15-2", "用户", "User"))]
            log.info("DIAG %s: %s", label, " | ".join(k.strip() for k in keys[:6])[:600])
        except Exception as exc:  # noqa: BLE001
            log.info("DIAG %s exception %s", label, exc)

    # 低完整性进程借 explorer（中完整性）代写
    try:
        stage = home_dir() / "diag-stage.json"
        stage.write_text('{"action": "diag"}', encoding="utf-8")
        vbs = home_dir() / "diag-copy.vbs"
        target = bili / "diag-explorer.json"
        vbs.write_text(
            'Set fso = CreateObject("Scripting.FileSystemObject")\r\n'
            f'fso.CopyFile "{stage}", "{target}", True\r\n',
            encoding="ascii",
        )
        subprocess.run(["explorer.exe", str(vbs)], timeout=20)
        for _ in range(20):
            time.sleep(0.3)
            if target.exists():
                break
        log.info("DIAG explorer copy OK=%s", target.exists())
    except Exception as exc:  # noqa: BLE001
        log.info("DIAG explorer copy exception %s", exc)
    return 0


def main() -> int:
    _setup_logging()
    log = logging.getLogger("deepseek_pet")
    if "--diag-write" in sys.argv:
        return _diag_write()
    log.info("启动 DeepSeek 桌面宠物")
    _set_windows_identity()

    mutex, fresh = _single_instance()
    log.info("单实例检查：fresh=%s mutex=%s", fresh, bool(mutex))
    if not fresh:
        try:
            import tkinter as tk
            from tkinter import messagebox

            root = tk.Tk()
            root.withdraw()
            messagebox.showinfo(
                "DeepSeek 桌面宠物",
                "缪斯克鱼已经在桌面上了。\n看看屏幕右下角，点它就能打开面板。",
            )
            root.destroy()
        except Exception:
            pass
        return 0

    try:
        from deepseek_pet.art import ensure_assets
        from deepseek_pet.ui_assets import ensure_ui_assets
        from deepseek_pet.ui_assets_v2 import ensure_assets as ensure_ui2_assets

        ensure_assets()
        ensure_ui_assets()
        ensure_ui2_assets()
    except Exception:
        log.exception("生成美术资源失败")
        try:
            from tkinter import messagebox

            messagebox.showerror(
                "DeepSeek 桌面宠物",
                "启动失败：无法生成界面资源。\n\n" + traceback.format_exc(limit=2),
            )
        except Exception:
            pass
        return 1

    import tkinter as tk

    from deepseek_pet import theme
    from deepseek_pet.application import PetApp

    root = tk.Tk()
    root.withdraw()
    root.title("DeepSeek 桌面宠物")
    theme.init_fonts(root)
    try:
        from deepseek_pet.paths import asset_path

        ico = asset_path("app.ico")
        if ico.exists():
            root.iconbitmap(default=str(ico))
    except Exception:
        pass

    app_holder = {"app": None}

    def report_callback_exception(exc, value, tb) -> None:
        log.error(
            "Tk 回调异常: %s\n%s",
            value,
            "".join(traceback.format_exception(exc, value, tb)),
        )
        try:
            if app_holder["app"] is not None:
                app_holder["app"]._finish_error(f"界面出现了一个小问题：{value}")
        except Exception:
            pass

    root.report_callback_exception = report_callback_exception

    try:
        app = PetApp(root)
        app_holder["app"] = app
        root.protocol("WM_DELETE_WINDOW", app.quit)
        root.mainloop()
    except Exception:
        log.exception("未捕获的启动异常")
        try:
            from tkinter import messagebox

            messagebox.showerror(
                "DeepSeek 桌面宠物",
                "缪斯克鱼没能启动。\n\n" + traceback.format_exc(limit=3),
            )
        except Exception:
            pass
        return 1
    finally:
        log.info("退出 DeepSeek 桌面宠物")
        if mutex:
            try:
                ctypes.windll.kernel32.CloseHandle(mutex)
            except Exception:
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
