import io
import json
import os
import subprocess
import sys
from datetime import datetime
from types import SimpleNamespace

from qqm_agent.companion.memory import Memory
from qqm_agent.companion.taste import SHELF
from qqm_agent.mcp_server import CompanionMcpServer, serve

NOW = int(datetime(2026, 12, 15, 20).timestamp())


def _fake_catalog():
    async def get(op, *args):
        if op == "chart.show":
            return {"chart": {"id": args[0], "name": "日本榜"}, "items": [{
                "kind": "song", "songid": "888", "songmid": "001MCP00000001",
                "title": "アイドル", "artists": ["YOASOBI"], "album": "IDOL",
                "duration_seconds": 213,
            }]}, False
        if op == "info":
            return {
                "kind": "song", "songid": "888", "songmid": "001MCP00000001",
                "title": "アイドル", "artists": ["YOASOBI"], "album": "IDOL",
                "genres": ["Pop"], "languages": ["日语"],
            }, False
        if op == "search":
            return {"query": args[1], "type": "song", "total": 1, "items": [{
                "kind": "song", "songid": "888", "songmid": "001MCP00000001",
                "title": "アイドル", "artists": ["YOASOBI"], "album": "IDOL",
            }]}, False
        raise AssertionError(op)

    return SimpleNamespace(get=get)


def _roundtrip_ndjson(server, messages):
    raw_in = b"".join((json.dumps(m, ensure_ascii=False) + "\n").encode("utf-8") for m in messages)
    out = io.BytesIO()
    assert serve(stdin=io.BytesIO(raw_in), stdout=out, server=server) == 0
    return [json.loads(line) for line in out.getvalue().decode("utf-8").splitlines() if line.strip()]


def _roundtrip_lsp(server, messages):
    chunks = []
    for m in messages:
        body = json.dumps(m, ensure_ascii=False).encode("utf-8")
        chunks.append(f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body)
    out = io.BytesIO()
    assert serve(stdin=io.BytesIO(b"".join(chunks)), stdout=out, server=server) == 0
    stream = io.BytesIO(out.getvalue())
    results = []
    while True:
        header = stream.readline()
        if not header:
            break
        assert header.lower().startswith(b"content-length:")
        length = int(header.split(b":", 1)[1].strip())
        assert stream.readline() == b"\r\n"
        results.append(json.loads(stream.read(length).decode("utf-8")))
    return results


def test_mcp_readonly_default_tools_resources_and_framing(tmp_path):
    mem = Memory(tmp_path / "mcp.db", clock=lambda: NOW)
    server = CompanionMcpServer(
        allow_feedback=False,
        allow_desktop_control=False,
        memory_factory=lambda: mem,
        catalog_factory=_fake_catalog,
    )
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "ping"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "qqm_companion_react", "arguments": {"action": "like", "mid": SHELF[0]["mid"]}}},
        {"jsonrpc": "2.0", "id": 5, "method": "resources/list"},
        {"jsonrpc": "2.0", "id": 6, "method": "resources/read", "params": {"uri": "xiya://harness/capabilities"}},
    ]
    nd = _roundtrip_ndjson(server, requests)
    lsp = _roundtrip_lsp(server, requests)
    assert nd == lsp
    assert nd[0]["result"]["serverInfo"]["name"] == "qqmusic-agent"
    assert "当前对话的身份" in nd[0]["result"]["instructions"]
    assert len(nd) == 6  # notification produced no response
    assert nd[0]["result"]["protocolVersion"] == "2025-03-26"
    assert nd[1]["result"] == {}
    tool_names = [t["name"] for t in nd[2]["result"]["tools"]]
    assert "qqm_companion_discover" in tool_names
    assert "qqm_companion_react" not in tool_names
    assert "qqm_player_control" not in tool_names
    assert nd[3]["result"]["isError"] is True  # unauthorized write rejected
    assert len(nd[4]["result"]["resources"]) == 4
    caps = json.loads(nd[5]["result"]["contents"][0]["text"])
    assert caps["allow_feedback"] is False and caps["allow_desktop_control"] is False
    assert not mem.path.exists()


def test_mcp_discover_feedback_growth_and_desktop_dry_run(tmp_path):
    mem = Memory(tmp_path / "mcp_rw.db", clock=lambda: NOW)
    server = CompanionMcpServer(
        allow_feedback=True,
        allow_desktop_control=True,
        memory_factory=lambda: mem,
        catalog_factory=_fake_catalog,
    )
    responses = _roundtrip_ndjson(server, [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "qqm_companion_discover", "arguments": {"lane": "xiya", "limit": 2}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "qqm_companion_react", "arguments": {"action": "like", "mid": "001MCP00000001"}}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "qqm_companion_shelf", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "qqm_player_control", "arguments": {"action": "play_track", "mid": "001MCP00000001", "dry_run": True}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "qqm_player_control", "arguments": {"action": "play_playlist", "playlist_id": "123456", "dry_run": True}}},
        {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "qqm_player_control", "arguments": {"action": "play_playlist", "playlist_id": "bad", "dry_run": True}}},
    ])
    disc = responses[0]["result"]["structuredContent"]
    assert disc["items"][0]["mid"] == "001MCP00000001"
    assert responses[1]["result"]["isError"] is False
    shelf = responses[2]["result"]["structuredContent"]
    assert shelf["total"] == len(SHELF) + 1
    assert shelf["growth"]["from_discover"] == 1
    ctrl = responses[3]["result"]["structuredContent"]
    assert ctrl["planned"] is True and ctrl["route"] == "qqmusic_desktop_uia"
    pl_ctrl = responses[4]["result"]["structuredContent"]
    assert pl_ctrl["planned"] is True and pl_ctrl["playlist_id"] == "123456"
    assert responses[5]["result"]["isError"] is True


def test_discovery_without_feedback_permission_never_records_impressions(tmp_path):
    mem = Memory(tmp_path / "read-only.db", clock=lambda: NOW)
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": "qqm_companion_discover", "arguments": {"refresh": True}}}
    for control in (False, True):
        server = CompanionMcpServer(memory_factory=lambda: mem, catalog_factory=_fake_catalog,
                                    allow_desktop_control=control)
        result = _roundtrip_ndjson(server, [request])[0]["result"]
        assert result["structuredContent"]["items"][0]["mid"] == "001MCP00000001"
        assert not mem.path.exists()

    writer = CompanionMcpServer(memory_factory=lambda: mem, catalog_factory=_fake_catalog, allow_feedback=True)
    _roundtrip_ndjson(writer, [request])
    before = mem.read_discoveries()
    assert next(iter(before.values()))["seen_count"] == 1
    _roundtrip_ndjson(server, [request])
    assert mem.read_discoveries() == before


def test_mcp_rejects_misspelled_and_mistyped_arguments_before_actions(tmp_path, monkeypatch):
    from qqm_agent import player

    calls = []

    async def control(action):
        calls.append(action)
        return {}

    monkeypatch.setattr(player, "control", control)
    mem = Memory(tmp_path / "unused.db")
    server = CompanionMcpServer(memory_factory=lambda: mem, allow_desktop_control=True, allow_feedback=True)
    bad_calls = [
        ("qqm_player_control", {"action": "next", "dryRun": True}),
        ("qqm_player_control", {"action": "next", "dry_run": 0}),
        ("qqm_player_control", {"action": "next", "dry_run": "false"}),
        ("qqm_player_control", {"action": "play_playlist", "playlist_id": "9" * 5000}),
        ("qqm_companion_react", {"action": "like", "mid": SHELF[0]["mid"], "dry_run": True}),
        ("qqm_companion_shelf", {"include_passed": "false"}),
        ("qqm_companion_pick", []),
    ]
    responses = _roundtrip_ndjson(server, [
        {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name, "arguments": args}}
        for i, (name, args) in enumerate(bad_calls)
    ])
    assert not calls and not mem.path.exists()
    assert len(responses) == len(bad_calls)
    for response in responses:
        assert response["result"]["isError"] is True
        assert response["result"]["structuredContent"]["error"]["code"] == "INVALID_ARGUMENT"


def test_invalid_stdio_line_does_not_consume_the_next_request():
    ping = b'{"jsonrpc":"2.0","id":42,"method":"ping"}\n'
    output = io.BytesIO()
    assert serve(stdin=io.BytesIO(b'bad json\n[]\nnull\n' + ping), stdout=output) == 0
    replies = [json.loads(line) for line in output.getvalue().splitlines()]
    assert [r["error"]["code"] for r in replies[:-1]] == [-32700, -32600, -32600]
    assert replies[-1] == {"jsonrpc": "2.0", "id": 42, "result": {}}


def test_mcp_cli_subprocess_handshake(tmp_path):
    payload = (
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}}) + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}) + "\n"
    ).encode("utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "qqm_agent", "mcp"],
        input=payload,
        capture_output=True,
        timeout=15,
        check=True,
        env={**os.environ, "LOCALAPPDATA": str(tmp_path), "PYTHONUTF8": "1"},
    )
    lines = [json.loads(line) for line in proc.stdout.decode("utf-8").splitlines() if line.strip()]
    assert len(lines) == 2
    assert lines[0]["result"]["serverInfo"]["name"] == "qqmusic-agent"
    assert any(t["name"] == "qqm_companion_discover" for t in lines[1]["result"]["tools"])
