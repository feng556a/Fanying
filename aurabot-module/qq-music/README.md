# Aurabot QQ 音乐扩展

模块 v0.3.1，沿用 Aurabot 扩展接口 v1。陪听与新歌发现功能依赖 qqm CLI v0.5.1 和 Node.js。Node 模块无需安装 npm 包。

## 使用

| 入口 | 行为 |
| --- | --- |
| 主人命令 /点歌 晴天 | 搜索并列出前五首候选。只有一个结果时直接分享 |
| 主人命令 /点歌 mid:0039MnYb0qxYhV | 直接分享指定版本。上游要验证或暂时不可用时，已知 MID 仍可生成官方页 |
| 主人命令 /听啥 | 只读查询电脑 QQ 音乐的媒体会话 |
| qqm_share_song | 按明确请求向当前聊天分享歌曲。多个版本时返回歌手和 MID |
| qqm_song_lookup | 搜索、详情、最多八行带时间戳的明文 LRC、最多三条热评、榜单分类与曲目 |
| qqm_player_control | 主人回合可查在播。开启桌面控制后可预览或执行指定动作 |
| qqm_companion | 主人私聊按需查看听歌画像与品味演进（report）、唱片架选曲（pick）、三动机发现新歌（discover）或查看成长唱片架（shelf） |
| qqm_companion_feedback | 单独授权后可评价、安利当前歌曲或已知 MID（含唱片架、本地收藏与刚发现新歌）。只写本机，不改变 QQ 音乐收藏 |

/点歌 现在用于分享。翻唱继续使用 /唱、/翻唱、/sing 或 qq_song_cover。查歌工具能辅助核对曲目，翻唱仍由原模块负责。

## 面板

在 Aurabot 侧栏打开「QQ 音乐」。修改后用底部「保存设置」提交。首次加载在内存中读取默认值，安装时无需写宿主配置。

| 设置 | 默认 | 行为 |
| --- | --- | --- |
| enabled | true | 启用命令、工具和可选陪听提示 |
| cardMode | link | 分享歌名、歌手、专辑和官方 HTTPS 歌曲页。native 使用 OneBot music 段和十进制歌曲 ID 字符串 |
| nativeFallbackToLink | true | 在原生模式下收到网关明确拒绝消息类型、且可判定未投递时，改发一次官方链接 |
| includeCover | false | 给链接加一张来自 QQ 音乐固定图床模板的封面 |
| enableNowPlayingContext | false | 每 30 秒查询一次，CLI 超时为 2 秒。只在主人私聊带入正在播放且 45 秒内的快照，最多一行 80 字 |
| enableCompanion | false | 私聊开放选曲和听歌摘要，模型可能看到聚合偏好、代表歌曲和歌手。不含逐条历史或备注 |
| allowCompanionFeedback | false | 依赖 enableCompanion，额外允许模型修改本机喜欢、略过、安利和撤销评价，并在 discover 时记录候选。禁用时不提供写工具，且 discover 传入 `--no-save` |
| allowDesktopControl | false | 允许主人回合控制当前队列、启动或开页。主人私聊可显式请求桌面端播指定曲或整张歌单 |

投递状态以消息 ID 回执为准。试运行、发送钩子拦下和回执超时都可能返回空，空回执只记录为未确认。Aurabot v1.2.1 的公开发送捷径会丢弃网关错误选项，原生卡开启降级时通过同一 hub 发送出口请求保留错误，继续受宿主发送钩子和试运行开关约束。

`play` 带曲目会给出官方页，`open_link` 请求浏览器打开。主人私聊并开启桌面控制后，`play_track` 用 `target` 指定曲目，`play_playlist` 支持 `playlistId` 字符串或 `playlistName` 的个人歌单准确名称。有重名时使用歌单 ID。两个动作调用新的桌面 CLI，正式请求最多等 120 秒。超时或未确认时先核对客户端状态。面板模拟工具和 Aurabot 试运行时，桌面写动作只生成 dry-run 计划。群聊、其他私聊、系统回合与非播放快照的陪听提示均为零字符。

「刷新」读取本机 GET /aurabot/api/ext/qq-music/status，展示版本、设置、CLI 健康、在播快照、计数和 auth.structureComplete。本地凭据状态仅检查文件结构，在线有效性可用 CLI 的 auth status --verify 查询。「运行 CLI 自检」使用同一路径前缀下的 GET /doctor，返回依赖、媒体会话、进程存在性和缓存状态。两个接口只接受本机直连请求，诊断结果省略完整路径和媒体来源 ID。

## 测试与部署

在项目根目录运行 `npm test`，也可以在含有 `test/` 的模块源码目录运行 `node --test`。测试模拟外部进程、时钟和 QQ 发送。独立插件包不含测试文件。

请配套安装同一批构建的核心和插件，确保 CLI 支持 `companion discover --no-save`。插件优先使用 `QQM_AGENT_ROOT` 指向的项目根目录绝对路径。在源码仓库中可自动推断项目根目录，独立部署未配置时会返回 `CLI_UNAVAILABLE`。插件直接调用该目录下的 `.venv\Scripts\qqm.exe`（其他系统为 `.venv/bin/qqm`），通过参数数组传参，使用 UTF-8 和项目内的 `.cache`。

测试通过后，将 `lib/`、`panel.js`、`README.md` 和 `index.mjs` 复制到本机 Aurabot 模块目录（例如 `%USERPROFILE%\.dsh\plugins-data\aurabot\modules\qq-music`），并在 Aurabot 运行环境中设置 `QQM_AGENT_ROOT` 指向你的 `qqmusic-agent` 根目录。首次部署将 `index.mjs` 最后落位，让宿主发现入口时其余文件已齐备。`test/` 只在源码侧保留，`.aurabot-cache/` 由宿主生成。热加载后在本机查询 `/status`，再查 Aurabot「已安装」的模块状态。

真实 QQ 发送、原生音乐卡渲染、桌面控播以及正在播放时的主人私聊陪听，需要在交互场景分别验收。
