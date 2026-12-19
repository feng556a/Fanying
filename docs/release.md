# 构建与验收

在项目根目录运行。首次安装开发依赖需访问软件源，安装完成后打包和打包内的冒烟测试可离线执行。

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[test,build]"
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -q
npm test
.\.venv\Scripts\python.exe tools\package_companion.py
Get-Content -LiteralPath dist\SHA256SUMS
```

## Windows 完整构建

在 Windows x64 使用 Python 3.12 x64 和独立虚拟环境。首次运行需要取得 WebView2 SDK。脚本按固定摘要校验并复用 `.cache/go-dock/webview2.zip`。应用运行时需要 Microsoft Edge WebView2 Runtime。

```powershell
npm ci --ignore-scripts --no-audit --no-fund
npm run test:desktop
npm run test:demo
.\.venv\Scripts\python.exe tools\package_windows.py
```

这一步同时构建下面五个文件，优先从清单内的 wheel 提取应用。打包工具按依赖元数据选择运行时文件并核对已安装包中的 SHA-256，复制 CPython 的标准库及许可证。安装程序的 `--extract` 模式只写入不存在的目标目录，便于无人值守验收。脚本会在临时中文路径解包，逐文件比对，再用内置解释器运行 CLI 和隔离的 WebView2 窗口验证。此验证不会启动 QQ 音乐。

### 可选的本机验收

完整解压便携包后，在源码根目录运行下面的命令。把示例目录换成解压位置。第一条在隔离的 WebView2 临时配置中收起窗口，等待 305 秒，启动第二个实例唤醒原窗，然后实际操作演示曲库。第二条在临时目录生成静音 PCM WAV，以打包版 CLI 完成搜索、点播、进度、暂停、恢复和演示隔离检查。它需要可用的 Windows 音频设备。已安装 FFmpeg 时，在末尾加上 `--mp3` 还会生成静音 MP3 并验证切歌。两个测试都不需要真实音乐文件或登录凭据。

```powershell
$folder = (Resolve-Path '.\dist\Fanying-0.5.1').Path
$test = Start-Process -FilePath "$folder\Fanying.exe" -ArgumentList '--verify','--residency' -WindowStyle Hidden -PassThru -Wait
if ($test.ExitCode -ne 0) { throw '长时恢复检查失败' }
.\.venv\Scripts\python.exe tools\check_local_audio.py $folder
```

## 产物与范围

核心构建生成源码、wheel、插件三份文件。Windows 完整构建还包括安装程序和便携包。以最后一次构建产生的校验单为准。

| 文件 | 给谁用 | 内容 |
| --- | --- | --- |
| `Fanying-<版本>-Setup.exe` | Windows 用户 | 自带核心，允许选目录安装和创建快捷方式。 |
| `Fanying-<版本>-windows-x64.zip` | 便携用户 | 解压运行 Fanying.exe，CLI 位于 app/qqm.exe。 |
| `qqmusic-agent-<版本>-source.zip` | 首次使用、二次开发、源码托管 | 经清单筛选的源码、预览、文档、Windows 启动脚本、宿主适配器、测试和构建工具 |
| `qqmusic_agent-<版本>-py3-none-any.whl` | 已有 Python 环境的使用者 | CLI、MCP、独立陪听室与帆影组件。通过 pip 安装，第三方依赖单独解析。 |
| `qq-music-<模块版本>-aurabot.zip` | Aurabot 用户 | 模块源码、许可和接入说明。需另装核心并配置 `QQM_AGENT_ROOT`。 |

只分发 `dist/SHA256SUMS` 列出的本轮文件和校验单。目录里可能还保留旧版产物。将源码上传托管平台前，先解压源码包、检查清单和截图，并确认没有个人配置、账号标识、扫码图片或私人笔记。构建不会创建远程仓库、推送代码或安装到正在运行的宿主。

安装 wheel 后可用 `qqm-companion --demo` 进入演示。打包脚本分别启动普通与演示模式，检查本机地址、版本、模式标记和退出后的数据目录。安装包不带签名。发布二进制时应一并准备版本匹配的项目源码、依赖来源与许可材料，并单独复核第三方分发要求。

## 如何校验

```powershell
Get-Content -LiteralPath dist\SHA256SUMS | ForEach-Object {
    $digest, $name = $_ -split '  ', 2
    $file = Join-Path 'dist' $name
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash -ne $digest) {
        throw "校验失败 $name"
    }
    Write-Output "OK $name"
}
```

[构建脚本](../tools/package_companion.py)按[逐文件清单](../tools/release-files.txt)复制临时快照，拒绝缺失文件、越界路径和重名。wheel 从该快照构建，逐项核对模块、网页素材与许可，再在一次性环境中用 `--no-deps` 安装，检查两个入口、默认歌曲页交接、MCP 握手和本机服务启动。该检查只覆盖无需外部依赖的路径。完整依赖由常规安装和单元测试覆盖。

版本从 [Python 包](../src/qqm_agent/__init__.py) 与 [Aurabot 模块](../aurabot-module/qq-music/index.mjs) 分别读取。发布新版本时同步更新面向用户的版本说明。归档使用固定时间戳，比较两次构建时请保持源码字节、换行、操作系统和构建工具版本一致。

## 持续集成

[工作流](../.github/workflows/ci.yml)在 Windows 和 Ubuntu 上运行 Python、Node 测试及打包检查。Windows 还会运行 Edge 界面测试和 WebView2 消息模拟。使用的 [checkout](https://github.com/actions/checkout/releases/tag/v7.0.1)、[setup-python](https://github.com/actions/setup-python/releases/tag/v7.1.0) 和 [setup-node](https://github.com/actions/setup-node/releases/tag/v7.2.0) 固定到相应提交。真实登录、播放器点播、QQ 消息投递与宿主加载需另行在获得授权的环境中验证。
