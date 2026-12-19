import asyncio
from datetime import datetime, timedelta, timezone
from enum import IntEnum
from types import SimpleNamespace

import pytest

from qqm_agent import player
from qqm_agent.errors import CliError


class PlaybackStatus(IntEnum):
    PLAYING = 4


class Session:
    def __init__(self, source, *, available=True, accepted=True):
        self.source_app_user_model_id = source
        self.available = available
        self.accepted = accepted
        self.actions = []

    async def try_get_media_properties_async(self):
        return SimpleNamespace(title="示例", artist="歌手", album_title="专辑")

    def get_playback_info(self):
        controls = SimpleNamespace(**{flag: self.available for flag, _ in player.CONTROL.values()})
        return SimpleNamespace(playback_status=PlaybackStatus.PLAYING, controls=controls)

    def get_timeline_properties(self):
        return SimpleNamespace(
            position=timedelta(milliseconds=1600), start_time=timedelta(), end_time=timedelta(seconds=70),
            last_updated_time=datetime(2026, 12, 8, tzinfo=timezone.utc),
        )

    def __getattr__(self, name):
        if name not in {method for _, method in player.CONTROL.values()}:
            raise AttributeError(name)

        async def command():
            self.actions.append(name)
            return self.accepted

        return command


def enable_fake_sessions(monkeypatch, items, *, running=True):
    async def manager():
        return SimpleNamespace(get_sessions=lambda: items)

    monkeypatch.delenv("QQM_SMTC_SOURCE_ID", raising=False)
    monkeypatch.setattr(player, "manager", manager)
    monkeypatch.setattr(player, "is_running", lambda: running)


def test_read_selects_qqmusic_and_exposes_units(monkeypatch):
    other, qq = Session("Quark"), Session("QQMusic.exe")
    enable_fake_sessions(monkeypatch, [other, qq])
    data = asyncio.run(player.now())
    assert data["status"] == "playing"
    assert data["position_ms"] == 1600 and data["end_ms"] == 70000
    assert data["controls"]["next"] is True
    assert data["title"] == "示例" and data["rights"] == "personal_streaming_only"
    assert other.actions == qq.actions == []


@pytest.mark.parametrize("action,method", player.CONTROL.items())
def test_controls_only_send_to_qq_music(monkeypatch, action, method):
    other, qq = Session("Quark"), Session("QQMusic")
    enable_fake_sessions(monkeypatch, [other, qq])
    result = asyncio.run(player.control(action))
    assert result["status"] == "accepted"
    assert qq.actions == [method[1]]
    assert other.actions == []


@pytest.mark.parametrize("running,code", [(False, "PLAYER_NOT_RUNNING"), (True, "PLAYER_NO_SESSION"), (None, "PLAYER_NO_SESSION")])
def test_no_qq_session_never_controls_other_app(monkeypatch, running, code):
    other = Session("Quark")
    enable_fake_sessions(monkeypatch, [other], running=running)
    with pytest.raises(CliError) as failure:
        asyncio.run(player.control("pause"))
    assert failure.value.code == code
    assert other.actions == []


def test_ambiguous_sessions_are_rejected(monkeypatch):
    targets = [Session("QQMusic"), Session("QQMusic.exe")]
    enable_fake_sessions(monkeypatch, targets)
    with pytest.raises(CliError) as failure:
        asyncio.run(player.now())
    assert failure.value.code == "PLAYER_AMBIGUOUS"


@pytest.mark.parametrize("available,accepted,code", [
    (False, True, "PLAYER_CONTROL_UNAVAILABLE"), (True, False, "PLAYER_CONTROL_REJECTED"),
])
def test_controls_distinguish_unavailable_and_rejected(monkeypatch, available, accepted, code):
    qq = Session("QQMusic", available=available, accepted=accepted)
    enable_fake_sessions(monkeypatch, [qq])
    with pytest.raises(CliError) as failure:
        asyncio.run(player.control("next"))
    assert failure.value.code == code
    assert bool(qq.actions) == available


def test_launch_uses_an_argument_vector_with_the_installed_path(monkeypatch, tmp_path):
    executable = tmp_path / "Tencent Media" / "QQMusic.exe"
    calls = []

    def popen(argv, **kwargs):
        calls.append((argv, kwargs))
        return SimpleNamespace(pid=42)

    monkeypatch.setattr(player, "executable", lambda: executable)
    monkeypatch.setattr(player.subprocess, "Popen", popen)
    assert player.launch() == {"status": "launch_requested", "pid": 42}
    argv, kwargs = calls[0]
    assert argv == [str(executable)] and kwargs["cwd"] == executable.parent
    assert not kwargs.get("shell")


def test_open_link_requests_only_an_official_https_page(monkeypatch):
    urls = []
    monkeypatch.setattr(player.webbrowser, "open", lambda url: urls.append(url) or True)
    data = player.track_handoff("0039MnYb0qxYhV", open_link=True)
    assert urls == ["https://y.qq.com/n/ryqq/songDetail/0039MnYb0qxYhV"]
    assert data["status"] == "open_requested" and data["played"] is False
    with pytest.raises(CliError):
        player.track_handoff("qqmusic://test", open_link=True)
    assert len(urls) == 1
