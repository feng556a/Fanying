import asyncio
import json
from types import SimpleNamespace

import pytest

from qqm_agent.companion import dock
from qqm_agent.companion.memory import Memory, track


@pytest.fixture
def player_mock(tmp_path, monkeypatch):
    memory = Memory(tmp_path / "test.db")
    state = {**track(dict(title="落日", artist="测试歌手", album="回程")),
             "status": "paused", "position_ms": 8200, "end_ms": 120000,
             "controls": {"play": True, "pause": False, "next": True, "prev": False}}
    played = []

    async def current():
        return state

    async def control(action):
        played.append(action)

    monkeypatch.setattr(dock.actions, "current", current)
    monkeypatch.setattr(dock.player, "control", control)
    bridge = dock.Dock(memory)
    return SimpleNamespace(
        run=lambda action, **data: asyncio.run(bridge.dispatch(dict(action=action, **data))),
        key=state["key"], memory=memory, played=played)


def test_snapshot_and_recommendation_are_read_only(player_mock):
    m = player_mock
    song = m.run("now")["track"]
    assert song["duration"] == 120 and song["elapsed"] == 8.2 and not song["playing"]
    assert song["controls"]["play"] and not song["liked"]
    assert "尚未播放" in m.run("pick", key=m.key)["suggestion"]
    assert not m.memory.path.exists() and not m.played


def test_track_change_cancels_control_and_feedback(player_mock):
    m = player_mock
    for action in ("heart", "prev", "next", "play", "pause"):
        assert "换歌" in m.run(action, key="stale", liked=True)["notice"]
    assert not m.played and not m.memory.path.exists()
    assert "error" in m.run("toggle", key=m.key)
    assert m.run("play", key=m.key) == {"refresh": True}
    assert m.played == ["play"]


def test_local_heart_does_not_record_plays(player_mock):
    m = player_mock
    assert m.run("heart", key=m.key, liked=True)["track"]["liked"]
    assert m.run("now")["track"]["liked"]
    assert not m.run("heart", key=m.key, liked=False)["track"]["liked"]
    assert m.memory.read() == ([], {})
    assert not m.played


def test_stdio_rejects_invalid_input_and_recovers(monkeypatch, player_mock):
    import io

    output = io.StringIO()
    monkeypatch.setattr(dock.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(b'bad\n{"action":"now"}\n')))
    monkeypatch.setattr(dock.sys, "stdout", output)
    monkeypatch.setattr(dock, "Memory", lambda: player_mock.memory)
    asyncio.run(dock.serve())
    first, second = map(json.loads, output.getvalue().splitlines())
    assert "error" in first and second["track"]["key"] == player_mock.key
