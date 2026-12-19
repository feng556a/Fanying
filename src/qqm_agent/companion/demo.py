"""Isolated, silent companion tour. Only the local recommendation engine is shared."""

import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from .discover import discover
from .memory import Memory, invalid, track
from .server import Room
from .taste import BY_KEY, SHELF

# Fictional metadata. No audio, QR state, online catalog or media sessions.
FERRY = track(dict(title="末班渡轮", artist="潮汐邮局", album="岸灯", genre="Folk", language="国语"))
SONGS = (
    ("汽水与风铃", "七月庭院", "Pop", "日语"),
    ("蓝色信号灯", "折纸列车", "Rock", "日语"),
    ("云的背面", "九格窗", "Soundtrack", "纯音乐"),
    ("天台入夜", "屋顶公路", "Rock", "国语"),
    ("波纹练习", "银色潜水艇", "Jazz", "纯音乐"),
    ("纸上星图", "晚空研究所", "Electronic", "纯音乐"),
    ("靠岸之前", "潮汐邮局", "Folk", "国语"),
    ("沿海慢车", "潮汐邮局", "Pop", "国语"),
    ("灯塔来信", "南方收音机", "Folk", "国语"),
    ("岛屿清晨", "玻璃海", "Pop", "国语"),
    ("半格月色", "夜间车站", "Jazz", "粤语"),
    ("候鸟电台", "原野回声", "Indie", "国语"),
)


class DemoCatalog:
    async def get(self, operation, *args):
        if operation == "search":
            matches = [i for i, song in enumerate(SONGS) if song[1] == args[1]]
            label = "示例歌手"
        elif operation == "chart.show":
            if args[0] in (17, 29, 72):
                matches, label = range(3), "晴日选集"
            elif args[0] in (62, 427, 73):
                matches, label = range(3, 6), "深夜电台"
            else:
                matches, label = range(6, len(SONGS)), "海岸民谣"
        else:
            invalid("演示曲库仅支持示例榜单与歌手")
        items = []
        for i in matches:
            title, artist, genre, language = SONGS[i]
            items.append(dict(title=title, artists=[artist], songmid=f"DEMO{i:010d}", album=title,
                              genres=[genre], languages=[language], duration_seconds=210))
        return {"chart": {"name": label}, "items": items}, False


def _seed(memory):
    # Two distinct days of shared listening let the first offer grow the shelf.
    evening = datetime.fromtimestamp(memory.clock()).replace(hour=19, minute=30, second=0, microsecond=0)
    for age, song in enumerate((FERRY, SHELF[4], FERRY, SHELF[7], FERRY, SHELF[6],
                                SHELF[0], SHELF[1], SHELF[0], SHELF[2], SHELF[1], SHELF[0]), start=1):
        stamp = int((evening - timedelta(days=age)).timestamp())
        memory.record(song, stamp)
    work = dict(title="片头试剪", artist="工作样带", genre="Electronic", language="纯音乐")
    memory.record(work, int((evening - timedelta(days=2, hours=4)).timestamp()), context="work")
    memory.react([SHELF[4], SHELF[2]], "like")


class DemoRoom(Room):
    engine = "demo"
    capabilities = ("search", "now", "play")

    def __init__(self, memory, *, companion_name=None):
        super().__init__(memory, companion_name=companion_name)
        self.selection = FERRY
        self.started = time.monotonic() - 73

    async def current(self):
        with self.lock:
            return dict(self.selection, status="playing", end_ms=210000,
                        position_ms=int((time.monotonic() - self.started) * 1000) % 210000)

    def overview(self, page):
        data = super().overview(page)
        data["demo"] = True
        for item in data["picks"] + data["discoveries"]:
            item["url"] = None
        return data

    async def dispatch(self, action, data):
        # Fail closed even for handcrafted POSTs or future online actions in the real room.
        if action == "record":
            if data.get("tags") not in (None, False):
                invalid("演示模式不联网查标签")
            return await super().dispatch(action, data)
        if action in {"state", "now", "offer", "rate", "edit", "delete", "forget"}:
            return await super().dispatch(action, data)
        if action == "search":
            query = data.get("query", "")
            if not isinstance(query, str) or len(query) > 120:
                invalid("请输入示例歌名或歌手")
            examples = [FERRY, *(track(dict(title=t, artist=a, album=t, genre=g, language=l))
                                  for t, a, g, l in SONGS)]
            self.results = {s["key"]: s for s in examples if query.strip().casefold() in
                            (s["title"] + " " + s["artist"]).casefold()}
            return {"items": list(self.results.values())}
        if action == "play-result":
            song = self.results.get(data.get("key"))
            if data.get("confirm") is not True or not song:
                invalid("请先选择一首示例歌曲")
            with self.lock:
                self.selection, self.started = song, time.monotonic()
            return {"simulated": True, "played": False}
        if action == "discover":
            result = await discover(self.memory, DemoCatalog(), lane=data.get("lane", "auto"),
                                    limit=data.get("limit", 6), refresh=data.get("refresh") is True)
            for item in result["items"]:
                item["url"] = None
            if result["source_mode"] != "local_shelf_fallback":
                result["source_mode"] = "demo"
            return result
        if action == "simulate":
            key = data.get("key")
            _, choices, discoveries = self.memory.read_all()
            song = BY_KEY.get(key) or choices.get(key) or discoveries.get(key)
            if not song:
                invalid("请先选择一首示例歌曲")
            with self.lock:
                self.selection = track(song)
                self.started = time.monotonic()
            return {"simulated": True, "played": False}
        invalid("离线演示不连接真实账号、文件或播放器")


@contextmanager
def open_demo(companion_name=None):
    """Always allocate a separate library. Never accept the user's memory path."""
    with TemporaryDirectory(prefix="qqm-demo-") as directory:
        memory = Memory(Path(directory) / "demo.sqlite3")
        _seed(memory)
        yield DemoRoom(memory, companion_name=companion_name)
