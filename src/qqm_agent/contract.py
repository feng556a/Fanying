"""Command and response contracts shared by schema and the argument parser."""

import argparse
from dataclasses import dataclass

from .errors import ERRORS, CliError
from .studio_flows import DEFAULT_CHARTS


@dataclass(frozen=True)
class Argument:
    name: str
    about: str
    kind: str = "string"
    optional: bool = False
    default: str | int | bool | None = None
    choices: tuple[str, ...] = ()
    bounds: tuple[int, int] | None = None

    @property
    def flag(self) -> bool:
        return self.name.startswith("--")

    def add_to(self, parser: argparse.ArgumentParser) -> None:
        options = {"help": self.about, "default": self.default}
        if self.kind == "boolean":
            options["action"] = "store_true"
        elif self.kind == "integer":
            options["type"] = int
        if self.choices:
            options["choices"] = self.choices
        if self.optional and not self.flag:
            options["nargs"] = "?"
        parser.add_argument(self.name, **options)

    def describe(self) -> dict:
        spec = {"name": self.name, "type": self.kind, "required": not (self.optional or self.flag), "description": self.about}
        if self.optional or self.flag:
            spec["default"] = self.default
        if self.choices:
            spec["enum"] = self.choices
        if self.bounds:
            spec["minimum"], spec["maximum"] = self.bounds
        return spec


@dataclass(frozen=True)
class Command:
    about: str
    output: str
    args: tuple[Argument, ...] = ()
    effect: str = "read"


REF = Argument("track", "数字歌曲 ID、14 位 MID、id:数字、mid:MID 或 <engine>:<kind>:<id>")
LIMIT = Argument("--limit", "返回条数", "integer", default=10, bounds=(1, 50))
PLAYLIST_ID = Argument("playlist_id", "正整数歌单 ID", "integer", bounds=(1, 2**63 - 1))
DESKTOP_ROUTE = "qqmusic_desktop_uia"
PAGE = Argument("--page", "页码", "integer", default=1, bounds=(1, 1_000_000))
PAGE_LIMIT = Argument("--limit", "返回歌曲条数", "integer", default=30, bounds=(1, 50))
QR_TYPE = Argument("--type", "扫码账号类型", default="qq", choices=("qq", "wx"))
QR_OUT = Argument("--out", "二维码 PNG 输出路径")
JSON_OUT = Argument("--out", "格式化 JSON 输出路径")
ENGINE_OPT = Argument("--engine", "指定音乐引擎标识（如 qqmusic、demo、reader），省略时按引用或默认引擎解析", default=None)
OPTIONS = (
    Argument("--pretty", "用空格排版单行 JSON", "boolean", default=False),
    Argument("--compact", "用紧凑格式输出单行 JSON，默认行为", "boolean", default=False),
    Argument("--raw", "附带经筛选的上游字段，保留标准 data 与外层契约", "boolean", default=False),
    Argument("--dry-run", "返回执行计划，跳过联网、文件写入、控播和进程启动", "boolean", default=False),
    Argument("--no-cache", "跳过数据缓存读写，仍使用共享限流器", "boolean", default=False),
    Argument("--version", "返回 CLI 版本", "boolean", default=False),
    Argument("--help", "以 JSON 返回指定命令或命令组的说明", "boolean", default=False),
)
COMMANDS = {
    "schema": Command("查询命令契约", "schema", (Argument("group", "命令组或点分命令名", optional=True),)),
    "doctor": Command("检查本机环境和只读状态", "doctor"),
    "engine list": Command("列出已注册的音乐引擎及其静态能力声明", "engine_list", (
        Argument("--hide-experimental", "隐藏实验性测试适配器", "boolean", default=False),
    )),
    "engine status": Command("探测指定或默认音乐引擎的运行状态与可用能力", "engine_status", (ENGINE_OPT,)),
    "engine use": Command("设置全局默认音乐引擎（离线演示不能设为默认）", "engine_use", (
        Argument("engine_id", "要设为默认的真实引擎标识"),
    ), "conditional"),
    "now": Command("读取指定或默认音乐引擎的当前在播状态", "now", (ENGINE_OPT,)),
    "play": Command("恢复播放队列，或由指定/默认音乐引擎播放唯一确认的曲目（--dry-run 仅预览）", "engine_play", (
        Argument("target", "曲目引用（如 qqmusic:mid:MID、demo:track:demo-0）或歌名", optional=True),
        ENGINE_OPT,
    ), "conditional"),
    "pause": Command("暂停当前音乐引擎的播放队列", "control", (ENGINE_OPT,), "smtc"),
    "toggle": Command("切换当前音乐引擎的播放/暂停状态", "control", (ENGINE_OPT,), "smtc"),
    "next": Command("切至下一首", "control", (ENGINE_OPT,), "smtc"),
    "prev": Command("切至上一首", "control", (ENGINE_OPT,), "smtc"),
    "recommend": Command("从陪听唱片架推荐一首（companion pick 简写）", "music_pick", (
        Argument("--offset", "换一首，按可用数量循环", "integer", default=0, bounds=(0, 10000)),
    )),
    "search": Command("查找公开曲库元数据", "search", (
        Argument("query", "1–120 个字符的搜索词"),
        Argument("--type", "结果类型", default="song", choices=("song", "playlist", "singer")),
        LIMIT,
        ENGINE_OPT,
    )),
    "song info": Command("读取歌曲详情", "song", (REF, ENGINE_OPT)),
    "song lyric": Command("读取公开明文 LRC", "lyric", (REF, ENGINE_OPT)),
    "song comments": Command("读取前 10 条公开热评", "comments", (REF, ENGINE_OPT)),
    "song link": Command("生成官方歌曲页 URL", "link", (REF, ENGINE_OPT)),
    "chart list": Command("列出榜单分类", "chart_categories"),
    "chart show": Command("读取一期榜单", "chart", (
        Argument("top_id", "正整数榜单 ID", "integer", bounds=(1, 2**31 - 1)), LIMIT,
    )),
    "player now": Command("读取 QQ 音乐当前媒体会话", "now"),
    "player play": Command("恢复当前队列，或按选择交接到官方页、在桌面端播放指定曲目", "control_or_handoff", (
        Argument("target", "歌名、14 位 MID、id:数字或 mid:MID", optional=True),
        Argument("--open-link", "打开指定曲目的官方页，需要曲目且与 --desktop 互斥", "boolean", default=False),
        Argument("--desktop", "在 QQ 音乐桌面端播放指定曲目，需要曲目且与 --open-link 互斥", "boolean", default=False),
    ), "conditional"),
    "player play-playlist": Command("在 QQ 音乐桌面端开始播放指定整张歌单", "desktop_playback", (PLAYLIST_ID,), "desktop"),
    "player pause": Command("请求暂停当前队列", "control", effect="smtc"),
    "player toggle": Command("请求切换播放状态", "control", effect="smtc"),
    "player next": Command("请求切至下一首", "control", effect="smtc"),
    "player prev": Command("请求切至上一首", "control", effect="smtc"),
    "player launch": Command("请求启动安装好的 QQ 音乐客户端", "launch", effect="process"),
    "auth status": Command("检查本地凭据结构，可选择在线验证", "auth", (
        Argument("--verify", "调用服务端检查凭据是否过期", "boolean", default=False),
    ), "conditional"),
    "auth qr-start": Command("获取 QQ 或微信登录二维码并生成受保护的待扫码会话", "qr_ready", (QR_TYPE, QR_OUT), "auth"),
    "auth qr-poll": Command("检查待扫码会话，确认后保存当前用户的加密凭据", "qr_event", (
        Argument("--wait", "总轮询秒数，0 表示查询一次", "integer", default=0, bounds=(0, 120)),
    ), "auth"),
    "auth login": Command("保存二维码并等待扫码确认", "qr_event", (
        QR_TYPE, QR_OUT, Argument("--timeout", "轮询等待秒数", "integer", default=120, bounds=(1, 120)),
    ), "auth"),
    "auth refresh": Command("刷新有效的本地登录状态", "auth_refresh", effect="auth"),
    "auth logout": Command("移除本地凭据、待扫码会话与登录作用域缓存", "auth_logout", (
        Argument("--remote", "同时向 QQ 音乐请求远端注销", "boolean", default=False),
    ), "auth"),
    "me info": Command("读取自己的会员状态和歌单限额", "account_info"),
    "me playlists": Command("读取自己的自建与收藏歌单", "account_playlists", (
        Argument("--kind", "歌单来源", default="all", choices=("all", "created", "fav")),
        Argument("--limit", "合计返回歌单数", "integer", default=50, bounds=(1, 50)),
    )),
    "me likes": Command("读取自己的我喜欢歌曲列表", "playlist_page", (PAGE_LIMIT, PAGE)),
    "companion report": Command("读取本机听歌画像、品味演进和七日回顾，不返回逐条记录或备注", "listening_report"),
    "companion pick": Command("从陪听唱片架中推荐一首，不控播", "music_pick", (
        Argument("--offset", "换一首，按可用数量循环", "integer", default=0, bounds=(0, 10000)),)),
    "companion discover": Command("从 QQ 音乐公开曲库按动机发现本地未见过的新歌，离线自动回退唱片架", "music_discovery", (
        Argument("--lane", "选曲动机：auto 均衡、xiya 唱片架偏好、bridge 贴近你、explore 一起尝鲜",
                 default="auto", choices=("auto", "xiya", "bridge", "explore")),
        Argument("--limit", "返回新歌条数", "integer", default=6, bounds=(1, 12)),
        Argument("--refresh", "加大近期已推曲目冷却权重，换一批新候选", "boolean", default=False),
        Argument("--no-save", "不保存发现候选或增加展示次数，仍使用曲库缓存和限流", "boolean", default=False),
    ), "conditional"),
    "companion shelf": Command("查看完整唱片架与成长收录来源", "companion_shelf", (
        Argument("--include-passed", "是否包含已略过的唱片", "boolean", default=False),
    )),
    "companion import": Command("导入 UTF-8 JSON 或 CSV 听歌历史", "history_import",
                                (Argument("file", "本地文件路径"),), "conditional"),
    "companion likes": Command("只读获取一页我喜欢，记为本机收藏", "likes_import", (PAGE,), "conditional"),
    "companion react": Command("评价或安利当前歌曲，指定 MID 时限唱片架、本地收藏或已发现歌曲", "music_reaction", (
        Argument("action", "喜欢、略过、撤销评价或安利", choices=("like", "pass", "reset", "offer")),
        Argument("--mid", "唱片架、本地收藏或已发现新歌的 MID")), "conditional"),
    "mcp": Command("启动 MCP stdio 服务，默认只读陪听记忆，曲库查询仍可联网和缓存", "mcp_server", (
        Argument("--allow-feedback", "允许记录新歌发现候选，并启用反馈工具 qqm_companion_react", "boolean", default=False),
        Argument("--allow-desktop-control", "显式开启本机 QQ 音乐控播工具 qqm_player_control", "boolean", default=False),
    ), "conditional"),
    "playlist show": Command("读取指定歌单的公开或本人授权可见曲目", "playlist_page", (PLAYLIST_ID, PAGE_LIMIT, PAGE)),
    "studio brief": Command("输出带授权边界、剪辑标记和 CC0 候选的配乐参考简报", "brief", (
        REF, Argument("--with-lyrics", "附带 LRC 时间戳分析", "boolean", default=False),
        Argument("--with-comments", "附带公开热评的简短参考", "boolean", default=False),
        Argument("--local-bgm-manifest", "本地 CC0 素材清单 JSON 路径"), JSON_OUT,
    ), "conditional"),
    "studio playlist-brief": Command("汇总参考歌单的曲目、时长和 BPM", "playlist_brief", (
        PLAYLIST_ID, Argument("--limit", "采样歌曲条数", "integer", default=20, bounds=(1, 50)), JSON_OUT,
    ), "conditional"),
    "studio trends": Command("聚合指定公开榜单并合并重复曲目的榜单来源", "trends", (
        Argument("--charts", "逗号分隔的榜单 ID，最多 8 个", default=DEFAULT_CHARTS), LIMIT, JSON_OUT,
    ), "conditional"),
    "studio chorus": Command("从公开明文 LRC 提取重复段候选", "chorus", (REF,)),
}

RESULTS = {
    "listening_report": {**dict.fromkeys(("today","week","previous","month","all"), "listening_window"),
                         "observation": "string", "evolution": "object", "discoveries_count": "integer",
                         "collection": "integer", "mutual": "integer",
                         "likes": "integer", "favorites": "integer", "offered": "integer",
                         "liked_artists": "object[]", "excluded_work": "integer",
                         "overlap_percent": "number|null", "rights": "string"},
    "listening_window": {"plays": "integer", "distinct": "integer", "together": "integer",
                         "artists": "object[]", "genres": "object[]", "languages": "object[]",
                         "tagged": "integer", "late": "integer", "most": "object|null"},
    "music_pick": {"song": "object|null", "available": "integer"},
    "music_discovery": {"lane": "auto|xiya|bridge|explore", "source_mode": "public_catalog|local_shelf_fallback",
                        "degraded": "boolean", "fallback_reason": "string|null", "has_personal_taste": "boolean",
                        "sources_queried": "object[]", "unavailable_sources": "object[]",
                        "items": "object[]", "rights": "string"},
    "companion_shelf": {"items": "object[]", "total": "integer", "available": "integer",
                        "growth": "object", "rights": "string"},
    "mcp_server": {"transport": "stdio", "protocol_versions": "string[]",
                   "allow_feedback": "boolean", "allow_desktop_control": "boolean",
                   "tools": "string[]", "resources": "string[]"},
    "engine_descriptor": {"id": "string", "name": "string", "api_version": "integer",
                          "platforms": "string[]", "capabilities": "string[]",
                          "demo": "boolean", "experimental": "boolean", "description": "string"},
    "engine_probe": {"engine": "string", "state": "ready|degraded|unavailable|offline_demo",
                     "available": "string[]", "reason": "string|null", "hint": "string|null", "details?": "object"},
    "engine_list": {"default_engine": "string", "engines": "engine_descriptor[]"},
    "engine_status": {"engine": "engine_descriptor", "probe": "engine_probe", "is_default": "boolean"},
    "engine_use": {"default_engine": "string", "engine": "engine_descriptor"},
    "engine_play": {"one_of": ["control", "desktop_playback", "dry_run"]},
    "history_import": {"added": "integer", "duplicates": "integer"},
    "likes_import": {"processed": "integer", "has_more": "boolean"},
    "music_reaction": {"action": "string", "title": "string", "artist": "string", "mid?": "string|null"},
    "schema": {"schema_version": "integer", "global_options": "argument[]", "commands": "command[]", "envelope": "object", "types": "object", "error_codes": "object"},
    "argument": {"name": "string", "type": "string|integer|boolean", "required": "boolean", "description": "string", "default?": "scalar|null", "enum?": "string[]", "minimum?": "integer", "maximum?": "integer"},
    "command": {"command": "string", "description": "string", "arguments": "argument[]", "result_type": "string", "effect": "read|conditional|smtc|process|auth|desktop"},
    "doctor": {
        "python": "{version: string, architecture: string, platform: string}",
        "dependencies": "map<string, string|null>",
        "smtc": "{available: boolean, session_count?: integer, qq_sources?: string[], error?: string}",
        "qqmusic": "{executable: string|null, running: boolean|null}",
        "cache": "{state: ok|not_created|invalid|unavailable, sqlite_version: string}",
    },
    "search": {"query": "string", "type": "song|playlist|singer", "total": "integer|null", "items": "(song|entity)[]"},
    "entity": {"kind": "playlist|singer", "id": "string|null", "mid": "string|null", "title": "string", "rights": "string"},
    "song": {"kind": "song", "songid": "string", "songmid": "string", "title": "string", "artists": "string[]", "album": "string|null", "duration_seconds": "integer|null", "bpm": "integer|null", "vip": "boolean|null", "url": "string", "cover_url?": "string", "genres?": "string[]", "languages?": "string[]", "rights": "string"},
    "lyric": {"track_ref": "string", "songid": "string|null", "format": "lrc", "lrc": "string", "rights": "string"},
    "comments": {"songid": "string", "items": "{content?, praise_num?, time?}[]", "has_more": "boolean", "rights": "string"},
    "link": {"songmid": "string", "url": "string", "rights": "string"},
    "chart_categories": {"groups": "{id, name, charts: {id, name, period, total_num}[]}[]"},
    "chart": {"chart": "{id, name, period, update_time, total_num}", "items": "song[]"},
    "now": {"source_app_user_model_id": "string", "title": "string|null", "artist": "string|null", "album": "string|null", "status": "string", "position_ms": "integer", "start_ms": "integer", "end_ms": "integer", "timeline_updated_at": "ISO 8601", "observed_at": "ISO 8601", "controls": "object", "rights": "string"},
    "control": {"action": "string", "status": "accepted", "source_app_user_model_id": "string"},
    "control_or_handoff": {"one_of": ["control", "handoff", "desktop_playback"]},
    "desktop_playback": {"status": "playing_verified", "played": "true", "route": DESKTOP_ROUTE, "evidence?": "object"},
    "handoff": {"status": "link_ready|open_requested", "route": "qqmusic_official_page", "songmid": "string", "url": "string", "played": "false", "rights": "string"},
    "launch": {"status": "launch_requested", "pid": "integer"},
    "auth": {"method": "string", "storage": "string", "storage_present": "boolean", "required_fields": "string[]", "present_fields": "string[]", "structure_complete": "boolean", "authentication": "unchecked|missing|valid|expired"},
    "qr_ready": {"status": "qr_ready", "login_type": "qq|wx", "qr_path": "string", "expires_in_seconds": "integer"},
    "qr_event": {"status": "SCAN|CONF|TIMEOUT|REFUSE|DONE", "login_type": "qq|wx", "expires_in_seconds": "integer", "qr_path?": "string"},
    "auth_refresh": {"status": "refreshed", "structure_complete": "true"},
    "auth_logout": {"status": "logged_out", "cleared_cache_entries": "integer", "remote_status": "not_requested|no_credential|requested|failed", "remote_error?": "string"},
    "account_info": {"vip": "boolean", "svip": "boolean", "max_dir_num": "integer|null", "max_song_num": "integer|null"},
    "playlist_summary": {"playlist_id": "string", "dirid": "integer|null", "title": "string", "song_count": "integer|null", "kind": "created|fav|likes|playlist", "rights": "personal_streaming_only"},
    "account_playlists": {"kind": "all|created|fav", "items": "playlist_summary[]", "totals": "map<created|fav, integer|null>", "rights": "personal_streaming_only"},
    "playlist_page": {"playlist": "playlist_summary", "items": "song[]", "page": "integer", "total": "integer|null", "has_more": "boolean", "unavailable_count": "integer", "rights": "personal_streaming_only"},
    "track_reference": {"songid": "string", "songmid": "string", "title": "string", "artists": "string[]", "duration_seconds": "integer|null", "rights": "personal_streaming_only", "url": "string"},
    "pacing_hints": {"basis": "catalog_duration|catalog_duration_and_lrc_timestamps", "duration_seconds": "integer|null", "timed_line_count": "integer|null", "lyric_lines_per_minute": "number|null", "first_timed_line_ms": "integer|null", "last_timed_line_ms": "integer|null", "repeat_candidates": "integer|null"},
    "timeline_marker": {"kind": "first_timed_line|last_timed_line|first_occurrence_of_repeat|repeated_lyric_candidate", "ms": "integer", "label": "mm:ss.s"},
    "cc0_candidate": {"file": "string", "file_available": "boolean", "title": "string", "tags": "string[]", "bpm": "number|null", "seconds": "number|null", "license": "CC0-1.0", "manifest_license": "string", "source": "string"},
    "safe_bgm_strategy": {
        "track_a_royalty_free": "{freesound_queries: string[], license_filter: string, query_basis: string, manifest_state: loaded|missing, local_cc0_candidates: cc0_candidate[], license_basis: string}",
        "track_b_official_library": "{timeline_markers: timeline_marker[], guidance: string, marker_basis: string}",
    },
    "brief": {
        "source_license": "reference_only", "publish_allowed": "false", "track": "track_reference",
        "bpm": "integer|null", "bpm_basis": "catalog|null", "chorus": "chorus|null", "pacing_hints": "pacing_hints",
        "mix_reference": "{basis: string, bgm_starting_db: number, listening_measured: false, guidance: string}",
        "safe_bgm_strategy": "safe_bgm_strategy",
        "comments_reference": "{read_count: integer, has_more: boolean, highlights: {text: string, likes: integer|null}[], basis: string}|null",
        "unavailable_references": "map<string, string>", "use": "string",
    },
    "distribution": {"known": "integer", "missing": "integer", "min": "number|null", "median": "number|null", "max": "number|null", "bins": "{from: integer, to_exclusive: integer|null, count: integer}[]"},
    "playlist_brief": {
        "source_license": "reference_only", "publish_allowed": "false", "playlist": "playlist_summary",
        "total": "integer|null", "has_more": "boolean", "unavailable_count": "integer",
        "tracks": "(track_reference & {bpm: integer|null, bpm_basis: catalog|null})[]",
        "duration_seconds_distribution": "distribution", "bpm_distribution": "distribution",
    },
    "trends": {
        "source_license": "reference_only", "publish_allowed": "false",
        "charts": "{top_id: integer, name: string, period: string|null, update_time: string|null, returned: integer}[]",
        "unavailable_charts": "{top_id: integer, code: string}[]",
        "items": "(track_reference & {chart_sources: {top_id: integer, name: string, rank: integer}[]})[]",
    },
    "chorus": {"source_license": "reference_only", "publish_allowed": "false", "basis": "repeated_lrc_lines", "timed_line_count": "integer", "candidates": "{start_ms, last_line_ms, first_occurrence_ms}[]", "track_ref?": "string"},
    "dry_run": {"planned": "true", "command": "string", "arguments": "object", "route": "string", "url?": "string", "lookup?": "track_info|search_and_confirm|playlist_detail", "qr_path?": "string"},
    "version": {"version": "string", "schema_version": "integer"},
}


class JsonParser(argparse.ArgumentParser):
    def error(self, message):
        raise CliError("INVALID_ARGUMENT")


def parse_global(argv: list[str]):
    parser = JsonParser(add_help=False, allow_abbrev=False)
    formatting = parser.add_mutually_exclusive_group()
    for option in OPTIONS:
        option.add_to(formatting if option.name in {"--pretty", "--compact"} else parser)
    return parser.parse_known_args(argv)


def parse_command(argv: list[str]):
    parser = JsonParser(prog="qqm", add_help=False, allow_abbrev=False)
    sub = parser.add_subparsers(required=True)
    groups = {}
    for name, command in COMMANDS.items():
        group, _, verb = name.partition(" ")
        if verb:
            if group not in groups:
                parent = sub.add_parser(group, add_help=False, allow_abbrev=False)
                groups[group] = parent.add_subparsers(required=True)
            leaf = groups[group].add_parser(verb, add_help=False, allow_abbrev=False)
        else:
            leaf = sub.add_parser(group, add_help=False, allow_abbrev=False)
        leaf.set_defaults(command=name)
        for argument in command.args:
            argument.add_to(leaf)
    namespace = parser.parse_args(argv)
    for arg in COMMANDS[namespace.command].args:
        value = getattr(namespace, arg.name.lstrip("-").replace("-", "_"))
        if arg.bounds and not arg.bounds[0] <= value <= arg.bounds[1]:
            raise CliError("INVALID_ARGUMENT", message=f"{arg.name} 须在 {arg.bounds[0]}–{arg.bounds[1]} 之间")
    return namespace


def schema(scope: str | None = None) -> dict:
    prefix = scope.replace(".", " ").strip() if scope else ""
    commands = [
        {"command": name, "description": spec.about, "arguments": [arg.describe() for arg in spec.args],
         "result_type": spec.output, "effect": spec.effect}
        for name, spec in COMMANDS.items()
        if not prefix or name == prefix or name.startswith(prefix + " ")
    ]
    if not commands:
        raise CliError("INVALID_ARGUMENT", message="没有这个命令或命令组")
    return {
        "schema_version": 1,
        "global_options": [arg.describe() for arg in OPTIONS],
        "commands": commands,
        "envelope": {
            "success": {"ok": True, "data": "command result", "meta": {"source": "string", "cached": "boolean", "output_path?": "string"}},
            "failure": {"ok": False, "error": {"code": "string", "message": "string", "hint": "string", "details?": "object"}},
            "json": "UTF-8, one object per invocation and one physical line",
        },
        "types": RESULTS,
        "error_codes": {
            code: {"exit_code": status, "message": message, "hint": hint}
            for code, (status, message, hint) in ERRORS.items()
        },
    }
