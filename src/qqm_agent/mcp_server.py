"""Zero-dependency Model Context Protocol (MCP) stdio server for cross-harness integration.

By default the companion database is read-only. Catalog lookups still use the
regular network cache and pacing. Saving discoveries and feedback requires
`--allow-feedback`. Desktop control requires `--allow-desktop-control`.
"""

import argparse
import asyncio
import io
import json
import sys
from contextlib import redirect_stderr, redirect_stdout

from . import __version__, player
from .auth import AuthStore
from .catalog import Catalog
from .companion import actions as companion_actions
from .companion.discover import LANES, discover, list_shelf
from .companion.memory import Memory
from .companion.taste import build
from .contract import DESKTOP_ROUTE
from .engines import EngineService, default_registry, guard_real_playback, playback_mutex
from .errors import CliError
from .storage import CatalogCache, auth_cache_path, cache_path
from .tracks import RIGHTS, TrackRef, clean_query, track_ref, valid_mid

SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL = "2025-03-26"
SERVER_INSTRUCTIONS = (
    "音乐陪听 MCP 适配层。沿用当前对话的身份与称呼。选曲理由是参考文案，按当前对话风格表达，不把预置偏好说成自己的经历。所有曲库元数据均为 personal_streaming_only，不下载或解密付费音源；"
    "听歌画像仅返回聚合统计与演进线索，不含逐条私密备注；聊天时基于客观证据温和交流，不凭歌名或深夜听歌断定心情。"
)


def _catalog() -> Catalog:
    return Catalog(
        CatalogCache(cache_path()),
        auth=AuthStore(),
        auth_cache=CatalogCache(auth_cache_path()),
    )


def _excerpt_lrc(lrc: str, max_lines: int = 12) -> tuple[str, bool]:
    lines = [line.strip() for line in (lrc or "").splitlines() if line.strip().startswith("[")]
    timed = [line for line in lines if len(line) > 4 and line[1:3].isdigit()]
    chosen = timed or lines
    return "\n".join(chosen[:max_lines]), len(chosen) > max_lines


def _checked_arguments(schema: dict, arguments: dict | None) -> dict:
    """Check the flat tool schemas before a typo can turn a preview into an action."""
    args = {} if arguments is None else arguments
    fields = schema["properties"]
    if not isinstance(args, dict) or args.keys() - fields.keys():
        raise CliError("INVALID_ARGUMENT", message="工具参数须为对象，且只能包含已声明的字段")
    if any(key not in args for key in schema.get("required", ())):
        raise CliError("INVALID_ARGUMENT", message="缺少必填工具参数")
    types = {"boolean": bool, "integer": int, "string": str}
    for key, value in args.items():
        field = fields[key]
        if type(value) is not types[field["type"]] or ("enum" in field and value not in field["enum"]):
            raise CliError("INVALID_ARGUMENT", message=f"{key} 的类型或取值不符合工具声明")
        if field["type"] == "integer" and not field.get("minimum", value) <= value <= field.get("maximum", value):
            raise CliError("INVALID_ARGUMENT", message=f"{key} 超出工具声明的范围")
    return args


class CompanionMcpServer:
    def __init__(
        self,
        *,
        allow_feedback: bool = False,
        allow_desktop_control: bool = False,
        memory_factory=Memory,
        catalog_factory=_catalog,
        engine_service_factory=None,
    ):
        self.allow_feedback = bool(allow_feedback)
        self.allow_desktop_control = bool(allow_desktop_control)
        self.memory_factory = memory_factory
        self.catalog_factory = catalog_factory
        self._engine_service_factory = engine_service_factory

    def _engine_service(self) -> EngineService:
        if self._engine_service_factory is not None:
            return self._engine_service_factory()
        return EngineService(default_registry())

    def capabilities_summary(self) -> dict:
        engines = self._engine_service().list_engines()
        return {
            "transport": "stdio",
            "protocol_versions": list(SUPPORTED_PROTOCOLS),
            "version": __version__,
            "allow_feedback": self.allow_feedback,
            "allow_desktop_control": self.allow_desktop_control,
            "default_engine": engines["default_engine"],
            "engines": engines["engines"],
            "tools": [tool["name"] for tool in self.tool_definitions()],
            "resources": [res["uri"] for res in self.resource_definitions()],
            "rights": RIGHTS,
        }

    def tool_definitions(self) -> list[dict]:
        tools = [
            {
                "name": "qqm_companion_report",
                "description": "只读获取本机个人听歌画像、近七日回顾与品味演进轨迹（自动排除工作选曲，不含逐条历史与私人备注）。",
                "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
            },
            {
                "name": "qqm_companion_pick",
                "description": "只读从成长唱片架推荐一首歌（含选曲理由与契机，不控播）。",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "offset": {"type": "integer", "minimum": 0, "maximum": 10000, "default": 0, "description": "换一首序号"},
                    },
                    "additionalProperties": False,
                },
            },
            {
                "name": "qqm_companion_discover",
                "description": (
                    "按唱片架偏好、近期口味或尝鲜方向发现新歌。会查询 QQ 音乐榜单，可能按常听歌手搜索，离线回退到唱片架。"
                    + ("候选会写入本机，便于后续反馈。" if self.allow_feedback else "本次候选不会写入陪听记忆。")
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "lane": {"type": "string", "enum": list(LANES), "default": "auto"},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 12, "default": 6},
                        "refresh": {"type": "boolean", "default": False, "description": "换一批并降权近期已展示曲目"},
                    },
                    "additionalProperties": False,
                },
            },
            {
                "name": "qqm_companion_shelf",
                "description": "只读查看完整唱片架（初始 8 首 + 共同陪听安利收录 + 发现共鸣收录）及成长摘要。",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "include_passed": {"type": "boolean", "default": False},
                    },
                    "additionalProperties": False,
                },
            },
            {
                "name": "qqm_player_now",
                "description": "只读查看当前音乐引擎（默认 QQ 音乐）的在播曲目、状态和进度。",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "engine": {"type": "string", "description": "可选音乐引擎标识（如 qqmusic、demo、reader）"},
                    },
                    "additionalProperties": False,
                },
            },
            {
                "name": "qqm_engine_status",
                "description": "只读查看已注册的音乐引擎、当前引擎运行状态以及在当前授权下的有效能力交集。",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "engine": {"type": "string", "description": "可选音乐引擎标识（默认按已配置的真实引擎）"},
                    },
                    "additionalProperties": False,
                },
            },
            {
                "name": "qqm_song_lookup",
                "description": "只读查询 QQ 音乐公开曲库（搜歌、单曲详情、明文歌词节选、前 3 条热评、榜单分类与榜单曲目）。",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["search", "info", "lyric", "comments", "chart_list", "chart_show"]},
                        "query": {"type": "string", "description": "搜歌关键词（action=search 时必填）"},
                        "track": {"type": "string", "description": "歌曲数字 ID、14 位 MID 或 <engine>:<kind>:<id>（info/lyric/comments 时必填）"},
                        "chart_id": {"type": "integer", "minimum": 1, "maximum": 2**31 - 1, "description": "榜单 ID（action=chart_show 时必填）"},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
                        "engine": {"type": "string", "description": "可选音乐引擎标识（如 qqmusic、demo、reader）"},
                    },
                    "required": ["action"],
                    "additionalProperties": False,
                },
            },
        ]
        if self.allow_feedback:
            tools.append({
                "name": "qqm_companion_react",
                "description": "记录用户明确的音乐反馈（like/pass/reset/offer）。省略 mid 时作用于当前桌面在播曲目，指定 mid 时限唱片架、本地收藏或已发现新歌。仅写本机，不改动 QQ 音乐云端。",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["like", "pass", "reset", "offer"]},
                        "mid": {"type": "string", "description": "14 位歌曲 MID（可选）"},
                    },
                    "required": ["action"],
                    "additionalProperties": False,
                },
            })
        if self.allow_desktop_control:
            tools.append({
                "name": "qqm_player_control",
                "description": "控制本机 QQ 音乐桌面端（pause/toggle/next/prev/resume/play_track/play_playlist/open_link），默认后台静默点播不抢前台。仅在用户明确要求发声或切歌时调用，可先用 dry_run 预览。",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "enum": ["resume", "pause", "toggle", "next", "prev", "play_track", "play_playlist", "open_link"]},
                        "mid": {"type": "string", "description": "play_track 或 open_link 的 14 位歌曲 MID 或 <engine>:<kind>:<id>"},
                        "playlist_id": {"type": "string", "description": "play_playlist 的正整数歌单 ID 字符串"},
                        "dry_run": {"type": "boolean", "default": False},
                        "engine": {"type": "string", "description": "可选音乐引擎标识（如 qqmusic、demo、reader）"},
                    },
                    "required": ["action"],
                    "additionalProperties": False,
                },
            })
        return tools

    def resource_definitions(self) -> list[dict]:
        return [
            {
                "uri": "xiya://companion/report",
                "name": "听歌画像与品味演进",
                "description": "本机个人听歌统计、七日回顾与品味演进摘要（不含逐条记录与私人备注）。",
                "mimeType": "application/json",
            },
            {
                "uri": "xiya://companion/shelf",
                "name": "成长唱片架",
                "description": "初始唱片架与成长收录清单。",
                "mimeType": "application/json",
            },
            {
                "uri": "xiya://player/now",
                "name": "QQ 音乐在播快照",
                "description": "Windows SMTC 当前 QQ 音乐在播曲目与进度。",
                "mimeType": "application/json",
            },
            {
                "uri": "xiya://harness/capabilities",
                "name": "跨 Harness 能力声明",
                "description": "当前 MCP 实例的权限分级、已注册工具和资源清单。",
                "mimeType": "application/json",
            },
        ]

    async def call_tool(self, name: str, arguments: dict | None) -> tuple[dict, bool]:
        tool = next((t for t in self.tool_definitions() if t["name"] == name), None)
        if tool is None:
            raise CliError("INVALID_ARGUMENT", message=f"工具 {name} 未启用或不存在")
        args = _checked_arguments(tool["inputSchema"], arguments)

        memory = self.memory_factory()
        if name == "qqm_companion_report":
            plays, choices, discoveries = memory.read_all()
            report, _, _ = build(plays, choices, memory.clock(), discoveries)
            return report, False

        if name == "qqm_companion_pick":
            offset = args.get("offset", 0)
            plays, choices, discoveries = memory.read_all()
            _, picks, _ = build(plays, choices, memory.clock(), discoveries)
            return {"song": picks[offset % len(picks)] if picks else None, "available": len(picks)}, False

        if name == "qqm_companion_discover":
            lane = args.get("lane", "auto")
            limit = args.get("limit", 6)
            data = await discover(memory, self.catalog_factory(), lane=lane, limit=limit,
                                  refresh=args.get("refresh", False), persist=self.allow_feedback)
            return data, False

        if name == "qqm_companion_shelf":
            return list_shelf(memory, include_passed=args.get("include_passed", False)), False

        if name == "qqm_player_now":
            engine_id = args.get("engine")
            if engine_id and engine_id.strip().lower() != "qqmusic":
                state = await self._engine_service().now(engine_id)
            else:
                state = await player.now()
            # Omit machine-specific AUMID from model context.
            sanitized = {k: v for k, v in state.items() if k != "source_app_user_model_id"}
            return sanitized, False

        if name == "qqm_engine_status":
            service = self._engine_service()
            engine_id = args.get("engine")
            caps = await service.capabilities(
                engine_id,
                allow_feedback=self.allow_feedback,
                allow_desktop_control=self.allow_desktop_control,
            )
            listing = service.list_engines()
            return {**caps, "default_engine": listing["default_engine"], "engines": listing["engines"]}, False

        if name == "qqm_song_lookup":
            return await self._song_lookup(args), False

        if name == "qqm_companion_react":
            action = args.get("action")
            mid = args.get("mid")
            if mid is not None and not valid_mid(mid):
                raise CliError("INVALID_ARGUMENT", message="歌曲 MID 格式无效")
            return await companion_actions.react(memory, action, mid), False

        if name == "qqm_player_control":
            return await self._player_control(args), False

        raise CliError("INVALID_ARGUMENT", message="未知工具")

    async def _song_lookup(self, args: dict) -> dict:
        action = args.get("action")
        limit = args.get("limit", 8)
        engine_id = args.get("engine")
        if engine_id and engine_id.strip().lower() != "qqmusic":
            service = self._engine_service()
            if action == "search":
                data, _ = await service.search(str(args.get("query") or ""), kind="song", limit=limit, engine_id=engine_id)
                return data
            if action == "info":
                data, _ = await service.song_info(str(args.get("track") or ""), engine_id=engine_id)
                return data
            if action == "lyric":
                data, _ = await service.song_lyric(str(args.get("track") or ""), engine_id=engine_id)
                return data
            if action == "comments":
                data, _ = await service.song_comments(str(args.get("track") or ""), engine_id=engine_id)
                return data
            service._require_capability(service.resolve_engine(engine_id), "catalog.charts")
        catalog = self.catalog_factory()
        if action == "search":
            query = clean_query(str(args.get("query") or ""))
            data, _ = await catalog.get("search", "song", query, limit)
            return data
        if action == "chart_list":
            data, _ = await catalog.get("chart.list")
            return data
        if action == "chart_show":
            chart_id = args.get("chart_id")
            if type(chart_id) is not int or not 1 <= chart_id < 2**31:
                raise CliError("INVALID_ARGUMENT", message="chart_id 须为正整数")
            data, _ = await catalog.get("chart.show", chart_id, limit)
            return data
        if action in ("info", "lyric", "comments"):
            raw_track = str(args.get("track") or "").strip()
            ref = track_ref(raw_track)
            if action == "info":
                data, _ = await catalog.get("info", ref)
                return data
            if action == "lyric":
                data, _ = await catalog.get("lyric", ref)
                excerpt, truncated = _excerpt_lrc(data.get("lrc", ""))
                return {"track_ref": data["track_ref"], "excerpt": excerpt, "truncated": truncated, "rights": RIGHTS}
            song_id = ref.value if ref.kind == "id" else int((await catalog.get("info", ref))[0]["songid"])
            data, _ = await catalog.get("comments", song_id)
            return {"songid": data["songid"], "items": data["items"][:3], "has_more": data["has_more"], "rights": RIGHTS}
        raise CliError("INVALID_ARGUMENT", message="不支持的查歌动作")

    async def _player_control(self, args: dict) -> dict:
        action = args.get("action")
        dry_run = args.get("dry_run", False)
        mid = args.get("mid")
        engine_id = args.get("engine")
        if engine_id and engine_id.strip().lower() != "qqmusic":
            service = self._engine_service()
            if action in ("resume", "pause", "toggle", "next", "prev"):
                ctrl_action = "play" if action == "resume" else action
                return await service.control(ctrl_action, engine_id=engine_id, dry_run=dry_run)
            if action == "play_track":
                if not isinstance(mid, str) or not mid.strip():
                    raise CliError("INVALID_ARGUMENT", message="play_track 需要曲目引用")
                return await service.play(mid, engine_id=engine_id, dry_run=dry_run)
            if action == "play_playlist":
                raw_pid = str(args.get("playlist_id") or "").strip()
                return await service.play_playlist(raw_pid, engine_id=engine_id, dry_run=dry_run)
            if action == "open_link":
                service._require_capability(service.resolve_engine(engine_id), "catalog.link")
                data, _ = await service.song_link(str(mid or ""), engine_id=engine_id)
                return data
        if action in ("resume", "pause", "toggle", "next", "prev"):
            smtc_action = "play" if action == "resume" else action
            if dry_run:
                return {"planned": True, "action": smtc_action, "route": "smtc"}
            guard_real_playback(engine_id="qqmusic")
            with playback_mutex("qqmusic"):
                return await player.control(smtc_action)
        if action == "play_playlist":
            raw_pid = args.get("playlist_id", "").strip()
            if not raw_pid.isascii() or not raw_pid.isdecimal() or len(raw_pid) > 19:
                raise CliError("INVALID_ARGUMENT", message="play_playlist 需要正整数字符串 playlist_id")
            pid = int(raw_pid)
            if not 0 < pid < 2**63:
                raise CliError("INVALID_ARGUMENT", message="playlist_id 超出有效范围")
            if dry_run:
                return {"planned": True, "action": action, "playlist_id": str(pid), "route": DESKTOP_ROUTE}
            guard_real_playback(engine_id="qqmusic")
            catalog = self.catalog_factory()
            item, _ = await catalog.get("playlist.show", pid, 50, 1)
            if item["playlist"]["playlist_id"] != str(pid):
                raise CliError("DESKTOP_TARGET_NOT_FOUND", message="曲库返回的歌单 ID 与指定目标不一致")
            with playback_mutex("qqmusic"):
                return await self._run_desktop_play("play_playlist", item)
        if action in ("play_track", "open_link"):
            if not valid_mid(mid):
                raise CliError("INVALID_ARGUMENT", message=f"{action} 需要有效的 14 位歌曲 MID")
            if dry_run:
                return {
                    "planned": True,
                    "action": action,
                    "mid": mid,
                    "route": DESKTOP_ROUTE if action == "play_track" else "qqmusic_official_page",
                }
            if action == "open_link":
                return player.track_handoff(mid, open_link=True)
            guard_real_playback(engine_id="qqmusic")
            catalog = self.catalog_factory()
            info, _ = await catalog.get("info", TrackRef("mid", mid))
            if info["songmid"] != mid:
                raise CliError("DESKTOP_TARGET_NOT_FOUND")
            with playback_mutex("qqmusic"):
                return await self._run_desktop_play("play_track", info)
        raise CliError("INVALID_ARGUMENT", message="不支持的播放器动作")

    @staticmethod
    async def _run_desktop_play(fn_name: str, payload: dict) -> dict:
        try:
            import comtypes
            from . import desktop
        except ImportError:
            raise CliError("DESKTOP_UNAVAILABLE") from None
        fn = getattr(desktop, fn_name, None)
        if not callable(fn):
            raise CliError("DESKTOP_UNAVAILABLE")
        com_inited = False
        try:
            comtypes.CoInitialize()
            com_inited = True
        except OSError:
            pass
        try:
            result = await fn(payload)
        finally:
            if com_inited:
                comtypes.CoUninitialize()
        if (not isinstance(result, dict) or result.get("status") != "playing_verified"
                or result.get("played") is not True or result.get("route") != DESKTOP_ROUTE):
            raise CliError("DESKTOP_PLAYBACK_UNCONFIRMED")
        return result

    async def read_resource(self, uri: str) -> dict:
        memory = self.memory_factory()
        if uri == "xiya://companion/report":
            plays, choices, discoveries = memory.read_all()
            payload, _, _ = build(plays, choices, memory.clock(), discoveries)
        elif uri == "xiya://companion/shelf":
            payload = list_shelf(memory, include_passed=False)
        elif uri == "xiya://player/now":
            try:
                state = await player.now()
                payload = {k: v for k, v in state.items() if k != "source_app_user_model_id"}
            except CliError as exc:
                payload = {"status": "unavailable", "code": exc.code, "message": exc.message}
        elif uri == "xiya://harness/capabilities":
            payload = self.capabilities_summary()
        else:
            raise CliError("INVALID_ARGUMENT", message=f"未知资源 URI：{uri}")
        return {
            "contents": [{
                "uri": uri,
                "mimeType": "application/json",
                "text": json.dumps(payload, ensure_ascii=False),
            }]
        }

    async def handle_message(self, message: dict) -> dict | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or "method" not in message:
            return {
                "jsonrpc": "2.0",
                "id": message.get("id") if isinstance(message, dict) else None,
                "error": {"code": -32600, "message": "Invalid JSON-RPC 2.0 request"},
            }
        method = message["method"]
        req_id = message.get("id")
        params = message.get("params") or {}

        # Notifications have no id and must not produce a response.
        if req_id is None:
            return None

        try:
            if method == "initialize":
                requested = params.get("protocolVersion") if isinstance(params, dict) else None
                protocol = requested if requested in SUPPORTED_PROTOCOLS else DEFAULT_PROTOCOL
                result = {
                    "protocolVersion": protocol,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False},
                    },
                    "serverInfo": {"name": "qqmusic-agent", "version": __version__},
                    "instructions": SERVER_INSTRUCTIONS,
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self.tool_definitions()}
            elif method == "tools/call":
                tool_name = params.get("name") if isinstance(params, dict) else None
                tool_args = params.get("arguments") if isinstance(params, dict) else {}
                try:
                    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                        payload, is_err = await self.call_tool(str(tool_name or ""), tool_args)
                    result = {
                        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                        "structuredContent": payload,
                        "isError": is_err,
                    }
                except CliError as exc:
                    err_payload = exc.as_json()
                    result = {
                        "content": [{"type": "text", "text": json.dumps(err_payload, ensure_ascii=False)}],
                        "structuredContent": err_payload,
                        "isError": True,
                    }
            elif method == "resources/list":
                result = {"resources": self.resource_definitions()}
            elif method == "resources/read":
                uri = params.get("uri") if isinstance(params, dict) else ""
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    result = await self.read_resource(str(uri or ""))
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Method not found: {method}"},
                }
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except CliError as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": exc.message, "data": exc.as_json()["error"]},
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32603, "message": f"Internal error: {type(exc).__name__}"},
            }


def _read_frame(stream) -> tuple[bytes | None, str]:
    """Return one frame. Only end of stream is None, even when the JSON value is null."""
    while True:
        line = stream.readline()
        if not line:
            return None, "ndjson"
        stripped = line.strip()
        if not stripped:
            continue
        if not stripped.lower().startswith((b"content-length:", b"content-type:")):
            return stripped, "ndjson"
        # Header-based framing (LSP / legacy MCP stdio).
        headers = {}
        current = line
        while current and current.strip():
            key, sep, value = current.decode("ascii", errors="ignore").partition(":")
            if sep:
                headers[key.strip().lower()] = value.strip()
            current = stream.readline()
        length = int(headers.get("content-length", "0"))
        if not 0 < length <= 4 * 1024 * 1024:
            raise ValueError("Invalid frame size")
        body = stream.read(length)
        return body if len(body) == length else b"", "lsp"


def _write_framed_message(stream, payload: dict, mode: str) -> None:
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "backslashreplace")
    if mode == "lsp":
        header = f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii")
        stream.write(header + encoded)
    else:
        stream.write(encoded + b"\n")
    stream.flush()


def serve(
    *,
    allow_feedback: bool = False,
    allow_desktop_control: bool = False,
    stdin=None,
    stdout=None,
    server: CompanionMcpServer | None = None,
) -> int:
    in_stream = stdin or sys.stdin.buffer
    out_stream = stdout or sys.stdout.buffer
    mcp = server or CompanionMcpServer(
        allow_feedback=allow_feedback,
        allow_desktop_control=allow_desktop_control,
    )
    loop = asyncio.new_event_loop()
    try:
        while True:
            mode = "ndjson"
            try:
                frame, mode = _read_frame(in_stream)
                if frame is None:
                    break
                message = json.loads(frame.decode("utf-8"))
            except (ValueError, RecursionError):
                _write_framed_message(
                    out_stream,
                    {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
                    mode,
                )
                continue
            response = loop.run_until_complete(mcp.handle_message(message))
            if response is not None:
                _write_framed_message(out_stream, response, mode)
    except KeyboardInterrupt:
        pass
    finally:
        loop.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qqm-mcp", description="音乐助手 MCP stdio 服务")
    parser.add_argument("--allow-feedback", action="store_true", help="允许写入本机音乐反馈和新歌发现记录")
    parser.add_argument("--allow-desktop-control", action="store_true", help="显式开启桌面控播工具")
    args = parser.parse_args(argv)
    return serve(allow_feedback=args.allow_feedback, allow_desktop_control=args.allow_desktop_control)


if __name__ == "__main__":
    raise SystemExit(main())
