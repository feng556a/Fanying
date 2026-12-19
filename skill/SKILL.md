---
name: qqmusic-agent
description: 调用本机 qqm（v0.5.1）查询 QQ 音乐曲库、歌词、热评与榜单，读写 Windows SMTC 播放状态，后台驱动官方桌面端播歌或交接官方歌曲页；支持音乐陪听、三动机新歌发现、MCP 接入、本人扫码与个人歌单只读查询，以及制片室配乐参考、剪辑标记和趋势榜单。触发词：QQ音乐、点歌、我在听什么、查歌词、扫码、我的歌单、我喜欢、陪听、淘新歌、配乐参考、飙升榜、qqm。
---

# qqmusic-agent（`qqm`）使用规范

## 入口与契约
- 可执行文件：在项目根目录使用 `.\.venv\Scripts\qqm.exe`（或按实际安装位置使用 `<项目目录>\.venv\Scripts\qqm.exe`；激活 `.venv` 后可直接调用 `qqm`）。
- 缓存目录（可选环境变量）：`QQM_CACHE_DIR=<项目目录>\.cache`（未设置时默认使用 `%LOCALAPPDATA%\qqmusic-agent\cache`；登录态 `auth:` 缓存始终保留在当前用户目录）。
- 其他可选环境变量：`QQM_PLAYER_EXE`（官方 `QQMusic.exe` 完整路径）、`QQM_SMTC_SOURCE_ID`（精确匹配的 SMTC 来源 ID）。
- **输出契约**：除进入 stdio 服务的 `qqm mcp` 外，`stdout` 永远是**单行 UTF-8 JSON**：
  - 成功（退出码 `0`）：`{"ok":true,"data":...,"meta":{"source":"...","cached":true|false}}`
  - 失败（退出码非 `0`）：`{"ok":false,"error":{"code":"...","message":"...","hint":"..."}}`
- 首次不确定参数或返回字段时，先执行：`.\.venv\Scripts\qqm.exe schema [command]`
- 环境自检：`.\.venv\Scripts\qqm.exe doctor`

## 常用命令速查
- **音乐陪听与跨 Harness 接入**（`qqm` 0.4 起，仅本人授权的本机或主人私聊）
  - 沿用当前对话的身份、称呼与说话方式。唱片架的选曲理由是参考文案，预置曲目不代表模型的个人经历。`xiya` 是唱片架偏好通道与资源 URI 的兼容标识。
  - 查询近况与品味演进用 `qqm companion report`，只将统计与变化作为线索。收藏不等于播放，避免替用户断定心情。
  - 从唱片架选歌用 `qqm companion pick [--offset 1]`。查成长唱片架用 `qqm companion shelf`。未得到播放请求时只推荐。
  - 只想找新歌时用 `qqm companion discover --lane auto --limit 6 --no-save`。可将 auto 改为 xiya、bridge 或 explore，加 `--refresh` 调低近期候选权重。会查询榜单，可能以常听歌手名搜索。需要记住候选以供后续评价时才去掉 `--no-save`。
  - 明确要求记录喜欢、略过、撤销评价或安利时，用 `qqm companion react like|pass|reset|offer [--mid MID]`（MID 支持唱片架、本地收藏和已发现新歌）。省略 MID 会操作桌面此时的歌曲。
  - `qqm companion import <文件路径>` 和 `qqm companion likes --page 1` 会持久化到本机，只在明确要求时执行。
  - 接入 MCP 宿主时运行 `qqm mcp`，默认只读陪听记忆，曲库查询仍可联网和缓存。`--allow-feedback` 允许记录发现候选和反馈。`--allow-desktop-control` 单独授权控播。用 `--dry-run` 检查开放工具。详见 [docs/companion.md](../docs/companion.md) 与 [docs/harness-adapters.md](../docs/harness-adapters.md)。
- **查歌 / 详情 / 歌词 / 热评 / 链接 / 榜单**：
  - `qqm search "<关键词>" --type song|playlist|singer --limit 5`
  - `qqm song info <songmid|id:数字>`
  - `qqm song lyric <songmid|id:数字>`
  - `qqm song comments <songmid|id:数字>`
  - `qqm song link <songmid|id:数字>`（已知 14 位 MID 可离线使用）
  - `qqm chart list` / `qqm chart show <top_id> --limit 10`
- **本机 QQ 音乐控播（Windows）**
  - 明确要求电脑播放某首歌时，使用 `qqm player play <songmid|id:数字|歌名> --desktop`。有同名版本时先按歌名和歌手查询，再传核对过的 MID。
  - 明确要求电脑播放整张歌单时，使用 `qqm player play-playlist <歌单ID>`。个人歌单可从 `me playlists` 匹配准确名称，公开歌单可用 `search --type playlist` 查询 ID。
  - 指定歌和歌单通过 Windows UI Automation 与后台窗口消息操作官方 QQ 音乐窗口，不主动抢占前台焦点或移动鼠标光标（若窗口原本最小化或隐藏在托盘，会短暂在窗口底部无激活恢复并在结束后还原，实际焦点状态见 `evidence.foreground_preserved`）。收到 `status: playing_verified` 和 `played: true` 才报告已开播。失败或超时先查 `player now`。
  - `qqm player now`（读当前 QQ 音乐在播曲目/进度/控制位）
  - `qqm player play`（恢复当前队列）；`qqm player pause` / `toggle` / `next` / `prev`
  - `qqm player play <songmid|id:数字|歌名> [--open-link]`（默认返回官方 HTTPS 歌曲页 `status: link_ready`；加 `--open-link` 请求浏览器打开，返回 `open_requested`，两者 `played` 均为 `false`）
  - `qqm player launch`（显式请求启动本机 `QQMusic.exe`）
  - 任何控播 / 启动 / 打开链接动作均可加 `--dry-run` 先预演不执行。
- **本人扫码和个人曲库**
  - `qqm auth status` 快查本地结构。加 `--verify` 才验证在线有效性。
  - 用户明确要求登录时用 `qqm auth qr-start --type qq`，按需换成 `wx`。将 `data.qr_path` 对应的 PNG 交给本人确认，再用 `qqm auth qr-poll --wait 120`。只在得到 `DONE` 后报告登录完成。
  - `qqm auth refresh` 刷新凭据。`qqm auth logout` 注销本地，用户明确要求远端注销时加 `--remote`。可先用 `--dry-run`。
  - `qqm me info`、`qqm me playlists --kind all --limit 50`、`qqm me likes --limit 30 --page 1` 和 `qqm playlist show <playlist_id> --limit 30 --page 1`。只在本人授权的私聊或本机流程读取个人资料，公开歌单可匿名查。
- **视频制片室配乐参考**
  - `qqm studio brief <songmid|id:数字> --with-lyrics --out music_brief.json`。可选 `--with-comments` 和 `--local-bgm-manifest <path>`。轨 A 使用 `freesound_queries` 与已登记 CC0 候选。轨 B 将 `timeline_markers` 用于 B 站或必剪官方曲库对齐。
  - `qqm studio playlist-brief <playlist_id> --limit 20 --out playlist_brief.json` 汇总参考歌单。BPM 为 `null` 时保留未知，片段时间以实际 LRC 为依据。
  - `qqm studio trends --charts 26,62,27 --limit 5 --out music_trends.json` 输出可交叉核对的榜单排名与官方歌曲页。
  - `qqm studio chorus <songmid|id:数字>` 提取重复歌词时间候选。产物保留 `source_license: "reference_only"` 和 `publish_allowed: false` 的授权边界。
- 更多命令、缓存 TTL 与错误码见 [docs/cli.md](../docs/cli.md)。

## 铁律与红线
1. **版权与授权隔离**：所有曲库结果均带 `rights: "personal_streaming_only"`，配乐简报、歌单参考和趋势产物带 `source_license: "reference_only"` 及 `publish_allowed: false`。**绝不**尝试解密 `.mgg` / `.mflac` / `.qmc*`，**绝不**把绿钻商业曲目直接混入公开投稿的视频成片；公开视频配乐必须走 CC0 / 免版税曲库或官方正版曲库。
2. **诚实汇报状态**：`link_ready`、`open_requested`、`accepted`、`launch_requested` 均不等于「已确认出声播放」，汇报结果时必须按真实字段如实说明。
3. **防风控克制**：上游返回 `AUTH_REQUIRED` 或 `RATE_LIMITED` 时立即停止连续重试，按 `error.hint` 告知用户或改用已知 MID 走 `qqm song link`。
4. **隐私与静音礼仪**：通过 `auth` 命令操作本机凭据，只使用脱敏回执和专供本人扫码的 PNG。用户明确要求发声时才调用 `player launch`、`player play` 或 `--open-link`。
