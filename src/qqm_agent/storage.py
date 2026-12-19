"""Cross-process TTL cache and request pacing for public metadata."""

import asyncio
import json
import math
import os
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path

from .errors import CliError


def private_root() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    parent = Path(local_app_data) if local_app_data else Path.home() / ".local" / "share"
    return parent / "qqmusic-agent"


def auth_cache_path(root: Path | None = None) -> Path:
    return (root if root is not None else private_root()) / "cache" / "catalog.sqlite3"


def cache_path() -> Path:
    directory = os.environ.get("QQM_CACHE_DIR")
    return Path(directory).expanduser() / "catalog.sqlite3" if directory else auth_cache_path()


class CatalogCache:
    def __init__(self, path: Path, *, clock=time.time, interval: float = 1.2, namespace: str = ""):
        self.path = path
        self.clock = clock
        self.interval = interval
        self.namespace = namespace.strip().lower()

    def _scoped_key(self, key: str) -> str:
        return f"{self.namespace}:{key}" if self.namespace else key

    def _pacing_scope(self, base: str) -> str:
        return f"{self.namespace}:{base}" if self.namespace else base

    @contextmanager
    def _connection(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=4.0)) as db, db:
                db.execute("PRAGMA busy_timeout = 4000")
                db.execute("""
                    CREATE TABLE IF NOT EXISTS response (
                        key TEXT PRIMARY KEY,
                        body TEXT NOT NULL,
                        expires_at REAL NOT NULL
                    )
                """)
                db.execute("""
                    CREATE TABLE IF NOT EXISTS pacing (
                        scope TEXT PRIMARY KEY,
                        next_at REAL NOT NULL
                    )
                """)
                yield db
        except (OSError, sqlite3.Error):
            raise CliError("CACHE_UNAVAILABLE") from None

    def get(self, key: str) -> dict | None:
        scoped = self._scoped_key(key)
        # Before scopes were introduced, every stored response was anonymous.
        fallback = scoped.removeprefix("anon:") if (not self.namespace and scoped.startswith("anon:")) else scoped
        with self._connection() as db:
            row = db.execute(
                "SELECT body FROM response WHERE key IN (?, ?) AND expires_at > ? "
                "ORDER BY (key = ?) DESC LIMIT 1",
                (scoped, fallback, self.clock(), scoped),
            ).fetchone()
            if row is None:
                return None
            try:
                body = json.loads(row[0])
            except (ValueError, TypeError):
                return None
            return body if isinstance(body, dict) else None

    def put(self, key: str, body: dict, ttl: int) -> None:
        now = self.clock()
        value = json.dumps(body, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        scoped = self._scoped_key(key)
        with self._connection() as db:
            db.execute("DELETE FROM response WHERE expires_at <= ?", (now,))
            db.execute("INSERT OR REPLACE INTO response VALUES (?, ?, ?)", (scoped, value, now + ttl))
            db.execute("""
                DELETE FROM response WHERE key IN (
                    SELECT key FROM response ORDER BY expires_at DESC, key LIMIT -1 OFFSET 512
                )
            """)

    @staticmethod
    def _next(db: sqlite3.Connection, scope: str) -> float:
        row = db.execute("SELECT next_at FROM pacing WHERE scope = ?", (scope,)).fetchone()
        return row[0] if row else 0.0

    def take_slot(self) -> float:
        """Atomically consume one slot, or return seconds until one is available."""
        req_scope = self._pacing_scope("request")
        cool_scope = self._pacing_scope("cooldown")
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            now = self.clock()
            wait = max(self._next(db, req_scope), self._next(db, cool_scope)) - now
            if wait > 0:
                return wait
            db.execute("INSERT OR REPLACE INTO pacing VALUES (?, ?)", (req_scope, now + self.interval))
            return 0.0

    async def acquire(self, *, wait_budget: float = 2.5) -> None:
        deadline = time.monotonic() + wait_budget
        while True:
            wait = self.take_slot()
            if not wait:
                return
            if wait > deadline - time.monotonic():
                raise CliError("RATE_LIMITED", source="local", retry_after_seconds=math.ceil(wait))
            await asyncio.sleep(wait)

    def cooldown(self, seconds: int) -> None:
        cool_scope = self._pacing_scope("cooldown")
        with self._connection() as db:
            db.execute("""
                INSERT INTO pacing VALUES (?, ?)
                ON CONFLICT(scope) DO UPDATE SET next_at = max(next_at, excluded.next_at)
            """, (cool_scope, self.clock() + seconds))

    def clear_authenticated(self) -> int:
        if not self.path.exists():
            return 0
        pattern = f"{self.namespace}:auth:*" if self.namespace else "auth:*"
        with self._connection() as db:
            return db.execute("DELETE FROM response WHERE key GLOB ?", (pattern,)).rowcount

    def status(self) -> dict:
        try:
            exists = self.path.is_file()
            if not exists and self.path.exists():
                return {"state": "unavailable", "sqlite_version": sqlite3.sqlite_version}
            target = self.path.resolve().as_uri() + "?mode=ro" if exists else ":memory:"
            with closing(sqlite3.connect(target, uri=exists, timeout=2.0)) as db:
                check = db.execute("PRAGMA quick_check(1)").fetchone()
            state = "ok" if exists else "not_created"
            return {"state": state if check == ("ok",) else "invalid", "sqlite_version": sqlite3.sqlite_version}
        except (OSError, sqlite3.Error):
            return {"state": "unavailable", "sqlite_version": sqlite3.sqlite_version}


AUTH_REQUIRED_FIELDS = ("musicid", "musickey", "login_type")
_GENERATION = re.compile(r"[0-9a-f]{32}", re.ASCII)


def active_generation(directory: Path) -> str | None:
    pointer = directory / "current"
    if not pointer.is_file():
        return None
    try:
        with pointer.open("r", encoding="ascii") as stream:
            generation = stream.read(33)
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError):
        raise CliError("AUTH_STORAGE_ERROR") from None
    if not _GENERATION.fullmatch(generation):
        raise CliError("AUTH_STORAGE_ERROR")
    return generation


def credential_path(directory: Path, generation: str | None, field: str) -> Path:
    filename = f"{generation}.{field}.dpapi" if generation else f"{field}.dpapi"
    return directory / filename


def auth_status(root: Path | None = None) -> dict:
    # Inspect the commit pointer and file presence without decrypting a field.
    directory = (private_root() if root is None else root) / "auth" / "v1"
    generation = active_generation(directory)
    required = AUTH_REQUIRED_FIELDS
    present = [field for field in required if credential_path(directory, generation, field).is_file()]
    return {
        "method": "qq_wx_qr",
        "storage": "windows_dpapi_per_field_v1",
        "storage_present": directory.is_dir(),
        "required_fields": list(required),
        "present_fields": present,
        "structure_complete": len(present) == len(required),
        "authentication": "unchecked",
    }
