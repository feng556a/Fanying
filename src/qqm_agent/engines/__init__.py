"""Pluggable music engine architecture shared by Desktop, CLI and MCP."""

from .base import MusicEngine
from .demo import DEMO_TRACKS, DemoEngine
from .guard import (
    acquire_demo_lock,
    demo_lock_path,
    demo_lock_status,
    demo_session_lock,
    desktop_demo_guard,
    guard_real_playback,
    is_demo_active,
    playback_lock_path,
    playback_mutex,
    release_demo_lock,
)
from .local import LocalMusicEngine
from .qqmusic import QQMusicEngine
from .reader import ReadOnlyTestEngine
from .registry import (
    EngineRegistry,
    config_file_path,
    default_registry,
    load_default_engine_id,
    save_default_engine_id,
)
from .service import EngineService
from .types import (
    CAPABILITIES,
    ENGINE_API_VERSION,
    VALID_CAPABILITIES,
    EngineDescriptor,
    EnginePlaylistRef,
    EngineProbe,
    EngineTrackRef,
    parse_playlist_ref,
    parse_track_ref,
    try_parse_track_ref,
    validate_engine_id,
)

__all__ = [
    "CAPABILITIES",
    "DEMO_TRACKS",
    "ENGINE_API_VERSION",
    "EngineDescriptor",
    "EnginePlaylistRef",
    "EngineProbe",
    "EngineRegistry",
    "EngineService",
    "EngineTrackRef",
    "LocalMusicEngine",
    "MusicEngine",
    "QQMusicEngine",
    "ReadOnlyTestEngine",
    "VALID_CAPABILITIES",
    "acquire_demo_lock",
    "config_file_path",
    "default_registry",
    "demo_lock_path",
    "demo_lock_status",
    "demo_session_lock",
    "desktop_demo_guard",
    "guard_real_playback",
    "is_demo_active",
    "load_default_engine_id",
    "parse_playlist_ref",
    "parse_track_ref",
    "playback_lock_path",
    "playback_mutex",
    "release_demo_lock",
    "save_default_engine_id",
    "try_parse_track_ref",
    "validate_engine_id",
]
