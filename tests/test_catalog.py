import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from qqm_agent import studio
from qqm_agent.catalog import Catalog, plain_lrc, project, sdk_request
from qqm_agent.errors import CliError
from qqm_agent.storage import CatalogCache
from qqm_agent.tracks import track_ref

MID = "0039MnYb0qxYhV"


def test_cache_ttl_across_connections(tmp_path):
    now = [1000.0]
    path = tmp_path / "catalog.sqlite3"
    a = CatalogCache(path, clock=lambda: now[0])
    b = CatalogCache(path, clock=lambda: now[0])
    a.put("x", {"v": 42}, ttl=30)
    assert b.get("x") == {"v": 42}
    now[0] += 30
    assert b.get("x") is None
    assert a.status()["state"] == "ok"


def test_cache_claim_is_atomic_and_cooldown_is_shared(tmp_path):
    now = [1000.0]
    path = tmp_path / "catalog.sqlite3"
    a = CatalogCache(path, clock=lambda: now[0], interval=1.2)
    b = CatalogCache(path, clock=lambda: now[0], interval=1.2)
    with ThreadPoolExecutor(max_workers=2) as pool:
        waits = sorted(pool.map(lambda cache: cache.take_slot(), [a, b]))
    assert waits == pytest.approx([0, 1.2])
    b.cooldown(30)
    assert a.take_slot() == pytest.approx(30)
    with pytest.raises(CliError, match="限流") as failure:
        asyncio.run(a.acquire(wait_budget=0))
    assert failure.value.details["retry_after_seconds"] == 30
    now[0] += 30
    assert a.take_slot() == 0


def test_no_cache_still_reserves_a_rate_slot(tmp_path):
    clock = lambda: 1000.0
    cache = CatalogCache(tmp_path / "catalog.sqlite3", clock=clock, interval=10)
    calls = []

    async def request(*args):
        calls.append(args)
        return {"group": []}

    catalog = Catalog(cache, request=request, no_cache=True)
    asyncio.run(catalog.get("chart.list"))
    with pytest.raises(CliError) as failure:
        asyncio.run(catalog.get("chart.list"))
    assert failure.value.code == "RATE_LIMITED"
    assert len(calls) == 1


def test_upstream_rate_limit_updates_other_clients(tmp_path):
    path = tmp_path / "catalog.sqlite3"
    cache = CatalogCache(path)

    async def throttled(*args):
        raise CliError("RATE_LIMITED", source="upstream", retry_after_seconds=30)

    with pytest.raises(CliError):
        asyncio.run(Catalog(cache, request=throttled).get("chart.list"))
    assert CatalogCache(path).take_slot() > 25


def test_lyric_accepts_plain_and_base64_and_rejects_opaque_content():
    lrc = "[00:01.00]音节\n[00:02.00]两个字"
    assert plain_lrc(lrc) == lrc
    assert plain_lrc(base64.b64encode(lrc.encode()).decode()) == lrc
    with pytest.raises(CliError) as failure:
        plain_lrc("ffeeddccbbaa00998877665544332211")
    assert failure.value.code == "LYRIC_UNAVAILABLE"


@pytest.fixture
def sdk_double(monkeypatch):
    import niquests
    import qqmusic_api
    from qqmusic_api.core import transport

    state = SimpleNamespace(transport=None, request=None, error=None, client=None)

    @dataclass
    class Request:
        param: dict
        response_model: str | None = "sdk model"

        def __await__(self):
            async def execute():
                state.request = self
                if state.error:
                    raise state.error
                return {"songID": 97773, "lyric": "[00:00.00]示例"}

            return execute().__await__()

    class Client:
        def __init__(self, **kwargs):
            state.client = kwargs
            self.lyric = SimpleNamespace(get_lyric=lambda value, qrc: Request({"songMid": value, "crypt": 1, "qrc": int(qrc)}))
            self.search = SimpleNamespace(search_by_type=lambda *a, **kw: Request({}))

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    def new_transport(**kwargs):
        state.transport = kwargs
        return object()

    monkeypatch.setattr(qqmusic_api, "Client", Client)
    monkeypatch.setattr(niquests, "AsyncSession", lambda **kw: SimpleNamespace(**kw, trust_env=True))
    monkeypatch.setattr(transport, "NiquestsTransport", new_transport)
    return state


def test_sdk_requests_plain_lyrics_without_opening_user_state(sdk_double):
    result = asyncio.run(sdk_request("lyric", track_ref(MID)))
    assert result["songID"] == 97773
    assert sdk_double.request.param == {"songMid": MID, "crypt": 0, "qrc": 0}
    assert sdk_double.request.response_model is None
    assert sdk_double.transport["session"].trust_env is False
    assert sdk_double.transport["session"].allow_incoming_cookies is False
    assert not sdk_double.client["credential"].is_valid()
    assert "device_path" not in sdk_double.client


def test_sdk_reports_challenge_without_returning_upstream_payload(sdk_double):
    from qqmusic_api import RatelimitedError

    sdk_double.error = RatelimitedError(code=2001, data={"feedbackURL": "https://example.org/opaque"})
    with pytest.raises(CliError) as failure:
        asyncio.run(sdk_request("search", "song", "晴天", 3))
    assert failure.value.code == "AUTH_REQUIRED"
    assert failure.value.details == {"upstream_code": 2001, "reason": "verification_required"}


def test_chart_shapes_from_provider_contract():
    info = {"id": 26, "name": "热歌榜", "period": "2026-12-07", "total_num": 300}
    groups, _ = project("chart.list", {"group": [{"id": 0, "name": "巅峰榜", "toplist": [info]}]}, ())
    assert groups["groups"][0]["charts"] == [info]
    songs, raw = project("chart.show", {
        "info": info, "songs": [{"id": 97773, "mid": MID, "name": "晴天", "singer": [], "album": {}}],
    }, (26, 3))
    assert songs["items"][0]["rights"] == "personal_streaming_only"
    assert raw["songs"][0]["rights"] == "personal_streaming_only"


@pytest.mark.parametrize("kind,field", [("singer", "singer"), ("playlist", "songlist")])
def test_search_variants_keep_the_same_usage_label(kind, field):
    result, raw = project("search", {field: [{"id": 9007199254740993, "title": "标题"}]}, (kind, "测试", 1))
    item = result["items"][0]
    assert item["kind"] == kind
    assert item["id"] == "9007199254740993"
    assert raw[field][0]["rights"] == item["rights"] == "personal_streaming_only"


def test_ambiguous_title_needs_selection(tmp_path):
    async def request(*args):
        return {
            "song": [
                {"id": 1, "name": "晴天", "mid": MID},
                {"id": 2, "name": "晴天", "mid": "0042rlGx2WHBrG"},
            ],
            "total_num": 2,
        }

    with pytest.raises(CliError) as failure:
        asyncio.run(Catalog(CatalogCache(tmp_path / "db"), request=request).resolve_query("晴天"))
    assert failure.value.code == "TRACK_SELECTION_REQUIRED"
    assert [item["songid"] for item in failure.value.details["candidates"]] == ["1", "2"]


def test_chorus_returns_timestamps_for_repeated_lines():
    result = studio.chorus(
        "[00:10.00]A\n[00:11.00]B\n[00:12.00]C\n[00:30.00]A\n[00:31.00]B\n[00:32.00]C"
    )
    assert result["source_license"] == "reference_only"
    assert result["candidates"] == [{"start_ms": 30000, "last_line_ms": 32000, "first_occurrence_ms": 10000}]
