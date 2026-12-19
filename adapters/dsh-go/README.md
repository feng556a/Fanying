# 帆影 · DSH Go 桌面适配器

适配 Windows x64 的 DSH Go 2.1.0+1。桌面版的[外部 Agent 对话页](https://github.com/ccch1mneyyy/dsh-Go/blob/v2.1.0/app/lib/ui/chat/agent_chat_screen.dart)自行布局权限按钮与任务栏。[原生插件槽](https://github.com/ccch1mneyyy/dsh-Go/blob/v2.1.0/docs/plugins/slots.md)提供短状态行和胶囊，无法容纳这套完整的海景控件。这里用一个归属于 DSH Go 的独立 WebView2 工具窗，沿用同一套帆影组件。无需改动 DSH Go 安装目录、配置、插件或会话。

## 启动与退出

1. 使用已经安装本项目的 Windows Python 3.12 虚拟环境 `.venv`，另需 Windows .NET Framework 4.8、Edge WebView2 Runtime 和 DSH Go。首次运行会下载固定版本的 Microsoft WebView2 NuGet 包，校验 SHA-256 后在项目的 `.cache/go-dock/` 中编译。后续直接复用构建。
2. 双击`tools/launchers/` 下的「开启 DSH Go 陪听.cmd」。已运行的 DSH Go 会直接复用。尚未运行时按默认安装路径启动；如果装在其他位置，请先打开客户端。打开对话并在 QQ 音乐桌面端加载歌曲。能识别权限按钮时停靠在其右侧，权限行暂时消失时尝试移到输入框右侧，空间不足或定位失败时隐藏。若换页后对位有误，可在托盘菜单选「重新定位」。
3. 托盘右键能切换夜色或退出。也可以双击同目录的「关闭 DSH Go 陪听.cmd」。退出不会关闭 DSH Go 和 QQ 音乐。完全退出 DSH Go 后陪听栏随之退出。下次使用带陪听的启动脚本即可，不注册 Windows 开机启动。

## 交互约定

- 通过本机 Windows UI Automation 获取窗口几何信息和输入框标签，按能识别的 AI 名称区分昵称与互动偏好。偏好保存在本机 WebView2 配置目录中。同一显示名称共用设置，无法确认名称时不向输入框填字。
- WebView2 仅加载本地素材。桌面适配器通过子进程标准输入输出读取 Windows SMTC 的 QQ 音乐状态，无需开放网络端口。默认不开启听歌记录。播放、暂停和上下首只在点击后调用。爱心写入当前 Windows 用户的本机反馈，不修改 QQ 音乐云端收藏。
- 陪聊模式下点选歌或聊歌，卡片会显示草稿，并尝试填入当前 AI 的空白输入框。只有读回相同的文字才显示「已填入」。若输入框已有内容、客户端正忙或无法确认身份，可以点「复制草稿」手动粘贴。由你发送后 AI 才会收到请求。简洁模式从本地唱片架选歌，不直接切歌。安静模式收起短评和互动。
- 回复过程中，权限按钮可能移到任务条右侧。输入框右侧只够放一枚唱片时，点击唱片仍可打开卡片。最近一次草稿写入状态见 `.cache/go-dock/draft-status.txt`，只保留时间、序号和状态码。构建适配器后可以用 `node tests/dsh-go-bridge.cjs` 运行 WebView 消息模拟测试，依赖 `playwright-core` 和 Edge。
- 重新构建前先退出陪听栏，在项目根目录运行 `powershell.exe -NoProfile -File adapters\dsh-go\build.ps1`，再重新启动。诊断文件 `.cache/go-dock/status.txt` 是最近一次定位结果，不代表当前进程仍在运行。显式用 `Fanying.Go.exe --verify` 启动才会额外在本机缓存目录保存控件自身的渲染截图，可能含在播曲目。
