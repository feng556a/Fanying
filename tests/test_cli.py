import functools
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import qqm_agent
from qqm_agent import cli, player
from qqm_agent.catalog import Catalog
from qqm_agent.contract import COMMANDS
from qqm_agent.errors import CliError
from qqm_agent.storage import CatalogCache
from qqm_agent.tracks import TrackRef

MID = "0039MnYb0qxYhV"
PLAYLIST_ID = 9007199254740993
DESKTOP_RESULT = {
    "status": "playing_verified", "played": True, "route": "qqmusic_desktop_uia",
    "evidence": {"observed": "offline_fixture"},
}
SONG = {
    "id": 97773, "mid": MID, "name": "晴天",
    "singer": [{"id": 4558, "name": "周杰伦"}],
    "album": {"name": "叶惠美"}, "pay": {"pay_play": 1},
    "interval": 269, "bpm": 0, "internal": {"private_format": "ignored"},
}


@pytest.fixture(autouse=True)
def isolated_cli_storage(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local-app-data"))
    monkeypatch.setenv("QQM_CACHE_DIR", str(tmp_path / "cache"))


def invoke(capsys, *args):
    status = cli.main(list(args))
    out = capsys.readouterr()
    assert len(out.out.splitlines()) == 1
    assert out.err == ""
    response = json.loads(out.out)
    assert response["ok"] is (status == 0)
    return status, response, out.out


@pytest.fixture
def catalog(monkeypatch, tmp_path):
    calls = []

    async def request(operation, *args):
        calls.append((operation, args))
        match operation:
            case "search":
                return {"song": [SONG], "total_num": 1, "nextpage": -1, "perpage": 10}
            case "info":
                return {"track": SONG}
            case "lyric":
                return {"songID": 97773, "lyric": "[00:01.00]测试行\n[00:02.00]下一行"}
            case "comments":
                return {"comments": [{"content": "公开评论", "time": 100, "userid": "excluded"}], "has_more": True}
            case "playlist.show":
                return {"info": {"id": PLAYLIST_ID, "dirid": 3, "title": "样本歌单", "songnum": 192},
                        "songs": [SONG], "total": 192, "hasmore": True}
            case _:
                raise AssertionError(operation)

    monkeypatch.setenv("QQM_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(cli, "Catalog", functools.partial(Catalog, request=request))
    monkeypatch.setattr(cli, "CatalogCache", functools.partial(CatalogCache, interval=0))
    return calls


def test_schema_and_json_help(capsys):
    _, full, _ = invoke(capsys, "schema")
    assert len(full["data"]["commands"]) == len(COMMANDS)
    desktop = next(cmd for cmd in full["data"]["commands"] if cmd["command"] == "player play-playlist")
    assert desktop["effect"] == "desktop" and desktop["result_type"] == "desktop_playback"
    assert full["data"]["types"]["desktop_playback"]["route"] == "qqmusic_desktop_uia"
    assert all(code in full["data"]["error_codes"] for code in (
        "DESKTOP_UNAVAILABLE", "DESKTOP_TARGET_NOT_FOUND", "DESKTOP_TARGET_AMBIGUOUS",
        "DESKTOP_PLAYBACK_UNCONFIRMED", "DESKTOP_BUSY",
    ))
    assert full["data"]["error_codes"]["AUTH_REQUIRED"]["exit_code"] == 4
    _, subset, _ = invoke(capsys, "schema", "song.lyric")
    assert [c["command"] for c in subset["data"]["commands"]] == ["song lyric"]
    _, help_data, _ = invoke(capsys, "player", "--help")
    assert {c["command"] for c in help_data["data"]["commands"]} == {
        "player now", "player play", "player pause", "player toggle", "player next", "player prev", "player launch",
        "player play-playlist",
    }


def test_version_pretty_and_compact_are_single_line(capsys):
    _, compact, compact_text = invoke(capsys, "--version", "--compact")
    _, pretty, pretty_text = invoke(capsys, "--pretty", "--version")
    assert compact == pretty
    assert compact["data"]["version"] == qqm_agent.__version__
    assert '"ok": true' in pretty_text and '"ok":true' in compact_text


def test_mcp_and_companion_discover_dry_run(capsys):
    _, mcp_ro, _ = invoke(capsys, "mcp", "--dry-run")
    assert mcp_ro["data"]["route"] == "mcp_stdio"
    assert mcp_ro["data"]["allow_feedback"] is False
    assert "qqm_companion_discover" in mcp_ro["data"]["tools"]
    assert "qqm_companion_react" not in mcp_ro["data"]["tools"]
    _, mcp_rw, _ = invoke(capsys, "mcp", "--allow-feedback", "--allow-desktop-control", "--dry-run")
    assert "qqm_companion_react" in mcp_rw["data"]["tools"]
    assert "qqm_player_control" in mcp_rw["data"]["tools"]
    _, disc_plan, _ = invoke(capsys, "companion", "discover", "--lane", "xiya", "--limit", "4", "--dry-run")
    assert disc_plan["data"]["route"] == "catalog"
    assert disc_plan["data"]["arguments"]["lane"] == "xiya"
    _, shelf_res, _ = invoke(capsys, "companion", "shelf")
    assert shelf_res["data"]["total"] == 8 and shelf_res["data"]["growth"]["seed"] == 8


@pytest.mark.parametrize("args", [
    (), ("search",), ("unknown-entry",), ("chart", "show", "0"),
    ("search", "x", "--limit", "51"), ("search", "x", "--type", "bogus"),
    ("song", "info", "https://example.org/track"), ("song", "info", "9999999999999999999"),
    ("song", "info", "00000000000000"),
    ("--pretty", "schema", "--compact"), ("player", "play", "--open-link"),
    ("search", "  "), ("--version", "schema"),
    ("player", "play", "--desktop"),
    ("player", "play", MID, "--open-link", "--desktop", "--dry-run"),
    ("player", "play-playlist", "0"),
    ("player", "play-playlist", "9223372036854775808"),
    ("player", "play-playlist", "123", "--open-link"),
    ("player", "play-playlist", "123", "--desktop"),
])
def test_invalid_arguments_always_return_envelope(capsys, args):
    status, response, _ = invoke(capsys, *args)
    assert status == 2
    assert set(response) == {"ok", "error"}
    assert response["error"]["code"] == "INVALID_ARGUMENT"
    assert response["error"]["hint"]


def test_search_rights_raw_cache_and_no_cache(capsys, catalog):
    _, first, first_text = invoke(capsys, "--raw", "search", "晴天")
    assert first["meta"] == {"source": "catalog", "cached": False}
    assert first["data"]["items"][0]["rights"] == "personal_streaming_only"
    assert first["data"]["items"][0]["songid"] == "97773"
    assert first["data"]["raw"]["song"][0]["rights"] == "personal_streaming_only"
    assert "internal" not in first_text
    _, second, _ = invoke(capsys, "search", "晴天", "--compact")
    assert second["meta"]["cached"] and "raw" not in second["data"]
    _, uncached, _ = invoke(capsys, "search", "晴天", "--no-cache")
    assert not uncached["meta"]["cached"]
    assert [n for n, _ in catalog] == ["search", "search"]


def test_lrc_is_a_json_string_instead_of_output_lines(capsys, catalog):
    _, result, text = invoke(capsys, "song", "lyric", MID, "--pretty")
    assert "\n" in result["data"]["lrc"]
    assert r"\n" in text and "测试行" in text
    assert result["data"]["rights"] == "personal_streaming_only"


def test_comments_mid_resolves_numeric_id_without_author_metadata(capsys, catalog):
    _, result, text = invoke(capsys, "song", "comments", MID, "--raw")
    assert result["data"]["songid"] == "97773"
    assert result["data"]["items"] == [{"content": "公开评论", "time": 100}]
    assert "userid" not in text
    assert catalog[-1] == ("comments", (97773,))


def test_auth_required_has_stable_exit_and_hint(capsys, monkeypatch, tmp_path):
    async def blocked(*args):
        raise CliError("AUTH_REQUIRED", upstream_code=2001)

    monkeypatch.setenv("QQM_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(cli, "Catalog", functools.partial(Catalog, request=blocked))
    status, response, _ = invoke(capsys, "search", "晴天")
    assert status == 4
    assert response["error"]["code"] == "AUTH_REQUIRED"
    assert response["error"]["details"]["upstream_code"] == 2001


@pytest.mark.parametrize("args,route", [
    (("player", "play", MID, "--open-link"), "qqmusic_official_page"),
    (("player", "launch"), "qqmusic_executable"),
    (("player", "next"), "smtc"),
    (("player", "play", MID, "--desktop"), "qqmusic_desktop_uia"),
    (("player", "play", "晴天", "--desktop"), "qqmusic_desktop_uia"),
    (("player", "play-playlist", str(PLAYLIST_ID)), "qqmusic_desktop_uia"),
    (("player", "now"), "smtc"),
    (("search", "晴天"), "catalog"),
    (("song", "lyric", MID), "catalog"),
])
def test_dry_run_avoids_all_target_calls(capsys, monkeypatch, args, route):
    def blocked(*a, **kw):
        raise AssertionError("dry run called a live action")

    for name in ("manager", "launch", "control", "track_handoff", "now"):
        monkeypatch.setattr(player, name, blocked)
    monkeypatch.setattr(cli, "Catalog", blocked)
    monkeypatch.setattr(cli, "CatalogCache", blocked)
    _, result, _ = invoke(capsys, *args, "--dry-run")
    data = result["data"]
    assert data["route"] == route
    assert data["planned"] is True
    if args[:2] == ("player", "play-playlist"):
        assert data["arguments"]["playlist_id"] == str(PLAYLIST_ID)
        assert data["lookup"] == "playlist_detail"


def test_known_mid_link_is_offline(capsys, catalog):
    _, result, _ = invoke(capsys, "song", "link", MID)
    assert result["data"]["url"] == f"https://y.qq.com/n/ryqq/songDetail/{MID}"
    assert catalog == []


def test_play_known_mid_hands_off_without_opening_browser(capsys, catalog, monkeypatch):
    def blocked(*args):
        raise AssertionError("unexpected browser launch")

    monkeypatch.setattr(player.webbrowser, "open", blocked)
    _, result, _ = invoke(capsys, "player", "play", MID)
    assert result["data"]["status"] == "link_ready"
    assert result["data"]["played"] is False
    assert catalog == []


@pytest.fixture
def desktop_bridge(monkeypatch):
    invocations = []

    async def track(item):
        invocations.append(("track", item))
        return DESKTOP_RESULT

    async def playlist(item):
        invocations.append(("playlist", item))
        return DESKTOP_RESULT

    monkeypatch.setattr(qqm_agent, "desktop", SimpleNamespace(play_track=track, play_playlist=playlist), raising=False)
    return invocations


@pytest.mark.parametrize("target,lookups", [
    (MID, [("info", (TrackRef("mid", MID),))]),
    ("id:97773", [("info", (TrackRef("id", 97773),)), ("info", (TrackRef("mid", MID),))]),
    ("晴天", [("search", ("song", "晴天", 10)), ("info", (TrackRef("mid", MID),))]),
])
def test_explicit_desktop_song_uses_canonical_mid_detail(capsys, catalog, desktop_bridge, target, lookups):
    _, reply, _ = invoke(capsys, "player", "play", target, "--desktop", "--raw")
    assert catalog == lookups
    [(kind, track)] = desktop_bridge
    assert kind == "track"
    assert track["songmid"] == MID and track["title"] == "晴天"
    assert track["artists"] == ["周杰伦"] and track["rights"] == "personal_streaming_only"
    assert "raw" not in track and "internal" not in track
    assert reply["data"] == DESKTOP_RESULT
    assert reply["meta"] == {"source": "qqmusic_desktop_uia", "cached": False}


def test_desktop_play_playlist_passes_normalized_page_and_keeps_full_target(capsys, catalog, desktop_bridge):
    _, reply, _ = invoke(capsys, "player", "play-playlist", str(PLAYLIST_ID))
    assert catalog == [("playlist.show", (PLAYLIST_ID, cli.DESKTOP_PLAYLIST_SAMPLE, 1))]
    [(kind, page)] = desktop_bridge
    assert kind == "playlist"
    assert page["playlist"]["playlist_id"] == str(PLAYLIST_ID)
    assert page["playlist"]["title"] == "样本歌单"
    assert page["total"] == 192 and page["has_more"] is True
    assert page["items"][0]["songmid"] == MID
    assert reply["data"] == DESKTOP_RESULT


def test_desktop_ambiguous_song_leaves_selection_to_the_caller(capsys, monkeypatch, tmp_path, desktop_bridge):
    async def search(operation, *args):
        assert operation == "search"
        alternate = {**SONG, "id": 222, "mid": "0029MnYb0qxYhV"}
        return {"song": [SONG, alternate], "total_num": 2}

    monkeypatch.setenv("QQM_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(cli, "Catalog", functools.partial(Catalog, request=search))
    _, reply, _ = invoke(capsys, "player", "play", "晴天", "--desktop")
    assert reply["error"]["code"] == "TRACK_SELECTION_REQUIRED"
    assert len(reply["error"]["details"]["candidates"]) == 2
    assert desktop_bridge == []


@pytest.mark.parametrize("argv", [("play", MID, "--desktop"), ("play-playlist", str(PLAYLIST_ID))])
def test_catalog_identity_mismatch_stops_before_desktop(capsys, monkeypatch, tmp_path, desktop_bridge, argv):
    async def wrong_identity(operation, *args):
        if operation == "info":
            return {"track": {**SONG, "mid": "0029MnYb0qxYhV"}}
        return {"info": {"id": PLAYLIST_ID + 1, "title": "其他歌单"}, "songs": [SONG], "total": 1}

    monkeypatch.setenv("QQM_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(cli, "Catalog", functools.partial(Catalog, request=wrong_identity))
    _, reply, _ = invoke(capsys, "player", *argv)
    assert reply["error"]["code"] == "DESKTOP_TARGET_NOT_FOUND"
    assert desktop_bridge == []


def test_missing_adapter_is_an_error_without_metadata_query(capsys, monkeypatch, catalog):
    monkeypatch.delattr(qqm_agent, "desktop", raising=False)
    monkeypatch.setitem(sys.modules, "qqm_agent.desktop", None)
    _, reply, _ = invoke(capsys, "player", "play", MID, "--desktop")
    assert reply["error"]["code"] == "DESKTOP_UNAVAILABLE"
    assert catalog == []


@pytest.mark.parametrize("code", [
    "DESKTOP_UNAVAILABLE", "DESKTOP_TARGET_NOT_FOUND", "DESKTOP_TARGET_AMBIGUOUS",
    "DESKTOP_BUSY", "DESKTOP_PLAYBACK_UNCONFIRMED",
])
def test_adapter_error_passes_through_once(capsys, catalog, monkeypatch, code):
    calls = []

    async def track(item):
        calls.append(item["songmid"])
        raise CliError(code)

    monkeypatch.setattr(qqm_agent, "desktop", SimpleNamespace(play_track=track), raising=False)
    status, reply, _ = invoke(capsys, "player", "play", MID, "--desktop")
    assert status == 8 and reply["error"]["code"] == code
    assert calls == [MID]


def test_unconfirmed_adapter_response_is_never_success(capsys, catalog, monkeypatch):
    async def track(item):
        return {**DESKTOP_RESULT, "played": False}

    monkeypatch.setattr(qqm_agent, "desktop", SimpleNamespace(play_track=track), raising=False)
    _, reply, _ = invoke(capsys, "player", "play", MID, "--desktop")
    assert reply["error"]["code"] == "DESKTOP_PLAYBACK_UNCONFIRMED"


def test_play_legacy_explicit_browser_and_smtc_routes(capsys, catalog, monkeypatch, desktop_bridge):
    urls = []
    controls = []

    async def control(action):
        controls.append(action)
        return {"status": "accepted"}

    monkeypatch.setattr(player.webbrowser, "open", lambda url: urls.append(url) or True)
    monkeypatch.setattr(player, "control", control)
    _, opened, _ = invoke(capsys, "player", "play", MID, "--open-link")
    _, resumed, _ = invoke(capsys, "player", "play")
    assert opened["data"]["status"] == "open_requested" and opened["data"]["played"] is False
    assert urls == ["https://y.qq.com/n/ryqq/songDetail/" + MID]
    assert resumed["meta"]["source"] == "smtc" and controls == ["play"]
    assert catalog == [] and desktop_bridge == []


def test_auth_status_inspects_filenames_only(capsys, monkeypatch, tmp_path):
    auth_dir = tmp_path / "auth" / "v1"
    auth_dir.mkdir(parents=True)
    for field in ("musicid", "musickey", "login_type"):
        (auth_dir / f"{field}.dpapi").write_text("fixture", encoding="utf-8")
    monkeypatch.setattr(cli, "auth_status", functools.partial(cli.auth_status, tmp_path))

    def blocked(*a, **kw):
        raise AssertionError("credential contents read")

    monkeypatch.setattr(Path, "open", blocked)
    _, result, text = invoke(capsys, "auth", "status")
    assert result["data"]["structure_complete"] is True
    assert result["data"]["authentication"] == "unchecked"
    assert "fixture" not in text


def test_studio_brief_keeps_reference_label_and_omits_lyric_text(capsys, catalog):
    _, result, text = invoke(capsys, "studio", "brief", MID, "--with-lyrics")
    assert result["data"]["source_license"] == "reference_only"
    assert result["data"]["track"]["rights"] == "personal_streaming_only"
    assert result["data"]["bpm"] is None
    assert result["data"]["chorus"]["timed_line_count"] == 2
    assert "测试行" not in text
