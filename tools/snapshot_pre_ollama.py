"""保存"使用 Ollama 之前"的配置快照，并提供一键回退脚本。

快照内容（都是当时的值，不是现在）：
  cmd_config.json            → 默认模型回空（自动选第一个），datetime 提示恢复开启，
                               移除 ollama 相关的 provider / provider_source
  plugin config              → 模型回 dsh-shim-chat，fallback 清空
  personas                   → 当前人格（回退时保留，不算模型配置）
  companion 配置值           → 当前角色档案

回退：python tools/rollback_pre_ollama.py
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

ROOT = Path(r"D:\AstrBot")
OUT = Path(__file__).resolve().parent.parent / "backups" / f"pre-ollama-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
OUT.mkdir(parents=True, exist_ok=True)

# ---- 1. cmd_config：构造"没有 Ollama 时"的样子 ----
cfg = json.loads((ROOT / "data" / "cmd_config.json").read_text(encoding="utf-8-sig"))
snapshot = json.loads(json.dumps(cfg))

providers = [item for item in snapshot.get("provider", [])
             if "ollama" not in str(item.get("provider_source_id", ""))
             and item.get("id") not in ("hermes3-local", "dolphin3-local", "qwen-ablit-local", "qwen35-local")]
snapshot["provider"] = providers
sources = [item for item in snapshot.get("provider_sources", [])
           if not str(item.get("id", "")).startswith("ollama")]
snapshot["provider_sources"] = sources
snapshot.setdefault("agent_runner", {}).setdefault("config", {}).setdefault("model", {})["provider_id"] = ""
snapshot.setdefault("provider_settings", {})["datetime_system_prompt"] = True

(OUT / "cmd_config.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8-sig")

# ---- 2. 插件配置 ----
plugin_cfg_path = ROOT / "data" / "config" / "astrbot_plugin_private_companion_config.json"
plugin = json.loads(plugin_cfg_path.read_text(encoding="utf-8-sig"))
plugin_backup = json.loads(json.dumps(plugin))
plugin_backup.setdefault("model", {})
plugin_backup["model"]["provider_id"] = "dsh-shim-chat"
plugin_backup["model"]["fallback_provider_id"] = ""
(OUT / "astrbot_plugin_private_companion_config.json").write_text(
    json.dumps(plugin_backup, ensure_ascii=False, indent=2), encoding="utf-8")

# ---- 3. 人格 ----
con = sqlite3.connect(ROOT / "data" / "data_v4.db")
personas = {pid: prompt for pid, prompt in con.execute("select persona_id, system_prompt from personas")}
con.close()
(OUT / "personas.json").write_text(json.dumps(personas, ensure_ascii=False, indent=1), encoding="utf-8")

# ---- 4. 说明 ----
readme = OUT / "README.txt"
readme.write_text(
    "这是「接入 Ollama 之前」的 AstrBot 配置快照。\n\n"
    "回退方法（在同一台机器、AstrBot 目录不变的前提下）：\n"
    "  1. 先关掉 AstrBot；\n"
    "  2. 运行：python tools/rollback_pre_ollama.py\n"
    "  3. 再启动 AstrBot。\n\n"
    "回退后：默认模型为空（自动选第一个云端 provider），插件用 dsh-shim-chat，\n"
    "datetime 提示恢复开启，Ollama 相关 provider 会被移除（模型文件仍在本地，不删）。\n",
    encoding="utf-8")

print("快照已保存到:", OUT)
print("  cmd_config.json / 插件配置 / personas.json / README.txt")
