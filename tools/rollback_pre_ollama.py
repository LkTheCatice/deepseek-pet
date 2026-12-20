"""一键回退到「接入 Ollama 之前」的配置（取最近一份 pre-ollama-* 快照）。"""

from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

ROOT = Path(r"D:\AstrBot")
BACKUPS = Path(__file__).resolve().parent.parent / "backups"
candidates = sorted(BACKUPS.glob("pre-ollama-*"))
if not candidates:
    raise SystemExit("没有找到 pre-ollama 快照")
src = candidates[-1]
stamp = datetime.now().strftime("%Y%m%d-%H%M%S")

# 先把当前配置另存一份，防手滑
safety = BACKUPS / f"before-rollback-{stamp}"
safety.mkdir(parents=True, exist_ok=True)
shutil.copy2(ROOT / "data" / "cmd_config.json", safety / "cmd_config.json")
shutil.copy2(ROOT / "data" / "config" / "astrbot_plugin_private_companion_config.json",
             safety / "astrbot_plugin_private_companion_config.json")

shutil.copy2(src / "cmd_config.json", ROOT / "data" / "cmd_config.json")
shutil.copy2(src / "astrbot_plugin_private_companion_config.json",
             ROOT / "data" / "config" / "astrbot_plugin_private_companion_config.json")

personas = json.loads((src / "personas.json").read_text(encoding="utf-8"))
con = sqlite3.connect(ROOT / "data" / "data_v4.db")
with con:
    for persona_id, prompt in personas.items():
        con.execute("update personas set system_prompt=?, updated_at=? where persona_id=?",
                    (prompt, datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"), persona_id))
con.commit()
con.close()

print("已回退到:", src.name)
print("回退前的配置另存到:", safety.name)
print("现在请重启 AstrBot。")
