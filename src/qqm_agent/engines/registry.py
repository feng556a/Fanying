"""Engine registry and persisted default engine preference."""

from __future__ import annotations

import json
import os
from pathlib import Path

from ..errors import CliError
from ..files import atomic_write
from ..storage import CatalogCache, private_root
from .base import MusicEngine
from .demo import DemoEngine
from .local import LocalMusicEngine
from .qqmusic import QQMusicEngine
from .reader import ReadOnlyTestEngine
from .types import ENGINE_API_VERSION, VALID_CAPABILITIES, validate_engine_id


def config_file_path(config_path: Path | None = None) -> Path:
    return config_path if config_path is not None else private_root() / "config.json"


def load_default_engine_id(config_path: Path | None = None) -> str:
    env_override = os.environ.get("QQM_ENGINE", "").strip().lower()
    if env_override:
        return validate_engine_id(env_override)
    path = config_file_path(config_path)
    if not path.is_file():
        return "qqmusic"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "qqmusic"
    if isinstance(raw, dict) and isinstance(raw.get("default_engine"), str):
        try:
            chosen = validate_engine_id(raw["default_engine"])
            if chosen != "demo":
                return chosen
        except CliError:
            return "qqmusic"
    return "qqmusic"


def save_default_engine_id(engine_id: str, config_path: Path | None = None) -> str:
    chosen = validate_engine_id(engine_id)
    if chosen == "demo":
        raise CliError("ENGINE_DEMO_BLOCKED", message="离线演示不能保存为全局默认引擎，请按会话显式启用")
    path = config_file_path(config_path)
    data: dict = {}
    if path.is_file():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(existing, dict):
                data = existing
        except (OSError, ValueError):
            data = {}
    data["default_engine"] = chosen
    try:
        payload = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        atomic_write(path, payload)
    except OSError:
        raise CliError("OUTPUT_WRITE_FAILED", message="无法保存默认引擎设置") from None
    return chosen


class EngineRegistry:
    """Explicit engine registry enforcing unique IDs and API version compatibility."""

    def __init__(self):
        self._engines: dict[str, MusicEngine] = {}

    def register(self, engine: MusicEngine) -> None:
        desc = engine.describe()
        engine_id = validate_engine_id(desc.id)
        if desc.api_version != ENGINE_API_VERSION:
            raise CliError(
                "INVALID_ARGUMENT",
                message=f"引擎 {engine_id} 接口版本 {desc.api_version} 与当前版本 {ENGINE_API_VERSION} 不兼容",
            )
        unknown = set(desc.capabilities) - VALID_CAPABILITIES
        if unknown:
            raise CliError("INVALID_ARGUMENT", message=f"引擎 {engine_id} 声明了未知能力：{', '.join(sorted(unknown))}")
        if engine_id in self._engines:
            raise CliError("INVALID_ARGUMENT", message=f"引擎标识重复：{engine_id}")
        self._engines[engine_id] = engine

    def has(self, engine_id: str) -> bool:
        return engine_id.strip().lower() in self._engines

    def get(self, engine_id: str) -> MusicEngine:
        key = validate_engine_id(engine_id)
        engine = self._engines.get(key)
        if engine is None:
            raise CliError("ENGINE_NOT_FOUND", message=f"未注册音乐引擎：{key}", engine=key)
        return engine

    def list_descriptors(self, *, include_experimental: bool = True) -> list[dict]:
        items = []
        for engine in self._engines.values():
            desc = engine.describe()
            if not include_experimental and desc.experimental:
                continue
            items.append(desc.as_dict())
        return items

    def close_all(self) -> None:
        for engine in self._engines.values():
            engine.close()


def default_registry(
    *,
    cache: CatalogCache | None = None,
    no_cache: bool = False,
    raw: bool = False,
    include_reader: bool = True,
    qqmusic_engine: MusicEngine | None = None,
    local_engine: MusicEngine | None = None,
    demo_engine: MusicEngine | None = None,
    reader_engine: MusicEngine | None = None,
) -> EngineRegistry:
    registry = EngineRegistry()
    registry.register(qqmusic_engine or QQMusicEngine(cache=cache, no_cache=no_cache, raw=raw))
    registry.register(local_engine or LocalMusicEngine())
    registry.register(demo_engine or DemoEngine())
    if include_reader:
        registry.register(reader_engine or ReadOnlyTestEngine())
    return registry
