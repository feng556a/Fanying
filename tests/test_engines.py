"""Isolated tests for the multi-engine core, refs, migration, CLI shorthands and MCP."""

import asyncio
import io
import json
import os
import sqlite3
from contextlib import closing
from datetime import datetime

import pytest

from qqm_agent import cli
from qqm_agent.companion.memory import MEMORY_SCHEMA_VERSION, Memory, track
from qqm_agent.engines import (
    ENGINE_API_VERSION,
    EngineDescriptor,
    EngineProbe,
    EngineService,
    EngineTrackRef,
    LocalMusicEngine,
    MusicEngine,
    QQMusicEngine,
    ReadOnlyTestEngine,
    acquire_demo_lock,
    default_registry,
    demo_lock_status,
    is_demo_active,
    parse_playlist_ref,
    parse_track_ref,
    release_demo_lock,
    try_parse_track_ref,
)
from qqm_agent.engines.guard import desktop_demo_guard, playback_lock_path, playback_mutex
from qqm_agent.errors import CliError
from qqm_agent.mcp_server import CompanionMcpServer, serve
from qqm_agent.storage import CatalogCache

MID = "0039MnYb0qxYhV"
HEX64 = "a" * 64
NOW = int(datetime(2026, 12, 18, 20).timestamp())


def invoke(capsys, *argv):
    code = cli.main(list(argv))
    out = capsys.readouterr()
    assert out.err == ""
    lines = out.out.splitlines()
    assert len(lines) == 1
    return code, json.loads(lines[0])


def test_track_and_playlist_ref_parsing_and_legacy_compatibility():
    assert parse_track_ref(f"qqmusic:mid:{MID}") == EngineTrackRef("qqmusic", "mid", MID)
    assert parse_track_ref(f"mid:{MID}") == EngineTrackRef("qqmusic", "mid", MID)
    assert parse_track_ref(MID) == EngineTrackRef("qqmusic", "mid", MID)
    assert parse_track_ref("id:97773") == EngineTrackRef("qqmusic", "id", "97773")
    assert parse_track_ref("97773") == EngineTrackRef("qqmusic", "id", "97773")
    # Only the first two colons are split so native IDs may contain colons.
    assert parse_track_ref("local:file:C:/Music/a:b.flac") == EngineTrackRef("local", "file", "C:/Music/a:b.flac")
    assert parse_track_ref(f"local:track:{HEX64.upper()}") == EngineTrackRef("local", "track", HEX64)
    assert parse_track_ref("demo:track:demo-0").to_str() == "demo:track:demo-0"

    assert try_parse_track_ref("晴天") is None
    assert try_parse_track_ref("demo:track:demo-1") == EngineTrackRef("demo", "track", "demo-1")
    assert try_parse_track_ref(MID) == EngineTrackRef("qqmusic", "mid", MID)

    assert parse_playlist_ref("123456").to_str() == "qqmusic:playlist:123456"
    assert parse_playlist_ref("local:playlist:road-trip").to_str() == "local:playlist:road-trip"

    for bad in ("", "qqmusic:mid:short", "qqmusic:id:0", "local:track:nothex", "BAD ENGINE:track:1", "only:two"):
        with pytest.raises(CliError) as exc:
            parse_track_ref(bad)
        assert exc.value.code == "INVALID_ARGUMENT"


def test_registry_enforces_unique_ids_api_version_and_valid_capabilities():
    reg = default_registry()
    ids = [item["id"] for item in reg.list_descriptors()]
    assert ids == ["qqmusic", "local", "demo", "reader"]
    assert [item["id"] for item in reg.list_descriptors(include_experimental=False)] == ["qqmusic", "local", "demo"]

    with pytest.raises(CliError) as dup:
        reg.register(ReadOnlyTestEngine())
    assert dup.value.code == "INVALID_ARGUMENT"

    class FutureEngine(MusicEngine):
        def describe(self):
            return EngineDescriptor(id="future", name="Future", api_version=ENGINE_API_VERSION + 1)

        async def probe(self):
            return EngineProbe(engine="future", state="ready")

    with pytest.raises(CliError) as bad_ver:
        reg.register(FutureEngine())
    assert bad_ver.value.code == "INVALID_ARGUMENT"

    class BadCapEngine(MusicEngine):
        def describe(self):
            return EngineDescriptor(id="badcap", name="Bad", capabilities=("nonexistent.cap",))

        async def probe(self):
            return EngineProbe(engine="badcap", state="ready")

    with pytest.raises(CliError) as bad_cap:
        reg.register(BadCapEngine())
    assert bad_cap.value.code == "INVALID_ARGUMENT"


def test_readonly_reader_engine_blocks_unsupported_ops_before_qqmusic(tmp_path):
    qq_touched = []

    class GuardQQ(QQMusicEngine):
        async def search(self, *args, **kwargs):
            qq_touched.append("search")
            return {}, False

        async def play_track(self, *args, **kwargs):
            qq_touched.append("play_track")
            return {}, False

    reg = default_registry(qqmusic_engine=GuardQQ())
    service = EngineService(reg, config_path=tmp_path / "config.json")

    now = asyncio.run(service.now("reader"))
    assert now["engine"] == "reader" and now["title"] == "沿海慢车" and now["ref"] is None
    assert all(value is False for value in now["controls"].values())

    caps = asyncio.run(service.capabilities("reader", allow_desktop_control=True))
    assert caps["declared"] == ["playback.now"]
    assert caps["effective"] == ["playback.now"]

    for coro in (
        service.search("晴天", engine_id="reader"),
        service.play("晴天", engine_id="reader"),
        service.control("pause", engine_id="reader"),
        service.launch(engine_id="reader"),
        service.song_link("reader:track:1", engine_id="reader"),
    ):
        with pytest.raises(CliError) as exc:
            asyncio.run(coro)
        assert exc.value.code == "ENGINE_UNSUPPORTED"
    assert qq_touched == []


def test_demo_engine_is_silent_isolated_and_cannot_become_default(tmp_path):
    service = EngineService(default_registry(), config_path=tmp_path / "config.json")

    status = asyncio.run(service.status("demo"))
    assert status["probe"]["state"] == "offline_demo"
    assert status["engine"]["demo"] is True

    with pytest.raises(CliError) as blocked:
        service.select_default_engine("demo")
    assert blocked.value.code == "ENGINE_DEMO_BLOCKED"
    assert service.default_engine_id == "qqmusic"

    found, cached = asyncio.run(service.search("渡轮", engine_id="demo"))
    assert cached is False and found["demo"] is True and found["items"][0]["url"] is None
    assert found["items"][0]["ref"]["uri"] == "demo:track:demo-0"

    played = asyncio.run(service.play("demo:track:demo-2", engine_id="demo"))
    assert played["played"] is False and played["demo"] is True and played["status"] == "simulated"
    now = asyncio.run(service.now("demo"))
    assert now["title"] == "蓝色信号灯" and now["demo"] is True

    paused = asyncio.run(service.control("pause", engine_id="demo"))
    assert paused["played"] is False and paused["demo"] is True
    assert asyncio.run(service.now("demo"))["status"] == "paused"

    with pytest.raises(CliError) as conflict:
        asyncio.run(service.play("demo:track:demo-1", engine_id="qqmusic", dry_run=True))
    assert conflict.value.code == "ENGINE_CONFLICT"


def test_memory_v1_to_v2_migration_creates_backup_and_is_idempotent(tmp_path):
    db_path = tmp_path / "memory.sqlite3"
    song = track({"title": "晴天", "artist": "周杰伦", "album": "叶惠美", "mid": MID})
    legacy_play = track({"title": "旧曲", "artist": "旧歌手", "album": "旧专辑"})

    # Seed a legacy v1 SQLite database (user_version == 0, no track_refs table, no updated_at).
    with closing(sqlite3.connect(db_path)) as db, db:
        db.executescript("""
            CREATE TABLE plays (
             id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL, at INTEGER NOT NULL,
             title TEXT NOT NULL, artist TEXT NOT NULL, album TEXT NOT NULL,
             genre TEXT NOT NULL, language TEXT NOT NULL, origin TEXT NOT NULL,
             context TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', UNIQUE(key,at)
            );
            CREATE TABLE choices (
             key TEXT PRIMARY KEY, title TEXT NOT NULL, artist TEXT NOT NULL, album TEXT NOT NULL,
             genre TEXT NOT NULL, language TEXT NOT NULL, mid TEXT NOT NULL,
             vote TEXT NOT NULL DEFAULT '', offered INTEGER NOT NULL DEFAULT 0,
             favorite INTEGER NOT NULL DEFAULT 0
            );
        """)
        db.execute(
            "INSERT INTO plays(key,at,title,artist,album,genre,language,origin,context) VALUES(?,?,?,?,?,?,?,?,?)",
            (legacy_play["key"], NOW - 3600, legacy_play["title"], legacy_play["artist"], legacy_play["album"], "", "", "together", "personal"),
        )
        db.execute(
            "INSERT INTO choices(key,title,artist,album,genre,language,mid,vote) VALUES(?,?,?,?,?,?,?,?)",
            (song["key"], song["title"], song["artist"], song["album"], "", "", MID, "like"),
        )

    mem = Memory(db_path, clock=lambda: NOW)
    # Trigger write-path migration.
    assert mem.bind_ref(song["key"], engine="local", kind="file", native_id="music/qingtian.flac") is True
    backup = tmp_path / "memory.sqlite3.v1.bak"
    assert backup.is_file()
    assert mem.schema_version() == MEMORY_SCHEMA_VERSION

    # Legacy data preserved intact; valid QQ MID backfilled automatically; unlinked play kept unlinked.
    plays, choices, _ = mem.read_all()
    assert len(plays) == 1 and plays[0]["key"] == legacy_play["key"]
    assert choices[song["key"]]["mid"] == MID and choices[song["key"]]["vote"] == "like"
    assert mem.resolve_ref(engine="qqmusic", kind="mid", native_id=MID) == song["key"]
    assert mem.resolve_ref(engine="local", kind="file", native_id="music/qingtian.flac") == song["key"]
    assert mem.refs_for(legacy_play["key"]) == []
    assert len(mem.refs_for(song["key"])) == 2

    # Idempotent re-migration & unbind.
    mem.react([song], "like")
    assert len(mem.refs_for(song["key"])) == 2
    assert mem.unbind_ref(engine="local", kind="file", native_id="music/qingtian.flac") is True
    assert mem.resolve_ref(engine="local", kind="file", native_id="music/qingtian.flac") is None


def test_catalog_cache_namespace_isolates_responses_and_pacing(tmp_path):
    now = [1000.0]
    qq_cache = CatalogCache(tmp_path / "catalog.sqlite3", clock=lambda: now[0], interval=1.0)
    other_cache = CatalogCache(tmp_path / "catalog.sqlite3", clock=lambda: now[0], interval=1.0, namespace="other")

    qq_cache.put("anon:search:q", {"engine": "qqmusic"}, 60)
    other_cache.put("anon:search:q", {"engine": "other"}, 60)
    assert qq_cache.get("anon:search:q") == {"engine": "qqmusic"}
    assert other_cache.get("anon:search:q") == {"engine": "other"}

    qq_cache.cooldown(30)
    assert qq_cache.take_slot() > 0
    assert other_cache.take_slot() == 0.0


def test_cli_engine_commands_shorthands_and_legacy_semantics(capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QQM_CACHE_DIR", str(tmp_path / "cache"))

    code, listed = invoke(capsys, "engine", "list")
    assert code == 0 and listed["ok"] is True
    assert listed["data"]["default_engine"] == "qqmusic"
    assert [e["id"] for e in listed["data"]["engines"]] == ["qqmusic", "local", "demo", "reader"]

    code, st = invoke(capsys, "engine", "status", "--engine", "reader")
    assert code == 0 and st["data"]["probe"]["state"] == "ready"
    assert st["data"]["engine"]["capabilities"] == ["playback.now"]

    code, now_reader = invoke(capsys, "now", "--engine", "reader")
    assert code == 0 and now_reader["data"]["title"] == "沿海慢车"

    code, denied_demo = invoke(capsys, "engine", "use", "demo")
    assert code == 8 and denied_demo["error"]["code"] == "ENGINE_DEMO_BLOCKED"

    code, dry_play = invoke(capsys, "play", f"qqmusic:mid:{MID}", "--dry-run")
    assert code == 0 and dry_play["data"]["planned"] is True and dry_play["data"]["engine"] == "qqmusic"

    code, conflict = invoke(capsys, "play", "demo:track:demo-0", "--engine", "qqmusic", "--dry-run")
    assert code == 2 and conflict["error"]["code"] == "ENGINE_CONFLICT"

    code, unsup = invoke(capsys, "play", "晴天", "--engine", "reader")
    assert code == 3 and unsup["error"]["code"] == "ENGINE_UNSUPPORTED"

    code, demo_play = invoke(capsys, "play", "demo:track:demo-1", "--engine", "demo")
    assert code == 0 and demo_play["data"]["played"] is False and demo_play["data"]["demo"] is True

    code, demo_search = invoke(capsys, "search", "渡轮", "--engine", "demo")
    assert code == 0 and demo_search["data"]["items"][0]["title"] == "末班渡轮"

    code, demo_info = invoke(capsys, "song", "info", "demo:track:demo-0")
    assert code == 0 and demo_info["data"]["title"] == "末班渡轮"

    code, rec = invoke(capsys, "recommend", "--offset", "0")
    assert code == 0 and rec["data"]["song"] is not None

    # Legacy `player play <mid>` still defaults to official link handoff.
    code, legacy = invoke(capsys, "player", "play", MID, "--dry-run")
    assert code == 0 and legacy["data"]["route"] == "qqmusic_official_page"

    # Persist a real default engine in isolated temp LOCALAPPDATA.
    code, used = invoke(capsys, "engine", "use", "reader")
    assert code == 0 and used["data"]["default_engine"] == "reader"
    code, now_default = invoke(capsys, "now")
    assert code == 0 and now_default["data"]["engine"] == "reader"


def test_mcp_multi_engine_status_isolation_and_permission_boundaries(tmp_path):
    mem = Memory(tmp_path / "mcp-engines.db", clock=lambda: NOW)
    service = EngineService(default_registry(), config_path=tmp_path / "config.json")
    readonly_server = CompanionMcpServer(
        allow_feedback=False,
        allow_desktop_control=False,
        memory_factory=lambda: mem,
        engine_service_factory=lambda: service,
    )

    def call_all(srv, reqs):
        raw = b"".join((json.dumps(m, ensure_ascii=False) + "\n").encode("utf-8") for m in reqs)
        out = io.BytesIO()
        assert serve(stdin=io.BytesIO(raw), stdout=out, server=srv) == 0
        return [json.loads(line) for line in out.getvalue().decode("utf-8").splitlines() if line.strip()]

    replies = call_all(readonly_server, [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "qqm_engine_status", "arguments": {"engine": "reader"}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "qqm_player_now", "arguments": {"engine": "reader"}}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "qqm_song_lookup", "arguments": {"action": "search", "query": "晴天", "engine": "reader"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "qqm_song_lookup", "arguments": {"action": "search", "query": "渡轮", "engine": "demo"}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "qqm_player_control", "arguments": {"action": "pause", "engine": "demo"}}},
    ])
    assert replies[0]["result"]["isError"] is False
    assert replies[0]["result"]["structuredContent"]["effective"] == ["playback.now"]
    assert replies[1]["result"]["structuredContent"]["title"] == "沿海慢车"
    assert replies[2]["result"]["isError"] is True
    assert replies[2]["result"]["structuredContent"]["error"]["code"] == "ENGINE_UNSUPPORTED"
    assert replies[3]["result"]["isError"] is False
    assert replies[3]["result"]["structuredContent"]["items"][0]["title"] == "末班渡轮"
    # Switching engine to demo never bypasses allow_desktop_control gate.
    assert replies[4]["result"]["isError"] is True
    assert not mem.path.exists()


def test_local_music_engine_delegates_to_desktop_local_request(tmp_path):
    calls = []
    sample_ref = f"local:track:{HEX64}"
    sample = {"key": HEX64, "ref": sample_ref, "title": "夜航船", "artist": "海湾乐队", "album": "港灯", "mid": ""}

    def fake_request(action, **kwargs):
        calls.append((action, kwargs))
        if action == "search":
            return {"items": [sample], "total": 1}
        if action == "now":
            return {
                "engine": "local",
                "ref": sample_ref,
                "title": sample["title"],
                "artist": sample["artist"],
                "album": sample["album"],
                "status": "playing",
                "position_ms": 12000,
                "end_ms": 180000,
            }
        if action == "control":
            return {"engine": "local", "status": "paused", "title": sample["title"]}
        if action == "play-result":
            return {"played": True, "status": "playing", "ref": sample_ref}
        raise AssertionError(action)

    reg = default_registry(local_engine=LocalMusicEngine(request_fn=fake_request))
    service = EngineService(reg, config_path=tmp_path / "config.json", demo_lock_path=tmp_path / "demo.lock", lock_dir=tmp_path)

    st = asyncio.run(service.status("local"))
    assert st["probe"]["state"] == "ready"

    found, cached = asyncio.run(service.search("夜航", engine_id="local"))
    assert cached is False and found["items"][0]["ref"]["uri"] == f"local:track:{HEX64}"

    now = asyncio.run(service.now("local"))
    assert now["engine"] == "local" and now["ref"]["uri"] == f"local:track:{HEX64}"

    ctrl = asyncio.run(service.control("toggle", engine_id="local"))
    assert ctrl["operation"] == "pause"

    played = asyncio.run(service.play(f"local:track:{HEX64}", engine_id="local"))
    assert played["played"] is True and played["status"] == "playing_verified"
    assert ("play-result", {"key": HEX64, "confirm": True}) in calls

    # When desktop host is offline, probe degrades cleanly to unavailable.
    def offline(_action, **_kwargs):
        raise CliError("ENGINE_UNAVAILABLE", message="桌面端未运行")

    offline_reg = default_registry(local_engine=LocalMusicEngine(request_fn=offline))
    offline_service = EngineService(offline_reg, config_path=tmp_path / "config.json", demo_lock_path=tmp_path / "demo.lock")
    off_status = asyncio.run(offline_service.status("local"))
    assert off_status["probe"]["state"] == "unavailable" and off_status["probe"]["available"] == []


def test_cross_process_demo_lock_blocks_real_playback_but_allows_reads_and_stale_recovery(capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QQM_CACHE_DIR", str(tmp_path / "cache"))
    lock_file = tmp_path / "qqmusic-agent" / "demo-session.lock"

    # Stale lock (dead PID) must not block real playback.
    acquire_demo_lock(pid=99999999, owner="crashed-desktop", lock_path=lock_file)
    st = demo_lock_status(lock_path=lock_file, pid_alive=lambda p: p == os.getpid())
    assert st["active"] is False and st["stale"] is True
    assert release_demo_lock(pid=12345, lock_path=lock_file) is False
    assert release_demo_lock(pid=99999999, lock_path=lock_file) is True

    # Live lock blocks real playback across EngineService, legacy CLI and MCP, while keeping reads and demo working.
    with desktop_demo_guard(owner="desktop", lock_path=lock_file):
        assert is_demo_active(lock_path=lock_file) is True
        service = EngineService(default_registry(), config_path=tmp_path / "config.json", demo_lock_path=lock_file, lock_dir=tmp_path)
        assert service.list_engines()["demo_lock_active"] is True

        with pytest.raises(CliError) as exc1:
            asyncio.run(service.control("pause", engine_id="qqmusic"))
        assert exc1.value.code == "ENGINE_DEMO_BLOCKED"

        # Demo playback and read-only queries still work.
        demo_ctrl = asyncio.run(service.control("pause", engine_id="demo"))
        assert demo_ctrl["played"] is False and demo_ctrl["demo"] is True
        assert asyncio.run(service.now("reader"))["title"] == "沿海慢车"

        # Legacy CLI real playback blocked with exit code 8.
        code, err = invoke(capsys, "player", "pause")
        assert code == 8 and err["error"]["code"] == "ENGINE_DEMO_BLOCKED"

        # MCP real playback blocked even with allow_desktop_control=True.
        srv = CompanionMcpServer(allow_desktop_control=True)
        raw = (json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "qqm_player_control", "arguments": {"action": "pause"}},
        }) + "\n").encode("utf-8")
        out = io.BytesIO()
        assert serve(stdin=io.BytesIO(raw), stdout=out, server=srv) == 0
        reply = json.loads(out.getvalue().decode("utf-8").splitlines()[0])
        assert reply["result"]["isError"] is True
        assert reply["result"]["structuredContent"]["error"]["code"] == "ENGINE_DEMO_BLOCKED"

    assert is_demo_active(lock_path=lock_file) is False


def test_playback_mutex_enforces_per_engine_exclusion_and_recovers_stale_lock(tmp_path):
    with playback_mutex("qqmusic", lock_dir=tmp_path):
        with pytest.raises(CliError) as busy:
            with playback_mutex("qqmusic", lock_dir=tmp_path):
                pass
        assert busy.value.code == "DESKTOP_BUSY"
        # Different engine is not blocked.
        with playback_mutex("local", lock_dir=tmp_path):
            pass

    # Stale lock left by a dead PID is cleared automatically.
    lock_file = playback_lock_path("qqmusic", lock_dir=tmp_path)
    lock_file.write_text(json.dumps({"pid": 99999999, "engine": "qqmusic", "token": "dead"}), encoding="utf-8")
    with playback_mutex("qqmusic", lock_dir=tmp_path, pid_alive=lambda p: p == os.getpid()):
        assert lock_file.is_file()
    assert not lock_file.exists()


def test_qqmusic_adapter_rejects_confirmation_for_a_different_recording():
    from qqm_agent.contract import DESKTOP_ROUTE

    class Catalog:
        async def get(self, action, ref):
            return {"songmid": MID}, False

    class Desktop:
        @staticmethod
        async def play_track(info):
            return {"status": "playing_verified", "route": DESKTOP_ROUTE,
                    "played": True, "songmid": "12345678901234"}

    adapter = QQMusicEngine(catalog_factory=Catalog, desktop_loader=lambda: Desktop)
    with pytest.raises(CliError) as exc:
        asyncio.run(adapter.play_track(EngineTrackRef("qqmusic", "mid", MID)))
    assert exc.value.code == "DESKTOP_PLAYBACK_UNCONFIRMED"
