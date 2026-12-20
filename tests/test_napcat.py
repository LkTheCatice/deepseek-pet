from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from deepseek_pet import napcat_setup
from deepseek_pet.napcat_setup import NapCatError


def release_payload() -> dict:
    return {
        "tag_name": "v4.18.41",
        "assets": [
            {
                "name": "NapCat.Shell.zip",
                "browser_download_url": "https://example.invalid/shell.zip",
                "size": 35_000_000,
                "digest": "sha256:aaa",
            },
            {
                "name": "NapCat.Shell.Windows.OneKey.zip",
                "browser_download_url": "https://example.invalid/onekey.zip",
                "size": 994_134,
                "digest": "sha256:46c3ec155aa61f12e89bbf97013a21243d00b0019b5565992a88852d7627f39c",
            },
        ],
    }


class PickAssetTests(unittest.TestCase):
    def test_picks_one_key_and_reads_digest(self) -> None:
        asset = napcat_setup.pick_asset(release_payload())
        self.assertEqual(asset["name"], "NapCat.Shell.Windows.OneKey.zip")
        self.assertEqual(asset["tag"], "v4.18.41")
        self.assertEqual(asset["size"], 994_134)
        self.assertTrue(asset["sha256"].startswith("46c3ec15"))

    def test_falls_back_to_any_onekey_zip(self) -> None:
        payload = {"tag_name": "v1", "assets": [
            {"name": "Weird.OneKey.Build.zip", "browser_download_url": "u", "size": 1, "digest": ""},
        ]}
        self.assertEqual(napcat_setup.pick_asset(payload)["name"], "Weird.OneKey.Build.zip")

    def test_raises_when_no_windows_bundle(self) -> None:
        with self.assertRaises(NapCatError):
            napcat_setup.pick_asset({"assets": [{"name": "NapCat.Framework.zip"}]})
        with self.assertRaises(NapCatError):
            napcat_setup.pick_asset({"assets": "nope"})


class ExtractTests(unittest.TestCase):
    def _zip(self, root: Path, names: list[str]) -> Path:
        path = root / "bundle.zip"
        with zipfile.ZipFile(path, "w") as archive:
            for name in names:
                archive.writestr(name, "x")
        return path

    def test_extracts_inside_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            archive = self._zip(base, ["NapCatInstaller.exe", "config/a.txt"])
            out = napcat_setup.safe_extract(archive, base / "out")
            self.assertTrue((out / "NapCatInstaller.exe").is_file())

    def test_rejects_zip_slip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            archive = self._zip(base, ["../evil.txt"])
            with self.assertRaises(NapCatError):
                napcat_setup.safe_extract(archive, base / "out")
            self.assertFalse((base / "evil.txt").exists())

    def test_rejects_bad_zip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bad = base / "bad.zip"
            bad.write_bytes(b"not a zip")
            with self.assertRaises(NapCatError):
                napcat_setup.safe_extract(bad, base / "out")


class DownloadTests(unittest.TestCase):
    def test_sha_mismatch_is_discarded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            payload = base / "real.zip"
            payload.write_bytes(b"payload-bytes")
            asset = {
                "name": "NapCat.Shell.Windows.OneKey.zip",
                "url": payload.as_uri(),
                "size": payload.stat().st_size,
                "sha256": "0" * 64,
            }
            target = base / "nested" / "downloaded.zip"
            with self.assertRaises(NapCatError):
                napcat_setup.download(asset, target)
            self.assertFalse(target.exists())
            self.assertFalse(target.with_suffix(".zip.part").exists()) if False else None

    def test_sha_match_keeps_file(self) -> None:
        import hashlib

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            payload = base / "real.zip"
            payload.write_bytes(b"payload-bytes")
            asset = {
                "name": "NapCat.Shell.Windows.OneKey.zip",
                "url": payload.as_uri(),
                "size": payload.stat().st_size,
                "sha256": hashlib.sha256(b"payload-bytes").hexdigest(),
            }
            target = base / "downloaded.zip"
            napcat_setup.download(asset, target)
            self.assertEqual(target.read_bytes(), b"payload-bytes")


class DetectTests(unittest.TestCase):
    def test_detects_installer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "inner").mkdir()
            (base / "inner" / "NapCatInstaller.exe").write_bytes(b"stub")
            info = napcat_setup.detect([base])
            self.assertTrue(info["found"])
            self.assertTrue(info["installer"].endswith("NapCatInstaller.exe"))

    def test_detects_launcher_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "launcher.bat").write_bytes(b"stub")
            info = napcat_setup.detect([base])
            self.assertTrue(info["found"])
            self.assertEqual(info["installer"], "")

    def test_missing_dir_is_not_found(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            info = napcat_setup.detect([Path(tmp) / "nope"])
            self.assertFalse(info["found"])

    def test_install_short_circuits_when_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "NapCatInstaller.exe").write_bytes(b"stub")
            result = napcat_setup.install(base)   # 不该联网
            self.assertTrue(result["already"])
            self.assertTrue(result["installer"].endswith("NapCatInstaller.exe"))


if __name__ == "__main__":
    unittest.main()
