# 帆影音乐 · Fanying

在一个窗口里听 QQ 音乐、播放本地歌曲，和你的音乐搭子交换一只耳机。想在写代码时把它收起来，可以切成迷你条，也可以用 `qqm` 或 MCP 让 AI 查询在播、选歌和控制播放。

**[Windows 使用指南](docs/desktop.md)** · [命令参考](docs/cli.md) · [引擎接口](docs/engines.md) · [AI 接入](docs/harness-adapters.md) · [参与开发](CONTRIBUTING.md)

![帆影音乐，离线陪听示例中的双人唱盘](docs/companion-preview.png)

## 先听一首

Windows x64 用户可选 `Fanying-0.5.1-Setup.exe`，或解压 `Fanying-0.5.1-windows-x64.zip`，双击 **Fanying.exe**。桌面版自带 Python，需 Windows 10/11、.NET Framework 4.8 和 Microsoft Edge WebView2 运行时。只有源码时请看[从源码运行](#从源码运行)。

| 你想做的事 | 在顶栏选择 | 接下来 |
| --- | --- | --- |
| 先逛逛，不登录也不出声 | 离线演示 | 把《末班渡轮》安利给搭子，唱片架从 8 首长到 9 首。再点「淘一批新歌」，挑一首喜欢的收架。 |
| 播放自己的歌 | 本地音乐 | 选择含普通 MP3 或 WAV 的目录，在「本地曲库」搜索、播放。无需安装 QQ 音乐。 |
| 只想查歌 | QQ 音乐 | 直接选「浏览曲库」，输入歌名或歌手。点「官方页」可用浏览器查看歌曲，无需启动官方客户端。 |
| 继续听 QQ 音乐 | QQ 音乐 | 在官方客户端加载一首歌，回帆影查看在播、切歌、搜索与点播。打开个人收藏时按需扫码。 |

关窗默认收进托盘，双击托盘图标恢复，右键可完全退出。再次启动会唤醒已有窗口。无需手动管理后台服务。

**播放边界**　帆影不会在启动或点播时自动打开 QQ 音乐。要用桌面控播，先点「启动 QQ 音乐」或自行打开。QQ 曲目由官方桌面客户端出声，指定版本点播依赖客户端界面与 Windows 媒体会话。后台操作可能受客户端改版、当前账号权益、锁屏或权限影响。只有核对到目标处于播放状态才会显示确认成功。遇到未确认提示，先检查实际队列。

## 为什么叫陪听

搭子从自己的唱片架选一首回应。一起听过的歌、明确表达的喜欢和略过会影响下一次推荐。近七天和前七天的变化可在听歌画像里查看，规则和证据都留在本机。需要自由对话时，可由接入的 AI 宿主提供模型。

- **听歌记录默认关闭**。开启个人陪听后，观察到累计 15 秒有效播放才记一次。工作选曲保留记录，排除在个人画像和推荐之外。
- 演示模式使用临时数据库，不登录、不连接真实播放器。真实账号的歌曲、备注和本地文件不会自动导入示例库。
- 扫码、导入、查看歌单、写入反馈和控播分别授权。QQ 账号的「我喜欢」是收藏，不代表播放历史。此项目不自动取回全部云端历史。
- 私人数据默认保存在 `%LOCALAPPDATA%\qqmusic-agent`。同一系统用户下的多个 QQ 账号共用本机听歌记忆。退出登录会保留记忆。详见[数据与安全](SECURITY.md)。

## 给脚本和 AI

便携版在解压根目录使用 `.\app\qqm.exe`，源码版可用 `.\.venv\Scripts\qqm.exe`。下面几条命令可离线执行。

```powershell
.\app\qqm.exe engine list
.\app\qqm.exe now --engine demo
.\app\qqm.exe search "灯" --engine demo
.\app\qqm.exe play qqmusic:mid:0039MnYb0qxYhV --dry-run
.\app\qqm.exe companion pick
.\app\qqm.exe mcp --dry-run
```

`qqm` 0.5.1 的 49 条命令共用一套机器可读契约。除 MCP 服务外，每次调用向标准输出写一行 UTF-8 JSON。运行 `qqm schema` 查看参数、错误码和副作用。**新的 `qqm play <目标>` 会实际请求播放**。旧的 `qqm player play <目标>` 默认仍生成官方歌曲页。真实本地播放队列由桌面进程持有，命令行查询该队列前需先进入本地音乐。

`qqm mcp` 默认提供 7 个工具和 4 个资源。宿主可读取听歌摘要、唱片架、引擎状态和在播信息。反馈与控播需要分别开启 `--allow-feedback` 与 `--allow-desktop-control`。曲库查询可能联网、使用本机登录身份、写缓存和限流记录。结果可能进入模型服务。

| 接入场景 | 说明 |
| --- | --- |
| 新音乐引擎 | [引擎开发与引用格式](docs/engines.md)。内置 QQ 音乐、本地音乐、无声演示及只读参考实现。 |
| 浏览器和其他宿主 | [陪听室](docs/companion.md) · [MCP 和嵌入视图](docs/harness-adapters.md) · [Agent 技能](skill/SKILL.md) |
| DSH Go 陪听栏 | 在帆影托盘按需开启。[桌面适配器](adapters/dsh-go/README.md) · [交互预览](docs/xiya-dock-preview.html) |
| Aurabot | [模块安装与授权](aurabot-module/qq-music/README.md)。独立部署需配置 `QQM_AGENT_ROOT`，默认关闭反馈、控播和私聊陪听。 |

## 从源码运行

**零第三方依赖体验**　装有 Python 3.12 或以上版本时，在源码根目录运行以下命令进入浏览器演示。Windows 也可打开 [tools/launchers/体验离线陪听.cmd](<tools/launchers/体验离线陪听.cmd>)。

```sh
cd src
python -B -S -m qqm_agent.companion --demo
```

**开发 Windows 桌面端**　在源码根目录的 PowerShell 运行。首次安装需联网，构建脚本会校验 WebView2 SDK 的 SHA-256。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test,build]"
.\.venv\Scripts\python.exe -m pytest -q
powershell.exe -NoProfile -File .\adapters\desktop\build.ps1
.\.cache\desktop\bin\Fanying.exe --demo
```

CLI 与浏览器演示可独立使用。桌面程序、DPAPI、SMTC、UI 自动化、本地 MCI 播放及 DSH Go 适配器依赖 Windows。详见[贡献指南](CONTRIBUTING.md)、[构建与校验](docs/release.md)和[版本记录](CHANGELOG.md)。

## 数据来源与许可

本项目为非官方独立工具，按 [GPL-3.0-or-later](LICENSE) 提供源码。音乐、歌词、封面和服务权限由各自权利方决定。本项目不提供平台音频下载、解密或绕过权限的功能。制片室输出仅作选曲参考。
