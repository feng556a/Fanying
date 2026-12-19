"""Versioned engine metadata, canonical track/playlist references and capabilities."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..errors import CliError
from ..tracks import ID_PATTERN, valid_mid

ENGINE_API_VERSION = 1

ENGINE_ID_PATTERN = re.compile(r"[a-z][a-z0-9_-]{0,31}", re.ASCII)
REF_KIND_PATTERN = re.compile(r"[a-z][a-z0-9_-]{0,31}", re.ASCII)
HEX64_PATTERN = re.compile(r"[0-9a-fA-F]{64}", re.ASCII)

CAPABILITIES = (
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
VALID_CAPABILITIES = frozenset(CAPABILITIES)


def validate_engine_id(engine_id: str) -> str:
    if not isinstance(engine_id, str):
        raise CliError("INVALID_ARGUMENT", message="引擎标识须为字符串")
    cleaned = engine_id.strip().lower()
    if not ENGINE_ID_PATTERN.fullmatch(cleaned):
        raise CliError("INVALID_ARGUMENT", message="引擎标识须为 1–32 位小写字母、数字、连字符或下划线")
    return cleaned


@dataclass(frozen=True)
class EngineTrackRef:
    engine: str
    kind: str
    id: str

    def to_str(self) -> str:
        return f"{self.engine}:{self.kind}:{self.id}"

    def as_dict(self) -> dict:
        return {
            "engine": self.engine,
            "kind": self.kind,
            "id": self.id,
            "uri": self.to_str(),
        }


@dataclass(frozen=True)
class EnginePlaylistRef:
    engine: str
    id: str

    def to_str(self) -> str:
        return f"{self.engine}:playlist:{self.id}"

    def as_dict(self) -> dict:
        return {
            "engine": self.engine,
            "kind": "playlist",
            "id": self.id,
            "uri": self.to_str(),
        }


@dataclass(frozen=True)
class EngineDescriptor:
    id: str
    name: str
    api_version: int = ENGINE_API_VERSION
    platforms: tuple[str, ...] = ("win32", "linux", "darwin")
    capabilities: tuple[str, ...] = ()
    demo: bool = False
    experimental: bool = False
    description: str = ""

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "api_version": self.api_version,
            "platforms": list(self.platforms),
            "capabilities": list(self.capabilities),
            "demo": self.demo,
            "experimental": self.experimental,
            "description": self.description,
        }


@dataclass(frozen=True)
class EngineProbe:
    engine: str
    state: str
    available: tuple[str, ...] = ()
    reason: str | None = None
    hint: str | None = None
    details: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        payload = {
            "engine": self.engine,
            "state": self.state,
            "available": list(self.available),
            "reason": self.reason,
            "hint": self.hint,
        }
        if self.details:
            payload["details"] = dict(self.details)
        return payload


def _validate_native_id(value: str) -> str:
    if not value or len(value) > 180 or any(ord(char) < 32 for char in value):
        raise CliError("INVALID_ARGUMENT", message="曲目原生 ID 须为 1–180 个字符且不含控制字符")
    return value


def parse_track_ref(raw: str, *, default_engine: str = "qqmusic") -> EngineTrackRef:
    """Parse canonical `<engine>:<kind>:<id>` or legacy QQ Music refs (`id:`, `mid:`, bare ID/MID)."""
    if not isinstance(raw, str):
        raise CliError("INVALID_ARGUMENT", message="歌曲引用须为字符串")
    value = raw.strip()
    if not value or any(ord(char) < 32 for char in value):
        raise CliError("INVALID_ARGUMENT", message="歌曲引用无效")

    # Split ONLY the first two colons so native IDs may contain colons if needed.
    first, sep1, rest = value.partition(":")
    if sep1:
        second, sep2, third = rest.partition(":")
        if sep2:
            engine = validate_engine_id(first)
            kind = second.strip().lower()
            if not REF_KIND_PATTERN.fullmatch(kind):
                raise CliError("INVALID_ARGUMENT", message="曲目引用类型无效")
            native_id = _validate_native_id(third.strip())
            if engine == "qqmusic":
                if kind == "mid" and not valid_mid(native_id):
                    raise CliError("INVALID_ARGUMENT", message="QQ 音乐 MID 须为 14 位 ASCII 字母或数字")
                if kind == "id" and (not ID_PATTERN.fullmatch(native_id) or not 0 < int(native_id) < 2**63):
                    raise CliError("INVALID_ARGUMENT", message="QQ 音乐数字歌曲 ID 须为正整数且在 64 位范围内")
            elif engine == "local" and kind == "track":
                if not HEX64_PATTERN.fullmatch(native_id):
                    raise CliError("INVALID_ARGUMENT", message="本地音乐曲目 key 须为 64 位十六进制字符串")
                native_id = native_id.lower()
            return EngineTrackRef(engine=engine, kind=kind, id=native_id)

        legacy_kind = first.strip().lower()
        payload = rest.strip()
        if legacy_kind == "id" and ID_PATTERN.fullmatch(payload) and 0 < int(payload) < 2**63:
            return EngineTrackRef(engine="qqmusic", kind="id", id=str(int(payload)))
        if legacy_kind == "mid" and valid_mid(payload):
            return EngineTrackRef(engine="qqmusic", kind="mid", id=payload)
        raise CliError("INVALID_ARGUMENT", message="曲目引用须为 <engine>:<kind>:<id>、id:数字或 mid:MID")

    if ID_PATTERN.fullmatch(value):
        number = int(value)
        if 0 < number < 2**63:
            return EngineTrackRef(engine=default_engine, kind="id", id=str(number))
        raise CliError("INVALID_ARGUMENT", message="数字歌曲 ID 须为正整数且在 64 位范围内")
    if valid_mid(value):
        return EngineTrackRef(engine=default_engine, kind="mid", id=value)
    raise CliError("INVALID_ARGUMENT", message="曲目引用须为 <engine>:<kind>:<id>、正整数 ID 或 14 位 MID")


def try_parse_track_ref(raw: str, *, default_engine: str = "qqmusic") -> EngineTrackRef | None:
    """Parse explicit track references while allowing free-text search queries to pass through."""
    if not isinstance(raw, str):
        return None
    value = raw.strip()
    if not value:
        return None
    lower = value.lower()
    first, sep1, rest = value.partition(":")
    if sep1:
        _, sep2, _ = rest.partition(":")
        if sep2 or lower.startswith(("id:", "mid:")):
            return parse_track_ref(value, default_engine=default_engine)
        return None
    if valid_mid(value) and not value.isdecimal():
        return parse_track_ref(value, default_engine=default_engine)
    return None


def parse_playlist_ref(raw: str, *, default_engine: str = "qqmusic") -> EnginePlaylistRef:
    if not isinstance(raw, str):
        raise CliError("INVALID_ARGUMENT", message="歌单引用须为字符串")
    value = raw.strip()
    first, sep1, rest = value.partition(":")
    if sep1:
        second, sep2, third = rest.partition(":")
        if sep2 and second.strip().lower() == "playlist":
            engine = validate_engine_id(first)
            native_id = _validate_native_id(third.strip())
            return EnginePlaylistRef(engine=engine, id=native_id)
        raise CliError("INVALID_ARGUMENT", message="歌单引用须为 <engine>:playlist:<id> 或正整数歌单 ID")
    if ID_PATTERN.fullmatch(value) and 0 < int(value) < 2**63:
        return EnginePlaylistRef(engine=default_engine, id=str(int(value)))
    raise CliError("INVALID_ARGUMENT", message="歌单引用须为 <engine>:playlist:<id> 或正整数歌单 ID")
