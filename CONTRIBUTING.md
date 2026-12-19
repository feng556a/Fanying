# 参与 qqmusic-agent

从一个能重现的现象开始。例如只读宿主调用「发现新歌」后，用户的听歌库是否发生变化。把最少的模拟输入、预期结果和错误码写进测试，便于其他人复现。

## 准备开发环境

桌面组件位于 `adapters/desktop/` 和 `src/qqm_agent/companion/`。接入新引擎先阅读[引擎协议](docs/engines.md)，声明最小能力，并用隔离测试验证未知引擎、缺少权限、跨引擎引用与无网络场景。Windows 桌面构建及安装验收见[发布指南](docs/release.md)。

Windows 推荐 Python 3.12 x64 和 Node.js 24。下面的命令在项目根目录的 PowerShell 中运行。已有虚拟环境时跳过第一行。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test,build]"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q
npm test
```

Linux 可使用 `python3.12 -m venv .venv` 和 `.venv/bin/python` 运行核心测试。DPAPI、SMTC、UI Automation 和 DSH Go 桌面适配依赖 Windows。Node 单元测试只用内置测试框架。测试数据请用虚构值和临时路径。所有面向 QQ 音乐、播放器、登录与消息网关的测试应替换为模拟对象。

## 改哪里

| 想改的行为 | 入口 | 回归测试 |
| --- | --- | --- |
| CLI 参数、帮助、错误码、单行 JSON | `src/qqm_agent/contract.py`、`cli.py`、`errors.py` | `tests/test_cli.py` |
| 查询、登录与缓存 | `catalog.py`、`sdk.py`、`auth.py`、`storage.py` | `tests/test_catalog.py`、`tests/test_auth.py` |
| 记忆、画像与选歌 | `companion/memory.py`、`taste.py`、`discover.py` | `tests/test_companion.py` |
| 独立陪听室与帆影组件 | `companion/server.py`、`companion/web/` | `tests/test_companion.py`、`tests/test_dock.py`、浏览器测试 |
| MCP 和宿主集成 | `mcp_server.py`、`aurabot-module/`、`adapters/` | `tests/test_mcp.py`、`npm test`、桥接测试 |

## 运行界面测试

在安装 Edge 的 Windows 上执行。使用其他 Chromium 浏览器可设置 `CHROMIUM_PATH` 为浏览器可执行文件路径。浏览器测试使用隔离上下文，不需要个人浏览器资料。

```powershell
npm ci --ignore-scripts
npm run test:demo
npm run test:dock
powershell.exe -NoProfile -File adapters\dsh-go\build.ps1
npm run test:bridge
```

桥接测试会模拟 WebView2 消息。构建脚本首次下载并校验固定版本的 WebView2 SDK，后续复用缓存。若桌面陪听栏正在运行，请先退出它再编译。

## 提交前

- CLI 继续以 UTF-8 单行 JSON 输出，保留错误码、退出码和 `--dry-run` 的无副作用约定。更改命令时同步 [CLI 参考](docs/cli.md) 和 [Agent 技能](skill/SKILL.md)。
- 检查工作记录未参与私人画像，模型输出没有逐条历史、备注、凭据或本机访问令牌。新增宿主权限默认关闭。详见 [数据与安全](SECURITY.md)。
- 新增源码、测试、静态资源或文档时，把要随发布提供的文件逐项列入 [发布清单](tools/release-files.txt)。网页资源还需同步 `pyproject.toml` 的 package-data。按[构建指引](docs/release.md)验证干净安装。
- 在合并请求中说明改变在哪里、如何复现、跑过哪些命令，以及哪些只在模拟环境中验证。请只贡献有权以 [GPL-3.0-or-later](LICENSE) 授权的内容。
