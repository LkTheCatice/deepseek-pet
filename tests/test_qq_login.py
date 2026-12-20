from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from deepseek_pet import qq_login


class HashTests(unittest.TestCase):
    def test_token_hash_is_sha256_with_suffix(self) -> None:
        token = "c9380925ef63"
        expected = hashlib.sha256((token + ".napcat").encode()).hexdigest()
        self.assertEqual(qq_login.hash_token(token), expected)
        self.assertEqual(len(qq_login.hash_token(token)), 64)


class ConfigDiscoveryTests(unittest.TestCase):
    def _make(self, root: Path, port: int, token: str) -> Path:
        config = root / "NapCat.52230.Shell" / "versions" / "9.9.33-52230" / "resources" / "app" / "napcat" / "config"
        config.mkdir(parents=True)
        path = config / "webui.json"
        path.write_text(json.dumps({"host": "::", "port": port, "token": token}), encoding="utf-8")
        return path

    def test_finds_installed_webui(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self._make(Path(tmp), 6099, "abc")
            info = qq_login.find_webui_config(Path(tmp))
            self.assertIsNotNone(info)
            assert info is not None
            self.assertEqual(info["port"], 6099)
            self.assertEqual(info["token"], "abc")
            self.assertTrue(info["path"].endswith("webui.json"))

    def test_missing_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(qq_login.find_webui_config(Path(tmp)))

    def test_bad_json_is_skipped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "napcat" / "config"
            config.mkdir(parents=True)
            (config / "webui.json").write_text("{broken", encoding="utf-8")
            self.assertIsNone(qq_login.find_webui_config(Path(tmp)))


class PhaseTests(unittest.TestCase):
    def test_phase_text_known_and_passthrough(self) -> None:
        self.assertEqual(qq_login._phase_text("qrcode_scanned"), "已扫码，请在手机上确认")
        self.assertEqual(qq_login._phase_text("weird_phase"), "weird_phase")
        self.assertEqual(qq_login._phase_text(""), "等待中")


class ClientTests(unittest.TestCase):
    def test_wildcard_host_is_mapped_to_loopback(self) -> None:
        client = qq_login.NapCatClient(6099, "t", "::")
        self.assertEqual(client.host, "127.0.0.1")
        client = qq_login.NapCatClient(6099, "t", "0.0.0.0")
        self.assertEqual(client.host, "127.0.0.1")
        client = qq_login.NapCatClient(6099, "t", "192.168.1.5")
        self.assertEqual(client.host, "192.168.1.5")

    def test_login_without_token_raises(self) -> None:
        client = qq_login.NapCatClient(6099, "")
        with self.assertRaises(qq_login.NapCatError):
            client.login()


if __name__ == "__main__":
    unittest.main()
