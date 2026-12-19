"""One listener per Windows profile. Imports, likes and observed plays stay distinct."""

import csv
import hashlib
import io
import json
import os
import sqlite3
import time
import unicodedata
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..errors import CliError
from ..storage import private_root
from ..tracks import valid_mid

MAX_BYTES = 4 * 1024 * 1024
MEMORY_SCHEMA_VERSION = 2
SCHEMA = """
CREATE TABLE IF NOT EXISTS plays (
 id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL, at INTEGER NOT NULL,
 title TEXT NOT NULL, artist TEXT NOT NULL, album TEXT NOT NULL,
 genre TEXT NOT NULL, language TEXT NOT NULL, origin TEXT NOT NULL,
 context TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', UNIQUE(key,at)
);
CREATE INDEX IF NOT EXISTS recent ON plays(at DESC);
CREATE TABLE IF NOT EXISTS choices (
 key TEXT PRIMARY KEY, title TEXT NOT NULL, artist TEXT NOT NULL, album TEXT NOT NULL,
 genre TEXT NOT NULL, language TEXT NOT NULL, mid TEXT NOT NULL,
 vote TEXT NOT NULL DEFAULT '', offered INTEGER NOT NULL DEFAULT 0,
 favorite INTEGER NOT NULL DEFAULT 0, updated_at INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS discoveries (
 key TEXT PRIMARY KEY, mid TEXT NOT NULL, title TEXT NOT NULL, artist TEXT NOT NULL,
 album TEXT NOT NULL, genre TEXT NOT NULL, language TEXT NOT NULL,
 lane TEXT NOT NULL, source_kind TEXT NOT NULL, source_name TEXT NOT NULL,
 reason TEXT NOT NULL, evidence TEXT NOT NULL,
 discovered_at INTEGER NOT NULL, seen_count INTEGER NOT NULL DEFAULT 1,
 last_shown_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS discoveries_recent ON discoveries(last_shown_at DESC);
CREATE TABLE IF NOT EXISTS track_refs (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 track_key TEXT NOT NULL,
 engine TEXT NOT NULL,
 kind TEXT NOT NULL,
 native_id TEXT NOT NULL,
 scope TEXT NOT NULL DEFAULT 'default',
 created_at INTEGER NOT NULL DEFAULT 0,
 UNIQUE(engine, kind, native_id, scope)
);
CREATE INDEX IF NOT EXISTS track_refs_key ON track_refs(track_key);
"""
MAX_DISCOVERIES = 300


def invalid(message):
    raise CliError("INVALID_ARGUMENT", message=message)


def clean(text, limit=180):
    if text is None:
        return ""
    if not isinstance(text, str) or len(text) > limit:
        invalid(f"文本须在 {limit} 字以内")
    text = " ".join(text.split())
    if any(unicodedata.category(c) in ("Cc", "Cs") for c in text):
        invalid("文本包含无效字符")
    return text


def track(row):
    if not isinstance(row, dict):
        invalid("需要歌曲对象")
    result = {k: clean(row.get(k)) for k in ("title", "artist", "album", "genre", "language", "mid")}
    if not result["title"] or not result["artist"]:
        invalid("需要歌名和歌手")
    if result["mid"] and not valid_mid(result["mid"]):
        invalid("歌曲 MID 格式无效")
    identity = "\0".join(unicodedata.normalize("NFKC", result[k]).casefold()
                         for k in ("title", "artist", "album"))
    result["key"] = hashlib.sha256(identity.encode()).hexdigest()
    return result


def catalog_track(item):
    return track(dict(title=item["title"], artist="/".join(item["artists"]), album=item.get("album"),
                      mid=item["songmid"], genre=(item.get("genres") or [""])[0],
                      language=(item.get("languages") or [""])[0]))


def context_of(value):
    if value not in ("personal", "work"):
        invalid("场景可选 personal 或 work")
    return value


def parse_history(text, now):
    if not isinstance(text, str) or len(text.encode("utf8")) > MAX_BYTES:
        invalid("请使用 4 MB 以内的 UTF-8 文件")
    text = text.lstrip("\ufeff \t\r\n")
    try:
        rows = json.loads(text) if text.startswith("[") else list(csv.DictReader(io.StringIO(text), strict=True))
    except (ValueError, csv.Error, RecursionError):
        invalid("请检查 JSON 数组或 CSV 表格格式")
    if not 1 <= len(rows) <= 10000:
        invalid("一次请导入 1 至 10000 条记录")
    records = []
    for i, row in enumerate(rows, 1):
        try:
            song = track(row)
            stamp = clean(row.get("played_at"), 40)
            if len(stamp) < 16 or stamp[10] not in (" ", "T"):
                invalid("played_at 需包含日期和时分")
            at = int(datetime.fromisoformat(stamp).timestamp())
            if not 0 <= at <= now:
                invalid("时间超出范围或晚于现在")
            records.append(dict(song, at=at, origin="import", context=context_of(row.get("context") or "personal"),
                                note=clean(row.get("note"), 300)))
        except (ValueError, OSError, OverflowError, CliError) as exc:
            reason = exc.message if isinstance(exc, CliError) else "时间格式错误"
            invalid(f"第 {i} 条记录无法导入，{reason}")
    return records


class Memory:
    def __init__(self, path: Path | None = None, clock=time.time):
        self.path = path or private_root() / "companion" / "memory.sqlite3"
        self.clock = clock

    @contextmanager
    def connection(self, write=False):
        try:
            if not write and not self.path.exists():
                yield None
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=4)) as db, db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA busy_timeout = 4000")
                if write:
                    db.execute("PRAGMA secure_delete = ON")
                    db.execute("PRAGMA journal_mode = WAL")
                    db.execute("BEGIN IMMEDIATE")
                    self._migrate_schema(db)
                else:
                    db.execute("BEGIN")
                yield db
        except (sqlite3.Error, OSError):
            raise CliError("MEMORY_UNAVAILABLE") from None

    def _backup_before_migration(self):
        # This runs while the writer holds BEGIN IMMEDIATE. Include committed WAL pages
        # and publish only a complete backup. Copying the db file alone may lose records.
        backup = self.path.with_name(f"{self.path.name}.v1.bak")
        if backup.exists():
            return
        with NamedTemporaryFile(dir=self.path.parent, prefix=".migration-", delete=False) as handle:
            stage = Path(handle.name)
        try:
            with closing(sqlite3.connect(self.path)) as source, closing(sqlite3.connect(stage)) as target:
                source.backup(target)
                target.execute("PRAGMA journal_mode = DELETE")
            os.replace(stage, backup)
        finally:
            stage.unlink(missing_ok=True)

    def _migrate_schema(self, db):
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > MEMORY_SCHEMA_VERSION:
            raise CliError("MEMORY_UNAVAILABLE", message="记忆库由更新版本创建，请升级应用后再写入")
        if version == MEMORY_SCHEMA_VERSION:
            return
        if any(self._has_table(db, name) for name in ("plays", "choices", "discoveries")):
            self._backup_before_migration()
        # executescript would commit the existing transaction before applying DDL.
        for statement in SCHEMA.split(";"):
            if statement.strip():
                db.execute(statement)
        cols = {r["name"] for r in db.execute("PRAGMA table_info(choices)")}
        if "updated_at" not in cols:
            db.execute("ALTER TABLE choices ADD COLUMN updated_at INTEGER NOT NULL DEFAULT 0")
        stamp = int(self.clock())
        for table in ("choices", "discoveries"):
            if not self._has_table(db, table):
                continue
            rows = db.execute(f"SELECT key, mid FROM {table} WHERE mid != ''").fetchall()
            for row in rows:
                if valid_mid(row["mid"]):
                    db.execute(
                        """
                        INSERT OR IGNORE INTO track_refs(track_key, engine, kind, native_id, scope, created_at)
                        VALUES(?, 'qqmusic', 'mid', ?, 'default', ?)
                        """,
                        (row["key"], row["mid"], stamp),
                    )
        db.execute(f"PRAGMA user_version = {MEMORY_SCHEMA_VERSION}")

    def schema_version(self) -> int:
        with self.connection() as db:
            if db is None:
                return 0
            return int(db.execute("PRAGMA user_version").fetchone()[0])

    def bind_ref(self, track_key: str, *, engine: str, kind: str, native_id: str, scope: str = "default") -> bool:
        key = clean(track_key, 64)
        eng = clean(engine, 40).lower()
        ref_kind = clean(kind, 40).lower()
        ref_id = clean(native_id, 180)
        ref_scope = clean(scope, 80) or "default"
        if not key or not eng or not ref_kind or not ref_id:
            invalid("曲目来源映射参数无效")
        stamp = int(self.clock())
        with self.connection(True) as db:
            cur = db.execute(
                """
                INSERT INTO track_refs(track_key, engine, kind, native_id, scope, created_at)
                VALUES(?, ?, ?, ?, ?, ?)
                ON CONFLICT(engine, kind, native_id, scope) DO UPDATE SET
                    track_key=excluded.track_key,
                    created_at=excluded.created_at
                """,
                (key, eng, ref_kind, ref_id, ref_scope, stamp),
            )
            return cur.rowcount > 0

    def unbind_ref(self, *, engine: str, kind: str, native_id: str, scope: str = "default") -> bool:
        eng = clean(engine, 40).lower()
        ref_kind = clean(kind, 40).lower()
        ref_id = clean(native_id, 180)
        ref_scope = clean(scope, 80) or "default"
        with self.connection(True) as db:
            cur = db.execute(
                "DELETE FROM track_refs WHERE engine=? AND kind=? AND native_id=? AND scope=?",
                (eng, ref_kind, ref_id, ref_scope),
            )
            return cur.rowcount > 0

    def resolve_ref(self, *, engine: str, kind: str, native_id: str, scope: str = "default") -> str | None:
        eng = clean(engine, 40).lower()
        ref_kind = clean(kind, 40).lower()
        ref_id = clean(native_id, 180)
        ref_scope = clean(scope, 80) or "default"
        with self.connection() as db:
            if db is None or not self._has_table(db, "track_refs"):
                return None
            row = db.execute(
                "SELECT track_key FROM track_refs WHERE engine=? AND kind=? AND native_id=? AND scope=?",
                (eng, ref_kind, ref_id, ref_scope),
            ).fetchone()
            return row["track_key"] if row else None

    def refs_for(self, track_key: str) -> list[dict]:
        key = clean(track_key, 64)
        with self.connection() as db:
            if db is None or not self._has_table(db, "track_refs"):
                return []
            rows = db.execute(
                "SELECT engine, kind, native_id, scope, created_at FROM track_refs WHERE track_key=? ORDER BY engine, kind, native_id",
                (key,),
            ).fetchall()
            return [dict(row) for row in rows]

    @staticmethod
    def _has_table(db, name):
        row = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
        return row is not None

    def liked(self, key):
        with self.connection() as db:
            if db is None:
                return False
            row = db.execute("SELECT vote FROM choices WHERE key=?", (key,)).fetchone()
            return bool(row and row["vote"] == "like")

    def read(self):
        with self.connection() as db:
            if db is None:
                return [], {}
            plays = [dict(row) for row in db.execute("SELECT * FROM plays ORDER BY at DESC, id DESC")]
            choices = {row["key"]: dict(row) for row in db.execute("SELECT * FROM choices")}
            return plays, choices

    def read_discoveries(self):
        with self.connection() as db:
            if db is None or not self._has_table(db, "discoveries"):
                return {}
            rows = db.execute("SELECT * FROM discoveries ORDER BY last_shown_at DESC, discovered_at DESC")
            return {row["key"]: dict(row) for row in rows}

    def read_all(self):
        with self.connection() as db:
            if db is None:
                return [], {}, {}
            plays = [dict(row) for row in db.execute("SELECT * FROM plays ORDER BY at DESC, id DESC")]
            choices = {row["key"]: dict(row) for row in db.execute("SELECT * FROM choices")}
            discoveries = {}
            if self._has_table(db, "discoveries"):
                rows = db.execute("SELECT * FROM discoveries ORDER BY last_shown_at DESC, discovered_at DESC")
                discoveries = {row["key"]: dict(row) for row in rows}
            return plays, choices, discoveries

    def save_discoveries(self, items, now=None):
        if not items:
            return 0
        stamp = int(self.clock() if now is None else now)
        prepared = []
        for item in items:
            data = track(item)
            if not data["mid"]:
                continue
            prepared.append({
                **data,
                "lane": clean(item.get("lane"), 32) or "explore",
                "source_kind": clean(item.get("source_kind"), 32) or "chart",
                "source_name": clean(item.get("source_name"), 120),
                "reason": clean(item.get("reason"), 300),
                "evidence": clean(item.get("evidence"), 300),
                "discovered_at": stamp,
                "last_shown_at": stamp,
            })
        if not prepared:
            return 0
        with self.connection(True) as db:
            db.executemany("""
                INSERT INTO discoveries(
                    key,mid,title,artist,album,genre,language,
                    lane,source_kind,source_name,reason,evidence,
                    discovered_at,seen_count,last_shown_at
                )
                VALUES(
                    :key,:mid,:title,:artist,:album,:genre,:language,
                    :lane,:source_kind,:source_name,:reason,:evidence,
                    :discovered_at,1,:last_shown_at
                )
                ON CONFLICT(key) DO UPDATE SET
                    mid=coalesce(nullif(excluded.mid,''),mid),
                    genre=coalesce(nullif(excluded.genre,''),genre),
                    language=coalesce(nullif(excluded.language,''),language),
                    lane=excluded.lane,
                    source_kind=excluded.source_kind,
                    source_name=excluded.source_name,
                    reason=excluded.reason,
                    evidence=excluded.evidence,
                    seen_count=seen_count+1,
                    last_shown_at=excluded.last_shown_at
            """, prepared)
            db.execute("""
                DELETE FROM discoveries WHERE key NOT IN (
                    SELECT key FROM discoveries ORDER BY last_shown_at DESC LIMIT ?
                ) AND key NOT IN (SELECT key FROM choices)
            """, (MAX_DISCOVERIES,))
            for item in prepared:
                if valid_mid(item["mid"]):
                    db.execute(
                        """
                        INSERT OR IGNORE INTO track_refs(track_key, engine, kind, native_id, scope, created_at)
                        VALUES(?, 'qqmusic', 'mid', ?, 'default', ?)
                        """,
                        (item["key"], item["mid"], stamp),
                    )
        return len(prepared)

    def _insert(self, rows):
        with self.connection(True) as db:
            count = db.executemany("""
                INSERT INTO plays(key,at,title,artist,album,genre,language,origin,context,note)
                VALUES(:key,:at,:title,:artist,:album,:genre,:language,:origin,:context,:note)
                ON CONFLICT(key,at) DO NOTHING
            """, rows).rowcount
        return {"added": count, "duplicates": len(rows) - count}

    def import_text(self, text):
        return self._insert(parse_history(text, self.clock()))

    @staticmethod
    def _store_local_ref(db, key, ref, stamp):
        if isinstance(ref, str) and ref.startswith("local:track:"):
            native_id = ref.removeprefix("local:track:")
            if len(native_id) == 64 and all(c in "0123456789abcdef" for c in native_id):
                db.execute("""
                    INSERT OR IGNORE INTO track_refs(track_key, engine, kind, native_id, scope, created_at)
                    VALUES(?, 'local', 'track', ?, 'default', ?)
                """, (key, native_id, stamp))

    def record(self, song, at, context="personal"):
        data = track(song)
        with self.connection(True) as db:
            self._store_local_ref(db, data["key"], song.get("ref"), at)
            previous = db.execute("""
                SELECT genre,language FROM plays WHERE key=? AND context='personal'
                AND (genre!='' OR language!='') ORDER BY at DESC LIMIT 1
            """, (data["key"],)).fetchone()
            if previous and context == "personal":
                data.update(dict(previous))
            cur = db.execute("""
                INSERT INTO plays(key,at,title,artist,album,genre,language,origin,context)
                VALUES(:key,:at,:title,:artist,:album,:genre,:language,'together',:context)
                ON CONFLICT(key,at) DO NOTHING
            """, dict(data, at=at, context=context_of(context)))
            return cur.lastrowid if cur.rowcount else None

    def fill_tags(self, event_id, song):
        with self.connection(True) as db:
            changed = db.execute("""
                UPDATE plays SET genre=?,language=? WHERE id=? AND key=? AND context='personal'
                AND genre='' AND language=''
            """, (song["genre"], song["language"], event_id, song["key"])).rowcount
        return bool(changed)

    @staticmethod
    def _forget_unused_refs(db, key):
        db.execute("""
            DELETE FROM track_refs WHERE track_key=? AND scope='default'
              AND NOT EXISTS(SELECT 1 FROM choices WHERE key=?)
              AND NOT EXISTS(SELECT 1 FROM plays WHERE key=?)
              AND NOT EXISTS(SELECT 1 FROM discoveries WHERE key=?)
        """, (key,) * 4)

    def react(self, songs, action):
        updates = {"like": {"vote": "like"}, "pass": {"vote": "pass"}, "reset": {"vote": ""},
                   "offer": {"offered": 1}, "favorite": {"favorite": 1}}
        if action not in updates:
            invalid("请选择喜欢、略过、撤销、安利或导入收藏")
        stamp = int(self.clock())
        with self.connection(True) as db:
            for song in songs:
                data = track(song)
                self._store_local_ref(db, data["key"], song.get("ref"), stamp)
                db.execute("""
                    INSERT INTO choices(key,title,artist,album,genre,language,mid,updated_at)
                    VALUES(:key,:title,:artist,:album,:genre,:language,:mid,:updated_at)
                    ON CONFLICT(key) DO UPDATE SET
                      mid=coalesce(nullif(excluded.mid,''),mid),
                      genre=coalesce(nullif(excluded.genre,''),genre),
                      language=coalesce(nullif(excluded.language,''),language),
                      updated_at=excluded.updated_at
                """, dict(data, updated_at=stamp))
                for field, value in updates[action].items():
                    db.execute(f"UPDATE choices SET {field}=?, updated_at=? WHERE key=?",
                               (value, stamp, data["key"]))
                removed = db.execute("DELETE FROM choices WHERE key=? AND vote='' AND NOT offered AND NOT favorite",
                                     (data["key"],)).rowcount
                if removed:
                    self._forget_unused_refs(db, data["key"])
                    continue
                if valid_mid(data["mid"]):
                    db.execute(
                        """
                        INSERT OR IGNORE INTO track_refs(track_key, engine, kind, native_id, scope, created_at)
                        VALUES(?, 'qqmusic', 'mid', ?, 'default', ?)
                        """,
                        (data["key"], data["mid"], stamp),
                    )
        return {"processed": len(songs)}

    def edit(self, event_id, changes=None):
        if type(event_id) is not int or not 0 < event_id < 2**63:
            invalid("记录编号无效")
        with self.connection(True) as db:
            if changes is None:
                deleted = db.execute("DELETE FROM plays WHERE id=? RETURNING key", (event_id,)).fetchone()
                if deleted is None:
                    invalid("记录已不存在")
                self._forget_unused_refs(db, deleted["key"])
                return
            else:
                query = db.execute("UPDATE plays SET context=?,genre=?,language=?,note=? WHERE id=?",
                                   (context_of(changes.get("context")), clean(changes.get("genre")),
                                    clean(changes.get("language")), clean(changes.get("note"), 300), event_id))
            if not query.rowcount:
                invalid("记录已不存在")

    def forget_choice(self, key):
        key = clean(key, 64)
        with self.connection(True) as db:
            db.execute("DELETE FROM choices WHERE key=?", (key,))
            self._forget_unused_refs(db, key)

    def clear(self):
        with self.connection(True) as db:
            db.execute("DELETE FROM plays")
            db.execute("DELETE FROM choices")
            db.execute("DELETE FROM discoveries")
            if self._has_table(db, "track_refs"):
                db.execute("DELETE FROM track_refs")


class Observer:
    """Count verifiable progress only. Never treat pausing, seeking or a poll as a play."""

    def __init__(self):
        self.last = None
        self.saved = False
        self.elapsed = 0

    def sample(self, state, now, save):
        if not state or not state.get("title") or not state.get("artist"):
            self.last = None
            return False
        song = track(state)
        pos, end = state["position_ms"], state["end_ms"]
        playing = state["status"] == "playing"
        before = self.last
        self.last = (song["key"], pos, now, playing)
        if before:
            key, old_pos, old_time, was_playing = before
            gap = now - old_time
            wrapped = end > 20000 and end - 10000 <= old_pos <= end and 0 <= pos < 10000
            if key == song["key"] and 0 <= gap <= 30 and not wrapped:
                delta = (pos - old_pos) / 1000
                if playing and was_playing and 0 < delta <= gap + 2:
                    self.elapsed += min(delta, gap)
                if playing and self.elapsed >= 15 and not self.saved:
                    save(song, self.start)
                    self.saved = True
                    return True
                return False
        self.start = int(now)
        self.elapsed = 0
        self.saved = False
        return False
