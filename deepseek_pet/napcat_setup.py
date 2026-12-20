"""One-click NapCat setup for the QQ link.

Only official artefacts are touched: the GitHub API of NapNeko/NapCatQQ gives us
the release asset **and its sha256 digest**, so a download can be verified before
anything is extracted.  We never run the installer silently — the user clicks it.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any, Callable
from urllib.request import Request, urlopen

log = logging.getLogger(__name__)

API_LATEST = "https://api.github.com/repos/NapNeko/NapCatQQ/releases/latest"
PAGE = "https://github.com/NapNeko/NapCatQQ/releases"
ASSET_HINT = "NapCat.Shell.Windows.OneKey"
DEFAULT_DIR = Path("D:/DeepSeekPet/napcat")
CHUNK = 256 * 1024

Progress = Callable[[int, int, str], None]


class NapCatError(RuntimeError):
    pass


def _noop(done: int, total: int, note: str) -> None:
    pass


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def pick_asset(release: dict[str, Any]) -> dict[str, Any]:
    """Choose the Windows one-key bundle out of a GitHub release payload."""
    assets = release.get("assets") or []
    if not isinstance(assets, list):
        raise NapCatError("发布信息里没有 assets")
    candidate = None
    for asset in assets:
        name = str(asset.get("name") or "")
        if name.startswith(ASSET_HINT) and name.endswith(".zip"):
            candidate = asset
            break
    if candidate is None:
        for asset in assets:
            name = str(asset.get("name") or "")
            if "OneKey" in name and name.endswith(".zip"):
                candidate = asset
                break
    if candidate is None:
        raise NapCatError("这个版本没有 Windows 一键包，去发布页手动下")
    digest = str(candidate.get("digest") or "")
    sha = digest.split(":", 1)[1] if digest.startswith("sha256:") else ""
    return {
        "tag": str(release.get("tag_name") or ""),
        "name": str(candidate.get("name") or ""),
        "url": str(candidate.get("browser_download_url") or ""),
        "size": int(candidate.get("size") or 0),
        "sha256": sha,
    }


def fetch_latest(timeout: float = 20.0) -> dict[str, Any]:
    request = Request(
        API_LATEST,
        headers={
            "User-Agent": "DeepSeekPet/2.0",
            "Accept": "application/vnd.github+json",
        },
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except Exception as exc:   # noqa: BLE001 - 网络问题要原样告诉用户
        raise NapCatError(f"查不到最新版本：{exc}") from exc
    if not isinstance(payload, dict):
        raise NapCatError("发布信息格式不对")
    return pick_asset(payload)


def download(asset: dict[str, Any], dest: Path, progress: Progress | None = None) -> Path:
    progress = progress or _noop
    dest.parent.mkdir(parents=True, exist_ok=True)
    total = int(asset.get("size") or 0)
    request = Request(str(asset["url"]), headers={"User-Agent": "DeepSeekPet/2.0"})
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        with urlopen(request, timeout=60) as response, tmp.open("wb") as handle:
            done = 0
            while True:
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                handle.write(chunk)
                done += len(chunk)
                progress(done, total, "下载中")
        expected = str(asset.get("sha256") or "")
        if expected:
            actual = _sha256_file(tmp)
            if actual != expected:
                tmp.unlink(missing_ok=True)
                raise NapCatError("下载文件的 sha256 和官方发布信息对不上，已丢弃")
        tmp.replace(dest)
        progress(dest.stat().st_size, total, "下载完成")
        return dest
    except NapCatError:
        raise
    except Exception as exc:   # noqa: BLE001
        tmp.unlink(missing_ok=True)
        raise NapCatError(f"下载失败：{exc}") from exc


def safe_extract(zip_path: Path, target: Path) -> Path:
    """Extract a zip, refusing entries that would escape the target folder."""
    target.mkdir(parents=True, exist_ok=True)
    base = target.resolve()
    try:
        with zipfile.ZipFile(zip_path) as archive:
            for member in archive.infolist():
                name = member.filename.replace("\\", "/")
                if name.startswith("/") or ".." in Path(name).parts:
                    raise NapCatError(f"压缩包里有可疑路径：{member.filename}")
                destination = (base / name).resolve()
                if not str(destination).startswith(str(base)):
                    raise NapCatError(f"压缩包里有可疑路径：{member.filename}")
            archive.extractall(base)
    except zipfile.BadZipFile as exc:
        raise NapCatError(f"压缩包坏了：{exc}") from exc
    return base


def find_installer(root: Path) -> Path | None:
    """Locate the one-click installer (or the shell launcher) under ``root``."""
    if not root.exists():
        return None
    for pattern in ("NapCatInstaller.exe", "NapCatInstaller*.exe"):
        for hit in sorted(root.rglob(pattern)):
            return hit
    return None


def detect(candidates: list[Path] | None = None) -> dict[str, Any]:
    """Best-effort detection of an existing NapCat install."""
    roots = candidates or [DEFAULT_DIR]
    for root in roots:
        try:
            if not root or not Path(root).exists():
                continue
        except OSError:
            continue
        root = Path(root)
        installer = find_installer(root)
        launchers = [
            p for p in root.rglob("*")
            if p.is_file() and p.name.lower() in {"napcat.mjs", "launcher.bat", "launcher-win.bat", "napcat.bat"}
        ]
        # 一键包装完的结构：<root>\NapCat.<build>.Shell\napcat.bat（用它启动小号 QQ）
        shell = None
        for hit in sorted(root.glob("NapCat.*.Shell/napcat.bat")):
            shell = hit
            break
        if installer or launchers or shell:
            return {
                "found": True,
                "dir": str(root),
                "installer": str(installer) if installer else "",
                "launcher": str(launchers[0]) if launchers else "",
                "shell": str(shell) if shell else "",
                "installed": bool(shell),
            }
    return {"found": False, "dir": "", "installer": "", "launcher": "", "shell": "", "installed": False}


def launch_shell(bat: Path) -> None:
    """Start the bundled NapCat shell (it boots QQ and prints the QR code)."""
    bat = Path(bat)
    if not bat.is_file():
        raise NapCatError("没找到 napcat.bat")
    subprocess.Popen(
        ["cmd.exe", "/c", "call", str(bat)],
        cwd=str(bat.parent),
        creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010) if sys.platform == "win32" else 0,
    )



def open_path(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(str(path))   # noqa: S606 - 用户主动点按钮
    else:
        subprocess.Popen(["xdg-open", str(path)])


def launch_installer(exe: Path) -> None:
    """Start the one-click installer with its own folder as the CWD.

    ⚠️ 2026-10-29 实测：`os.startfile` 不设工作目录，安装器会用相对路径写
    `QQ.exe`；从桌宠里点按钮时 CWD 不是 NapCat 目录 ⇒ 报「无法打开文件进行写入」。
    所以这里显式给 cwd，并新开一个控制台窗口（它是个 console 程序，要让人看见进度）。
    """
    exe = Path(exe)
    if not exe.is_file():
        raise NapCatError("没找到安装器")
    flags = 0
    if sys.platform == "win32":
        flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010)
    subprocess.Popen([str(exe)], cwd=str(exe.parent), creationflags=flags)



def install(root: Path, progress: Progress | None = None) -> dict[str, Any]:
    """Download + verify + extract the one-key bundle into ``root``."""
    progress = progress or _noop
    root = Path(root)
    existing = find_installer(root)
    if existing is not None:
        return {"ok": True, "already": True, "dir": str(root),
                "installer": str(existing), "tag": ""}
    asset = fetch_latest()
    archive = root / asset["name"]
    progress(0, asset.get("size") or 0, f"下载 {asset['tag']} {asset['name']}")
    download(asset, archive, progress)
    progress(1, 1, "解压中")
    target = safe_extract(archive, root)
    installer = find_installer(target)
    return {
        "ok": True,
        "already": False,
        "dir": str(target),
        "installer": str(installer) if installer else "",
        "tag": asset.get("tag", ""),
    }


def clear_download(root: Path) -> None:
    """Remove leftover .zip/.part files after a successful extract."""
    root = Path(root)
    if not root.exists():
        return
    for pattern in ("NapCat.Shell.Windows.OneKey*.zip", "*.part"):
        for path in root.glob(pattern):
            try:
                path.unlink()
            except OSError:
                pass


def disk_hint() -> str:
    try:
        usage = shutil.disk_usage(DEFAULT_DIR.anchor or "D:/")
        free = usage.free / (1024 ** 3)
        return f"{DEFAULT_DIR.anchor or 'D:/'} 剩余 {free:.0f} GB"
    except OSError:
        return ""
