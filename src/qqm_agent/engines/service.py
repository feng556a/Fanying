"""Shared multi-engine service layer used by Desktop, CLI and MCP."""

from __future__ import annotations

from pathlib import Path

from ..errors import CliError
from ..tracks import clean_query
from .base import MusicEngine
from .guard import demo_lock_status, guard_real_playback, playback_mutex
from .registry import EngineRegistry, default_registry, load_default_engine_id, save_default_engine_id
from .types import (
    EnginePlaylistRef,
    EngineTrackRef,
    parse_playlist_ref,
    parse_track_ref,
    try_parse_track_ref,
    validate_engine_id,
)

_WRITE_PLAYBACK_CAPS = frozenset({"playback.control", "playback.launch", "playback.play_track", "playback.play_playlist"})


class EngineService:
    """Coordinates engine selection, capability checks, demo isolation and execution."""

    def __init__(
        self,
        registry: EngineRegistry | None = None,
        *,
        default_engine: str | None = None,
        config_path: Path | None = None,
        demo_lock_path: Path | None = None,
        lock_dir: Path | None = None,
    ):
        self.registry = registry or default_registry()
        self._config_path = config_path
        self._demo_lock_path = demo_lock_path
        self._lock_dir = lock_dir
        self._default_override = validate_engine_id(default_engine) if default_engine else None

    @property
    def default_engine_id(self) -> str:
        if self._default_override is not None:
            return self._default_override
        loaded = load_default_engine_id(self._config_path)
        return loaded if self.registry.has(loaded) else "qqmusic"

    def list_engines(self, *, include_experimental: bool = True) -> dict:
        return {
            "default_engine": self.default_engine_id,
            "demo_lock_active": demo_lock_status(lock_path=self._demo_lock_path)["active"],
            "engines": self.registry.list_descriptors(include_experimental=include_experimental),
        }

    def select_default_engine(self, engine_id: str) -> dict:
        engine = self.registry.get(engine_id)
        desc = engine.describe()
        if desc.demo:
            raise CliError("ENGINE_DEMO_BLOCKED", message="离线演示不能设为全局默认引擎，请按会话显式选择")
        saved = save_default_engine_id(desc.id, self._config_path)
        self._default_override = saved
        return {"default_engine": saved, "engine": desc.as_dict()}

    def resolve_engine(
        self,
        engine_id: str | None = None,
        *,
        ref: EngineTrackRef | EnginePlaylistRef | None = None,
    ) -> MusicEngine:
        explicit = validate_engine_id(engine_id) if engine_id else None
        if explicit and ref is not None and explicit != ref.engine:
            raise CliError(
                "ENGINE_CONFLICT",
                message=f"曲目引用属于 {ref.engine}，与指定的 --engine {explicit} 冲突",
                engine=explicit,
                ref_engine=ref.engine,
            )
        chosen = explicit or (ref.engine if ref is not None else self.default_engine_id)
        return self.registry.get(chosen)

    def _require_capability(self, engine: MusicEngine, capability: str) -> None:
        desc = engine.describe()
        if capability not in desc.capabilities:
            raise CliError(
                "ENGINE_UNSUPPORTED",
                message=f"音乐引擎 {desc.name}（{desc.id}）不支持 {capability}",
                engine=desc.id,
                capability=capability,
            )

    async def status(self, engine_id: str | None = None) -> dict:
        engine = self.resolve_engine(engine_id)
        desc = engine.describe()
        probe = await engine.probe()
        return {
            "engine": desc.as_dict(),
            "probe": probe.as_dict(),
            "is_default": desc.id == self.default_engine_id,
        }

    async def capabilities(
        self,
        engine_id: str | None = None,
        *,
        allow_feedback: bool = False,
        allow_desktop_control: bool = False,
    ) -> dict:
        """Intersect declared capabilities, runtime availability, and caller permissions."""
        engine = self.resolve_engine(engine_id)
        desc = engine.describe()
        probe = await engine.probe()
        declared = list(desc.capabilities)
        available = [cap for cap in declared if cap in probe.available]
        authorized = []
        reasons: dict[str, str] = {}
        for cap in declared:
            if cap in _WRITE_PLAYBACK_CAPS and not allow_desktop_control and not desc.demo:
                reasons[cap] = "not_authorized"
            else:
                authorized.append(cap)
            if cap not in probe.available:
                reasons.setdefault(cap, probe.reason or "unavailable")
        effective = [cap for cap in available if cap in authorized]
        return {
            "engine": desc.id,
            "name": desc.name,
            "demo": desc.demo,
            "experimental": desc.experimental,
            "state": probe.state,
            "declared": declared,
            "available": available,
            "authorized": authorized,
            "effective": effective,
            "allow_feedback": bool(allow_feedback),
            "allow_desktop_control": bool(allow_desktop_control),
            "reasons": reasons,
        }

    async def now(self, engine_id: str | None = None) -> dict:
        engine = self.resolve_engine(engine_id)
        self._require_capability(engine, "playback.now")
        return await engine.now()

    async def control(self, action: str, *, engine_id: str | None = None, dry_run: bool = False) -> dict:
        if action not in ("play", "pause", "toggle", "next", "prev"):
            raise CliError("INVALID_ARGUMENT", message=f"不支持的播放控制动作：{action}")
        engine = self.resolve_engine(engine_id)
        self._require_capability(engine, "playback.control")
        desc = engine.describe()
        if dry_run:
            return {
                "planned": True,
                "engine": desc.id,
                "action": action,
                "demo": desc.demo,
                "route": "demo_simulated" if desc.demo else "engine_playback_control",
            }
        if not desc.demo:
            guard_real_playback(engine_id=desc.id, lock_path=self._demo_lock_path)
            with playback_mutex(desc.id, lock_dir=self._lock_dir):
                return await engine.control(action)
        return await engine.control(action)

    async def launch(self, *, engine_id: str | None = None, dry_run: bool = False) -> dict:
        engine = self.resolve_engine(engine_id)
        self._require_capability(engine, "playback.launch")
        desc = engine.describe()
        if dry_run:
            return {"planned": True, "engine": desc.id, "action": "launch", "route": "engine_launch"}
        if not desc.demo:
            guard_real_playback(engine_id=desc.id, lock_path=self._demo_lock_path)
            with playback_mutex(desc.id, lock_dir=self._lock_dir):
                return await engine.launch()
        return await engine.launch()

    async def play(
        self,
        target: str | None = None,
        *,
        engine_id: str | None = None,
        dry_run: bool = False,
    ) -> dict:
        if target is None:
            return await self.control("play", engine_id=engine_id, dry_run=dry_run)
        cleaned = clean_query(target)
        default_for_parse = validate_engine_id(engine_id) if engine_id else self.default_engine_id
        parsed_ref = try_parse_track_ref(cleaned, default_engine=default_for_parse)
        engine = self.resolve_engine(engine_id, ref=parsed_ref)
        self._require_capability(engine, "playback.play_track")
        desc = engine.describe()
        if dry_run:
            return {
                "planned": True,
                "engine": desc.id,
                "demo": desc.demo,
                "target": parsed_ref.as_dict() if parsed_ref else cleaned,
                "lookup": "track_ref" if parsed_ref else "search_and_confirm",
                "route": "demo_simulated" if desc.demo else "engine_play_track",
            }
        if not desc.demo:
            guard_real_playback(engine_id=desc.id, lock_path=self._demo_lock_path)
            with playback_mutex(desc.id, lock_dir=self._lock_dir):
                result, _ = await engine.play_track(parsed_ref if parsed_ref is not None else cleaned)
                return result
        result, _ = await engine.play_track(parsed_ref if parsed_ref is not None else cleaned)
        return result

    async def play_playlist(
        self,
        raw_ref: str,
        *,
        engine_id: str | None = None,
        dry_run: bool = False,
    ) -> dict:
        default_for_parse = validate_engine_id(engine_id) if engine_id else self.default_engine_id
        parsed_ref = parse_playlist_ref(raw_ref, default_engine=default_for_parse)
        engine = self.resolve_engine(engine_id, ref=parsed_ref)
        self._require_capability(engine, "playback.play_playlist")
        desc = engine.describe()
        if dry_run:
            return {
                "planned": True,
                "engine": desc.id,
                "playlist": parsed_ref.as_dict(),
                "route": "engine_play_playlist",
            }
        if not desc.demo:
            guard_real_playback(engine_id=desc.id, lock_path=self._demo_lock_path)
            with playback_mutex(desc.id, lock_dir=self._lock_dir):
                result, _ = await engine.play_playlist(parsed_ref)
                return result
        result, _ = await engine.play_playlist(parsed_ref)
        return result

    async def search(
        self,
        query: str,
        *,
        kind: str = "song",
        limit: int = 10,
        engine_id: str | None = None,
    ) -> tuple[dict, bool]:
        cleaned = clean_query(query)
        engine = self.resolve_engine(engine_id)
        self._require_capability(engine, "catalog.search")
        return await engine.search(cleaned, kind=kind, limit=limit)

    async def song_info(self, raw_ref: str, *, engine_id: str | None = None) -> tuple[dict, bool]:
        default_for_parse = validate_engine_id(engine_id) if engine_id else self.default_engine_id
        ref = parse_track_ref(raw_ref, default_engine=default_for_parse)
        engine = self.resolve_engine(engine_id, ref=ref)
        self._require_capability(engine, "catalog.info")
        return await engine.song_info(ref)

    async def song_lyric(self, raw_ref: str, *, engine_id: str | None = None) -> tuple[dict, bool]:
        default_for_parse = validate_engine_id(engine_id) if engine_id else self.default_engine_id
        ref = parse_track_ref(raw_ref, default_engine=default_for_parse)
        engine = self.resolve_engine(engine_id, ref=ref)
        self._require_capability(engine, "catalog.lyric")
        return await engine.song_lyric(ref)

    async def song_comments(self, raw_ref: str, *, engine_id: str | None = None) -> tuple[dict, bool]:
        default_for_parse = validate_engine_id(engine_id) if engine_id else self.default_engine_id
        ref = parse_track_ref(raw_ref, default_engine=default_for_parse)
        engine = self.resolve_engine(engine_id, ref=ref)
        self._require_capability(engine, "catalog.comments")
        return await engine.song_comments(ref)

    async def song_link(self, raw_ref: str, *, engine_id: str | None = None) -> tuple[dict, bool]:
        default_for_parse = validate_engine_id(engine_id) if engine_id else self.default_engine_id
        ref = parse_track_ref(raw_ref, default_engine=default_for_parse)
        engine = self.resolve_engine(engine_id, ref=ref)
        self._require_capability(engine, "catalog.link")
        return await engine.song_link(ref)
