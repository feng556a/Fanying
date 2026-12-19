import asyncio

from qqm_agent import desktop
from qqm_agent.personal import playlist_summary


def test_desktop_track_confirmation_distinguishes_same_title_and_artist_versions():
    track = {"title": "晴天", "artists": ["周杰伦"], "album": "叶惠美"}
    assert desktop._track_matches({"title": "晴天", "artist": "周杰伦", "album": "叶惠美"}, track)
    assert not desktop._track_matches({"title": "晴天", "artist": "周杰伦", "album": "其他专辑"}, track)
    assert desktop._artists_match(["甲/乙"], ["甲", "乙"])
    assert not desktop._artists_match(["甲/乙"], ["甲"])


def test_playlist_creator_projection_keeps_only_the_display_name():
    data = {"id": 88, "title": "歌单", "creator": {"nick": "作者", "musicid": 123, "encrypt_uin": "private"}}
    summary = playlist_summary(data, "playlist")
    assert summary["creator_name"] == "作者"
    assert "musicid" not in summary and "encrypt_uin" not in summary
    assert "creator_name" not in playlist_summary({"id": 88}, "playlist")


def test_desktop_confirmation_waits_for_the_requested_track_to_keep_playing(monkeypatch):
    track = {"title": "晴天", "artists": ["周杰伦"], "album": "叶惠美"}
    match = {"title": "晴天", "artist": "周杰伦", "album": "叶惠美", "status": "playing"}
    other = {**match, "album": "其他专辑"}
    states = iter([other, match, {**match, "status": "paused"}, match, {**match, "position_ms": 1000}])

    async def now():
        return next(states)

    async def sleep(_seconds):
        return None

    monkeypatch.setattr(desktop.player, "now", now)
    monkeypatch.setattr(desktop.asyncio, "sleep", sleep)
    assert asyncio.run(desktop._confirm_playback([track]))["position_ms"] == 1000


def test_lparam_encoding_handles_positive_and_negative_coordinates():
    from qqm_agent._desktop_uia import _make_lparam

    assert _make_lparam(120, 340) == (340 << 16) | 120
    assert _make_lparam(-7, -3) == (0xFFFD << 16) | 0xFFF9


def test_desktop_duration_tolerance_allows_one_second_rounding_drift():
    from types import SimpleNamespace

    class FakeEl:
        def __init__(self, name, children=()):
            self.CurrentName = name
            self._children = list(children)

    link = FakeEl("晴天")
    row_269 = FakeEl("row", [link, FakeEl("歌手：周杰伦"), FakeEl("专辑：叶惠美"), FakeEl("时长：04:29")])
    link_far = FakeEl("晴天")
    row_275 = FakeEl("row2", [link_far, FakeEl("歌手：周杰伦"), FakeEl("专辑：叶惠美"), FakeEl("时长：04:35")])
    parents = {link: row_269, link_far: row_275}
    root_el = FakeEl("root")

    class FakeClient:
        root = root_el
        types = SimpleNamespace(UIA_HyperlinkControlTypeId=1)
        walker = SimpleNamespace(GetParentElement=lambda el: parents.get(el))
        automation = SimpleNamespace(CompareElements=lambda a, b: a is b)

        def find(self, parent, *, role=None, name=None):
            if parent is root_el:
                return [link, link_far]
            return parent._children

    track = {"title": "晴天", "artists": ["周杰伦"], "album": "叶惠美", "duration_seconds": 268}
    assert desktop._candidate_rows(FakeClient(), track, duration_tolerance=0) == []
    assert desktop._candidate_rows(FakeClient(), track, duration_tolerance=1) == [row_269]


def test_desktop_matches_subtitle_appended_title_and_rejects_live_or_speed_variants():
    from types import SimpleNamespace

    class FakeEl:
        def __init__(self, name, children=()):
            self.CurrentName = name
            self._children = list(children)

    link_orig = FakeEl("红色高跟鞋《爱情左右》电影主题曲")
    row_orig = FakeEl("orig", [link_orig, FakeEl("歌手：蔡健雅"), FakeEl("专辑：若你碰到他"), FakeEl("时长：03:26")])
    link_live = FakeEl("红色高跟鞋 (Live)")
    row_live = FakeEl("live", [link_live, FakeEl("歌手：蔡健雅"), FakeEl("专辑：若你碰到他"), FakeEl("时长：03:26")])
    link_speed = FakeEl("红色高跟鞋 (0.9X版)")
    row_speed = FakeEl("spd", [link_speed, FakeEl("歌手：蔡健雅"), FakeEl("专辑：若你碰到他"), FakeEl("时长：03:26")])
    parents = {link_orig: row_orig, link_live: row_live, link_speed: row_speed}
    root_el = FakeEl("root")

    class FakeClient:
        root = root_el
        types = SimpleNamespace(UIA_HyperlinkControlTypeId=1)
        walker = SimpleNamespace(GetParentElement=lambda el: parents.get(el))
        automation = SimpleNamespace(CompareElements=lambda a, b: a is b)

        def find(self, parent, *, role=None, name=None):
            return [link_orig, link_live, link_speed] if parent is root_el else parent._children

    track = {"title": "红色高跟鞋", "artists": ["蔡健雅"], "album": "若你碰到他", "duration_seconds": 206}
    assert desktop._candidate_rows(FakeClient(), track, duration_tolerance=0) == [row_orig]
    assert desktop._title_match_level("红色高跟鞋《爱情左右》电影主题曲", track) == 1
    assert desktop._title_match_level("红色高跟鞋《爱情左右》电影主题曲", {**track, "subtitle": "《爱情左右》电影主题曲"}) == 2
    assert desktop._title_match_level("红色高跟鞋 (Live)", track) == 0
    assert desktop._title_match_level("红色高跟鞋 (0.9X版)", track) == 0
