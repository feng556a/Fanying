# 多音乐引擎架构与开发指南（`qqm_agent` v0.5.1）

从核心层开始，`qqm_agent` 将**曲目身份、曲库查询、账号收藏、播放控制**抽象为版本化接口（`src/qqm_agent/engines/`），供单窗口桌面客户端、CLI 与 MCP 共享。

- 首发真实引擎：**`qqmusic`**（QQ 音乐曲库、个人扫码与 Windows SMTC / UIA 桌面控播）。
- 内置本地引擎：**`local`**（本地音频目录与 Windows MCI 独立播放，需桌面端运行，引用格式 `local:track:<64位hex>`）。
- 内置离线引擎：**`demo`**（无声虚构曲库与内存模拟播放，不访问网络、真实账号或外部播放器，且禁止设为全局默认引擎）。
- 内置只读测试适配器：**`reader`**（仅声明 `playback.now`，用于验证最小能力引擎接入，不作为正式音乐平台）。

---

## 1. 曲目与歌单引用格式

统一外部引用采用 `<engine>:<kind>:<id>`，解析器**仅拆分前两个冒号**，原生 ID 允许保留冒号等字符：

| 示例 | 解析结果 | 说明 |
| --- | --- | --- |
| `qqmusic:mid:0039MnYb0qxYhV` | `engine="qqmusic", kind="mid", id="0039MnYb0qxYhV"` | 规范 QQ 音乐曲目引用 |
| `0039MnYb0qxYhV` / `mid:0039MnYb0qxYhV` | `engine="qqmusic", kind="mid", ...` | 兼容旧裸 MID / `mid:` 写法 |
| `97773` / `id:97773` | `engine="qqmusic", kind="id", id="97773"` | 兼容旧数字 ID 写法 |
| `demo:track:demo-0` | `engine="demo", kind="track", id="demo-0"` | 离线演示曲目 |
| `local:track:<64位hex>` | `engine="local", kind="track", id="<64位hex>"` | 本地音乐引擎曲目引用 |
| `qqmusic:playlist:123456` | `EnginePlaylistRef("qqmusic", "123456")` | 规范歌单引用 |

若曲目引用中的 `<engine>` 与命令行/工具的 `--engine` 冲突，核心会在访问适配器前直接返回 `ENGINE_CONFLICT`。

---

## 2. 引擎接口与两步生命周期

所有适配器继承 `qqm_agent.engines.MusicEngine`（当前 `ENGINE_API_VERSION = 1`）：

1. **静态声明 `describe() -> EngineDescriptor`**：注册阶段调用。严禁联网、读取凭据或启动外部程序。
2. **运行时探测 `async probe() -> EngineProbe`**：用户或调用方选中该引擎查询状态时调用，返回 `state`（`ready` / `degraded` / `unavailable` / `offline_demo`）与当前实际可用的 `available` 能力列表。

### 标准能力声明（`CAPABILITIES`）

| 分类 | 能力标识 | 对应方法 |
| --- | --- | --- |
| 曲库 | `catalog.search`, `catalog.info`, `catalog.lyric`, `catalog.comments`, `catalog.charts`, `catalog.discover`, `catalog.link` | `search` / `song_info` / `song_lyric` / `song_comments` / `song_link` |
| 账号与个人库 | `account.auth`, `library.playlists`, `library.likes` | 独立按需实现 |
| 播放与在播 | `playback.now`, `playback.control`, `playback.launch`, `playback.play_track`, `playback.play_playlist` | `now` / `control` / `launch` / `play_track` / `play_playlist` |

`EngineService` 在调用适配器之前先校验 `capabilities`；未声明的能力直接返回 `ENGINE_UNSUPPORTED`，不会误触发 QQ 音乐逻辑。

### 能力交集（桌面 / CLI / MCP 统一口径）

`await EngineService.capabilities(engine_id, allow_feedback=..., allow_desktop_control=...)` 返回三层交集：
- `declared`：引擎静态声明的能力
- `available`：运行时探测可用的能力
- `authorized`：当前调用方授权允许的能力
- `effective`：三者交集（`reasons` 中区分 `not_authorized` 与引擎运行时原因）

---

## 3. 编写一个新引擎的最小示例

```python
from qqm_agent.engines import EngineDescriptor, EngineProbe, EngineRegistry, MusicEngine

class MyReadOnlyEngine(MusicEngine):
    def describe(self) -> EngineDescriptor:
        return EngineDescriptor(
            id="my_engine",
            name="我的音乐源",
            capabilities=("playback.now",),
        )

    async def probe(self) -> EngineProbe:
        return EngineProbe(engine="my_engine", state="ready", available=("playback.now",))

    async def now(self) -> dict:
        return {"engine": "my_engine", "ref": None, "status": "playing", "title": "示例曲目", "artist": "示例歌手", "controls": {}}

registry = EngineRegistry()
registry.register(MyReadOnlyEngine())
```

注册表会自动拒绝重复 `id`、不兼容的 `api_version` 与未定义的 `capabilities`。

---

## 4. 数据兼容与隔离边界

- **听歌记忆迁移（`companion/memory.py`）**：保留既有 `plays`、`choices`、`discoveries` 表结构与 `key`/`mid` 列；首次写迁移升级至 `user_version = 2` 前自动生成同目录 `.v1.bak` 备份，新增 `track_refs(track_key, engine, kind, native_id, scope, created_at)` 映射表并幂等回填已有的合法 QQ MID，不联网猜测缺失来源。同时启用 SQLite WAL 模式以支持桌面端与无窗口 CLI 并发访问。
- **缓存与限流隔离（`storage.py`）**：`CatalogCache(..., namespace="<engine>")` 为不同引擎隔离响应缓存键与请求/冷却限流槽位，避免单一上游冷却误伤其他引擎。
- **演示隔离与跨进程互斥（`engines/guard.py`）**：`demo` 始终只操作虚构示例数据，播放控制恒返回 `played: false` 与 `demo: true`，且不能通过 `qqm engine use` 保存为全局默认引擎。桌面端进入离线演示时使用 `with desktop_demo_guard():` 写入 `%LOCALAPPDATA%\qqmusic-agent\demo-session.lock`（退出自动释放，并校验 PID 存活防止崩溃残留），期间外部 CLI / MCP 的真实播放控制统一返回 `ENGINE_DEMO_BLOCKED`，只读查询与演示会话不受影响。同一引擎的写播控操作通过 `playback_mutex(engine_id)` 实现跨进程互斥，冲突时返回 `DESKTOP_BUSY`。
