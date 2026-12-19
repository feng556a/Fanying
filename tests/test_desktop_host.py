"""Contract tests for the private desktop child, HTTP surface and local engine."""

import asyncio
import http.client
import json
import os
import sqlite3
from contextlib import closing

import pytest

from qqm_agent.companion import desktop_host as host
from qqm_agent.companion import server
from qqm_agent.companion.local_audio import LocalLibrary
from qqm_agent.companion.memory import MEMORY_SCHEMA_VERSION, SCHEMA, Memory
from qqm_agent.engines import EngineService
from qqm_agent.engines.demo_lock import is_demo_active
from qqm_agent.engines.guard import playback_lock_path, playback_mutex
from qqm_agent.errors import CliError


def test_missing_official_window_does_not_launch_from_desktop(monkeypatch, tmp_path):
    from qqm_agent import _desktop_uia as uia
    client = object.__new__(uia.Client)
    monkeypatch.setattr(uia.player, "executable", lambda: tmp_path / "QQMusic.exe")
    monkeypatch.setattr(client, "_main_window", lambda path: None)
    monkeypatch.setattr(uia.player, "launch", lambda **kw: pytest.fail("unexpected QQ Music launch"))
    with pytest.raises(CliError) as exc:
        client.open(allow_launch=False)
    assert exc.value.code == "PLAYER_NOT_RUNNING"


class SilentDevice:
    def __init__(self):
        self.history = []
        self.position = 0

    def open(self, path):
        self.history.append(path.name)
        self.mode = "playing"
        self.position = 0

    def state(self):
        return self.mode, self.position, 9000

    def close(self):
        self.mode = "closed"

    def control(self, action):
        self.mode = "paused" if action == "pause" else "playing"

    def shutdown(self):
        self.history.append("shutdown")


def run(room, endpoint, **args):
    return asyncio.run(room.dispatch(endpoint, args))


def test_desktop_demo_session_isolation_and_switch_guard(monkeypatch):
    def forbidden(*args, **kw):
        pytest.fail("unexpected real lookup")
    monkeypatch.setattr(server, "library", forbidden)
    monkeypatch.setattr(server.actions, "current", forbidden)
    with host.session("demo") as service:
        assert is_demo_active()
        room = service.room
        state = run(room, "state")
        assert state["desktop"] and state["engine"] == "demo" and "search" in state["capabilities"]
        item, = run(room, "search", query="风铃")["items"]
        with pytest.raises(CliError):
            run(room, "play-result", key=item["key"])
        result = run(room, "play-result", key=item["key"], confirm=True)
        assert result["simulated"] and not result["played"]
        assert run(room, "now")["current"]["title"] == item["title"]
        run(room, "settings", name="示例名")
        run(room, "settings", theme="day")
        assert run(room, "state")["theme"] == "day" and not host.config("theme")
        for action in ("control", "folder", "playlist", "playlists", "login", "import", "play"):
            with pytest.raises(CliError):
                run(room, action, action="launch")
        path = room.room.memory.path
    assert not is_demo_active() and not path.exists()
    assert not host.config("companion-name") and not Memory().path.exists()


def test_qq_search_plays_only_returned_mid_and_version(monkeypatch):
    mid = "0039MnYb0qxYhV"
    wrong = "12345678901234"

    class Catalog:
        async def get(self, op, *args):
            item = dict(title="同名", artists=["甲"], album="原版", songmid=mid)
            if op == "search":
                return {"items": [item, dict(item, songmid=wrong)]}, False
            assert op == "info"
            return dict(item, album="现场版"), False

    monkeypatch.setattr(server, "library", Catalog)
    room = host.DesktopSession(server.Room(Memory()))
    results = run(room, "search", query="同名")["items"]
    assert [s["key"] for s in results] == [mid, wrong]
    assert [s["url"] for s in results] == [server.song_page(mid), server.song_page(wrong)]
    for key in [mid, wrong, "ignored"]:
        with pytest.raises(CliError):
            run(room, "play-result", key=key, confirm=True)
    assert run(room, "settings", name="  小岛  ")["companion_name"] == host.config("companion-name") == "小岛"
    run(room, "settings", theme="dusk")
    assert host.config("theme") == "dusk" and host.config("companion-name") == "小岛"
    with pytest.raises(CliError):
        run(room, "settings", name="x" * 33)


def test_local_playlist_uses_opaque_keys_and_selected_root_only(tmp_path):
    root = tmp_path / "唱片"
    root.mkdir()
    for file in ["A - 一.wav", "B - 二.MP3", "C.flac", "D.txt"]:
        (root / file).touch()
    (tmp_path / "outside.wav").touch()
    device = SilentDevice()
    audio = LocalLibrary(root, device)
    room = host.LocalRoom(Memory(), audio)
    items = run(room, "search")["items"]
    assert [i["artist"] for i in items] == ["A", "B"]
    assert str(root) not in str(items)
    assert run(room, "search", query="a 一")["items"] == items[:1]
    for action in ("import", "discover", "likes", "playlist", "login", "enrich", "play", "match", "folder"):
        with pytest.raises(CliError):
            run(room, action, path=str(tmp_path))
    for key in ["../outside.wav", str(root / "A - 一.wav"), "unknown"]:
        with pytest.raises(CliError):
            run(room, "play-result", key=key, confirm=True)
    assert not device.history
    assert run(room, "play-result", key=items[0]["key"], confirm=True)["played"]
    assert run(room, "control", action="pause")["status"] == "paused"
    assert run(room, "control", action="play")["status"] == "playing"
    device.mode, device.position = "stopped", 9000
    audio.advance()
    assert run(room, "now")["current"]["title"] == "二"
    assert run(room, "control", action="next")["title"] == "一"
    assert run(room, "control", action="prev")["title"] == "二"
    assert not Memory().path.exists()
    audio.close()
    assert device.history[-1] == "shutdown"


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI bridge")
def test_desktop_cli_loopback_requires_token_and_stops_with_parent(tmp_path):
    root = tmp_path / "本地库"
    root.mkdir()
    (root / "演示曲.wav").touch()
    host.save("music-folder", str(root))
    with host.session("local") as service:
        assert host.bridge_path().is_file()
        assert service.token.encode() not in host.bridge_path().read_bytes()
        assert host.local_request("search", query="演示")["total"] == 1
        probe = asyncio.run(EngineService().status("local"))["probe"]
        assert probe["state"] == "ready" and probe["details"]["status"] == "idle"
        with pytest.raises(CliError):
            host.local_request("folder", path=str(tmp_path))
        con = http.client.HTTPConnection("127.0.0.1", service.server_port, timeout=4)
        try:
            con.request("POST", "/search", b"{}", {"Origin": "http://" + service.host, "Content-Type": "application/json"})
            assert con.getresponse().status == 403
        finally:
            con.close()
        result = asyncio.run(EngineService().search("演示", engine_id="local"))
        assert "演示曲" in json.dumps(result, ensure_ascii=False)
    assert not host.bridge_path().exists()
    with pytest.raises(CliError):
        host.local_request("search", query="演示")


def test_heart_for_unseen_local_track_can_be_undone_without_an_offer(tmp_path):
    (tmp_path / "演奏者 - 曲目.wav").touch()
    room = host.LocalRoom(Memory(), LocalLibrary(tmp_path, SilentDevice()))
    song, = run(room, "search")["items"]
    run(room, "play-result", key=song["key"], confirm=True)
    key = run(room, "now")["current"]["key"]
    assert key != song["key"]
    with pytest.raises(CliError):
        run(room, "rate", key="unknown", vote="like", title="伪造")
    run(room, "rate", key=key, vote="like")
    _, choices = room.memory.read()
    assert choices[key]["vote"] == "like" and not choices[key]["offered"]
    assert room.memory.resolve_ref(engine="local", kind="track", native_id=song["key"]) == key
    run(room, "rate", key=key, vote="reset")
    assert not room.memory.read()[1] and not room.memory.refs_for(key)


def test_background_recording_reports_once_on_return_and_removes_last_ref(tmp_path):
    (tmp_path / "示例.wav").touch()
    now = 1000
    device = SilentDevice()
    room = host.LocalRoom(Memory(clock=lambda: now), LocalLibrary(tmp_path, device))
    native_id = run(room, "search")["items"][0]["key"]
    run(room, "play-result", key=native_id, confirm=True)
    run(room, "record", context="personal")
    for _ in range(6):
        asyncio.run(room.tick(background=True))
        now += 3
        device.position += 3000
    state = run(room, "now")
    assert state["added"] and not run(room, "now")["added"]
    key = state["current"]["key"]
    assert room.memory.refs_for(key)[0]["native_id"] == native_id
    run(room, "delete", id=state["added"])
    assert not room.memory.refs_for(key)


def test_migration_copies_committed_wal_before_upgrading(tmp_path):
    path = tmp_path / "memory.sqlite3"
    memory = Memory(path)
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA.partition("CREATE TABLE IF NOT EXISTS track_refs")[0])
        db.execute("PRAGMA user_version=1")
        db.execute("INSERT INTO choices(key,title,artist,album,genre,language,mid) VALUES('k','歌','人','','','','')")
        db.commit()
        assert (tmp_path / "memory.sqlite3-wal").stat().st_size
        memory.bind_ref("k", engine="local", kind="track", native_id="a" * 64)
        with closing(sqlite3.connect(tmp_path / "memory.sqlite3.v1.bak")) as old:
            assert old.execute("PRAGMA user_version").fetchone()[0] == 1
            assert old.execute("SELECT title FROM choices").fetchone()[0] == "歌"
            assert not old.execute("SELECT 1 FROM sqlite_master WHERE name='track_refs'").fetchone()
        assert db.execute("PRAGMA user_version").fetchone()[0] == MEMORY_SCHEMA_VERSION


@pytest.mark.parametrize("version", [1, MEMORY_SCHEMA_VERSION + 1])
def test_incompatible_database_refuses_writes_without_partial_tables(tmp_path, version):
    path = tmp_path / "old.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE choices (key TEXT)")
        db.execute(f"PRAGMA user_version={version}")
        with pytest.raises(CliError) as exc:
            Memory(path).bind_ref("k", engine="local", kind="track", native_id="f" * 64)
        assert exc.value.code == "MEMORY_UNAVAILABLE"
        assert db.execute("PRAGMA user_version").fetchone()[0] == version
        assert db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [("choices",)]
        assert [c[1] for c in db.execute("PRAGMA table_info(choices)")] == ["key"]


def test_fresh_lock_being_written_is_not_stolen(tmp_path):
    path = playback_lock_path("local", lock_dir=tmp_path)
    path.touch()
    with pytest.raises(CliError) as exc:
        with playback_mutex("local", lock_dir=tmp_path):
            pytest.fail("overlapping control")
    assert exc.value.code == "DESKTOP_BUSY" and path.exists()
