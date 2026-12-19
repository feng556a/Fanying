import asyncio
import functools
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from qqm_agent import cli
from qqm_agent.auth import AuthSession
from qqm_agent.catalog import Catalog, sdk_request
from qqm_agent.errors import CliError
from qqm_agent.storage import CatalogCache
from qqm_agent.tracks import RIGHTS

MID = "0039MnYb0qxYhV"
SECOND = "0029MnYb0qxYhV"
PLAYLIST_ID = 9100000000000001
SONG = {"id": 97773, "mid": MID, "name": "Piano idea", "singer": [{"name": "歌手甲"}],
        "album": {"name": "Acoustic"}, "interval": 180, "bpm": 96}
ALT = {"id": 221, "mid": SECOND, "name": "另一个版本", "singer": [], "interval": 290}
PLAYLIST = {"id": PLAYLIST_ID, "dirid": 4, "title": "参考歌单", "songnum": 3, "nick": "discarded fixture"}
LRC = "[00:05.00]测试甲\n[00:06.50]测试乙\n[00:15.00]测试丙\n[01:00.00]测试甲\n[01:01.50]测试乙\n[01:10.00]测试丙"


class SelectedAccount:
    def __init__(self, generation="a"):
        fixture = SimpleNamespace(musickey_create_time=0, key_expires_in=0, musicid=123, encrypt_uin="fixture")
        self.current = AuthSession(generation, fixture)

    def load(self):
        return self.current

    @contextmanager
    def guard(self, session):
        if self.current is not session:
            raise CliError("AUTH_SESSION_CHANGED")
        yield


def invoke(capsys, *argv):
    exit_code = cli.main(list(argv))
    captured = capsys.readouterr()
    assert captured.err == ""
    assert len(captured.out.splitlines()) == 1
    return exit_code, json.loads(captured.out)


@pytest.fixture
def live_cli(monkeypatch, tmp_path):
    calls = []
    account = SelectedAccount()
    scoped = CatalogCache(tmp_path / "auth-cache", interval=0)
    monkeypatch.setenv("QQM_CACHE_DIR", str(tmp_path / "anonymous"))
    monkeypatch.setattr(cli, "CatalogCache", functools.partial(CatalogCache, interval=0))
    monkeypatch.setattr(cli, "auth_cache_path", lambda: scoped.path)
    monkeypatch.setattr(cli, "AuthStore", lambda: account)

    async def request(operation, *args, credential=None):
        calls.append((operation, args, credential is not None))
        if operation == "me.info":
            return {"identity": {"vip": 1}, "svip": 0, "max_dir_num": 110, "max_song_num": 5000, "owner": "discarded fixture"}
        if operation in ("me.created", "me.fav"):
            row = PLAYLIST if operation == "me.created" else {**PLAYLIST, "id": PLAYLIST_ID + 1}
            return {"playlists": [row], "total": 1}
        if operation in ("playlist.show", "me.likes"):
            return {"info": PLAYLIST, "songs": [SONG, ALT, {"id": 0, "mid": ""}], "total": 3, "hasmore": 0}
        if operation == "info":
            return {"track": SONG}
        if operation == "lyric":
            return {"lyric": LRC}
        if operation == "comments":
            return {"comments": [{"content": "适合找段落灵感", "praise_num": 12}], "has_more": False}
        if operation == "chart.show":
            top_id, _ = args
            return {"info": {"id": top_id, "name": "榜单 " + str(top_id), "period": "17"},
                    "songs": [SONG, ALT] if top_id == 26 else [ALT]}
        raise ValueError(operation)

    monkeypatch.setattr(cli, "Catalog", functools.partial(Catalog, request=request))
    return account, calls


def test_private_info_and_playlist_projections_omit_owner_data(capsys, live_cli):
    _, reply = invoke(capsys, "me", "info", "--raw")
    assert reply["data"] == {"vip": True, "svip": False, "max_dir_num": 110, "max_song_num": 5000, "raw": {}}
    _, reply = invoke(capsys, "me", "playlists", "--limit", "2")
    assert [item["kind"] for item in reply["data"]["items"]] == ["created", "fav"]
    assert reply["data"]["items"][0]["playlist_id"] == str(PLAYLIST_ID)
    assert reply["data"]["items"][1]["rights"] == RIGHTS
    assert "discarded fixture" not in json.dumps(reply)
    _, favorites = invoke(capsys, "me", "playlists", "--kind", "fav")
    assert len(favorites["data"]["items"]) == 1
    _, liked = invoke(capsys, "me", "likes", "--limit", "3", "--page", "2")
    assert [item["songmid"] for item in liked["data"]["items"]] == [MID, SECOND]
    assert liked["data"]["page"] == 2 and liked["data"]["unavailable_count"] == 1
    assert [call for call in live_cli[1] if call[0] == "me.likes"] == [("me.likes", (3, 2), True)]


def test_me_requires_auth_and_public_playlist_attaches_it_only_when_present(capsys, live_cli):
    account, calls = live_cli
    _, first = invoke(capsys, "playlist", "show", str(PLAYLIST_ID), "--page", "2")
    assert first["data"]["rights"] == RIGHTS
    account.current = None
    status, private = invoke(capsys, "me", "likes")
    assert status == 4 and private["error"]["code"] == "AUTH_REQUIRED"
    _, second = invoke(capsys, "playlist", "show", str(PLAYLIST_ID), "--page", "2")
    assert second["data"]["playlist"]["playlist_id"] == str(PLAYLIST_ID)
    assert [(op, args[-1], auth) for op, args, auth in calls] == [
        ("playlist.show", 2, True), ("playlist.show", 2, False),
    ]


def test_cache_legacy_anonymous_entries_never_feed_logged_in_scope(tmp_path):
    cache = CatalogCache(tmp_path / "db", interval=0)
    suffix = json.dumps(["qqmusic-api-python/0.9.0", "public", 1, "search", "song", "demo", 5])
    cache.put(suffix, {"data": {"other": "legacy anonymous"}, "raw": {}}, 60)
    account = SelectedAccount()

    async def request(operation, *_args, credential=None):
        assert operation == "search" and credential is not None
        return {"song": [SONG], "total_num": 1}

    async def compare():
        anon, anon_hit = await Catalog(cache, request=request).get("search", "song", "demo", 5)
        assert anon_hit and anon["other"] == "legacy anonymous"
        auth = Catalog(cache, request=request, auth=account)
        first, first_hit = await auth.get("search", "song", "demo", 5)
        second, second_hit = await auth.get("search", "song", "demo", 5)
        assert not first_hit and second_hit and first == second
        assert first["items"][0]["songmid"] == MID

    asyncio.run(compare())
    with sqlite3.connect(cache.path) as db:
        assert any(key.startswith("auth:a:") for (key,) in db.execute("SELECT key FROM response"))


def test_auth_scope_changes_prevent_inflight_response_from_repopulating_cache(tmp_path):
    cache = CatalogCache(tmp_path / "catalog", interval=0)
    account = SelectedAccount()

    async def request(*args, **kwargs):
        account.current = None
        return {"song": [SONG], "total_num": 1}

    with pytest.raises(CliError) as error:
        asyncio.run(Catalog(cache, request=request, auth=account).get("search", "song", "demo", 5))
    assert error.value.code == "AUTH_SESSION_CHANGED"
    assert cache.clear_authenticated() == 0


@pytest.mark.parametrize("reason,retries", [("credential_invalid", True), ("verification_required", False)])
def test_public_fallback_is_for_definitively_invalid_login_only(tmp_path, reason, retries):
    cache = CatalogCache(tmp_path / "catalog", interval=0)
    traces = []

    async def request(operation, *args, credential=None):
        traces.append(credential is not None)
        if credential is not None:
            raise CliError("AUTH_REQUIRED", reason=reason)
        return {"track": SONG}

    catalog = Catalog(cache, request=request, auth=SelectedAccount())
    if retries:
        assert asyncio.run(catalog.get("info", "synthetic"))[0]["songmid"] == MID
    else:
        with pytest.raises(CliError):
            asyncio.run(catalog.get("info", "synthetic"))
    assert traces == ([True, False] if retries else [True])


def test_sdk_routes_playlist_and_favorites_with_real_parameter_names(monkeypatch):
    from contextlib import asynccontextmanager
    from qqm_agent import catalog
    calls = []

    def record(name):
        async def handler(*args, **kwargs):
            calls.append((name, args, kwargs))
            return {"ok": True}
        return handler

    @asynccontextmanager
    async def scope(_credential):
        user = SimpleNamespace(get_created_songlist=record("created"), get_fav_songlist=record("fav"),
                               get_fav_song=record("likes"), get_vip_info=record("vip"))
        yield SimpleNamespace(user=user, songlist=SimpleNamespace(get_detail=record("details")))

    monkeypatch.setattr(catalog, "client_scope", scope)
    profile = SelectedAccount().current.credential

    async def query():
        for op, args in [("me.created", (40,)), ("me.fav", (25,)), ("me.likes", (30, 2)),
                         ("me.info", ()), ("playlist.show", (PLAYLIST_ID, 30, 3))]:
            await sdk_request(op, *args, credential=profile)

    asyncio.run(query())
    assert calls == [
        ("created", (123,), {}), ("fav", ("fixture",), {"page": 1, "num": 25}),
        ("likes", ("fixture",), {"page": 2, "num": 30}), ("vip", (), {}),
        ("details", (PLAYLIST_ID,), {"page": 3, "num": 30}),
    ]


def test_brief_loads_cc0_only_and_exports_formatted_reference_json(capsys, live_cli, tmp_path):
    path = tmp_path / "manifest.json"
    (tmp_path / "piano.mp3").write_bytes(b"synthetic")
    path.write_text(json.dumps([
        {"file": "piano.mp3", "title": "Piano", "tags": ["piano"], "bpm": 96, "seconds": 20,
         "license": "CC0-1.0（可商用、无需署名）", "source": "https://example.invalid/asset"},
        {"file": "skip.mp3", "title": "Excluded", "license": "CC BY-NC"},
    ]), encoding="utf-8")
    out = tmp_path / "render" / "music_brief.json"
    code, value = invoke(capsys, "studio", "brief", MID, "--with-lyrics", "--with-comments",
                         "--local-bgm-manifest", str(path), "--out", str(out))
    assert code == 0
    data = value["data"]
    assert data["source_license"] == "reference_only" and data["publish_allowed"] is False
    assert data["bpm"] == 96 and data["bpm_basis"] == "catalog"
    assert data["pacing_hints"]["lyric_lines_per_minute"] == 2
    assert data["comments_reference"]["read_count"] == 1
    assert data["mix_reference"]["listening_measured"] is False
    tracks = data["safe_bgm_strategy"]
    assert [item["title"] for item in tracks["track_a_royalty_free"]["local_cc0_candidates"]] == ["Piano"]
    assert tracks["track_a_royalty_free"]["local_cc0_candidates"][0]["file_available"]
    assert tracks["track_a_royalty_free"]["freesound_queries"][0].startswith("piano")
    assert {"ms": 60_000, "label": "01:00.0", "kind": "repeated_lyric_candidate"} in tracks["track_b_official_library"]["timeline_markers"]
    assert len(out.read_text(encoding="utf-8").splitlines()) > 1
    assert json.loads(out.read_text(encoding="utf-8")) == data
    assert value["meta"]["output_path"] == str(out)


def test_missing_manifest_is_empty_and_unmeasured_timeline_is_empty(capsys, live_cli, tmp_path):
    _, result = invoke(capsys, "studio", "brief", MID, "--local-bgm-manifest", str(tmp_path / "missing.json"))
    strategy = result["data"]["safe_bgm_strategy"]
    assert strategy["track_a_royalty_free"]["manifest_state"] == "missing"
    assert strategy["track_a_royalty_free"]["local_cc0_candidates"] == []
    assert strategy["track_b_official_library"]["timeline_markers"] == []
    assert result["data"]["pacing_hints"]["timed_line_count"] is None


def test_playlist_brief_keeps_unknown_bpm_out_of_measured_bins(capsys, live_cli, tmp_path):
    path = tmp_path / "playlist-brief.json"
    _, result = invoke(capsys, "studio", "playlist-brief", str(PLAYLIST_ID), "--limit", "2", "--out", str(path))
    data = result["data"]
    assert data["publish_allowed"] is False
    assert data["source_license"] == "reference_only"
    assert data["bpm_distribution"]["known"] == 1 and data["bpm_distribution"]["missing"] == 1
    assert [item["count"] for item in data["duration_seconds_distribution"]["bins"]] == [0, 1, 1]
    assert json.loads(path.read_text(encoding="utf-8"))["tracks"][1]["bpm_basis"] is None


def test_trends_deduplicates_songs_preserving_chart_source_and_rank(capsys, live_cli):
    code, result = invoke(capsys, "studio", "trends", "--charts", "26,62,26,27", "--limit", "2")
    data = result["data"]
    assert code == 0 and data["publish_allowed"] is False
    assert [chart["top_id"] for chart in data["charts"]] == [26, 62, 27]
    assert [entry["songmid"] for entry in data["items"]] == [MID, SECOND]
    assert [(src["top_id"], src["rank"]) for src in data["items"][1]["chart_sources"]] == [(26, 2), (62, 1), (27, 1)]
    assert data["items"][1]["url"].endswith(SECOND)


@pytest.mark.parametrize("argv", [
    ("studio", "brief", MID), ("studio", "playlist-brief", str(PLAYLIST_ID)),
    ("studio", "trends"), ("auth", "qr-start", "--type", "wx"), ("auth", "login"),
])
def test_dry_run_never_writes_artifacts_or_requests_network(capsys, monkeypatch, tmp_path, argv):
    from qqm_agent.auth import AuthStore

    def blocked(*args, **kwargs):
        pytest.fail("dry-run performed an effect")

    monkeypatch.setattr(cli, "AuthStore", lambda: AuthStore(tmp_path / "private"))
    monkeypatch.setattr(cli, "Catalog", blocked)
    monkeypatch.setattr(cli, "CatalogCache", blocked)
    monkeypatch.setattr(cli, "run_auth", blocked)
    file = tmp_path / "new" / ("planned.png" if argv[0] == "auth" else "planned.json")
    code, result = invoke(capsys, *argv, "--out", str(file), "--dry-run")
    assert code == 0 and result["data"]["planned"] is True
    assert not file.parent.exists() and not (tmp_path / "private").exists()
