# CLI 完整参考（`qqm` v0.5.1）

`qqm` 是面向 AI Agent 与脚本的 QQ 音乐命令行入口，所有命令（除进入 stdio 服务的 `qqm mcp` 外）均向 `stdout` 输出**单行 UTF-8 JSON**。

首次安装请看源码包根目录的 `README.md`。[陪听室指南](companion.md)和[宿主接入指南](harness-adapters.md)分别介绍独立界面与 MCP 配置。

---

## 输出契约与全局选项

- **成功**（退出码 `0`）：`{"ok":true,"data":...,"meta":{"source":"...","cached":true|false}}`
- **失败**（退出码非 `0`）：`{"ok":false,"error":{"code":"...","message":"...","hint":"..."}}`（部分错误附带 `details`）
- 随时运行 `qqm schema [group]`（例如 `qqm schema song` 或 `qqm schema song.lyric`）查询机器可读的参数约束、返回结构、副作用级别与错误码。当前 `schema_version` 为 `1`。

| 全局选项 | 说明 |
| --- | --- |
| `--pretty` | 在**同一行** JSON 中增加冒号与逗号后的空格，仍保持单行 |
| `--compact` | 紧凑单行 JSON（默认行为） |
| `--raw` | 在曲库查询结果的 `data.raw` 中附带经筛选的上游字段，保留标准 `data` 与外层契约 |
| `--dry-run` | 返回执行计划，跳过联网、文件写入、控播和进程启动 |
| `--no-cache` | 跳过数据缓存读写，但共享限流器依然生效 |
| `--version` | 输出 CLI 版本与 `schema_version`（不接收子命令） |
| `--help` | 以 JSON 返回指定命令或命令组的说明 |

---

## 命令参考

下表命令在项目根目录可通过 `.\.venv\Scripts\qqm.exe` 调用（激活虚拟环境后可直接使用 `qqm`）。

### 契约与自检

| 命令 | 副作用 | 用途与关键参数 |
| --- | --- | --- |
| `qqm schema [group]` | `read` | 返回参数、输出结构和稳定错误码，可用命令组或点分命令名筛选（如 `song`、`song.lyric`、`companion`） |
| `qqm doctor` | `read` | 检查本机 Python 版本/架构、关键依赖、Windows SMTC 会话状态、`QQMusic.exe` 存在性与运行状态、本地缓存 SQLite 状态 |

### 多音乐引擎与快捷命令

完整架构见 [多音乐引擎架构与开发指南](engines.md)。桌面界面中的点播只连接已运行的 QQ 音乐。显式的 CLI 桌面点播和获授权的 MCP 点播仍可启动官方客户端。旧版 `player *` 命令语义保持不变；新增的快捷命令通过统一引擎层执行，并支持 `--engine <id>`（如 `qqmusic`、`local`、`demo`、`reader`）：

| 命令 | 副作用 | 用途与关键参数 |
| --- | --- | --- |
| `qqm engine list [--hide-experimental]` | `read` | 列出已注册音乐引擎、默认引擎与静态能力声明 |
| `qqm engine status [--engine <id>]` | `read` | 探测指定或默认引擎的运行状态与当前可用能力 |
| `qqm engine use <engine_id>` | `conditional` | 设置全局默认真实引擎（持久化到 `config.json`；禁止将 `demo` 设为默认） |
| `qqm now [--engine <id>]` | `read` | 读取指定或默认引擎的当前在播状态 |
| `qqm play [target] [--engine <id>]` | `conditional` | 无目标时恢复队列；指定 `<engine>:<kind>:<id>` 或歌名时在有权限且目标唯一时直接请求播放，`--dry-run` 仅预览不联网不控播；不支持点播时返回 `ENGINE_UNSUPPORTED` |
| `qqm pause\|toggle\|next\|prev [--engine <id>]` | `smtc` | 控制指定或默认引擎的播放队列 |
| `qqm recommend [--offset 0]` | `read` | `companion pick` 的简写，从陪听唱片架推荐一首 |

```powershell
.\.venv\Scripts\qqm.exe engine list
.\.venv\Scripts\qqm.exe engine status --engine qqmusic
.\.venv\Scripts\qqm.exe now --engine reader
.\.venv\Scripts\qqm.exe play qqmusic:mid:0039MnYb0qxYhV --dry-run
.\.venv\Scripts\qqm.exe play demo:track:demo-0 --engine demo
```

### 公开曲库与榜单

| 命令 | 副作用 | 用途与关键参数 |
| --- | --- | --- |
| `qqm search <query> [--type song\|playlist\|singer] [--limit 10] [--engine <id>]` | `read` | 搜索公开曲库元数据。`query` 为 1–120 字符；`--limit` 范围 1–50（默认 10） |
| `qqm song info <track> [--engine <id>]` | `read` | 读取公开曲目详情（含 `songid`、`songmid`、歌手、专辑、时长、BPM、官方页 URL 等） |
| `qqm song lyric <track> [--engine <id>]` | `read` | 读取可公开访问的明文 LRC（不解密加密歌词） |
| `qqm song comments <track> [--engine <id>]` | `read` | 读取前 10 条公开热评的内容与计数 |
| `qqm song link <track> [--engine <id>]` | `read` | 生成官方歌曲页 URL。已知 14 位 MID 时可离线使用 |
| `qqm chart list` | `read` | 列出 QQ 音乐榜单分类 |
| `qqm chart show <top_id> [--limit 10]` | `read` | 读取指定正整数榜单 ID 的曲目元数据（如热歌榜 `26`）。`--limit` 范围 1–50（默认 10） |

**曲目参数 `<track>` 规则**：支持规范引用 `<engine>:<kind>:<id>`（如 `qqmusic:mid:0039MnYb0qxYhV`、`demo:track:demo-0`），并兼容旧版十进制数字 ID、14 位 MID 及 `id:`、`mid:` 前缀。例如：

```powershell
.\.venv\Scripts\qqm.exe search "晴天" --type song --limit 5
.\.venv\Scripts\qqm.exe song info 0039MnYb0qxYhV
.\.venv\Scripts\qqm.exe song lyric 0039MnYb0qxYhV
.\.venv\Scripts\qqm.exe song comments 764256
.\.venv\Scripts\qqm.exe song link 0039MnYb0qxYhV
.\.venv\Scripts\qqm.exe chart show 26 --limit 3
```

### 播放器控制与桌面点播（Windows）

| 命令 | 副作用 | 用途与关键参数 |
| --- | --- | --- |
| `qqm player now` | `read` | 读取 QQ 音乐当前 Windows SMTC 媒体会话（曲目、状态、进度、控制位） |
| `qqm player play` | `conditional` | 无曲目参数时，向当前 QQ 音乐队列发出 SMTC 恢复播放请求 |
| `qqm player play <target> [--open-link]` | `conditional` | 带曲目时默认返回官方 HTTPS 歌曲页；加 `--open-link` 请求默认浏览器打开 |
| `qqm player play <target> --desktop` | `conditional` | 显式调用桌面播放适配器在官方 QQ 音乐客户端播放指定曲目 |
| `qqm player play-playlist <playlist_id>` | `desktop` | 显式调用桌面播放适配器开始播放指定整张歌单（正整数歌单 ID） |
| `qqm player pause` | `smtc` | 向当前 QQ 音乐媒体会话发出暂停请求 |
| `qqm player toggle` | `smtc` | 向当前 QQ 音乐媒体会话发出播放/暂停切换请求 |
| `qqm player next` | `smtc` | 向当前 QQ 音乐媒体会话发出下一首请求 |
| `qqm player prev` | `smtc` | 向当前 QQ 音乐媒体会话发出上一首请求 |
| `qqm player launch` | `process` | 显式请求启动本机已安装的官方 `QQMusic.exe` |

### 本人扫码与个人曲库

| 命令 | 副作用 | 用途与关键参数 |
| --- | --- | --- |
| `qqm auth status [--verify]` | `conditional` | 快查本地凭据文件结构；加 `--verify` 才联网检查是否过期 |
| `qqm auth qr-start [--type qq\|wx] [--out qr.png]` | `auth` | 保存本人扫码用的二维码 PNG，并创建受保护的待扫码会话（120 秒有效） |
| `qqm auth qr-poll [--wait 0..120]` | `auth` | 查询扫码进度（默认 `--wait 0` 查一次）；确认后保存当前用户的加密凭据 |
| `qqm auth login [--type qq\|wx] [--out qr.png] [--timeout 120]` | `auth` | 将生成二维码与轮询合为一条命令在同一进程内等待（`--timeout` 1–120 秒） |
| `qqm auth refresh` | `auth` | 刷新有效的本地登录状态 |
| `qqm auth logout [--remote]` | `auth` | 清除本地加密凭据、待扫码会话与全部 `auth:` 缓存；加 `--remote` 追加远端注销请求 |
| `qqm me info` | `read` | 查看本人会员状态和歌单/歌曲限额 |
| `qqm me playlists [--kind all\|created\|fav] [--limit 50]` | `read` | 查看本人自建与收藏歌单（`--limit` 1–50，默认 50） |
| `qqm me likes [--limit 30] [--page 1]` | `read` | 查看本人「我喜欢」歌曲列表（`--limit` 1–50，默认 30） |
| `qqm playlist show <playlist_id> [--limit 30] [--page 1]` | `read` | 读取指定歌单及当前账号可见的曲目（公开歌单可匿名查；`--limit` 1–50） |

### 音乐陪听与 MCP 服务

`qqm companion` 共提供 7 个子命令，均操作本机 SQLite 记忆与唱片架（详见 [陪听使用与插件接入](companion.md)）。

| 命令 | 副作用 | 用途与关键参数 |
| --- | --- | --- |
| `qqm companion report` | `read` | 读取本机听歌画像、品味演进与七日回顾，不含逐条记录或私人备注 |
| `qqm companion pick [--offset 0]` | `read` | 从成长唱片架推荐一首歌（`--offset` 0–10000，按可用数量循环），无播放副作用 |
| `qqm companion discover [--lane auto\|xiya\|bridge\|explore] [--limit 6] [--refresh] [--no-save]` | `conditional` | 查询榜单或用常听歌手名搜索。返回 1–12 首候选，无可用结果时回到唱片架。加 `--no-save` 跳过保存候选及展示次数 |
| `qqm companion shelf [--include-passed]` | `read` | 查看完整成长唱片架与收录来源 |
| `qqm companion import <file>` | `conditional` | 导入 UTF-8 CSV 或 JSON 听歌历史，返回新增与重复条数 |
| `qqm companion likes [--page 1]` | `conditional` | 只读获取一页「我喜欢」（每页 50 首）并记为本机收藏，不回写 QQ 音乐 |
| `qqm companion react <like\|pass\|reset\|offer> [--mid MID]` | `conditional` | 评价或安利歌曲；省略 `--mid` 作用于当前桌面在播/暂停曲目，指定时限唱片架、本地收藏或近期发现 |
| `qqm mcp [--allow-feedback] [--allow-desktop-control]` | `conditional` | 以 MCP stdio 接入宿主，默认不写陪听记忆或控播，详见[权限说明](harness-adapters.md) |

`--no-save` 仍可使用已有陪听记忆、登录和曲库缓存。若某首歌仅在本次发现中出现，跳过保存后，后续 `react --mid` 无法仅凭该候选识别它。`--no-cache` 控制曲库结果缓存，独立于陪听记忆和限流。

### 制片室配乐参考

| 命令 | 副作用 | 用途与关键参数 |
| --- | --- | --- |
| `qqm studio brief <track> [--with-lyrics] [--with-comments] [--local-bgm-manifest <path>] [--out file.json]` | `conditional` | 输出带授权边界、剪辑标记和 CC0 候选的配乐参考简报 |
| `qqm studio playlist-brief <playlist_id> [--limit 20] [--out file.json]` | `conditional` | 汇总参考歌单的曲目、时长与 BPM 分布（`--limit` 1–50，默认 20） |
| `qqm studio trends [--charts 26,62,27] [--limit 10] [--out file.json]` | `conditional` | 聚合指定公开榜单（逗号分隔，最多 8 个）并合并重复曲目的榜单来源（`--limit` 1–50） |
| `qqm studio chorus <track>` | `read` | 从公开明文 LRC 提取重复歌词段落的时间戳候选 |

---

## 播放行为与状态语义

### 曲目目标与歧义处理

- 给 `player play` 传数字 ID 时必须使用 `id:` 前缀（例如 `id:97773`）；传 14 位 MID 可直接写或加 `mid:` 前缀。
- 传入歌名时，CLI 会检查查询结果中是否有唯一同名条目；存在多个版本或歧义时返回错误码 `TRACK_SELECTION_REQUIRED` 及候选 MID，不会盲目播放。

### 播放与交接状态

| 方式 | 路线 (`route`) | 典型状态 (`status`) | `played` | 说明 |
| --- | --- | --- | --- | --- |
| `player play <曲目>` | `qqmusic_official_page` | `link_ready` | `false` | 仅返回官方 HTTPS 歌曲页 URL |
| `player play <曲目> --open-link` | `qqmusic_official_page` | `open_requested` | `false` | 请求系统默认浏览器打开官方歌曲页 |
| `player play`（无曲目）/ `pause` / `toggle` / `next` / `prev` | `smtc` | `accepted` | — | Windows SMTC 媒体会话接纳了控制请求 |
| `player play <曲目> --desktop` / `player play-playlist <ID>` | `qqmusic_desktop_uia` | `playing_verified` | `true` | 通过桌面适配器切歌并经 SMTC 确认正在播放 |
| `player launch` | `qqmusic_executable` | `launch_requested` | — | 仅请求启动官方 `QQMusic.exe` |

> **重要**：`link_ready`、`open_requested`、`accepted`、`launch_requested` 均**不等于**「已确认出声播放」。只有 `playing_verified` 且 `played: true` 才代表已通过 SMTC 确认播放。

### 桌面点播适配器（`qqmusic_desktop_uia`）细节

- `--desktop` 与 `--open-link` 互斥，且都需要指定曲目。
- `player play-playlist <歌单ID>` 接受正整数歌单 ID。CLI 会先读取歌单详情和**首页最多 50 首**曲目交给适配器核对，实际播放队列由官方客户端整张歌单的「播放全部」动作生成。
- 适配器使用 Windows UI Automation 与**后台窗口消息（`PostMessageW`）**驱动官方客户端，不主动调用 `SetForegroundWindow`、不移动系统鼠标光标、不注入全局 `SendInput`：
  - 若客户端尚未运行，会以最小化无激活方式启动（`SW_SHOWMINNOACTIVE`）。
  - 若窗口原本处于最小化或托盘隐藏状态，会以 `SW_SHOWNOACTIVATE` 在窗口层级底部（`HWND_BOTTOM`）短暂恢复以便 UIA 定位控件，操作结束后还原为原状态。
  - 响应中的 `evidence` 字段包含 `mode: "background_window_message"` 与 `foreground_preserved`（布尔值，记录操作前后前台焦点是否未被 QQ 音乐抢占）。
- 启动播放后，适配器会在 10 秒内通过 SMTC 轮询确认目标曲目处于 `playing` 状态（连续命中两次才确认）。遇到 `DESKTOP_PLAYBACK_UNCONFIRMED` 或超时，请先用 `qqm player now` 查看当前曲目和队列。
- 两项命令均可先加 `--dry-run` 预览路线，预览会跳过曲库查询、缓存与适配器调用：

```powershell
.\.venv\Scripts\qqm.exe player play 0039MnYb0qxYhV --dry-run
.\.venv\Scripts\qqm.exe player play 0039MnYb0qxYhV --desktop --dry-run
.\.venv\Scripts\qqm.exe player play-playlist 123456 --dry-run
.\.venv\Scripts\qqm.exe player launch --dry-run
```

- 桌面适配依赖官方 QQ 音乐 Windows 客户端的界面结构（如 22.31 等实测版本）以及当前用户的 Windows 图形桌面会话。若本机窗口锁屏、客户端界面改版或存在同名冲突，可能返回 `DESKTOP_UNAVAILABLE`、`DESKTOP_TARGET_NOT_FOUND` 或 `DESKTOP_TARGET_AMBIGUOUS`。

---

## 缓存、限流与环境变量

- **作用域隔离**：匿名查询结果存入 `anon:` 作用域；登录查询结果始终写入本机用户目录，使用独立 `auth:` 作用域。旧版无前缀缓存继续可读。
- **默认路径**：`%LOCALAPPDATA%\qqmusic-agent\cache\catalog.sqlite3`（非 Windows 回退至 `~/.local/share/qqmusic-agent/cache/catalog.sqlite3`）。
- **TTL**：
  - `search`：10 分钟（600 秒）
  - `song info`、`song lyric`：1 天（86400 秒）
  - `song comments`、`playlist show`：5 分钟（300 秒）
  - `chart list`、`chart show`：15 分钟（900 秒）
  - `me info`：2 分钟（120 秒）
  - `me playlists`（自建/收藏）、`me likes`：1 分钟（60 秒）

| 环境变量 | 适用范围 | 说明 |
| --- | --- | --- |
| `QQM_CACHE_DIR` | CLI / MCP / 陪听室 | 指定匿名缓存与共享起发限流库所在目录（默认 `%LOCALAPPDATA%\qqmusic-agent\cache`）；登录态 `auth:` 缓存仍保留在当前用户目录 |
| `QQM_PLAYER_EXE` | CLI / MCP / 陪听室 | 当 QQ 音乐未安装在默认路径时，指定官方 `QQMusic.exe` 的完整绝对路径 |
| `QQM_SMTC_SOURCE_ID` | CLI / MCP / 陪听室 | 若本机 QQ 音乐的 SMTC 来源 ID 无法自动识别，指定精确匹配的来源 ID（不区分大小写） |
| `QQM_ENGINE` | CLI / MCP | 临时覆盖默认音乐引擎标识（不修改已保存的 `config.json`） |
| `QQM_AGENT_ROOT` | Aurabot 扩展模块 | 指定包含 `.venv` 的 `qqmusic-agent` 项目根目录 |

> SMTC 默认按 `qqmusic`、`qqmusic.exe`、`tencent.qqmusic` 或匹配 `QQMusic.exe` 完整路径识别会话。若本机版本不同，可先运行 `qqm doctor` 与查看 Windows 系统媒体面板，再通过 `QQM_SMTC_SOURCE_ID` 精确指定。音频权限与播放结果始终以官方客户端为准。

---

## 本人扫码与个人歌单

1. 发起扫码（微信登录改用 `--type wx`）：
   ```powershell
   .\.venv\Scripts\qqm.exe auth qr-start --type qq
   ```
   从返回的 `data.qr_path` 打开 PNG，由本人扫码确认。默认路径为 `%LOCALAPPDATA%\qqmusic-agent\auth\qr-pending.png`，本地二维码会话有效期为 120 秒。
2. 轮询扫码结果：
   ```powershell
   .\.venv\Scripts\qqm.exe auth qr-poll --wait 120
   ```
   状态含义：`SCAN` 待扫码、`CONF` 待确认、`DONE` 本机凭据已保存、`TIMEOUT` 超时、`REFUSE` 拒绝。
3. 核对并查询个人曲库：
   ```powershell
   .\.venv\Scripts\qqm.exe auth status --verify
   .\.venv\Scripts\qqm.exe me info
   .\.venv\Scripts\qqm.exe me playlists --kind all --limit 50
   .\.venv\Scripts\qqm.exe me likes --limit 30 --page 1
   ```

- `qqm auth login` 将生成二维码与轮询合为一条命令，可在另一窗口打开默认 PNG 或事先通过 `--out` 指定的路径。分步形式（`qr-start` + `qr-poll`）会立即返回二维码路径，更适合 Agent 交接。
- 任意 `auth` 命令均可先加 `--dry-run` 预览。
- 凭据使用 **Windows DPAPI** 按当前 Windows 用户逐字段加密，提交时成组切换。`auth status` 仅读取文件结构，`--verify` 才请求在线校验。
- `auth logout` 会清理本地加密字段、待扫码会话与全部 `auth:` 缓存；加 `--remote` 会额外向远端发送注销请求并报告状态。
- `search`、`song`、`chart` 与 `playlist show` 会优先使用有效本地凭据，未登录时查公开曲库；公开查询遇到已确认失效的凭据可自动走一次匿名分支。安全验证、限流与个人接口保持原错误码。
- 仅在本人授权的私聊或本机流程中交换扫码图片与个人歌单。

---

## 制片室配乐参考

```powershell
.\.venv\Scripts\qqm.exe studio brief 0039MnYb0qxYhV --with-lyrics --with-comments --out music_brief.json
.\.venv\Scripts\qqm.exe studio playlist-brief <playlist_id> --limit 20 --out playlist_brief.json
.\.venv\Scripts\qqm.exe studio trends --charts 26,62,27 --limit 5 --out music_trends.json
.\.venv\Scripts\qqm.exe studio chorus 0039MnYb0qxYhV
```

- 支持 `--out` 的三个命令会将格式化 JSON 写入目标文件（扩展名须为 `.json`），`stdout` 仍输出单行信封，`meta.output_path` 指向写入路径。加 `--dry-run` 仅返回计划。
- `pacing_hints` 提供歌词时间戳密度与首尾时间线索，`safe_bgm_strategy` 提供双轨候选策略：
  - **轨 A（免版税）**：生成 Freesound CC0 英文检索词，并尝试读取 `%USERPROFILE%\.dsh\one-click-video\bgm\manifest.json` 中明确标注 CC0 的本地候选（可用 `--local-bgm-manifest` 指定其他 JSON 清单路径；清单缺失时列表为空）。
  - **轨 B（官方曲库）**：提供 `timeline_markers`，便于在 B 站/必剪官方正版曲库中对齐节奏点。
- `mix_reference` 提供旁白避让的参考工作基线。曲库无 BPM 时保留 `null`。
- **授权边界**：所有曲库歌曲统一标记 `rights: "personal_streaming_only"`；参考简报、歌单与趋势固定输出 `source_license: "reference_only"` 与 `publish_allowed: false`。成片用音请使用授权来源实际提供的音源，并按素材记录核对许可。

---

## 常见退出码与错误码

| 退出码 | 类别 | 典型错误码 |
| --- | --- | --- |
| `0` | 成功 | — |
| `1` | 内部错误 | `INTERNAL_ERROR` |
| `2` | 参数或引擎冲突错误 | `INVALID_ARGUMENT`、`ENGINE_NOT_FOUND`、`ENGINE_CONFLICT` |
| `3` | 目标未找到、有歧义或引擎不支持 | `TRACK_NOT_FOUND`、`TRACK_SELECTION_REQUIRED`、`LYRIC_UNAVAILABLE`、`ENGINE_UNSUPPORTED` |
| `4` | 认证或验证问题 | `AUTH_REQUIRED`、`AUTH_SESSION_CHANGED`、`AUTH_QR_NOT_PENDING`、`AUTH_REFRESH_FAILED` |
| `5` | 限流 | `RATE_LIMITED`（等待 `error.details.retry_after_seconds` 后重试） |
| `6` | 网络或上游异常 | `NETWORK_UNAVAILABLE`、`UPSTREAM_TIMEOUT`、`UPSTREAM_ERROR`、`UPSTREAM_SCHEMA_CHANGED` |
| `7` | 本地存储或文件错误 | `MEMORY_UNAVAILABLE`、`CACHE_UNAVAILABLE`、`AUTH_STORAGE_UNAVAILABLE`、`AUTH_STORAGE_ERROR`、`MANIFEST_INVALID`、`OUTPUT_EXISTS` |
| `8` | 播放器、桌面端或引擎状态错误 | `SMTC_UNAVAILABLE`、`PLAYER_NOT_INSTALLED`、`PLAYER_NOT_RUNNING`、`PLAYER_NO_SESSION`、`DESKTOP_UNAVAILABLE`、`DESKTOP_TARGET_NOT_FOUND`、`DESKTOP_TARGET_AMBIGUOUS`、`DESKTOP_PLAYBACK_UNCONFIRMED`、`DESKTOP_BUSY`、`ENGINE_UNAVAILABLE`、`ENGINE_DEMO_BLOCKED` |
| `130` | 已取消 | `CANCELLED` |
