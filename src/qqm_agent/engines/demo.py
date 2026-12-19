"""Built-in isolated silent demo engine. Never touches network, credentials, or real players."""

from __future__ import annotations

import time
from datetime import datetime, timezone

from ..errors import CliError
from ..tracks import RIGHTS
from .base import MusicEngine
from .types import EngineDescriptor, EngineProbe, EngineTrackRef

# Fictional sample catalog shared with the offline demo tour. No real audio or URLs.
DEMO_TRACKS = (
    {"id": "demo-0", "title": "末班渡轮", "artist": "潮汐邮局", "album": "岸灯", "genre": "Folk", "language": "国语", "duration_seconds": 210},
    {"id": "demo-1", "title": "汽水与风铃", "artist": "七月庭院", "album": "汽水与风铃", "genre": "Pop", "language": "日语", "duration_seconds": 210},
    {"id": "demo-2", "title": "蓝色信号灯", "artist": "折纸列车", "album": "蓝色信号灯", "genre": "Rock", "language": "日语", "duration_seconds": 210},
    {"id": "demo-3", "title": "云的背面", "artist": "九格窗", "album": "云的背面", "genre": "Soundtrack", "language": "纯音乐", "duration_seconds": 210},
    {"id": "demo-4", "title": "天台入夜", "artist": "屋顶公路", "album": "天台入夜", "genre": "Rock", "language": "国语", "duration_seconds": 210},
    {"id": "demo-5", "title": "波纹练习", "artist": "银色潜水艇", "album": "波纹练习", "genre": "Jazz", "language": "纯音乐", "duration_seconds": 210},
    {"id": "demo-6", "title": "纸上星图", "artist": "晚空研究所", "album": "纸上星图", "genre": "Electronic", "language": "纯音乐", "duration_seconds": 210},
    {"id": "demo-7", "title": "靠岸之前", "artist": "潮汐邮局", "album": "岸灯", "genre": "Folk", "language": "国语", "duration_seconds": 210},
    {"id": "demo-8", "title": "沿海慢车", "artist": "潮汐邮局", "album": "岸灯", "genre": "Pop", "language": "国语", "duration_seconds": 210},
    {"id": "demo-9", "title": "灯塔来信", "artist": "南方收音机", "album": "灯塔来信", "genre": "Folk", "language": "国语", "duration_seconds": 210},
)

DEMO_CAPABILITIES = (
    "catalog.search",
    "catalog.info",
    "catalog.discover",
    "playback.now",
    "playback.control",
    "playback.play_track",
)


def _format_song(entry: dict) -> dict:
    ref = EngineTrackRef("demo", "track", entry["id"])
    return {
        "kind": "song",
        "engine": "demo",
        "ref": ref.as_dict(),
        "songid": entry["id"],
        "songmid": None,
        "title": entry["title"],
        "artists": [entry["artist"]],
        "album": entry["album"],
        "duration_seconds": entry["duration_seconds"],
        "bpm": None,
        "vip": False,
        "url": None,
        "genres": [entry["genre"]],
        "languages": [entry["language"]],
        "demo": True,
        "rights": RIGHTS,
    }


class DemoEngine(MusicEngine):
    """Silent offline engine backed purely by in-memory fictional tracks."""

    def __init__(self, *, monotonic=time.monotonic):
        self._monotonic = monotonic
        self._index = 0
        self._status = "playing"
        self._started = self._monotonic() - 73
        self._paused_ms = 73_000

    def describe(self) -> EngineDescriptor:
        return EngineDescriptor(
            id="demo",
            name="离线演示",
            platforms=("win32", "linux", "darwin"),
            capabilities=DEMO_CAPABILITIES,
            demo=True,
            experimental=False,
            description="无声离线示例曲库与模拟播放，不访问网络、真实账号或外部播放器。",
        )

    async def probe(self) -> EngineProbe:
        return EngineProbe(
            engine="demo",
            state="offline_demo",
            available=DEMO_CAPABILITIES,
            reason=None,
            hint="当前为无声离线演示会话，所有操作仅限示例曲库。",
            details={"demo": True, "silent": True, "track_count": len(DEMO_TRACKS)},
        )

    def _find_by_id(self, track_id: str) -> tuple[int, dict]:
        for idx, entry in enumerate(DEMO_TRACKS):
            if entry["id"] == track_id:
                return idx, entry
        raise CliError("TRACK_NOT_FOUND", message=f"离线演示曲库中未找到 {track_id}")

    async def search(self, query: str, *, kind: str = "song", limit: int = 10) -> tuple[dict, bool]:
        if kind != "song":
            return {"engine": "demo", "query": query, "type": kind, "total": 0, "items": [], "demo": True}, False
        needle = query.casefold()
        matches = [
            _format_song(entry)
            for entry in DEMO_TRACKS
            if needle in entry["title"].casefold()
            or needle in entry["artist"].casefold()
            or needle in entry["album"].casefold()
        ][:limit]
        return {"engine": "demo", "query": query, "type": "song", "total": len(matches), "items": matches, "demo": True}, False

    async def song_info(self, ref: EngineTrackRef) -> tuple[dict, bool]:
        if ref.engine != "demo":
            raise CliError("ENGINE_CONFLICT", message="离线演示引擎仅接受 demo 曲目引用", engine=ref.engine)
        _, entry = self._find_by_id(ref.id)
        return _format_song(entry), False

    async def now(self) -> dict:
        entry = DEMO_TRACKS[self._index]
        end_ms = entry["duration_seconds"] * 1000
        if self._status == "playing":
            position_ms = int((self._monotonic() - self._started) * 1000) % end_ms
        else:
            position_ms = self._paused_ms % end_ms
        now_iso = datetime.now(timezone.utc).isoformat()
        return {
            "engine": "demo",
            "ref": EngineTrackRef("demo", "track", entry["id"]).as_dict(),
            "title": entry["title"],
            "artist": entry["artist"],
            "album": entry["album"],
            "status": self._status,
            "position_ms": position_ms,
            "start_ms": 0,
            "end_ms": end_ms,
            "timeline_updated_at": now_iso,
            "observed_at": now_iso,
            "controls": {
                "play": True,
                "pause": True,
                "toggle": True,
                "next": True,
                "prev": True,
            },
            "demo": True,
            "silent": True,
            "rights": RIGHTS,
        }

    async def control(self, action: str) -> dict:
        entry = DEMO_TRACKS[self._index]
        end_ms = entry["duration_seconds"] * 1000
        if action == "play":
            self._status = "playing"
            self._started = self._monotonic() - (self._paused_ms / 1000)
        elif action == "pause":
            if self._status == "playing":
                self._paused_ms = int((self._monotonic() - self._started) * 1000) % end_ms
            self._status = "paused"
        elif action == "toggle":
            return await self.control("pause" if self._status == "playing" else "play")
        elif action == "next":
            self._index = (self._index + 1) % len(DEMO_TRACKS)
            self._status = "playing"
            self._started = self._monotonic()
            self._paused_ms = 0
        elif action == "prev":
            self._index = (self._index - 1) % len(DEMO_TRACKS)
            self._status = "playing"
            self._started = self._monotonic()
            self._paused_ms = 0
        else:
            raise CliError("INVALID_ARGUMENT", message=f"未知播放控制动作：{action}")
        current = DEMO_TRACKS[self._index]
        return {
            "engine": "demo",
            "action": action,
            "status": "simulated",
            "played": False,
            "demo": True,
            "silent": True,
            "ref": EngineTrackRef("demo", "track", current["id"]).as_dict(),
            "title": current["title"],
            "artist": current["artist"],
        }

    async def play_track(self, target: EngineTrackRef | str) -> tuple[dict, bool]:
        if isinstance(target, EngineTrackRef):
            if target.engine != "demo":
                raise CliError("ENGINE_CONFLICT", message="离线演示引擎仅接受 demo 曲目引用", engine=target.engine)
            idx, entry = self._find_by_id(target.id)
        else:
            needle = target.casefold()
            matches = [
                (idx, entry)
                for idx, entry in enumerate(DEMO_TRACKS)
                if needle in entry["title"].casefold() or needle in entry["artist"].casefold()
            ]
            if not matches:
                raise CliError("TRACK_NOT_FOUND", message=f"离线演示曲库中未找到：{target}")
            if len(matches) > 1:
                exact = [(idx, entry) for idx, entry in matches if entry["title"].casefold() == needle]
                if len(exact) == 1:
                    matches = exact
                else:
                    candidates = [
                        {"ref": EngineTrackRef("demo", "track", e["id"]).to_str(), "title": e["title"], "artist": e["artist"]}
                        for _, e in matches[:5]
                    ]
                    raise CliError("TRACK_SELECTION_REQUIRED", message="演示曲库匹配到多首歌曲，请指定具体引用", candidates=candidates)
            idx, entry = matches[0]
        self._index = idx
        self._status = "playing"
        self._started = self._monotonic()
        self._paused_ms = 0
        return {
            "engine": "demo",
            "status": "simulated",
            "played": False,
            "demo": True,
            "silent": True,
            "route": "demo_simulated",
            "ref": EngineTrackRef("demo", "track", entry["id"]).as_dict(),
            "title": entry["title"],
            "artist": entry["artist"],
        }, False
