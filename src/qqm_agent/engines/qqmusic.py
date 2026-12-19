"""Built-in QQ Music engine wrapping existing catalog, SMTC and desktop UIA adapters."""

from __future__ import annotations

import sys

from .. import player
from ..auth import AuthStore
from ..catalog import Catalog
from ..contract import DESKTOP_ROUTE
from ..errors import CliError
from ..storage import CatalogCache, auth_cache_path, cache_path
from ..tracks import RIGHTS, TrackRef, song_page
from .base import MusicEngine
from .types import EngineDescriptor, EnginePlaylistRef, EngineProbe, EngineTrackRef

QQMUSIC_CAPABILITIES = (
    "catalog.search",
    "catalog.info",
    "catalog.lyric",
    "catalog.comments",
    "catalog.charts",
    "catalog.discover",
    "catalog.link",
    "account.auth",
    "library.playlists",
    "library.likes",
    "playback.now",
    "playback.control",
    "playback.launch",
    "playback.play_track",
    "playback.play_playlist",
)


def _to_legacy_ref(ref: EngineTrackRef) -> TrackRef:
    if ref.engine != "qqmusic":
        raise CliError("ENGINE_CONFLICT", message="QQ 音乐引擎仅接受 qqmusic 曲目引用", engine=ref.engine)
    if ref.kind == "id":
        return TrackRef("id", int(ref.id))
    if ref.kind == "mid":
        return TrackRef("mid", ref.id)
    raise CliError("INVALID_ARGUMENT", message="QQ 音乐曲目引用类型仅支持 id 或 mid")


class QQMusicEngine(MusicEngine):
    """Primary real music engine backed by QQ Music catalog and Windows SMTC/UIA."""

    def __init__(
        self,
        *,
        cache: CatalogCache | None = None,
        no_cache: bool = False,
        raw: bool = False,
        catalog_factory=None,
        player_module=player,
        desktop_loader=None,
    ):
        self._cache = cache
        self._no_cache = no_cache
        self._raw = raw
        self._catalog_factory = catalog_factory
        self._player = player_module
        self._desktop_loader = desktop_loader
        self._catalog: Catalog | None = None

    def describe(self) -> EngineDescriptor:
        return EngineDescriptor(
            id="qqmusic",
            name="QQ 音乐",
            platforms=("win32", "linux", "darwin"),
            capabilities=QQMUSIC_CAPABILITIES,
            demo=False,
            experimental=False,
            description="QQ 音乐公开曲库、个人扫码收藏，以及 Windows 媒体会话与桌面控播。",
        )

    def _get_catalog(self) -> Catalog:
        if self._catalog is None:
            if self._catalog_factory is not None:
                self._catalog = self._catalog_factory()
            else:
                cache = self._cache or CatalogCache(cache_path())
                self._catalog = Catalog(
                    cache,
                    no_cache=self._no_cache,
                    raw=self._raw,
                    auth=AuthStore(),
                    auth_cache=CatalogCache(auth_cache_path()),
                )
        return self._catalog

    def _load_desktop(self):
        if self._desktop_loader is not None:
            return self._desktop_loader()
        try:
            from .. import desktop
            return desktop
        except ImportError:
            raise CliError("DESKTOP_UNAVAILABLE") from None

    async def probe(self) -> EngineProbe:
        available = [
            "catalog.search",
            "catalog.info",
            "catalog.lyric",
            "catalog.comments",
            "catalog.charts",
            "catalog.discover",
            "catalog.link",
            "account.auth",
            "library.playlists",
            "library.likes",
        ]
        if sys.platform != "win32":
            return EngineProbe(
                engine="qqmusic",
                state="degraded",
                available=tuple(available),
                reason="non_windows_platform",
                hint="当前平台支持曲库查询与陪听，本机播放器控制仅在 Windows 可用。",
                details={"platform": sys.platform},
            )
        exe = self._player.executable()
        running = self._player.is_running()
        smtc = await self._player.status()
        has_session = bool(smtc.get("available") and smtc.get("qq_sources"))
        if exe is not None:
            available.append("playback.launch")
        if has_session:
            available.extend(["playback.now", "playback.control"])
        if running and exe is not None:
            available.extend(["playback.play_track", "playback.play_playlist"])
        if has_session and running:
            state, reason, hint = "ready", None, None
        elif running:
            state = "degraded"
            reason = "no_media_session"
            hint = "QQ 音乐已运行，请先加载一首歌以激活系统媒体会话。"
        elif exe is not None:
            state = "degraded"
            reason = "player_not_running"
            hint = "未检测到 QQ 音乐运行，可启动官方客户端或先使用曲库与离线演示。"
        else:
            state = "degraded"
            reason = "player_not_installed"
            hint = "未找到 QQMusic.exe，可先使用曲库查询或设置 QQM_PLAYER_EXE。"
        return EngineProbe(
            engine="qqmusic",
            state=state,
            available=tuple(available),
            reason=reason,
            hint=hint,
            details={
                "installed": exe is not None,
                "running": running,
                "smtc_available": bool(smtc.get("available")),
                "session_active": has_session,
            },
        )

    async def search(self, query: str, *, kind: str = "song", limit: int = 10) -> tuple[dict, bool]:
        data, cached = await self._get_catalog().get("search", kind, query, limit)
        enriched = dict(data, engine="qqmusic")
        if isinstance(enriched.get("items"), list):
            items = []
            for item in enriched["items"]:
                if isinstance(item, dict) and item.get("songmid"):
                    copy = dict(item)
                    copy["ref"] = EngineTrackRef("qqmusic", "mid", item["songmid"]).as_dict()
                    items.append(copy)
                else:
                    items.append(item)
            enriched["items"] = items
        return enriched, cached

    async def song_info(self, ref: EngineTrackRef) -> tuple[dict, bool]:
        data, cached = await self._get_catalog().get("info", _to_legacy_ref(ref))
        enriched = dict(data, engine="qqmusic")
        if enriched.get("songmid"):
            enriched["ref"] = EngineTrackRef("qqmusic", "mid", enriched["songmid"]).as_dict()
        return enriched, cached

    async def song_lyric(self, ref: EngineTrackRef) -> tuple[dict, bool]:
        data, cached = await self._get_catalog().get("lyric", _to_legacy_ref(ref))
        return dict(data, engine="qqmusic", ref=ref.as_dict()), cached

    async def song_comments(self, ref: EngineTrackRef) -> tuple[dict, bool]:
        catalog = self._get_catalog()
        legacy = _to_legacy_ref(ref)
        if legacy.kind == "id":
            data, cached = await catalog.get("comments", legacy.value)
        else:
            song, detail_hit = await catalog.get("info", legacy)
            data, comments_hit = await catalog.get("comments", int(song["songid"]))
            cached = detail_hit and comments_hit
        return dict(data, engine="qqmusic", ref=ref.as_dict()), cached

    async def song_link(self, ref: EngineTrackRef) -> tuple[dict, bool]:
        mid, cached = await self._get_catalog().resolve_mid(_to_legacy_ref(ref))
        canonical = EngineTrackRef("qqmusic", "mid", mid)
        return {
            "engine": "qqmusic",
            "ref": canonical.as_dict(),
            "songmid": mid,
            "url": song_page(mid),
            "rights": RIGHTS,
        }, cached

    async def now(self) -> dict:
        state = await self._player.now()
        return {
            "engine": "qqmusic",
            "ref": None,
            "demo": False,
            **state,
        }

    async def control(self, action: str) -> dict:
        result = await self._player.control(action)
        return {"engine": "qqmusic", "demo": False, **result}

    async def launch(self) -> dict:
        result = self._player.launch(background=True)
        return {"engine": "qqmusic", "demo": False, **result}

    async def play_track(self, target: EngineTrackRef | str) -> tuple[dict, bool]:
        desktop = self._load_desktop()
        play = getattr(desktop, "play_track", None)
        if not callable(play):
            raise CliError("DESKTOP_UNAVAILABLE")
        catalog = self._get_catalog()
        if isinstance(target, EngineTrackRef):
            legacy = _to_legacy_ref(target)
            if legacy.kind == "mid":
                mid, resolved_hit = str(legacy.value), True
            else:
                mid, resolved_hit = await catalog.resolve_mid(legacy)
        else:
            mid, resolved_hit = await catalog.resolve_query(target)
        item, detail_hit = await catalog.get("info", TrackRef("mid", mid))
        cached = resolved_hit and detail_hit
        if item["songmid"] != mid:
            raise CliError("DESKTOP_TARGET_NOT_FOUND", message="曲库返回的歌曲 MID 与指定目标不一致")
        result = await play(item)
        if (not isinstance(result, dict) or result.get("status") != "playing_verified"
                or result.get("played") is not True or result.get("route") != DESKTOP_ROUTE
                or result.get("songmid") != mid):
            raise CliError("DESKTOP_PLAYBACK_UNCONFIRMED")
        canonical = EngineTrackRef("qqmusic", "mid", mid)
        return {
            "engine": "qqmusic",
            "ref": canonical.as_dict(),
            "demo": False,
            **result,
        }, cached

    async def play_playlist(self, ref: EnginePlaylistRef) -> tuple[dict, bool]:
        if ref.engine != "qqmusic":
            raise CliError("ENGINE_CONFLICT", message="QQ 音乐引擎仅接受 qqmusic 歌单引用", engine=ref.engine)
        desktop = self._load_desktop()
        play = getattr(desktop, "play_playlist", None)
        if not callable(play):
            raise CliError("DESKTOP_UNAVAILABLE")
        playlist_id = int(ref.id)
        item, cached = await self._get_catalog().get("playlist.show", playlist_id, 50, 1)
        if item["playlist"]["playlist_id"] != str(playlist_id):
            raise CliError("DESKTOP_TARGET_NOT_FOUND", message="曲库返回的歌单 ID 与指定目标不一致")
        result = await play(item)
        if (not isinstance(result, dict) or result.get("status") != "playing_verified"
                or result.get("played") is not True or result.get("route") != DESKTOP_ROUTE
                or str(result.get("playlist_id")) != str(playlist_id)):
            raise CliError("DESKTOP_PLAYBACK_UNCONFIRMED")
        return {
            "engine": "qqmusic",
            "ref": ref.as_dict(),
            "demo": False,
            **result,
        }, cached
