import asyncio
import http.client
import json
import threading
from datetime import datetime, timedelta

import pytest

from qqm_agent import cli, player
from qqm_agent.catalog import project
from qqm_agent.companion import actions
from qqm_agent.companion.memory import Memory, Observer, track
from qqm_agent.companion.server import Room, Server
from qqm_agent.companion.taste import SHELF, build
from qqm_agent.errors import CliError

TODAY = datetime(2026, 12, 15, 20)
NOW = int(TODAY.timestamp())
SONG = dict(title="星河", artist="风", album="专辑")
MEDIA = dict(SONG, position_ms=600, end_ms=210000, status="playing")


@pytest.fixture
def memory(tmp_path):
    return Memory(tmp_path / "music.db", clock=lambda: NOW)


def at(days, hour=14):
    return int((TODAY.replace(hour=hour) - timedelta(days=days)).timestamp())


def report(memory):
    return build(*memory.read(), memory.clock())[0]


def test_no_data_no_writes(memory):
    r = report(memory)
    assert not memory.path.exists()
    assert r["week"]["plays"] == 0 and r["overlap_percent"] is None
    assert r["collection"] == 8


def test_import_timestamp_normalization_idempotency_and_context(memory):
    text = "\ufeffplayed_at,title,artist,album,context,note\n2026-12-14 14:00,星河,风,专辑,personal,不外发的故事\n"
    assert memory.import_text(text)["added"] == 1
    iso = datetime.fromtimestamp(at(1)).astimezone().isoformat()
    rows = [dict(SONG, played_at=iso),dict(SONG, album="Live", played_at=iso, context="work")]
    assert memory.import_text(json.dumps(rows)) == {"added": 1, "duplicates": 1}
    r = report(memory)
    assert r["week"]["plays"] == 1 and r["week"]["together"] == 0
    assert r["excluded_work"] == 1 and "不外发的故事" not in str(r)
    assert len(memory.read()[0]) == 2


@pytest.mark.parametrize("bad", ["", "[]", "{}", "not-json", "[", '["song"]',
                                  '[{"played_at":"2025-12-11","title":"t","artist":"a"}]',
                                  '[{"played_at":"2030-01-01 12:00","title":"t","artist":"a"}]'])
def test_bad_import_atomic(memory, bad):
    with pytest.raises(CliError):
        memory.import_text(bad)
    with pytest.raises(CliError, match="第 2 条"):
        memory.import_text(json.dumps([dict(SONG,played_at=TODAY.isoformat()),{}]))
    assert not memory.path.exists()


def test_distinct_versions_and_normalization():
    assert track(SONG)["key"] == track(dict(SONG, title=" 星河 "))["key"]
    assert track(SONG)["key"] != track(dict(SONG, album="Live"))["key"]


def test_windows_and_correction(memory):
    for d in (0,6,7,13,14,29,30,365):
        memory.record(SONG, at(d))
    r = report(memory)
    assert [r[x]["plays"] for x in ("today","week","previous","month","all")] == [1,2,2,6,8]
    first = memory.read()[0][0]
    memory.edit(first["id"], dict(context="work",note="BGM"))
    assert report(memory)["today"]["plays"] == 0
    memory.edit(first["id"], dict(context="personal",genre="爵士",language="国语"))
    assert report(memory)["today"]["genres"][0]["name"] == "爵士"
    memory.edit(first["id"])
    assert report(memory)["all"]["plays"] == 7
    with pytest.raises(CliError):
        memory.edit(first["id"])


def test_late_requires_baseline_and_does_not_diagnose(memory):
    for i in range(5):
        memory.record(SONG, at(i, 2))
    assert "凌晨" not in report(memory)["observation"]
    for i in range(7,12):
        memory.record(SONG, at(i, 13))
    message = report(memory)["observation"]
    assert "5/5" in message and "0/5" in message and message.endswith("？")


def test_favorite_not_played_and_feedback_changes_picks(memory):
    favorite = SHELF[-1]
    memory.react([favorite,favorite],"favorite")
    r, picks, _ = build(*memory.read(), NOW)
    assert r["all"]["plays"] == 0 and r["favorites"] == 1
    assert r["mutual"] == 1 and r["overlap_percent"] == 12.5
    assert picks[0]["mid"] == favorite["mid"]
    memory.react([favorite],"pass")
    assert favorite["key"] not in {s["key"] for s in build(*memory.read(), NOW)[1]}
    memory.react([favorite],"reset")
    assert report(memory)["mutual"] == 1
    memory.forget_choice(favorite["key"])
    assert report(memory)["likes"] == 0


def test_learning_requires_two_distinct_shared_days(memory):
    memory.react([SONG], "offer")
    memory.record(SONG, at(0))
    memory.record(SONG, at(0, 15))
    memory.record(SONG, at(1), "work")
    memory.import_text(json.dumps([dict(SONG,played_at="2026-12-10T11:15:00")]))
    assert report(memory)["collection"] == len(SHELF)
    mid = memory.record(SONG, at(2))
    assert report(memory)["collection"] == len(SHELF)+1
    memory.edit(mid,dict(context="work"))
    assert report(memory)["collection"] == len(SHELF)
    memory.clear()
    assert memory.read() == ([], {})


def test_observer_pause_seek_repeat():
    obs, hits = Observer(), []
    def sample(t, pos, status="playing"):
        obs.sample(dict(MEDIA,position_ms=pos*1000,status=status),t,lambda s,at:hits.append(at))
    sample(0,0)
    sample(5,5)
    sample(10,10,"paused")
    sample(15,10)
    sample(20,180)
    sample(25,185)
    assert hits == []
    sample(30,190)
    sample(35,195)
    sample(48,208)
    assert hits == [0]
    sample(52,2)
    sample(67,17)
    assert hits == [0,52]


def test_observer_no_count_on_stale_or_changed_track():
    obs = Observer()
    for i, pos in enumerate((2,2,2,2,2,2,29,31)):
        obs.sample(dict(MEDIA,position_ms=pos*1000), i*4, None)
    obs.sample(dict(MEDIA,position_ms=50000),100,None)
    obs.sample(dict(MEDIA,position_ms=66000,title="other"),116,None)


def test_automatic_tags_explicit_only(memory,monkeypatch):
    room = Room(memory)
    clock = [NOW-200]
    memory.clock = lambda: clock[0]
    async def now():
        return dict(MEDIA, position_ms=(clock[0] % 100)*1000)
    calls = []
    async def match(catalog, row):
        calls.append(row["key"])
        return dict(row, genre="Folk", language="国语")
    monkeypatch.setattr(player,"now",now)
    monkeypatch.setattr(actions,"match",match)
    async def exercise():
        await room.tick()
        assert not memory.path.exists()
        for mode,tags in (("personal",False), ("work",True), ("personal",True)):
            await room.dispatch("record",dict(context=mode,tags=tags))
            await room.tick()
            clock[0] += 16
            snap = await room.tick()
            assert snap["added"]
            result = await room.enrich(snap["added"])
            assert result["updated"] == (tags and mode=="personal")
            assert not (await room.enrich(snap["added"]))["updated"]
        await room.dispatch("record",dict(context=None))
    asyncio.run(exercise())
    assert len(calls)==1
    assert report(memory)["today"]["tagged"]==1
    assert report(memory)["today"]["plays"]==2


def test_lyrics_and_account_data_not_in_projected_tags():
    d, raw = project("info",dict(track=dict(id=9,mid=SHELF[0]["mid"],name="n"),
                      genre=[{"value":" Rock ","jumpurl":"nonpublic"},None,{}],lan=[{"value":"国语"}]), ())
    assert d["genres"]==["Rock"] and d["languages"]==["国语"]
    assert "nonpublic" not in str((d,raw))


def test_cli_offline(tmp_path,monkeypatch,capsys):
    monkeypatch.setenv("LOCALAPPDATA",str(tmp_path))
    def invoke(*args):
        assert cli.main(["companion",*args])==0
        out=capsys.readouterr()
        assert len(out.out.splitlines())==1 and not out.err
        return json.loads(out.out)["data"]
    assert invoke("import","missing.csv","--dry-run")["planned"]
    assert invoke("likes","--dry-run")["route"]=="catalog"
    assert invoke("report")["all"]["plays"]==0
    assert not list(tmp_path.iterdir())
    name=tmp_path/"plays.json"
    name.write_text(json.dumps([dict(SONG,played_at="2020-01-01T13:00:01+08:00",note="private")]),encoding="utf8")
    assert invoke("import",str(name))["added"]==1
    assert "private" not in str(invoke("report"))
    pick=invoke("pick")["song"]
    assert invoke("react","pass","--mid",pick["mid"])["action"]=="pass"
    assert invoke("pick")["song"]["mid"]!=pick["mid"]


def test_local_service_is_private(memory):
    with Server(memory) as server:
        t=threading.Thread(target=server.serve_forever,daemon=True)
        t.start()
        try:
            def request(token,origin,path="/state"):
                conn=http.client.HTTPConnection("127.0.0.1",server.server_port)
                conn.request("POST",path,"{}",{"Origin":origin,"X-Room":token,"Content-Type":"application/json"})
                res=conn.getresponse()
                body=res.read()
                conn.close()
                return res.status,body
            origin="http://"+server.host
            assert request("",origin)[0]==403
            assert request(server.token,"http://untrusted.invalid")[0]==403
            status,body=request(server.token,origin)
            assert status==200 and json.loads(body)["data"]["context"] is None
            assert not json.loads(request(server.token,origin,"/clear")[1])["ok"]
            assert not memory.path.exists()
        finally:
            server.shutdown()
            t.join()

def test_approved_play_checks_identity_before_delegating_and_requires_confirmation(monkeypatch,memory):
    import sys
    from types import SimpleNamespace
    from qqm_agent import desktop
    from qqm_agent.companion import server
    song = SHELF[0]
    item = dict(title=song["title"], artists=[song["artist"]], songmid=song["mid"], album="wrong")
    calls = []
    async def get(operation, ref):
        assert operation == "info" and ref.value == song["mid"]
        return item, False
    async def play(info, *, allow_launch):
        assert allow_launch is False
        calls.append(info)
        return dict(route="qqmusic_desktop_uia", status="playing_verified", played=len(calls)==2,
                    songmid=info["songmid"])
    monkeypatch.setattr(server, "library", lambda: SimpleNamespace(get=get))
    monkeypatch.setattr(desktop, "play_track", play)
    monkeypatch.setitem(sys.modules,"comtypes",SimpleNamespace(CoInitialize=lambda:None,CoUninitialize=lambda:None))
    def request():
        return asyncio.run(Room(memory).dispatch("play",dict(key=song["key"])))
    with pytest.raises(CliError) as caught:
        request()
    assert caught.value.code=="DESKTOP_TARGET_NOT_FOUND" and not calls
    item["album"]=song["album"]
    with pytest.raises(CliError) as caught:
        request()
    assert caught.value.code=="DESKTOP_PLAYBACK_UNCONFIRMED"
    assert request()=={"played":True}
    assert not memory.path.exists()


def test_scan_projects_only_png_and_status(monkeypatch,tmp_path,memory):
    import hashlib
    from types import SimpleNamespace
    from qqm_agent.companion import server
    png = tmp_path/"fake.png"
    png.write_bytes(b"synthetic")
    async def start(self,kind,out):
        assert kind=="qq" and out is None
        return SimpleNamespace(revision="private", image_path=str(png), image_sha256=hashlib.sha256(b"synthetic").hexdigest())
    async def poll(self,wait,expected):
        assert expected=="private"
        return dict(status="DONE",extra="hidden")
    monkeypatch.setenv("LOCALAPPDATA",str(tmp_path))
    monkeypatch.setattr(server.AuthWorkflow,"start_pending",start)
    monkeypatch.setattr(server.AuthWorkflow,"qr_poll",poll)
    room = Room(memory)
    assert asyncio.run(room.dispatch("login",{}))=={"image":"c3ludGhldGlj"}
    assert asyncio.run(room.dispatch("poll",{}))=={"status":"DONE"}
    assert room.qr is None


def test_match_rejects_ambiguous_track():
    from types import SimpleNamespace
    async def get(operation, *args):
        assert operation=="search"
        item = dict(title=SONG["title"], artists=[SONG["artist"]], album=SONG["album"], songmid=SHELF[0]["mid"])
        return {"items":[item,dict(item,songmid=SHELF[1]["mid"])]},False
    with pytest.raises(CliError) as caught:
        asyncio.run(actions.match(SimpleNamespace(get=get),track(SONG)))
    assert caught.value.code=="TRACK_NOT_FOUND"


def _pub_song(mid, title, artist, album="测试专辑", duration=210, genres=None, languages=None):
    return {
        "kind": "song",
        "songid": "1001",
        "songmid": mid,
        "title": title,
        "artists": [artist],
        "album": album,
        "duration_seconds": duration,
        "genres": genres or [],
        "languages": languages or [],
    }


def test_discover_three_lanes_filters_noise_work_isolation_and_feedback_growth(memory):
    from types import SimpleNamespace
    from qqm_agent.companion.discover import discover

    # Work plays should never pollute bridge artist seeds.
    for d in range(5):
        memory.record(dict(title="工作BGM", artist="工作专用歌手", album="配乐"), at(d), context="work")
    # Personal listening history gives bridge signal for 陈奕迅.
    for d in range(3):
        memory.record(dict(title="十年", artist="陈奕迅", album="黑白灰", language="国语"), at(d), context="personal")
    # Favorite but unplayed song.
    fav_song = dict(title="富士山下", artist="陈奕迅", album="What's Going On", mid="002FAV00000001")
    memory.react([fav_song], "favorite")

    calls = []
    async def get(op, *args):
        calls.append((op, args))
        if op == "chart.show":
            cid = args[0]
            if cid == 17:
                return {"chart": {"id": 17, "name": "日本榜"}, "items": [
                    _pub_song("001XIYA0000001", "群青", "YOASOBI", "THE BOOK 2"),
                    _pub_song("001NOISE000001", "群青 (伴奏)", "YOASOBI", "THE BOOK 2"),
                    _pub_song("001SHORT000001", "片段铃声", "某人", "单曲", duration=25),
                    _pub_song(SHELF[0]["mid"], SHELF[0]["title"], SHELF[0]["artist"], SHELF[0]["album"]),
                ]}, False
            if cid == 62:
                return {"chart": {"id": 62, "name": "飙升榜"}, "items": [
                    _pub_song("003EXPL0000001", "夜航星", "不才", "我的三体原声带"),
                    _pub_song("003NOISE000002", "夜航星 (0.8x DJ版)", "不才", "抖音热播DJ"),
                ]}, False
            return {"chart": {"id": cid, "name": f"榜单{cid}"}, "items": [
                _pub_song("002BRDG0000002", "红豆", "王菲", "唱游"),
            ]}, False
        if op == "search":
            assert args[1] != "工作专用歌手"
            return {"items": [
                _pub_song("002BRDG0000001", "十年", "陈奕迅", "黑白灰"),  # already played recently -> skip
                _pub_song("002FAV00000001", "富士山下", "陈奕迅", "What's Going On"),
                _pub_song("002BRDG0000003", "浮夸", "陈奕迅", "U87"),
                _pub_song("002BRDG0000004", "浮夸 (Live)", "陈奕迅", "演唱会"),  # same title+artist dedup
            ]}, False
        if op == "info":
            mid = args[0].value
            return {**_pub_song(mid, "t", "a"), "genres": ["Pop"], "languages": ["日语" if "XIYA" in mid else "国语"]}, False
        raise AssertionError(op)

    res = asyncio.run(discover(memory, SimpleNamespace(get=get), lane="auto", limit=6))
    assert res["source_mode"] == "public_catalog" and res["has_personal_taste"] is True
    mids = [item["mid"] for item in res["items"]]
    assert "001NOISE000001" not in mids
    assert "001SHORT000001" not in mids
    assert "003NOISE000002" not in mids
    assert SHELF[0]["mid"] not in mids
    assert "002BRDG0000001" not in mids  # recently played excluded
    assert len({item["title"].split(" ")[0] for item in res["items"] if item["artist"] == "陈奕迅" and "浮夸" in item["title"]}) == 1
    lanes_present = {item["lane"] for item in res["items"]}
    assert lanes_present == {"xiya", "bridge", "explore"}
    fav_item = next(item for item in res["items"] if item["mid"] == "002FAV00000001")
    assert fav_item["local_status"] == "favorited_only"
    unseen_item = next(item for item in res["items"] if item["mid"] == "001XIYA0000001")
    assert unseen_item["local_status"] == "unseen" and unseen_item["language"] == "日语"

    # Feedback loop: liking a discovered song promotes it onto Xiya's growing shelf.
    react_res = asyncio.run(actions.react(memory, "like", mid="001XIYA0000001"))
    assert react_res["title"] == "群青"
    plays, choices, discoveries = memory.read_all()
    rep, _, shelf = build(plays, choices, NOW, discoveries)
    assert rep["collection"] == len(SHELF) + 1
    assert rep["evolution"]["shelf_growth"]["from_discover"] == 1
    assert any(s["mid"] == "001XIYA0000001" and s["origin"] == "discover" for s in shelf)

    # Passing a discovered song removes it from future discoveries.
    asyncio.run(actions.react(memory, "pass", mid="003EXPL0000001"))
    res2 = asyncio.run(discover(memory, SimpleNamespace(get=get), lane="auto", limit=6, refresh=True))
    mids2 = [item["mid"] for item in res2["items"]]
    assert "003EXPL0000001" not in mids2
    assert "001XIYA0000001" not in mids2  # now on shelf


def test_discover_offline_fallback_and_rate_limit_circuit_breaker(memory):
    from types import SimpleNamespace
    from qqm_agent.companion.discover import discover

    calls = []
    async def limited(op, *args):
        calls.append(op)
        raise CliError("RATE_LIMITED", retry_after_seconds=30)

    res = asyncio.run(discover(memory, SimpleNamespace(get=limited), lane="auto", limit=4))
    assert len(calls) == 1  # circuit breaker stops immediately on RATE_LIMITED
    assert res["degraded"] is True
    assert res["source_mode"] == "local_shelf_fallback"
    assert res["fallback_reason"] == "RATE_LIMITED"
    assert len(res["items"]) == 4
    assert not memory.path.exists()  # fallback must not pollute DB


def test_cli_discovery_no_save_keeps_candidates_out_of_memory(memory, monkeypatch, capsys):
    from types import SimpleNamespace

    async def get(op, *args):
        item = _pub_song("001TEST0000001", "海面", "南风", genres=["Folk"], languages=["国语"])
        return {"items": [item]}, False

    monkeypatch.setattr(cli, "Catalog", lambda *args, **kwargs: SimpleNamespace(get=get))
    monkeypatch.setattr(actions, "Memory", lambda: memory)
    for flags in (["--no-save"], []):
        assert cli.main(["companion", "discover", "--lane", "xiya", *flags]) == 0
        assert json.loads(capsys.readouterr().out)["data"]["items"][0]["title"] == "海面"
        assert bool(memory.read_discoveries()) is (not flags)


@pytest.mark.parametrize("code", ["RATE_LIMITED", "AUTH_REQUIRED"])
def test_partial_discovery_stops_detail_queries_after_challenge(memory, code):
    from types import SimpleNamespace
    from qqm_agent.companion.discover import discover

    calls = []

    async def get(op, *args):
        calls.append(op)
        if len(calls) == 1:
            return {"items": [_pub_song("001TEST0000001", "海面", "南风")]}, False
        raise CliError(code)

    result = asyncio.run(discover(memory, SimpleNamespace(get=get), lane="xiya"))
    assert calls == ["chart.show", "chart.show"]
    assert result["degraded"] and result["fallback_reason"] == code
    assert result["items"][0]["title"] == "海面"


def test_evolution_tracks_artist_and_language_shifts_and_legacy_db(tmp_path):
    import sqlite3
    # Build a legacy database without discoveries table or choices.updated_at column.
    legacy = tmp_path / "legacy.db"
    with sqlite3.connect(legacy) as db:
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
    mem = Memory(legacy, clock=lambda: NOW)
    assert mem.read_all() == ([], {}, {})

    # Previous week: 4 Mandarin plays of Artist A.
    for i in range(4):
        mem.record(dict(title=f"旧歌{i}", artist="旧常听歌手", album="A", language="国语", genre="Pop"), at(8 + i))
    # Current week: 4 Japanese plays of Artist B -> emerging artist & language shift.
    for i in range(4):
        mem.record(dict(title=f"新歌{i}", artist="新冒头歌手", album="B", language="日语", genre="Rock"), at(i))
    plays, choices, discoveries = mem.read_all()
    rep = build(plays, choices, NOW, discoveries)[0]
    evo = rep["evolution"]
    assert evo["status"] == "ready"
    assert evo["emerging_artists"][0]["name"] == "新冒头歌手"
    assert evo["fading_artists"][0]["name"] == "旧常听歌手"
    assert evo["language_shifts"][0]["name"] == "日语" and evo["language_shifts"][0]["direction"] == "up"
    assert "日语占比" in evo["summary"]

    # Long-term baseline ready while short-term week baseline is insufficient must still populate long_term_emerging_artists.
    mem2 = Memory(tmp_path / "long_only.db", clock=lambda: NOW)
    for i in range(6):
        mem2.record(dict(title=f"早年{i}", artist="早期歌手", album="A"), at(40 + i))
    for i in range(6):
        mem2.record(dict(title=f"本月{i}", artist="本月新宠", album="B"), at(15 + i))
    p2, c2, d2 = mem2.read_all()
    evo2 = build(p2, c2, NOW, d2)[0]["evolution"]
    assert evo2["status"] == "insufficient_data" and evo2["long_term_status"] == "ready"
    assert evo2["long_term_emerging_artists"][0]["name"] == "本月新宠"


def test_companion_display_name_is_per_room(memory):
    with Server(memory, companion_name="  示例搭子  ") as named, Server(memory, embed=True) as neutral:
        assert named.room.overview(1)["companion_name"] == "示例搭子"
        state = neutral.room.overview(1)
        assert state["companion_name"] == "音乐搭子"
        assert "示例搭子" not in json.dumps(state, ensure_ascii=False)
        assert named.room.overview(1)["picks"] == state["picks"]


def test_old_discovery_label_does_not_rename_song_or_modify_storage(memory):
    evidence = "来源：日本榜 · 贴合甲乙偏爱方向 · 命中甲乙唱片架偏爱歌手 · 本地没见过"
    memory.save_discoveries([dict(SONG, title="给甲乙", mid="001MCP00000001", lane="xiya", evidence=evidence)])
    item = Room(memory, companion_name="示例搭子").overview(1)["discoveries"][0]
    assert item["title"] == "给甲乙"
    assert item["evidence"] == "来源：日本榜 · 贴近唱片架偏好 · 唱片架已有这位歌手的作品 · 本地没见过"
    assert memory.read_discoveries()[item["key"]]["evidence"] == evidence


def test_server_embed_health_and_frame_origin_validation(memory):
    with pytest.raises(CliError):
        Server(memory, allow_frame_origin="https://evil.example")
    with Server(memory, embed=True, allow_frame_origin="http://127.0.0.1:4321") as server:
        assert "?embed=1#" in server.url
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", server.server_port)
            conn.request("GET", "/health")
            res = conn.getresponse()
            body = json.loads(res.read())
            csp = res.getheader("Content-Security-Policy")
            conn.close()
            assert res.status == 200 and body["ok"] is True and body["embed"] is True
            assert "frame-ancestors 'self' http://127.0.0.1:4321;" in csp
            # Query string on root path serves index.html cleanly.
            conn2 = http.client.HTTPConnection("127.0.0.1", server.server_port)
            conn2.request("GET", "/?embed=1")
            res2 = conn2.getresponse()
            html = res2.read().decode("utf-8")
            conn2.close()
            assert res2.status == 200 and "一起淘新歌" in html and "音乐搭子" in html
        finally:
            server.shutdown()
            t.join()
