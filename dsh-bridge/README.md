# DSH 小蓝鱼桥接

这是给 DeepSeek Harness 安装的本地桥接插件。它让桌面小蓝鱼：

- 直接使用 DSH 登录的 DeepSeek 账号额度和余额
- 读取 DSH 当前是否在工作
- 在 DSH 等待权限确认 / 方案讨论时通知桌宠
- 不需要另外填写 `sk-` API Key

桥接只监听 `127.0.0.1`，使用随机 token；账号 token 不会交给桌宠。

## 协议（v1.1 用量扩展）

`GET /state` 除原有 `status`、`pendingApproval`、`pendingPlan`、`account` 外，
新增 `usage`：

```json
{
  "usage": {
    "updatedAt": 1760000000000,
    "days": {
      "2026-10-26": {
        "prompt_tokens": 1200,
        "completion_tokens": 800,
        "total_tokens": 2000,
        "cache_hit_tokens": 400,
        "requests": 3
      }
    },
    "events": [
      {
        "id": "session-id:turn:step",
        "at": 1760000000000,
        "date": "2026-10-26",
        "model": "deepseek-flash",
        "prompt_tokens": 400,
        "completion_tokens": 120,
        "total_tokens": 520,
        "prompt_cache_hit_tokens": 100,
        "prompt_cache_miss_tokens": 300,
        "speed": 24.0,
        "duration": 5.0
      }
    ]
  }
}
```

桌宠按 `events[].id` 去重后写入本地 `stats.json`，因此：

- 主 DSH 会话的 provider-reported usage 会进入「今日消耗 / 近 7 天 / 最近会话」；
- 桌宠关闭期间桥接仍会把最近 14 天、最多 1000 条 turn 用量存到
  `%USERPROFILE%\.dsh\pet-bridge\usage.json`；
- 重启桌宠不会丢失，也不会重复计数；
- 不虚报：没有 provider usage 的 turn 不会生成数字。

## 安装

1. **完全退出 DeepSeek Harness**（托盘/后台进程也要退出）。
2. 双击 `install-dsh-bridge.bat`。
3. 重新打开 DeepSeek Harness。
4. 几秒后桌宠会自动发现桥接；面板右上角变为「DSH 已连接」。

安装器会：

- 把 `dsh-pet-bridge` 复制到 DSH profile 的 `node_modules`
- 备份 `cordis.patch.yml`
- 追加一条 `pet-bridge` 配置

默认安装到：

```
%USERPROFILE%\.dsh\profiles\desktop
```

如果 DSH profile 不在默认位置，可以在 PowerShell 中运行：

```powershell
.\install-dsh-bridge.ps1 -Profile "你的profile名" -DshHome "D:\path\to\.dsh"
```

## 卸载

先退出 DSH，然后双击 `uninstall-dsh-bridge.bat`。

卸载会移除配置条目、桥接包和 `%USERPROFILE%\.dsh\pet-bridge` 运行时文件，并保留配置备份。

## 故障排查

重启 DSH 后检查：

1. `%USERPROFILE%\.dsh\pet-bridge\runtime.json` 是否存在。
2. DSH 控制台里是否有 `[pet-bridge] listening on 127.0.0.1:...`。
3. 如果 DSH 报插件无法加载，确认 `node_modules\dsh-pet-bridge\index.js` 存在，并检查 DSH 的 profile patch 是否有重复的 `pet-bridge`。

桥接安装本质上是在 DSH 中运行本地 Host 插件。只从可信位置安装；DSH 或插件配置变化后可能需要重新安装。
