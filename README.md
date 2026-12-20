# DeepSeek 桌面宠物 · 桌面宠物

一只住在 Windows 桌面上的 DeepSeek 桌面宠物「缪斯克鱼」。她可以读取 **DSH 里登录的 DeepSeek 账号**，把余额、tokens、速度、工作状态、权限请求和方案讨论提醒放在一个小面板里；也可以继续用 API Key 直连。

> 非官方同人桌宠，与 DeepSeek 官方无关。角色立绘由用户提供，以三视图为服装与配色设定参考，桌宠使用 Q 版原图进行透明化处理。

## Windows 下载拦截

从网络下载的 zip 会被写入“来自 Internet”标记，解压后的 exe 随后会触发附件管理器 / SmartScreen。**解压前**先解锁 zip：

```powershell
Unblock-File -LiteralPath ".\DeepSeekPet-v2.0.0-win64.zip"
```

或在 zip 属性里勾选“解除锁定”，然后再解压。已经解压的话，双击根目录 `解除锁定.ps1` 或 `run.bat`。

未签名 exe 的 SmartScreen “无法识别的应用”只能靠可信代码签名彻底消除；证书可用时运行：

```powershell
.\tools\sign_release.ps1 -Pfx C:\path\codesign.pfx -PfxPassword 密码
```

详细步骤见 `使用前必读.txt`。

![缪斯克鱼表情预览](assets/preview.png)

## 角色设定

| 三视图设定 | Q 版桌宠立绘 |
| --- | --- |
| ![三视图](assets/reference/three_view.jpg) | ![Q 版立绘](assets/reference/chibi.jpg) |

实际桌宠不重绘脸部，只对原图做抠图、缩放和预渲染动画，以保留立绘细节。

## v2 更新

- **DSH 账号联动**：通过本地桥接直接使用 DSH 已登录的 DeepSeek 账号，不需要另外填写 `sk-` API Key。
- **数据 / 交流分栏**：数据页看余额、tokens、速度、7 天用量和最近会话；对话页专心聊天。
- **更轻的视觉**：海盐蓝 + 奶白，字更大、卡片更松，去掉旧版的深色控制台感。
- **设置收进右上角**：齿轮打开设置，DSH 联动、数据源、模型、提醒音和开机启动集中在一个角落。
- **伪 Live2D 互动**：点击摸头 / 戳身体、低余额抱钢盆、工作中写字卡、DSH 权限确认和方案讨论提醒。
- **不抽搐的状态机**：状态有优先级、切换去抖；权限/方案提醒优先，工作状态延迟回落，不会在几步之间疯狂切帧。

![实时数据](docs/dashboard.png)

![伪 Live2D 状态](docs/animations.png)

## 功能

### 桌面上的缪斯克鱼

- 透明无边框，可拖动，位置自动记住。
- **置顶 / 下层**：右键菜单或设置里切换「始终置顶」；关闭后可被其他窗口盖住。
- **大小**：右键菜单或设置里切换 80% / 100% / 125%，按底边中心缩放，位置不跳。
- **快速隐藏**：右键「快速隐藏」后缩成桌面右下角的小图标，点它恢复。
- **摸头**：点击头部，出现爱心和「好舒服…」。
- **戳一下**：点击身体，先弹一下，再打开面板。
- 右键菜单：刷新、置顶、桌宠大小、快速隐藏、回到默认位置、退出。
- 低于「钢盆线」（默认 ¥1，可在设置中调）时，安静地抱着钢盆。
- DSH 需要权限确认 / 方案讨论时，弹出感叹号/问号气泡，并可播放提示音（设置可关）。
- DSH 正在工作时，旁边浮出一张写着字的小卡片。
- 可关闭动画；减少动画时仍会显示当前状态的第一帧，而不是一律回到待机。

### 数据页

- **DSH 账号余额**：来自 DSH 账号服务；显示账号名、币种和可用余额。
- **今日消耗**：DSH 模式下按当天账户余额变化估算，并显示本机请求次数与本机 tokens；余额差只代表账号总余额变化，不等于官方账单。DSH 账号接口不提供逐会话 token 明细，因此不冒充“全账号 token 统计”。
- **本次会话**：输入 / 输出 tokens、生成速度、缓存命中。
- **近 7 天用量**：token 柱状图。
- **最近会话**：时间 / 模型 / tokens / 速度 / 费用五列，数值右对齐。
- 低于「钢盆线」时整张账户卡变成浅珊瑚色，并标注「钢盆模式」。

### 对话页

- 输入框对话、四个生活化快捷提问（陪我聊聊 / 今天吃啥 / 讲个笑话 / 放松一下），工作内容建议直接在 DSH 对话里做。
- 聊天改成左右气泡：用户消息在右，缪斯克鱼在左；不再显示可见的思考过程。
- 聊天记录可用鼠标滚轮上下翻；在底部时自动跟随新消息。
- 顶部只保留一条拟人化统计：`缪斯克鱼 · 在听` + `本轮 … tok · 语速 … tok/s · 记忆 …%`；没聊过时不显示假数据。
- DSH 模式下走 DSH 账号的 Messages 流；API 模式下仍使用 OpenAI 兼容接口。

### 设置

- DSH 联动状态、一键打开桥接安装说明。
- 数据源：**DSH 账号** / **API Key**。
- API Key（仅 API Key 模式）、Base URL；API 模式可选 Reasoner / Chat，DSH 模式由 DSH 管理模型。
- **称呼 / 体型**：和开关放在「桌宠」区；称呼可改，体型三档 80% / 100% / 125%。
- **钢盆线**：低于该余额时抱盆，范围 ¥0–¥10、步进 ¥0.5；设为 ¥0 关闭。
- **气泡**：点击后停留 2–12 秒、聊天内容回落 3–30 秒、事件气泡间隔 30–300 秒、事件气泡停留 3–10 秒，均为横向滑条。
- 窗口置顶、提醒音、减少动画、开机启动。
- 设置内容放进独立滚动区，滚到顶/底不会露出空白或圆角外内容；快捷操作在滚动区底部。
- 保存设置、退出桌宠固定在底部，不随滚动。

### 气泡

- **状态气泡**：只有点击桌宠（摸头/戳身体）才出现，显示当前 DSH 状态；停留时间可调。
- **聊天气泡**：发送消息后出现，随内容长高，最高约 280px；超过后可用滚轮在气泡内查看，不截断。回复完成后再保留 3–30 秒，然后切回状态文案。
- **事件气泡**：低余额、开始工作、工作完成、权限/方案提醒会主动出现；首次触发立即出现，之后按「事件气泡间隔」重复。事件文案从短句池随机抽取，不连续重复。
- 气泡只显示“当前这一轮”的聊天内容；新请求开始时会先清空旧正文，不会把很久以前的回答重新带出来。

![对话](docs/chat.png)

## DSH 联动是怎么工作的

DSH 的「DeepSeek 账号」是 OAuth 登录，凭据文件里保存的是登录 token，不是 `sk-` API Key。桌宠不能直接复制它，所以项目提供一个很小的 **DSH Host 插件** `dsh-pet-bridge`：

1. 在 DSH 进程内读取已登录账号的资料与余额。
2. 在本机 `127.0.0.1` 启动一个只允许本机访问的 HTTP 服务。
3. 把 DSH 的 `agent/status`、`approval/request`、`session/event` 转成桌宠可读的状态。
4. 用 DSH 账号 token 调用 `https://api.deepseek.com/anthropic/v1/messages`，把流式结果转给桌宠。
5. 桌宠只拿到短期桥接 token，**不读取、不保存 DSH 的账号 token**。

### 安装桥接

> 桥接必须安装到 DSH 的 profile 里。为了让当前 DSH 会话不被打断，安装器由你手动运行。

1. **完全退出 DeepSeek Harness**（包括后台/托盘进程）。
2. 打开软件目录下的 `dsh-bridge` 文件夹。
3. 双击 `install-dsh-bridge.bat`。
4. 重新打开 DSH。
5. 几秒后桌宠会自动连接，右上角显示「DSH 已连接」。

安装器会：

- 把 `dsh-pet-bridge` 复制到 `%USERPROFILE%\.dsh\profiles\desktop\node_modules`
- 备份 `cordis.patch.yml`
- 追加一条 `pet-bridge` 配置

如果 profile 不叫 `desktop`，用 PowerShell：

```powershell
.\install-dsh-bridge.ps1 -Profile "你的profile名" -DshHome "D:\path\to\.dsh"
```

### 卸载桥接

先退出 DSH，再双击 `dsh-bridge\uninstall-dsh-bridge.bat`。

### 账号登录

桌宠不单独弹登录窗。请在 DSH 里完成 **DeepSeek 账号** 登录；桥接连接后会自动读取该账号。若还没登录，设置页会显示「DSH 已连接 · 账号未登录」，桌宠也会提醒。

### 没有安装桥接时

- 设置 → 数据源选 **API Key**，填入 `sk-` Key 即可继续使用旧模式。
- 数据源选 **DSH 账号**但没有桥接时，进入演示模式，不会偷偷用 API Key 产生费用。

## 快速开始

1. 解压整个压缩包（不要只拿 exe）。
2. 双击根目录 `run.bat`，或 `DeepSeekPet\DeepSeekPet.exe`。
3. 如果已安装桥接：在 DSH 登录 DeepSeek 账号，等桌宠右上角变成「DSH 已连接」。
4. 如果没有桥接：点缪斯克鱼 → 齿轮 → 数据源选 API Key，粘贴 Key 并保存。
5. 点缪斯克鱼身体打开面板；摸头有互动。

也可以双击 `run.bat`，优先启动 `dist\DeepSeekPet\DeepSeekPet.exe`。

![设置](docs/settings.png)

## 交互与状态

| 状态 | 触发 | 表现 |
| --- | --- | --- |
| 待机 | 没有事件 | 轻微漂浮 |
| 思考 / 工作 | 桌宠对话中，或 DSH agent 正在运行 | 旁边浮出写字卡 |
| 开心 | 本轮回答完成 | 星星和轻跳 |
| 摸头 | 点击头部 | 爱心、「好舒服…」 |
| 被戳 | 点击身体 | 感叹号、轻跳，随后打开面板 |
| 低余额 | 总余额 < ¥1 | 抱着钢盆 |
| 权限确认 | DSH `approval/request` | 红色感叹号 + 提示音（可关） |
| 方案讨论 | DSH 计划审阅 | 紫色问号 + 提示音（可关） |
| 出错 | 网络 / 鉴权 / API 错误 | 汗滴，气泡保留原因 |
| 减少动画 | 设置中开启 | 显示当前状态的第一帧 |

状态按优先级切换：**权限/方案 > 工作 > 低余额 > 开心 > 待机**。DSH 工作结束后会延迟约 1.8 秒再回待机，避免几步之间反复切换。

### 鼠标

- **左键点头部**：摸头
- **左键点身体**：戳一下并打开面板
- **气泡滚轮**：聊天内容超过最大高度时，在气泡内上下查看
- **拖动**：移动位置
- **右键**：菜单（置顶 / 大小 / 快速隐藏 / 刷新 / 回默认位置 / 退出）
- **快速隐藏后**：点右下角的小鱼图标恢复
- **面板 `—` / `×`**：隐藏面板，缪斯克鱼仍在桌面
- **`Esc`**：设置页返回数据页；数据/对话页隐藏
- **输入框 Enter**：发送
- **生成中「停止」**：取消本轮
- **设置页滚轮**：上下滚动设置内容；底部保存按钮固定

## 安全与隐私

- DSH 账号 token 只存在 DSH 进程内；桥接通过短期 loopback token 与桌宠通信。
- 桥接只绑定 `127.0.0.1`，不监听局域网。
- API Key 使用 **Windows DPAPI** 加密保存，只能由当前 Windows 用户解开。
- 不包含遥测；只在对话/查余额时请求 DSH 桥接或你填写的 Base URL。
- 配置与统计在 `%APPDATA%\DeepSeekPet`。
- 可用 `DEEPSEEK_PET_HOME` 指向便携数据目录；桥接发现可用 `DSH_HOME` 覆盖。
- 估算费用不代替官方账单。

## 数据目录

```
%APPDATA%\DeepSeekPet\
├─ config.json   配置、窗口位置、加密后的 API Key
├─ stats.json    本地用量统计
└─ pet.log       运行日志（滚动）
```

DSH 侧：

```
%USERPROFILE%\.dsh\pet-bridge\runtime.json   桥接端口与短期 token（退出时删除）
```

## 从源码运行 / 打包

```powershell
python -m pip install -r requirements.txt
python app.py

# 打包（onedir）
python -m pip install pyinstaller
pyinstaller --noconfirm --clean DeepSeekPetOnedir.spec
```

`build.ps1` 会把 `dsh-bridge` 一并复制到 `dist\DeepSeekPet`。

### 开发结构

```
app.py                       入口、DPI、单实例、日志
deepseek_pet/
├─ application.py            状态机、线程、桥接、人格气泡
├─ bridge.py                 桥接发现、/state、/chat SSE 客户端
├─ client.py                 DeepSeek API SSE、余额、演示流
├─ dashboard_v2.py           500×720 海盐蓝面板（数据/对话/设置）
├─ dashboard.py              旧版深色面板（保留兼容）
├─ pet_window.py             透明桌宠、气泡、点击互动、拖拽
├─ art.py                    抠图、11 组预渲染帧、图标
├─ ui_assets_v2.py           海盐蓝背景与账户卡
├─ ui_assets.py              旧版深色资源（保留）
├─ light.py                  v2 色板
├─ theme.py                  旧色板/字体/文本换行（共用工具）
├─ config.py                 DPAPI 密钥与配置
├─ stats.py                  本地统计与 CSV
├─ startup.py                开机自启
└─ paths.py                  资源与数据路径
dsh-bridge/                  DSH 桥接包、安装/卸载器、自测脚本
tests/                       SSE/API、Tk、桥接联调
```

运行测试：

```powershell
python -m unittest discover -s tests -v
node dsh-bridge/test-bridge.mjs
node dsh-bridge/test-chat.mjs
```

## 常见问题

**DSH 显示已连接，但余额是空的？**
说明桥接在，但 DSH 里的 DeepSeek 账号还没登录或凭据过期。在 DSH 里重新登录账号。

**安装桥接后 DSH 报插件加载失败 / 桌宠显示未连接？**
先确认 `node_modules\dsh-pet-bridge\index.js` 存在。新版安装器会把 patch 写成：

```yaml
- insert:
    - id: pet-bridge
      name: "./node_modules/dsh-pet-bridge/index.js"
```

如果之前装过测试版，`cordis.patch.yml` 里可能是顶层的 `- id: pet-bridge`，DSH 会把它当成覆盖项并报 `entry "pet-bridge" not found`。重新运行新版安装器会自动迁移；也可以手动改成上面的 `insert` 形式后重启 DSH。

**没有安装桥接，但想立即聊天？**
设置 → 数据源 → API Key，填入 `sk-` Key。DSH 账号 token 不是 `sk-`，不能直接粘贴到 API Key 输入框。

**低余额抱盆了，但余额接口还能读？**
钢盆只表示余额低于 ¥1；实际推理是否被拒绝由 DeepSeek/DSH 决定。

**思考链是空的？**
DSH 账号的 `deepseek-flash` 通常返回思考；API 模式需要 `deepseek-reasoner`。部分回答可能没有思考内容。

**面板跑到屏幕外？**
右键缪斯克鱼 →「回到默认位置」。

**能不能用真正的 Live2D？**
当前使用预渲染帧 + 状态机，属于伪 Live2D；不依赖 Cubism SDK，也不需要骨骼绑定。优点是稳定、省资源，缺点是不能做任意角度的连续变形。

**Windows 提示「已保护你的电脑」？**
未签名 exe 的 SmartScreen 提示。确认来源后点「更多信息」→「仍要运行」。

## 说明

- 个人桌面工具，按现状提供，不提供可用性担保。
- “DeepSeek”名称与相关商标归其权利人所有；角色立绘由用户提供，项目仅进行桌宠化处理。
- 请遵守 DeepSeek 的服务条款与 API 使用政策。
