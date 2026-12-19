"""Built-in read-only test adapter proving minimal-capability engines work cleanly."""

from __future__ import annotations

from datetime import datetime, timezone

from ..tracks import RIGHTS
from .base import MusicEngine
from .types import EngineDescriptor, EngineProbe

READER_CAPABILITIES = ("playback.now",)


class ReadOnlyTestEngine(MusicEngine):
    """Minimal fixture adapter exposing ONLY `playback.now`.

    Used to verify that engines without catalog, account, links or playback
    controls integrate cleanly without triggering QQ Music operations.
    """

    def __init__(self, *, title: str = "沿海慢车", artist: str = "潮汐邮局", album: str = "岸灯"):
        self._title = title
        self._artist = artist
        self._album = album

    def describe(self) -> EngineDescriptor:
        return EngineDescriptor(
            id="reader",
            name="只读测试源",
            platforms=("win32", "linux", "darwin"),
            capabilities=READER_CAPABILITIES,
            demo=False,
            experimental=True,
            description="仅提供只读在播示例的接口验证适配器，不作为正式音乐平台。",
        )

    async def probe(self) -> EngineProbe:
        return EngineProbe(
            engine="reader",
            state="ready",
            available=READER_CAPABILITIES,
            reason=None,
            hint="该适配器仅支持只读在播信息，用于验证最小能力引擎接入。",
            details={"test_adapter": True},
        )

    async def now(self) -> dict:
        now_iso = datetime.now(timezone.utc).isoformat()
        return {
            "engine": "reader",
            "ref": None,
            "title": self._title,
            "artist": self._artist,
            "album": self._album,
            "status": "playing",
            "position_ms": 64_000,
            "start_ms": 0,
            "end_ms": 210_000,
            "timeline_updated_at": now_iso,
            "observed_at": now_iso,
            "controls": {
                "play": False,
                "pause": False,
                "toggle": False,
                "next": False,
                "prev": False,
            },
            "demo": False,
            "rights": RIGHTS,
        }
