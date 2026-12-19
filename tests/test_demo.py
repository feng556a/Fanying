"""Use the real local ranking and persistence without user directories or external services."""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from qqm_agent.companion import server
from qqm_agent.companion.demo import open_demo
from qqm_agent.errors import CliError


@pytest.fixture
def demo(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("demo attempted to use a live service")

    monkeypatch.setattr(server.actions, "current", forbidden)
    monkeypatch.setattr(server, "library", forbidden)
    monkeypatch.setattr(server, "AuthStore", forbidden)
    monkeypatch.setattr(server, "AuthWorkflow", forbidden)
    with open_demo("小岛") as room:
        yield lambda action, **kwargs: asyncio.run(room.dispatch(action, kwargs))
        path = room.memory.path
    assert not path.parent.exists()
    assert not (Path(os.environ["LOCALAPPDATA"]) / "qqmusic-agent").exists()
    assert not Path(os.environ["QQM_CACHE_DIR"]).exists()


def test_offline_exchange_grows_shelf_without_touching_real_player(demo):
    state = demo("state")
    assert state["demo"] and state["companion_name"] == "小岛" and state["context"] is None
    assert state["report"]["evolution"]["status"] == "ready"
    assert state["report"]["week"]["plays"] == state["report"]["previous"]["plays"] == 6
    assert state["report"]["excluded_work"] == 1
    assert all(item["url"] is None for item in state["picks"])
    initial = demo("now")["current"]
    assert initial["title"] == "末班渡轮"
    demo("offer", key=initial["key"])
    assert demo("state")["report"]["evolution"]["shelf_growth"]["from_offer"] == 1
    result = demo("discover")
    assert {item["lane"] for item in result["items"]} == {"xiya", "bridge", "explore"}
    assert all(item["url"] is None for item in result["items"])
    selected = result["items"][0]
    assert demo("simulate", key=selected["key"]) == {"simulated": True, "played": False}
    assert demo("now")["current"]["title"] == selected["title"]
    demo("rate", key=selected["key"], vote="like")
    assert demo("state")["report"]["evolution"]["shelf_growth"]["from_discover"] == 1
    assert demo("record", context="work") == {"context": "work"}
    assert demo("now")["added"] is None
    with pytest.raises(CliError):
        demo("offer", key=initial["key"])


@pytest.mark.parametrize("action", ["play", "login", "poll", "import", "likes", "match", "enrich",
                                    "clear", "record", "new-unknown-action"])
def test_demo_rejects_private_and_unknown_actions_at_the_server(demo, action):
    first = demo("state")
    with pytest.raises(CliError) as error:
        demo(action, key=first["picks"][0]["key"], context="personal", tags=True, confirm="clear")
    assert error.value.code == "INVALID_ARGUMENT"
    assert demo("state") == first


def test_demo_can_start_from_sources_without_any_installed_packages(tmp_path):
    src = Path(__file__).resolve().parents[1] / "src"
    result = subprocess.run(
        [sys.executable, "-B", "-S", "-m", "qqm_agent.companion", "--demo", "--embed",
         "--no-browser", "--idle-seconds", "1", "--print-ready-json"],
        cwd=src, capture_output=True, check=True, timeout=15,
        env={**os.environ, "PYTHONPATH": "", "TEMP": str(tmp_path), "TMPDIR": str(tmp_path)},
    )
    ready = json.loads(result.stdout)
    assert ready["demo"] and ready["embed"] and ready["ok"] and not result.stderr
    assert not list(tmp_path.glob("qqm-demo-*"))
