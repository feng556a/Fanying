"""Local music engine backed by the running desktop host (Windows MCI local audio)."""

from __future__ import annotations

from ..errors import CliError
from ..tracks import RIGHTS
from .base import MusicEngine
from .types import EngineDescriptor, EngineProbe, EngineTrackRef, parse_track_ref

LOCAL_CAPABILITIES = (
    "catalog.search",
    "playback.now",
    "playback.control",
    "playback.play_track",
)


def _default_local_request(action: str, **kwargs):
    try:
        from ..companion.desktop_host import local_request
    except ImportError:
        raise CliError(
            "ENGINE_UNAVAILABLE",
            message="本地音乐引擎需要运行中的桌面客户端",
            hint="请先启动帆影桌面端，再调用本地音乐引擎。",
            engine="local",
        ) from None
    return local_request(action, **kwargs)


def _format_local_item(item: dict) -> dict:
    key = str(item.get("key") or "")
    artist = item.get("artist") or ""
    artists = item["artists"] if isinstance(item.get("artists"), list) else ([artist] if artist else [])
    ref = EngineTrackRef("local", "track", key).as_dict() if key else None
    return {
        "kind": "song",
        "engine": "local",
        "ref": ref,
        "key": key,
        "songid": key or None,
        "songmid": item.get("mid") or None,
        "title": item.get("title") or "",
        "artists": artists,
        "artist": artist or "/".join(artists),
        "album": item.get("album") or "",
        "url": None,
        "rights": RIGHTS,
    }


class LocalMusicEngine(MusicEngine):
    """Local audio engine delegating over local IPC to the running desktop host."""

    def __init__(self, *, request_fn=None):
        self._request = request_fn or _default_local_request

    def describe(self) -> EngineDescriptor:
        return EngineDescriptor(
            id="local",
            name="本地音乐",
            platforms=("win32",),
            capabilities=LOCAL_CAPABILITIES,
            demo=False,
            experimental=False,
            description="本地音频目录索引与 Windows MCI 独立播放（需桌面端运行）。",
        )

    async def probe(self) -> EngineProbe:
        try:
            state = self._request("now")
        except CliError as exc:
            if exc.code == "PLAYER_NO_SESSION":
                return EngineProbe(
                    engine="local", state="ready", available=LOCAL_CAPABILITIES,
                    reason=None, hint="请从本地曲库选择歌曲。", details={"status": "idle"},
                )
            return EngineProbe(
                engine="local",
                state="unavailable",
                available=(),
                reason=exc.code.lower(),
                hint=exc.hint or "请先启动帆影桌面端以使用本地音乐引擎。",
            )
        return EngineProbe(
            engine="local",
            state="ready",
            available=LOCAL_CAPABILITIES,
            reason=None,
            hint=None,
            details={"status": state.get("status") if isinstance(state, dict) else None},
        )

    async def search(self, query: str, *, kind: str = "song", limit: int = 10) -> tuple[dict, bool]:
        if kind != "song":
            return {"engine": "local", "query": query, "type": kind, "total": 0, "items": []}, False
        raw = self._request("search", query=query)
        raw_items = raw.get("items", []) if isinstance(raw, dict) else []
        items = [_format_local_item(it) for it in raw_items if isinstance(it, dict)][:limit]
        total = raw.get("total", len(raw_items)) if isinstance(raw, dict) else len(items)
        return {
            "engine": "local",
            "query": query,
            "type": "song",
            "total": total,
            "items": items,
        }, False

    async def now(self) -> dict:
        state = self._request("now")
        if not isinstance(state, dict):
            raise CliError("ENGINE_UNAVAILABLE", message="本地音乐引擎返回了无效的在播状态")
        raw_ref = state.get("ref")
        key = state.get("key")
        if isinstance(raw_ref, str) and raw_ref.strip():
            ref = parse_track_ref(raw_ref, default_engine="local").as_dict()
        elif isinstance(raw_ref, dict):
            ref = raw_ref
        elif key:
            ref = EngineTrackRef("local", "track", str(key)).as_dict()
        else:
            ref = None
        return {
            **state,
            "engine": "local",
            "ref": ref,
            "demo": False,
        }

    async def control(self, action: str) -> dict:
        if action == "toggle":
            current = await self.now()
            op = "pause" if current.get("status") == "playing" else "play"
        elif action in ("play", "pause", "prev", "next"):
            op = action
        else:
            raise CliError("INVALID_ARGUMENT", message=f"本地音乐引擎不支持的动作：{action}")
        result = self._request("control", operation=op)
        if not isinstance(result, dict):
            result = {"status": "accepted"}
        return {
            **result,
            "engine": "local",
            "action": action,
            "operation": op,
            "demo": False,
        }

    async def play_track(self, target: EngineTrackRef | str) -> tuple[dict, bool]:
        if isinstance(target, EngineTrackRef):
            if target.engine != "local" or target.kind != "track":
                raise CliError("ENGINE_CONFLICT", message="本地音乐引擎仅接受 local:track:<key> 引用", engine=target.engine)
            key = target.id
        else:
            found, _ = await self.search(target, kind="song", limit=8)
            items = found["items"]
            if not items:
                raise CliError("TRACK_NOT_FOUND", message=f"本地音乐库中未找到：{target}")
            if len(items) > 1:
                needle = target.casefold()
                exact = [it for it in items if it["title"].casefold() == needle]
                if len(exact) == 1:
                    items = exact
                else:
                    candidates = [
                        {"ref": it["ref"]["uri"], "title": it["title"], "artist": it["artist"]}
                        for it in items[:5] if it.get("ref")
                    ]
                    raise CliError("TRACK_SELECTION_REQUIRED", message="本地音乐库匹配到多首歌曲，请指定具体引用", candidates=candidates)
            key = items[0]["key"]
        result = self._request("play-result", key=key, confirm=True)
        if not isinstance(result, dict) or not result.get("played"):
            raise CliError("DESKTOP_PLAYBACK_UNCONFIRMED", message="未能确认本地音乐引擎已开始播放指定曲目")
        ref = EngineTrackRef("local", "track", key)
        return {
            **result,
            "engine": "local",
            "ref": ref.as_dict(),
            "demo": False,
            "route": "local_desktop_mci",
            "status": "playing_verified",
        }, False
