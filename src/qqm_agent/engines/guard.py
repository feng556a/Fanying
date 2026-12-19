"""Cross-process desktop demo guard and per-engine playback write mutex."""

from __future__ import annotations

import json
import os
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from ..errors import CliError
from ..storage import private_root
from .demo_lock import (
    _pid_alive,
    acquire_demo_lock,
    demo_lock_path,
    demo_lock_status,
    demo_session_lock,
    guard_real_playback,
    is_demo_active,
    release_demo_lock,
)
from .types import validate_engine_id


@contextmanager
def desktop_demo_guard(*, pid: int | None = None, owner: str = "desktop", lock_path: Path | None = None):
    """Context manager held by the desktop host while demo mode is active.

    While active, cross-process CLI and MCP real playback control requests fail
    closed with `ENGINE_DEMO_BLOCKED` while read-only queries and demo sessions
    continue working.
    """
    with demo_session_lock(pid=pid, owner=owner, lock_path=lock_path) as info:
        yield info


def playback_lock_path(engine_id: str, *, lock_dir: Path | None = None) -> Path:
    eng = validate_engine_id(engine_id)
    root = lock_dir if lock_dir is not None else private_root()
    return root / f"playback-{eng}.lock"


def _try_create_lock(path: Path, payload: bytes) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    try:
        fd = os.open(str(path), flags, 0o600)
    except FileExistsError:
        return False
    try:
        os.write(fd, payload)
    finally:
        os.close(fd)
    return True


@contextmanager
def playback_mutex(engine_id: str, *, lock_dir: Path | None = None, pid_alive=_pid_alive):
    """Non-blocking cross-process mutex for exclusive write playback per engine."""
    eng = validate_engine_id(engine_id)
    path = playback_lock_path(eng, lock_dir=lock_dir)
    token = uuid.uuid4().hex
    payload = (json.dumps({"pid": os.getpid(), "engine": eng, "token": token, "at": time.time()}) + "\n").encode("utf-8")

    acquired = _try_create_lock(path, payload)
    if not acquired:
        # Check whether an existing lock belongs to a dead process.
        stale = False
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            holder_pid = existing.get("pid") if isinstance(existing, dict) else None
            stale = not isinstance(holder_pid, int) or not pid_alive(holder_pid)
        except ValueError:
            # A new owner can still be writing the pid after exclusive creation.
            try:
                stale = time.time() - path.stat().st_mtime > 30
            except OSError:
                pass
        except OSError:
            pass
        if stale:
            try:
                path.unlink()
            except OSError:
                pass
            acquired = _try_create_lock(path, payload)
    if not acquired:
        raise CliError(
            "DESKTOP_BUSY",
            message=f"音乐引擎 {eng} 正在执行另一项播放控制，请稍后再试",
            engine=eng,
        )
    try:
        yield path
    finally:
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(current, dict) and current.get("token") == token:
                path.unlink()
        except (OSError, ValueError):
            pass


__all__ = [
    "acquire_demo_lock",
    "demo_lock_path",
    "demo_lock_status",
    "demo_session_lock",
    "desktop_demo_guard",
    "guard_real_playback",
    "is_demo_active",
    "playback_lock_path",
    "playback_mutex",
    "release_demo_lock",
]
