"""Short-lived loopback host. No remote assets, request logs, or unattended recording."""

import argparse
import asyncio
import base64
import hashlib
import json
import re
import secrets
import threading
import time
import webbrowser
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .. import __version__
from ..auth import AuthStore, AuthWorkflow, QR_MAX_BYTES
from ..catalog import Catalog
from ..errors import CliError
from ..storage import CatalogCache, auth_cache_path, cache_path
from ..tracks import TrackRef, clean_query, song_page
from ..contract import DESKTOP_ROUTE
from . import actions
from .discover import LANE_LABELS, LOCAL_STATUS_LABELS, discover as discover_tracks
from .memory import MAX_BYTES, Memory, Observer, catalog_track, context_of, invalid
from .taste import BY_KEY, build

ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css"), "/tide.svg": ("tide.svg", "image/svg+xml"),
          "/xiya-dock.js": ("xiya-dock.js", "text/javascript"),
          "/xiya-dock.css": ("xiya-dock.css", "text/css")}
WEB = Path(__file__).with_name("web")
LOCAL_ORIGIN_RE = re.compile(r"^https?://(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?$")


def library():
    return Catalog(CatalogCache(cache_path()), auth=AuthStore(), auth_cache=CatalogCache(auth_cache_path()))


class Room:
    engine = "qqmusic"
    capabilities = ("search", "now", "control", "play", "launch", "library")

    def __init__(self, memory, *, companion_name=None):
        self.memory = memory
        self.companion_name = " ".join((companion_name or "").split())[:32] or "音乐搭子"
        self.context = None
        self.observer = Observer()
        self.lock = threading.RLock()
        self.qr = None
        self.auto_tags = False
        self.pending = None
        self.last_background_event = None
        self.results = {}

    async def current(self):
        return await actions.current()

    def overview(self, page):
        if type(page) is not int or not 1 <= page <= 1000000:
            invalid("页码无效")
        rows, choices, discoveries = self.memory.read_all()
        report, picks, shelf = build(rows, choices, self.memory.clock(), discoveries)
        shelf_keys = {s["key"] for s in shelf}
        played_keys = {r["key"] for r in rows if r["context"] == "personal"}
        recent_discoveries = []
        for k, d in discoveries.items():
            choice = choices.get(k, {})
            if choice.get("vote") == "pass" or k in shelf_keys:
                continue
            status = "played" if k in played_keys else ("favorited_only" if choice.get("favorite") else "unseen")
            # Older releases cached two named evidence labels. Leave song metadata and SQLite untouched.
            evidence = d.get("evidence", "")
            if d.get("lane") == "xiya":
                evidence = re.sub(r" · 命中[^·\r\n]{1,32}唱片架偏爱歌手(?= · )",
                                  " · 唱片架已有这位歌手的作品", evidence)
                evidence = re.sub(r" · 贴合[^·\r\n]{1,32}偏爱方向(?= · )",
                                  " · 贴近唱片架偏好", evidence)
            recent_discoveries.append({
                **d,
                "evidence": evidence,
                "lane_label": LANE_LABELS.get(d.get("lane"), LANE_LABELS["explore"]),
                "local_status": status,
                "local_status_label": LOCAL_STATUS_LABELS[status],
                "url": song_page(d["mid"]) if d.get("mid") else None,
            })
            if len(recent_discoveries) >= 12:
                break
        start = (page - 1)*30
        return dict(engine=self.engine, capabilities=list(self.capabilities), desktop=False,
                    companion_name=self.companion_name, report=report, picks=picks, shelf=shelf, discoveries=recent_discoveries,
                    choices=list(choices.values()), history=rows[start:start+30],
                    total=len(rows), page=page, context=self.context)

    async def tick(self, *, background=False):
        observer = self.observer
        try:
            state = await self.current()
        except CliError as exc:
            with self.lock:
                if observer is self.observer:
                    observer.sample(None, 0, None)
            return dict(current=None, message=exc.message, code=exc.code, context=self.context)
        with self.lock:
            event_id = None
            def save(song, at):
                nonlocal event_id
                event_id = self.memory.record(dict(song, ref=state.get("ref")), at, self.context)
            if self.context and observer is self.observer:
                observer.sample(state, self.memory.clock(), save)
                if event_id and self.auto_tags:
                    self.pending = event_id
            if background:
                if event_id:
                    self.last_background_event = event_id
            else:
                event_id = event_id or self.last_background_event
                self.last_background_event = None
            return dict(current=state, added=event_id, context=self.context,
                        enrich=bool(event_id and self.auto_tags))

    async def enrich(self, event_id):
        with self.lock:
            if not self.auto_tags or not self.pending or self.pending != event_id:
                return {"updated": False}
            self.pending = None
            observer = self.observer
        rows, _ = self.memory.read()
        row = next((r for r in rows if r["id"] == event_id), None)
        if not row or row["context"] != "personal" or row["genre"] or row["language"]:
            return {"updated": False}
        try:
            song = await actions.match(library(), row)
        except CliError as exc:
            if exc.code in ("AUTH_REQUIRED", "RATE_LIMITED", "UPSTREAM_SCHEMA_CHANGED"):
                with self.lock:
                    if self.observer is observer:
                        self.auto_tags = False
                return {"updated": False, "message": "曲库需要登录、验证或稍后再试，已暂停自动查标签。"}
            raise
        with self.lock:
            if observer is not self.observer or not (song["genre"] or song["language"]):
                return {"updated": False}
            return {"updated": self.memory.fill_tags(event_id, song)}

    async def browse(self, action, data):
        from .. import personal
        catalog = library()
        if action == "playlists":
            raw, _ = await personal.playlists(catalog, "all", 50)
            return {"items": [{"id": item["playlist_id"], "name": item["title"]} for item in raw["items"]]}
        if action == "playlist":
            key = str(data.get("id", ""))
            if not re.fullmatch("[1-9][0-9]{0,17}", key):
                invalid("请选择歌单")
            raw, _ = await catalog.get("playlist.show", int(key), 50, 1)
            if raw["playlist"]["playlist_id"] != key:
                raise CliError("DESKTOP_TARGET_NOT_FOUND")
        else:
            query = data.get("query")
            if not isinstance(query, str):
                invalid("请输入歌名或歌手")
            raw, _ = await catalog.get("search", "song", clean_query(query), 20)
        results = [catalog_track(item) for item in raw["items"] if item.get("title") and item.get("artists")]
        # Distinct releases may have identical title, artist and album. Select by MID.
        with self.lock:
            self.results = {song["mid"]: song for song in results}
            return {"items": [dict(song, key=mid, url=song_page(mid)) for mid, song in self.results.items()]}

    async def dispatch(self, action, data):
        if action in ("search", "playlist", "playlists"):
            return await self.browse(action, data)
        if action == "control":
            from ..engines import EngineService
            command = data.get("action")
            if command == "launch":
                return await EngineService().launch(engine_id="qqmusic")
            if command not in ("play", "pause", "toggle", "next", "prev"):
                invalid("不支持的播放控制")
            return await EngineService().control(command, engine_id="qqmusic")
        if action == "state":
            return self.overview(data.get("page", 1))
        if action == "now":
            return await self.tick()
        if action == "enrich":
            return await self.enrich(data.get("id"))
        if action == "record":
            with self.lock:
                mode = data.get("context")
                self.context = context_of(mode) if mode is not None else None
                self.auto_tags = mode == "personal" and data.get("tags") is True
                self.pending = None
                self.observer = Observer()
                return {"context": self.context}
        if action == "clear":
            if data.get("confirm") != "clear":
                invalid("请先确认清空")
            with self.lock:
                self.context = None
                self.auto_tags = False
                self.pending = None
                self.last_background_event = None
                self.observer = Observer()
                self.memory.clear()
        elif action == "import":
            return self.memory.import_text(data.get("text"))
        elif action == "likes":
            return await actions.likes(self.memory, library(), data.get("page"))
        elif action == "edit":
            self.memory.edit(data.get("id"), data)
        elif action == "delete":
            self.memory.edit(data.get("id"))
        elif action == "forget":
            self.memory.forget_choice(data.get("key"))
        elif action == "discover":
            lane = data.get("lane", "auto")
            limit = data.get("limit", 6)
            refresh = bool(data.get("refresh", False))
            return await discover_tracks(self.memory, library(), lane=lane, limit=limit, refresh=refresh)
        elif action == "offer":
            now = await self.current()
            if now["key"] != data.get("key"):
                invalid("已经换歌，请确认新歌后再安利")
            return self.memory.react([BY_KEY.get(now["key"], now)], "offer")
        elif action in ("rate", "play", "match", "play-result"):
            rows, choices, discoveries = self.memory.read_all()
            key = data.get("key")
            if action != "match" and not isinstance(key, str):
                invalid("请先选择歌曲")
            song = BY_KEY.get(key) or choices.get(key) or discoveries.get(key)
            if action == "rate" and not song and data.get("vote") == "like":
                # Allow a first heart for the actual playing track, never client-supplied metadata.
                now = await self.current()
                if now["key"] == key:
                    song = now
            if action == "play-result":
                if data.get("confirm") is not True:
                    invalid("请先确认点播")
                song = self.results.get(key)
                if not song:
                    invalid("搜索结果已更新，请重新选择")
                key = song["key"]
            if action == "match":
                row = next((r for r in rows if r["id"] == data.get("id")), None)
                if not row:
                    invalid("记录已不存在")
                return await actions.match(library(), row)
            if not song:
                invalid("唱片架里找不到这首歌")
            if action == "rate":
                if data.get("vote") not in ("like", "pass", "reset"):
                    invalid("评价无效")
                return self.memory.react([song], data["vote"])
            catalog = library()
            if not song["mid"]:
                resolved = await actions.match(catalog, song)
                song = resolved
            mid = song["mid"]
            ref = TrackRef("mid", mid)
            info, _ = await catalog.get("info", ref)
            if info["songmid"] != mid or catalog_track(info)["key"] != key:
                raise CliError("DESKTOP_TARGET_NOT_FOUND")
            # The HTTP worker thread changes per request. UI Automation requires COM on each.
            try:
                import comtypes
                from ..desktop import play_track
                comtypes.CoInitialize()
            except (ImportError, OSError):
                raise CliError("DESKTOP_UNAVAILABLE") from None
            try:
                from ..engines.guard import guard_real_playback, playback_mutex
                guard_real_playback(engine_id="qqmusic")
                with playback_mutex("qqmusic"):
                    result = await play_track(info, allow_launch=False)
            finally:
                comtypes.CoUninitialize()
            if (result.get("status") != "playing_verified" or result.get("played") is not True
                    or result.get("route") != DESKTOP_ROUTE or result.get("songmid") != mid):
                raise CliError("DESKTOP_PLAYBACK_UNCONFIRMED")
            return {"played": True}
        elif action == "login":
            workflow = AuthWorkflow(AuthStore())
            pending = await workflow.start_pending("qq", None)
            with workflow.store.locked():
                with Path(pending.image_path).open("rb") as stream:
                    png = stream.read(QR_MAX_BYTES + 1)
                if hashlib.sha256(png).hexdigest() != pending.image_sha256:
                    raise CliError("AUTH_SESSION_CHANGED")
                self.qr = pending.revision
            return {"image": base64.b64encode(png).decode("ascii")}
        elif action == "poll":
            revision = self.qr
            if not revision:
                raise CliError("AUTH_QR_NOT_PENDING")
            result = await AuthWorkflow(AuthStore()).qr_poll(0, expected=revision)
            if result["status"] not in ("SCAN", "CONF") and self.qr == revision:
                self.qr = None
            return {"status": result["status"]}
        else:
            invalid("没有这项操作")
        return {}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_body(self, status, body=b"", mime="text/plain"):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        ancestors = getattr(self.server, "frame_ancestors", "'none'")
        self.send_header("Content-Security-Policy", f"default-src 'self'; img-src data:; frame-ancestors {ancestors}; "
                         "object-src 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        route = self.path.split("?", 1)[0]
        if self.headers.get("Host") != self.server.host:
            return self.send_body(404)
        if route == "/health":
            payload = json.dumps({"ok": True, "version": __version__, "embed": self.server.embed}).encode("utf-8")
            return self.send_body(200, payload, "application/json")
        if route not in ASSETS:
            return self.send_body(404)
        name, mime = ASSETS[route]
        self.send_body(200, (WEB / name).read_bytes(), mime)

    def do_POST(self):
        server = self.server
        if (self.headers.get("Host") != server.host or self.headers.get("Origin") != "http://" + server.host
                or self.headers.get_content_type() != "application/json"
                or not secrets.compare_digest(self.headers.get("X-Room", "").encode(), server.token.encode())):
            return self.send_body(403)
        try:
            raw_size = self.headers.get("Content-Length", "")
            if not raw_size.isdigit():
                return self.send_body(400)
            size = int(raw_size)
            if not 0 < size <= MAX_BYTES*2 + 4096:
                return self.send_body(413)
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                return self.send_body(400)
            server.last_seen = time.monotonic()
            result = asyncio.run(server.room.dispatch(self.path[1:], data))
            response = {"ok": True, "data": result}
        except CliError as exc:
            response = {"ok": False, "message": exc.message, "code": exc.code}
        except (TypeError, ValueError, RecursionError, UnicodeError):
            response = {"ok": False, "message": "请检查输入内容"}
        except Exception:
            response = {"ok": False, "message": "操作未完成，请检查本机环境和 QQ 音乐状态"}
        self.send_body(200, json.dumps(response, ensure_ascii=True).encode(), "application/json")


class Server(ThreadingHTTPServer):
    def __init__(self, memory=None, *, port: int = 0, embed: bool = False, allow_frame_origin: str | None = None,
                 companion_name: str | None = None, room: Room | None = None):
        if allow_frame_origin is not None:
            if not isinstance(allow_frame_origin, str) or not LOCAL_ORIGIN_RE.fullmatch(allow_frame_origin):
                invalid("allow_frame_origin 仅支持本机 http(s)://127.0.0.1 或 localhost 来源")
            self.frame_ancestors = f"'self' {allow_frame_origin}"
        else:
            self.frame_ancestors = "'none'"
        self.embed = bool(embed)
        super().__init__(("127.0.0.1", port), Handler)
        self.timeout = 1
        self.token = secrets.token_urlsafe(32)
        self.host = "127.0.0.1:" + str(self.server_port)
        query = "?embed=1" if self.embed else ""
        self.url = "http://" + self.host + "/" + query + "#" + self.token
        self.last_seen = time.monotonic()
        self.room = room if room is not None else Room(memory or Memory(), companion_name=companion_name)

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(10)
        return sock, address


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(prog="qqm-companion", description="音乐陪听室本机服务与宿主嵌入式面板")
    parser.add_argument("--companion-name", help="本次运行显示的陪听者名称，默认使用「音乐搭子」")
    parser.add_argument("--demo", action="store_true", help="使用独立临时示例库和模拟播放器，无需登录或联网")
    parser.add_argument("--port", type=int, default=0, help="监听端口，0 为系统分配随机端口")
    parser.add_argument("--no-browser", action="store_true", help="仅启动本机服务，不自动打开浏览器")
    parser.add_argument("--embed", action="store_true", help="启用紧凑无外框嵌入式插件视图模式")
    parser.add_argument("--idle-seconds", type=int, default=150, help="无请求自动退出秒数，0 表示常驻")
    parser.add_argument("--allow-frame-origin", default=None, help="允许嵌入的本机宿主 Origin（仅限 localhost/127.0.0.1）")
    parser.add_argument("--print-ready-json", action="store_true", help="启动后向 stdout 输出一行连接信息 JSON")
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        invalid("--port 须在 0–65535 之间")
    if args.idle_seconds < 0:
        invalid("--idle-seconds 不能为负数")
    with ExitStack() as stack:
        room = None
        if args.demo:
            from .demo import open_demo

            room = stack.enter_context(open_demo(args.companion_name))
        server = stack.enter_context(Server(port=args.port, embed=args.embed, allow_frame_origin=args.allow_frame_origin,
                                            companion_name=args.companion_name, room=room))
        if args.print_ready_json:
            print(json.dumps({
                "ok": True, "host": server.host, "url": server.url,
                "embed": server.embed, "version": __version__, "demo": args.demo,
            }, ensure_ascii=False), flush=True)
        if not args.no_browser:
            if not webbrowser.open(server.url):
                raise RuntimeError("无法打开默认浏览器")
        while args.idle_seconds == 0 or time.monotonic() - server.last_seen < args.idle_seconds:
            server.handle_request()
