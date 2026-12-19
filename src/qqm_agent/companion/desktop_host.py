"""One desktop session per child process, owned by the native shell via redirected stdio."""

import argparse
import asyncio
import http.client
import json
import sys
import threading
from contextlib import ExitStack, contextmanager
from pathlib import Path

from .. import __version__, dpapi
from ..errors import CliError
from ..files import atomic_write
from ..storage import private_root
from .local_audio import LocalLibrary
from .memory import Memory, clean, invalid
from .server import Room, Server

LOCAL_API = frozenset({"search", "now", "control", "play-result"})
PROVISION = "desktop-local-v1"


def config(key, default=""):
    try:
        value = (private_root() / "desktop" / key).read_text("utf-8").strip()
        return value or default
    except (OSError, UnicodeError):
        return default


def save(key, value):
    atomic_write(private_root() / "desktop" / key, value.encode("utf-8"))


class LocalRoom(Room):
    engine = "local"
    capabilities = ("search", "now", "control", "play", "choose_folder")

    def __init__(self, memory, library, **options):
        super().__init__(memory, **options)
        self.audio = library

    async def current(self):
        return self.audio.now()

    async def dispatch(self, action, data):
        if action == "search":
            return self.audio.search(data.get("query", ""))
        if action == "play-result":
            if data.get("confirm") is not True:
                invalid("请先确认播放")
            state = self.audio.play(data.get("key"))
            return {"played": state["status"] == "playing", "ref": state["ref"], "status": state["status"]}
        if action == "control":
            return self.audio.control(data.get("action"))
        if action == "record" and data.get("tags"):
            invalid("本地音乐不会向在线服务请求标签")
        if action not in {"state", "now", "record", "rate", "offer", "edit", "delete", "forget", "clear"}:
            invalid("本地模式不访问在线曲库、账号或其他播放器")
        result = await super().dispatch(action, data)
        if action == "state":
            with self.audio.lock:
                result["folder_selected"] = self.audio.root is not None
                result["file_count"] = len(self.audio.index)
                # Memory is keyed by metadata, while the queue uses opaque file IDs.
                # Do not auto-select one of several copies with identical metadata.
                matches = {}
                for native_id, (_, song) in self.audio.index.items():
                    key = song["key"]
                    matches[key] = None if key in matches else native_id
            result["discoveries"] = []
            for item in result["picks"]:
                item["url"] = None
                item["local_key"] = matches.get(item["key"])
        return result


class DesktopSession:
    def __init__(self, room):
        self.room = room
        self.theme = "" if room.engine == "demo" else config("theme")
        self.stopping = threading.Event()
        self.writes = threading.Lock()

    async def dispatch(self, action, data):
        if self.stopping.is_set():
            invalid("窗口正在切换引擎")
        if action == "settings":
            if "theme" in data:
                theme = data["theme"]
                if theme not in ("day", "dusk"):
                    invalid("未知的界面主题")
                if self.room.engine != "demo":
                    save("theme", theme)
                self.theme = theme
                return {"theme": theme}
            name = clean(data.get("name"), 32) or "音乐搭子"
            if self.room.engine != "demo":
                save("companion-name", name)
            self.room.companion_name = name
            return {"companion_name": name}
        exclusive = action in ("play", "play-result", "control", "simulate")
        if exclusive and not self.writes.acquire(blocking=False):
            raise CliError("DESKTOP_BUSY")
        try:
            result = await self.room.dispatch(action, data)
        finally:
            if exclusive:
                self.writes.release()
        if action == "state":
            result["desktop"] = True
            result["theme"] = self.theme
        return result

    def sample(self):
        # Hidden WebViews throttle timers. Keep the sole observer alive while explicitly recording.
        while not self.stopping.wait(3):
            try:
                if self.room.engine == "local":
                    self.room.audio.advance()
                if self.room.context is not None:
                    asyncio.run(self.room.tick(background=True))
            except (CliError, ValueError, OSError, RuntimeError):
                continue


def bridge_path():
    return private_root() / "desktop" / "local-session.dpapi"


@contextmanager
def publish_local(server):
    # Only local-file mode advertises a bridge, bound to this Windows user and one ephemeral port.
    path = bridge_path()
    blob = dpapi.seal(json.dumps([server.server_port, server.token]).encode("ascii"), PROVISION)
    atomic_write(path, blob)
    try:
        yield
    finally:
        try:
            if path.read_bytes() == blob:
                path.unlink()
        except FileNotFoundError:
            pass


def local_request(action, **kwargs):
    """Restricted interface for the CLI. Never pass a directory or an arbitrary URL over this bridge."""
    if action not in LOCAL_API:
        invalid("本地音乐不支持此操作")
    if action == "control":
        kwargs = {"action": kwargs.get("operation")}
    try:
        port, token = json.loads(dpapi.unseal(bridge_path().read_bytes(), PROVISION))
        if type(port) is not int or not 0 < port <= 65535 or not isinstance(token, str):
            raise ValueError()
        con = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
        try:
            con.request("POST", "/" + action, json.dumps(kwargs).encode("ascii"), {
                "Origin": f"http://127.0.0.1:{port}", "Content-Type": "application/json", "X-Room": token})
            response = con.getresponse()
            if response.status != 200:
                raise ValueError()
            result = json.loads(response.read(2 * 1024 * 1024))
        finally:
            con.close()
    except (OSError, CliError, TypeError, ValueError, http.client.HTTPException):
        raise CliError("PLAYER_NOT_RUNNING", message="请在帆影中切换到本地音乐并选择文件夹",
                       hint="本地播放需要桌面端保持运行") from None
    if not result.get("ok"):
        raise CliError(result.get("code", "INVALID_ARGUMENT"), message=result.get("message"))
    data = result["data"]
    if action == "now":
        if not data.get("current"):
            raise CliError("PLAYER_NO_SESSION", message="本地播放器尚未选择歌曲", hint="请在本地曲库中选择一首歌。")
        return data["current"]
    return data


@contextmanager
def session(engine):
    with ExitStack() as stack:
        if engine == "demo":
            from .demo import open_demo
            from ..engines.guard import desktop_demo_guard
            stack.enter_context(desktop_demo_guard())
            room = stack.enter_context(open_demo())
        else:
            name = config("companion-name", "音乐搭子")
            if engine == "local":
                audio = LocalLibrary()
                stack.callback(audio.close)
                folder = config("music-folder")
                if folder:
                    try:
                        audio.scan(Path(folder))
                    except (OSError, CliError):
                        pass
                room = LocalRoom(Memory(), audio, companion_name=name)
            elif engine == "qqmusic":
                room = Room(Memory(), companion_name=name)
            else:
                invalid("未知的音乐引擎")
        wrapped = DesktopSession(room)
        server = stack.enter_context(Server(room=wrapped))
        if engine == "local":
            stack.enter_context(publish_local(server))
        listener = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .15}, daemon=True)
        sampler = threading.Thread(target=wrapped.sample, daemon=True)
        listener.start()
        sampler.start()
        try:
            yield server
        finally:
            wrapped.stopping.set()
            server.shutdown()
            sampler.join(timeout=2)
            with wrapped.writes:
                pass


def emit(**values):
    print(json.dumps(values, ensure_ascii=True), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", choices=("qqmusic", "demo", "local"), default="qqmusic")
    parser.add_argument("--remember", action="store_true")
    args = parser.parse_args()
    engine = args.engine
    if sys.stdin.isatty() or sys.stdout.isatty():
        parser.error("This private interface requires a desktop parent process.")
    with session(engine) as server:
        if args.remember and engine != "demo":
            from ..engines import save_default_engine_id
            save_default_engine_id(engine)
        # The URL contains a one-time secret, transmitted to the parent on its private pipe only.
        emit(ok=True, engine=engine, version=__version__, url=f"http://{server.host}/?desktop=1#{server.token}")
        for line in sys.stdin:
            try:
                command = json.loads(line)
                op = command["op"]
                if op == "stop":
                    break
                if op == "folder" and engine == "local":
                    folder = Path(command["path"])
                    room = server.room.room
                    room.audio.scan(folder)
                    save("music-folder", str(room.audio.root))
                    emit(ok=True, count=len(room.audio.index), truncated=room.audio.truncated)
                elif op == "record-off":
                    asyncio.run(server.room.dispatch("record", {"context": None}))
                    emit(ok=True)
                elif op in ("play", "pause", "next", "prev", "toggle"):
                    asyncio.run(server.room.dispatch("control", {"action": op}))
                    emit(ok=True)
                else:
                    emit(ok=False, message="不支持此命令")
            except CliError as exc:
                emit(ok=False, message=exc.message)
            except (OSError, ValueError, KeyError, TypeError):
                emit(ok=False, message="目录或操作不可用")


if __name__ == "__main__":
    main()
