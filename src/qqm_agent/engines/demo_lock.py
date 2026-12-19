"""Cross-process demo session lock preventing real playback while desktop is in demo mode."""

from __future__ import annotations

import ctypes
import json
import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from ..errors import CliError
from ..files import atomic_write
from ..storage import private_root

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259


def demo_lock_path(root: Path | None = None) -> Path:
    return (private_root() if root is None else root) / "demo-session.lock"


def _pid_alive(pid: int) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            # Access denied (ERROR_ACCESS_DENIED == 5) means process exists under another token.
            return ctypes.get_last_error() == 5 or kernel32.GetLastError() == 5
        try:
            code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == _STILL_ACTIVE
            return False
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def acquire_demo_lock(
    *,
    pid: int | None = None,
    owner: str = "desktop",
    lock_path: Path | None = None,
    clock=time.time,
) -> dict:
    path = lock_path if lock_path is not None else demo_lock_path()
    now = float(clock())
    payload = {
        "pid": os.getpid() if pid is None else int(pid),
        "owner": str(owner or "desktop")[:40],
        "started_at": now,
        "updated_at": now,
    }
    try:
        atomic_write(path, (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
    except OSError:
        raise CliError("OUTPUT_WRITE_FAILED", message="无法写入离线演示状态锁") from None
    return payload


def release_demo_lock(*, pid: int | None = None, lock_path: Path | None = None) -> bool:
    path = lock_path if lock_path is not None else demo_lock_path()
    if not path.is_file():
        return False
    if pid is not None:
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(existing, dict) and existing.get("pid") != int(pid):
                return False
        except (OSError, ValueError):
            pass
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def demo_lock_status(*, lock_path: Path | None = None, pid_alive=_pid_alive) -> dict:
    path = lock_path if lock_path is not None else demo_lock_path()
    if not path.is_file():
        return {"active": False, "pid": None, "owner": None, "started_at": None, "stale": False}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"active": False, "pid": None, "owner": None, "started_at": None, "stale": True}
    if not isinstance(raw, dict) or not isinstance(raw.get("pid"), int):
        return {"active": False, "pid": None, "owner": None, "started_at": None, "stale": True}
    pid = raw["pid"]
    alive = bool(pid_alive(pid))
    return {
        "active": alive,
        "pid": pid,
        "owner": raw.get("owner"),
        "started_at": raw.get("started_at"),
        "stale": not alive,
    }


def is_demo_active(*, lock_path: Path | None = None, pid_alive=_pid_alive) -> bool:
    return bool(demo_lock_status(lock_path=lock_path, pid_alive=pid_alive)["active"])


def guard_real_playback(*, engine_id: str | None = None, lock_path: Path | None = None, pid_alive=_pid_alive) -> None:
    if engine_id == "demo":
        return
    status = demo_lock_status(lock_path=lock_path, pid_alive=pid_alive)
    if status["active"]:
        raise CliError(
            "ENGINE_DEMO_BLOCKED",
            message="桌面端当前处于离线演示模式，已拦截真实播放控制",
            hint="请先在桌面端退出离线演示模式，再发起真实播放或切歌请求",
            owner=status["owner"],
        )


@contextmanager
def demo_session_lock(*, pid: int | None = None, owner: str = "desktop", lock_path: Path | None = None):
    lock_pid = os.getpid() if pid is None else int(pid)
    info = acquire_demo_lock(pid=lock_pid, owner=owner, lock_path=lock_path)
    try:
        yield info
    finally:
        release_demo_lock(pid=lock_pid, lock_path=lock_path)
