from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path


class BiliLogoutTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)
        self._old = os.environ.get("DSH_HOME")
        os.environ["DSH_HOME"] = str(self.home)

    def tearDown(self) -> None:
        if self._old is None:
            os.environ.pop("DSH_HOME", None)
        else:
            os.environ["DSH_HOME"] = self._old
        self._tmp.cleanup()

    def _write(self, payload: dict, *, bom: bool = False) -> Path:
        path = self.home / "bili-duty" / "bili_credential.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(payload, ensure_ascii=False)
        path.write_text(data, encoding="utf-8-sig" if bom else "utf-8")
        return path

    def test_logout_backs_up_and_clears(self) -> None:
        from deepseek_pet import bili_login

        path = self._write({"sessdata": "abc", "bili_jct": "x", "uid": 123})
        ok, message = bili_login.logout()
        self.assertTrue(ok, message)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {})
        backups = list(path.parent.glob("bili_credential.json.bak-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(json.loads(backups[0].read_text(encoding="utf-8"))["sessdata"], "abc")

    def test_logout_handles_bom_file(self) -> None:
        from deepseek_pet import bili_login

        path = self._write({"SESSDATA": "abc"}, bom=True)
        ok, message = bili_login.logout()
        self.assertTrue(ok, message)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {})
        backups = list(path.parent.glob("bili_credential.json.bak-*"))
        self.assertIn("SESSDATA", backups[0].read_text(encoding="utf-8"))

    def test_logout_without_login_is_friendly(self) -> None:
        from deepseek_pet import bili_login

        ok, message = bili_login.logout()
        self.assertTrue(ok)
        self.assertIn("本来就没有登录", message)


if __name__ == "__main__":
    unittest.main()
