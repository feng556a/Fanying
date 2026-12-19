"""Local credential ownership, protected QR state, and account operations."""

import asyncio
import hashlib
import io
import json
import math
import os
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from uuid import uuid4

from . import dpapi
from .errors import CliError
from .files import atomic_write
from .sdk import client_scope
from .storage import AUTH_REQUIRED_FIELDS, active_generation, auth_status, credential_path, private_root

QR_TTL_SECONDS = 120
QR_POLL_SECONDS = 2
QR_MAX_BYTES = 512 * 1024
CREDENTIAL_FIELDS = AUTH_REQUIRED_FIELDS + (
    "refresh_key", "encrypt_uin", "str_musicid", "openid", "unionid", "access_token",
    "refresh_token", "expired_at", "musickey_create_time", "key_expires_in",
    "first_login", "bind_account_type", "need_refresh_key_in",
)
TERMINAL_EVENTS = {"DONE", "TIMEOUT", "REFUSE"}
RENEWAL_FIELDS = ("encrypt_uin", "str_musicid", "openid", "unionid", "access_token", "refresh_token", "refresh_key")


def _file_lock(stream, lock: bool) -> None:
    if os.name == "nt":
        import msvcrt

        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK if lock else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(stream.fileno(), (fcntl.LOCK_EX | fcntl.LOCK_NB) if lock else fcntl.LOCK_UN)


@dataclass(frozen=True)
class AuthSession:
    generation: str
    credential: object = field(repr=False)

    def expired_locally(self) -> bool:
        value = self.credential
        return value.musickey_create_time > 0 and value.key_expires_in > 0 and value.is_expired()


@dataclass(frozen=True)
class PendingQr:
    revision: str
    login_type: str
    identifier: str = field(repr=False)
    expires_at: float
    image_path: str
    image_sha256: str

    def status(self, event: str, now: float) -> dict:
        return {
            "status": event,
            "login_type": self.login_type,
            "expires_in_seconds": 0 if event in TERMINAL_EVENTS else max(0, math.ceil(self.expires_at - now)),
        }


class AuthStore:
    """Use a commit pointer so a multi-field update exposes only a complete generation."""

    def __init__(self, root: Path | None = None, *, protect=dpapi.seal, unprotect=dpapi.unseal):
        self.root = (root if root is not None else private_root()) / "auth"
        self.directory = self.root / "v1"
        self.pending_path = self.root / "qr-session.dpapi"
        self.default_png = self.root / "qr-pending.png"
        self.protect = protect
        self.unprotect = unprotect

    @contextmanager
    def locked(self, *, create: bool = False):
        try:
            if not create and not self.root.is_dir():
                yield
                return
            self.root.mkdir(parents=True, exist_ok=True)
            with (self.root / ".lock").open("a+b") as stream:
                deadline = time.monotonic() + 2
                while True:
                    try:
                        _file_lock(stream, True)
                        break
                    except OSError:
                        if time.monotonic() >= deadline:
                            raise CliError("AUTH_BUSY") from None
                        time.sleep(0.025)
                try:
                    yield
                finally:
                    _file_lock(stream, False)
        except (OSError, UnicodeError):
            raise CliError("AUTH_STORAGE_ERROR") from None

    def status(self) -> dict:
        return auth_status(self.root.parent)

    def load(self) -> AuthSession | None:
        if not (self.directory / "current").is_file():
            return None
        with self.locked():
            return self.load_locked()

    def load_locked(self) -> AuthSession | None:
        generation = active_generation(self.directory)
        if generation is None:
            return None
        try:
            from qqmusic_api.models.request import Credential

            data = {}
            for name in CREDENTIAL_FIELDS:
                path = credential_path(self.directory, generation, name)
                if name in AUTH_REQUIRED_FIELDS or path.is_file():
                    data[name] = self.read_json(path, "credential:" + generation + ":" + name)
            credential = Credential.model_validate(data)
        except CliError:
            raise
        except Exception:
            raise CliError("AUTH_STORAGE_ERROR") from None
        if not credential.is_valid() or credential.login_type <= 0:
            raise CliError("AUTH_STORAGE_ERROR")
        return AuthSession(generation, credential)

    @contextmanager
    def guard(self, session: AuthSession):
        with self.locked():
            if active_generation(self.directory) != session.generation:
                raise CliError("AUTH_SESSION_CHANGED")
            yield

    def read_json(self, path: Path, purpose: str):
        try:
            with path.open("rb") as stream:
                blob = stream.read(65_537)
            if len(blob) > 65_536:
                raise ValueError
            return json.loads(self.unprotect(blob, purpose))
        except (OSError, ValueError, TypeError):
            raise CliError("AUTH_STORAGE_ERROR") from None

    def protected_json(self, value, purpose: str) -> bytes:
        return self.protect(json.dumps(value, ensure_ascii=True, allow_nan=False).encode("ascii"), purpose)

    def save_locked(self, credential) -> None:
        if credential is None or not credential.is_valid() or credential.login_type <= 0:
            raise CliError("AUTH_REQUEST_FAILED")
        generation = uuid4().hex
        written = []
        try:
            values = credential.model_dump(mode="json")
            for name in CREDENTIAL_FIELDS:
                if name not in AUTH_REQUIRED_FIELDS and values.get(name) in (None, ""):
                    continue
                path = credential_path(self.directory, generation, name)
                atomic_write(path, self.protected_json(values[name], "credential:" + generation + ":" + name))
                written.append(path)
            atomic_write(self.directory / "current", generation.encode("ascii"))
        except BaseException:
            for path in written:
                path.unlink(missing_ok=True)
            raise
        for path in self.directory.glob("*.dpapi"):
            if not path.name.startswith(generation + "."):
                path.unlink()

    def pending_locked(self) -> PendingQr | None:
        if not self.pending_path.is_file():
            return None
        try:
            pending = PendingQr(**self.read_json(self.pending_path, "qr-session"))
            if (pending.login_type not in {"qq", "wx"} or not pending.identifier
                    or not math.isfinite(pending.expires_at) or not Path(pending.image_path).is_absolute()):
                raise ValueError
            return pending
        except (TypeError, ValueError):
            raise CliError("AUTH_STORAGE_ERROR") from None

    def clear_pending_locked(self, pending: PendingQr | None) -> None:
        if pending is not None:
            path = Path(pending.image_path)
            if self.owns_image(pending, path):
                path.unlink(missing_ok=True)
        self.pending_path.unlink(missing_ok=True)

    @staticmethod
    def owns_image(pending: PendingQr | None, path: Path) -> bool:
        if pending is None or path != Path(pending.image_path) or path.is_symlink():
            return False
        try:
            with path.open("rb") as stream:
                value = stream.read(QR_MAX_BYTES + 1)
            return len(value) <= QR_MAX_BYTES and hashlib.sha256(value).hexdigest() == pending.image_sha256
        except FileNotFoundError:
            return False

    def clear_locked(self) -> None:
        (self.directory / "current").unlink(missing_ok=True)
        for path in self.directory.glob("*.dpapi"):
            path.unlink()
        try:
            pending = self.pending_locked()
        except CliError:
            pending = None
        self.clear_pending_locked(pending)
        self.default_png.unlink(missing_ok=True)


def qr_output(store: AuthStore, path: str | None) -> Path:
    target = (Path(path).expanduser() if path is not None else store.default_png).absolute()
    if target.suffix.lower() != ".png" or not target.name:
        raise CliError("INVALID_ARGUMENT", message="二维码输出需指定 PNG 文件路径")
    return target


def as_png(data: bytes) -> bytes:
    # QQ hands back PNG; WeChat hands back JPEG. Normalize to a real PNG.
    try:
        from PIL import Image

        if not isinstance(data, bytes) or len(data) > QR_MAX_BYTES:
            raise ValueError
        with Image.open(io.BytesIO(data), formats=["PNG", "JPEG"]) as image:
            if not (1 <= image.width <= 1024 and 1 <= image.height <= 1024):
                raise ValueError
            out = io.BytesIO()
            image.convert("RGB").save(out, format="PNG")
            if out.tell() > QR_MAX_BYTES:
                raise ValueError
            return out.getvalue()
    except ImportError:
        raise CliError("CATALOG_UNAVAILABLE") from None
    except (OSError, ValueError, Image.DecompressionBombError):
        raise CliError("AUTH_REQUEST_FAILED") from None


async def sdk_login(action: str, value=None):
    from qqmusic_api.models.login import QR, QRLoginType

    qr = action in {"qr-start", "qr-poll"}
    async with client_scope(credential=None if qr else value, qr=qr, timeout=42 if action == "qr-poll" else 25) as client:
        if action == "qr-start":
            return await client.login.get_qrcode(QRLoginType(value))
        if action == "qr-poll":
            image = QR(b"", QRLoginType(value.login_type), "image/png", value.identifier)
            response = await client.login.check_qrcode(image)
            return response.event.name, response.credential
        if action == "verify":
            return await client.login.check_expired(value)
        if action == "refresh":
            return await client.login.refresh_credential(value)
        if action == "logout":
            return await client.login.logout(value)
    raise ValueError("unknown login action")


class AuthWorkflow:
    def __init__(self, store: AuthStore, *, request=sdk_login, clock=time.time):
        self.store = store
        self.request = request
        self.clock = clock

    async def status(self, *, verify: bool) -> dict:
        data = self.store.status()
        if verify:
            session = self.store.load()
            if session is None:
                return {**data, "authentication": "missing"}
            try:
                expired = await self.request("verify", session.credential)
            except CliError as error:
                if error.code != "AUTH_REQUIRED" or error.details.get("reason") != "credential_invalid":
                    raise
                expired = True
            with self.store.guard(session):
                data["authentication"] = "expired" if expired else "valid"
        return data

    async def qr_start(self, login_type: str, out: str | None) -> dict:
        pending = await self.start_pending(login_type, out)
        return {**pending.status("qr_ready", self.clock()), "qr_path": pending.image_path}

    async def start_pending(self, login_type: str, out: str | None) -> PendingQr:
        store = self.store
        path = qr_output(store, out)
        if store.protect is dpapi.seal:
            dpapi.libraries()
        with store.locked():
            old = store.pending_locked()
            if (path.exists() or path.is_symlink()) and not store.owns_image(old, path):
                raise CliError("OUTPUT_EXISTS")
            old_revision = old.revision if old is not None else None
        qr = await self.request("qr-start", login_type)
        if not isinstance(qr.identifier, str) or not qr.identifier or len(qr.identifier) > 4096:
            raise CliError("AUTH_REQUEST_FAILED")
        png = as_png(qr.data)
        pending = PendingQr(uuid4().hex, login_type, qr.identifier, self.clock() + QR_TTL_SECONDS,
                            str(path), hashlib.sha256(png).hexdigest())
        encrypted = store.protected_json(asdict(pending), "qr-session")
        with store.locked(create=True):
            current_old = store.pending_locked()
            current_revision = current_old.revision if current_old is not None else None
            if current_revision != old_revision:
                raise CliError("AUTH_SESSION_CHANGED")
            if (path.exists() or path.is_symlink()) and not store.owns_image(current_old, path):
                raise CliError("OUTPUT_EXISTS")
            store.clear_pending_locked(current_old)
            try:
                atomic_write(path, png, replace=False)
            except FileExistsError:
                raise CliError("OUTPUT_EXISTS") from None
            except OSError:
                raise CliError("OUTPUT_WRITE_FAILED") from None
            try:
                atomic_write(store.pending_path, encrypted)
            except BaseException:
                store.clear_pending_locked(pending)
                raise
        return pending

    async def qr_poll(self, wait: int, *, expected: str | None = None) -> dict:
        store = self.store
        with store.locked():
            pending = store.pending_locked()
        if pending is None:
            raise CliError("AUTH_QR_NOT_PENDING")
        if expected is not None and expected != pending.revision:
            raise CliError("AUTH_SESSION_CHANGED")
        deadline = time.monotonic() + wait
        state = "SCAN"
        while True:
            seconds_left = pending.expires_at - self.clock()
            credential = None
            if seconds_left <= 0:
                state = "TIMEOUT"
            else:
                budget = min(seconds_left, max(0, deadline - time.monotonic())) if wait else seconds_left
                if budget > 0:
                    try:
                        async with asyncio.timeout(budget):
                            state, credential = await self.request("qr-poll", pending)
                    except TimeoutError:
                        pass
                    except CliError as error:
                        if not wait or error.code != "UPSTREAM_TIMEOUT":
                            raise
                if state != "DONE" and self.clock() >= pending.expires_at:
                    state = "TIMEOUT"
            if state not in TERMINAL_EVENTS | {"SCAN", "CONF"}:
                raise CliError("AUTH_REQUEST_FAILED")
            with store.locked():
                current = store.pending_locked()
                if current is None or current.revision != pending.revision:
                    raise CliError("AUTH_SESSION_CHANGED")
                if state == "DONE":
                    store.save_locked(credential)
                if state in TERMINAL_EVENTS:
                    store.clear_pending_locked(current)
            if state in TERMINAL_EVENTS or not wait or time.monotonic() >= deadline:
                return pending.status(state, self.clock())
            await asyncio.sleep(min(QR_POLL_SECONDS, max(0, deadline - time.monotonic()), max(0, pending.expires_at - self.clock())))

    async def login(self, login_type: str, out: str | None, timeout: int) -> dict:
        pending = await self.start_pending(login_type, out)
        result = await self.qr_poll(timeout, expected=pending.revision)
        return {**result, **({"qr_path": pending.image_path} if result["status"] in {"SCAN", "CONF"} else {})}

    async def refresh(self) -> dict:
        with self.store.locked():
            session = self.store.load_locked()
        if session is None:
            raise CliError("AUTH_REQUIRED")
        previous = session.credential
        credential = await self.request("refresh", previous)
        if credential is None or not credential.is_valid() or credential.musicid != previous.musicid:
            raise CliError("AUTH_REFRESH_FAILED")
        retained = {name: getattr(previous, name) for name in RENEWAL_FIELDS if name not in credential.model_fields_set}
        updated = credential.model_copy(update=retained)
        with self.store.guard(session):
            self.store.save_locked(updated)
        return {"status": "refreshed", "structure_complete": True}

    async def logout(self, cache, *, remote: bool) -> dict:
        remote_status = "not_requested"
        remote_error = None
        with self.store.locked(create=True):
            session = None
            if remote:
                try:
                    session = self.store.load_locked()
                except CliError as error:
                    remote_error = error.code
                remote_status = "no_credential" if remote_error is None else "failed"
            self.store.clear_locked()
            rows = cache.clear_authenticated()
        if session is not None:
            try:
                await self.request("logout", session.credential)
                remote_status = "requested"
            except CliError as error:
                remote_status, remote_error = "failed", error.code
        return {"status": "logged_out", "cleared_cache_entries": rows, "remote_status": remote_status,
                **({"remote_error": remote_error} if remote_error else {})}
