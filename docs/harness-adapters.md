# 音乐陪听 · 跨 Harness 插件适配

各宿主可复用同一套本地核心（`qqm_agent` v0.5.1）与本机 SQLite 记忆。MCP 提供工具和资源；对话框旁的固定栏需要宿主提供可挂载的界面位置。日常使用见 [陪听使用与插件接入](companion.md)，完整 CLI 命令见 [CLI 完整参考](cli.md)。

---

## 帆影陪听栏

把 `src/qqm_agent/companion/web/` 中的 `xiya-dock.js`、`xiya-dock.css`、`tide.svg` 一起放到宿主能加载的同一目录。加载普通脚本后，将 `<xiya-dock>` 放在与输入框一起固定的工具行。组件宽度上限为 `376 px`，高 `42 px`，卡片向上展开。父容器需允许溢出，必要时用 `--dock-space-above` 限制卡片高度。深色主题用 `theme="dark"`。

```html
<script src="./xiya-dock.js"></script>
<xiya-dock></xiya-dock>
<script>
  const dock = document.querySelector('xiya-dock')
  dock.companion = {id: 'demo-thread', name: '小岛', mode: 'chat'}
  dock.track = {key: 'demo-track', title: '晴天', artist: '周杰伦',
    evidence: '来自示例唱片架 · 《叶惠美》', playing: true, elapsed: 103, duration: 269}
  dock.setComment({agentId: 'demo-thread', trackKey: 'demo-track', text: '来数数前奏那几拍？'})
</script>
```

切换对话时，先设置 `companion`，再更新 `track`。给每个会话中的 AI 使用唯一的非敏感字符串 ID。昵称优先用用户指定的 `alias`，其次为当前 AI 的 `name`，无名称时显示「一起听」。避免从窗口标题、模型型号推断人格。切换会清除旧短评，异步返回时把请求发起时的 ID 和曲目标识交给 `setComment`，不匹配会返回 `false`。进度用 `dock.updateTime(已播秒数, 总秒数)`。

| 模式 | 卡片行为 |
| --- | --- |
| `chat` 陪聊 | 显示宿主提供的短评，没有时显示选曲依据。支持选歌。宿主支持草稿时可传 `canDiscuss: true` 开启「聊聊这首」。 |
| `brief` 简洁 | 显示依据和「换首推荐」，隐藏对话入口。 |
| `quiet` 安静 | 隐藏短评和互动，保留播放控件与进度。 |

- `xiya-preferences` 的 `detail` 包含 `agentId, alias, mode`。组件不写磁盘，宿主可按用户与 AI 分开保存和恢复界面偏好。「跟随当前 AI」清空昵称并恢复陪聊。
- `xiya-action` 的 `detail` 包含 `agentId, trackKey, mode, action`。宿主分别处理 `play / pause / prev / next / heart / pick / discuss`。选歌只请求推荐，聊歌只起草，不自动发送或控播。宿主自行校验会话、权限和曲目，不覆盖已有草稿。交互示例在完整源码包的 `docs/xiya-dock-preview.html`。
- 名称和模式不划分音乐数据库。同一 Windows 用户的陪听室仍共用本机听歌记录与唱片架。`xiya` 通道、资源 URI、元素名和事件名为兼容标识。
- 有 Node、`playwright-core` 和 Edge 的开发环境可在仓库根目录运行 `node tests/dock-browser.cjs`，可用 `CHROMIUM_PATH` 指定其他 Chromium 浏览器。

---

## 分层架构

```text
                   ┌──────────────────────────────────────────┐
                   │   独立核心层 (qqm_agent v0.5.1)          │
                   │  • companion/memory.py  本地 SQLite 记忆  │
                   │  • companion/taste.py   画像与品味演进    │
                   │  • companion/discover.py 三动机新歌发现   │
                   │  • catalog.py / player.py / desktop.py   │
                   └────────────────────┬─────────────────────┘
                                        │
        ┌───────────────────────────────┼──────────────────────────────┐
        ▼                               ▼                              ▼
  [1] 标准 MCP Server          [2] 嵌入式本地面板 / Bridge      [3] CLI & 专属插件
  qqm mcp (stdio JSON-RPC)     python -m qqm_agent.companion    qqm <subcmd> (单行 JSON)
  适配 DSH / Claude Code /     --embed --no-browser             Aurabot qq-music v0.3.1
  Antigravity / Cursor / ...   适配 Electron / WebView / 侧栏    适配 QQ 私聊与面板
```

---

## 方式一：标准 MCP Server（推荐对接各类 Agent Harness）

`qqm mcp` 提供零外部依赖的 **Model Context Protocol (stdio JSON-RPC 2.0)** 服务，同时兼容换行 JSON（NDJSON）与 `Content-Length` 帧，协议版本支持 `2024-11-05`、`2025-03-26`（默认）、`2025-06-18`。

### 权限分级

默认只读陪听记忆。曲库请求仍会使用本机登录、联网并维护缓存和限流记录。发现新歌可能把常听歌手名作为搜索词提交到 QQ 音乐。工具结果可能进入宿主和模型日志。

| 启动参数 | 额外开放的能力 | 风险与用途 |
| --- | --- | --- |
| 默认无参数 | 仅 7 个只读工具 + 4 个只读资源 | 查画像与演进、唱片架选歌、三动机发现新歌、查看唱片架、查在播、查公开曲库 |
| `--allow-feedback` | 追加 `qqm_companion_react` | 保存发现候选和展示次数，允许记录喜欢、略过、撤销或安利。仅写入本机。 |
| `--allow-desktop-control` | 追加 `qqm_player_control` | 允许控制本机 QQ 音乐（`resume` / `pause` / `toggle` / `next` / `prev` / `play_track` / `play_playlist` / `open_link`，支持 `dry_run` 预览） |

> 默认开放的 7 个只读工具为：`qqm_companion_report`、`qqm_companion_pick`、`qqm_companion_discover`、`qqm_companion_shelf`、`qqm_player_now`、`qqm_engine_status`、`qqm_song_lookup`（其中歌词返回最多 12 行带时间戳节选，热评返回最多 3 条）。`qqm_player_control` 的 `play_track` / `play_playlist` 使用后台窗口消息驱动官方客户端，不主动抢占前台焦点或移动鼠标光标，实际焦点状态记录在响应的 `evidence.foreground_preserved` 中。

在项目根目录可以先运行以下命令核对本次实例将开放的能力，不会阻塞 `stdin`：

```powershell
.\.venv\Scripts\qqm.exe mcp --dry-run
.\.venv\Scripts\qqm.exe mcp --allow-feedback --dry-run
```

### 通用 MCP 客户端配置片段

适用于 DeepSeek Harness（DSH）、Antigravity、Claude Code、Claude Desktop、Cursor、Windsurf 等任意支持 stdio MCP 的 Harness（请将下方 `C:\\path\\to\\qqmusic-agent` 替换为你的本地项目路径）：

```json
{
  "mcpServers": {
    "qqmusic-agent": {
      "command": "C:\\path\\to\\qqmusic-agent\\.venv\\Scripts\\qqm.exe",
      "args": ["mcp"]
    }
  }
}
```

示例使用默认权限。要保存发现候选、写入评价，可在 `args` 中追加 `"--allow-feedback"`。要让宿主操作桌面播放器，另加 `"--allow-desktop-control"`。更改启动参数后重启 MCP 服务。

### 暴露的 MCP Resources

| Resource URI | 内容 |
| --- | --- |
| `xiya://companion/report` | 个人听歌统计、七日回顾与品味演进（不含逐条历史与私人备注） |
| `xiya://companion/shelf` | 成长唱片架（初始 8 首 + 共同安利 + 发现共鸣） |
| `xiya://player/now` | Windows SMTC 当前 QQ 音乐在播快照（已省略本机 AUMID） |
| `xiya://harness/capabilities` | 当前 MCP 实例权限配置、工具与资源声明 |

---

## 方式二：客户端内嵌插件 UI（WebView / iframe / 侧栏）

完整陪听室支持嵌入式模式。在项目根目录运行（可加 `--companion-name "小岛"` 设置本次运行的陪听者名称）：

```powershell
.\.venv\Scripts\python.exe -m qqm_agent.companion `
  --embed --no-browser --idle-seconds 0 --print-ready-json `
  --allow-frame-origin http://127.0.0.1:3000
```

- `--embed`：自动进入紧凑单列布局（隐藏页脚与多余留白，适配 `380px–560px` 侧栏宽度）。
- `--print-ready-json` 会向父进程输出一行 `{ok, host, url, embed, version, demo}`。父宿主读取后将 `url` 加载进受信任的 WebView 或本地 iframe。该地址含访问令牌，请勿记录或转发。
- `--allow-frame-origin`：默认 `frame-ancestors 'none'`，仅在显式提供合法的 `http(s)://127.0.0.1` 或 `localhost` 来源时放行 iframe 嵌入，防止跨站劫持。
- `GET /health`：返回无敏感数据的存活状态、版本号与 `embed` 标记；业务操作均通过带一次性会话令牌（`X-Room`）的 `POST` 完成。

---

## 方式三：通用单行 UTF-8 JSON CLI（任意脚本或轻宿主）

对于不走 MCP 的轻宿主，继续通过 `qqm.exe` 子进程调用：

- `qqm companion report`：听歌画像 + 品味演进（`evolution`）
- `qqm companion pick --offset 0`：唱片架选歌
- `qqm companion discover --lane auto|xiya|bridge|explore --limit 6 [--refresh]`：三动机发现新歌（离线自动回退唱片架）
- `qqm companion shelf [--include-passed]`：查看成长唱片架
- `qqm companion react like|pass|reset|offer [--mid MID]`：记录反馈（支持唱片架、本地收藏与刚发现新歌）

更多命令与参数见 [CLI 完整参考](cli.md)。

---

## 方式四：Aurabot 扩展模块（`aurabot-module/qq-music` v0.3.1）

- 依赖 **qqm v0.5.1** 与 Node.js，通过环境变量 **`QQM_AGENT_ROOT`** 指向包含 `.venv` 的 `qqmusic-agent` 项目根目录。
- `qqm_companion` 支持 `report`、`pick`、`discover`（带 `lane` / `limit` / `refresh`）与 `shelf`。
- `qqm_companion_feedback` 支持对当前曲目或已核对 MID（含新发现曲目）记录反馈。
- 双重开关（`enableCompanion` / `allowCompanionFeedback`）与 `allowDesktopControl` 均保持**默认关闭**，且仅在主人私聊回合开放。
