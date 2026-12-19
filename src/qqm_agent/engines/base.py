"""Base interface for pluggable music engines."""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..errors import CliError
from .types import EngineDescriptor, EnginePlaylistRef, EngineProbe, EngineTrackRef


class MusicEngine(ABC):
    """Versioned music engine interface.

    Registration reads `describe()` only and MUST NOT access the network,
    credentials, or launch external processes.
    """

    @abstractmethod
    def describe(self) -> EngineDescriptor:
        raise NotImplementedError

    @abstractmethod
    async def probe(self) -> EngineProbe:
        raise NotImplementedError

    def close(self) -> None:
        return None

    def supports(self, capability: str) -> bool:
        return capability in self.describe().capabilities

    def _unsupported(self, capability: str) -> None:
        desc = self.describe()
        raise CliError(
            "ENGINE_UNSUPPORTED",
            message=f"音乐引擎 {desc.name}（{desc.id}）不支持 {capability}",
            engine=desc.id,
            capability=capability,
        )

    async def search(self, query: str, *, kind: str = "song", limit: int = 10) -> tuple[dict, bool]:
        self._unsupported("catalog.search")

    async def song_info(self, ref: EngineTrackRef) -> tuple[dict, bool]:
        self._unsupported("catalog.info")

    async def song_lyric(self, ref: EngineTrackRef) -> tuple[dict, bool]:
        self._unsupported("catalog.lyric")

    async def song_comments(self, ref: EngineTrackRef) -> tuple[dict, bool]:
        self._unsupported("catalog.comments")

    async def song_link(self, ref: EngineTrackRef) -> tuple[dict, bool]:
        self._unsupported("catalog.link")

    async def now(self) -> dict:
        self._unsupported("playback.now")

    async def control(self, action: str) -> dict:
        self._unsupported("playback.control")

    async def launch(self) -> dict:
        self._unsupported("playback.launch")

    async def play_track(self, target: EngineTrackRef | str) -> tuple[dict, bool]:
        self._unsupported("playback.play_track")

    async def play_playlist(self, ref: EnginePlaylistRef) -> tuple[dict, bool]:
        self._unsupported("playback.play_playlist")
