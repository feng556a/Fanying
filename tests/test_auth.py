import asyncio
import hashlib
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from qqmusic_api.models.request import Credential

from qqm_agent import cli, dpapi
from qqm_agent.auth import AuthStore, AuthWorkflow, QR_TTL_SECONDS
from qqm_agent.errors import CliError
from qqm_agent.storage import CatalogCache


def marker(name: str) -> str:
    return hashlib.sha256(("synthetic-test:" + name).encode("ascii")).hexdigest()


def credential(tag="primary"):
    return Credential.model_validate({
        "musicid": 12345,
        "musickey": marker(tag),
        "loginType": 2,
        "refresh_key": marker("refresh-" + tag),
        "encryptUin": marker("identity"),
        "str_musicid": "12345",
        "access_token": marker("access"),
        "refresh_token": marker("renew"),
        "openid": "test-open-id",
    })


def protect_fixture(value, purpose):
    key = hashlib.sha256(purpose.encode("ascii")).digest()
    return bytes(byte ^ key[index % len(key)] for index, byte in enumerate(value))


def image(format="PNG"):
    pixels = io.BytesIO()
    Image.new("RGB", (16, 16), "#ffffff").save(pixels, format=format)
    return pixels.getvalue()


def pending_fixture(login_type="qq"):
    return SimpleNamespace(data=image("JPEG" if login_type == "wx" else "PNG"), identifier=marker("pending"))


def no_leak(value):
    serialized = value if isinstance(value, str) else json.dumps(value)
    if any(marker(name) in serialized for name in ("primary", "refresh-primary", "identity", "access", "renew", "pending")):
        pytest.fail("an internal value appeared in serialized output")


def run(awaitable):
    return asyncio.run(awaitable)


@pytest.fixture
def store(tmp_path):
    return AuthStore(tmp_path, protect=protect_fixture, unprotect=protect_fixture)


@pytest.mark.skipif(sys.platform != "win32", reason="Current-user Windows DPAPI")
def test_real_dpapi_roundtrip_and_wrong_entropy(tmp_path):
    source = marker("dpapi-fake").encode("ascii")
    payload = dpapi.seal(source, "synthetic-roundtrip")
    if source in payload or dpapi.unseal(payload, "synthetic-roundtrip") != source:
        pytest.fail("DPAPI roundtrip or at-rest protection failed")
    with pytest.raises(CliError) as wrong:
        dpapi.unseal(payload, "other-field")
    assert wrong.value.code == "AUTH_STORAGE_ERROR"
    current = AuthStore(tmp_path)
    with current.locked(create=True):
        current.save_locked(credential())
    files = list((tmp_path / "auth" / "v1").glob("*.dpapi"))
    assert len(files) >= 7
    for file in files:
        blob = file.read_bytes()
        if any(marker(name).encode("ascii") in blob for name in ("primary", "refresh-primary", "identity", "access", "renew")):
            pytest.fail("clear fixture appeared in protected field data")
    loaded = current.load()
    if loaded is None or loaded.credential.musickey != marker("primary") or loaded.credential.encrypt_uin != marker("identity"):
        pytest.fail("DPAPI credential fields did not survive the roundtrip")


def test_commit_pointer_keeps_old_fields_on_interrupted_update(store):
    with store.locked(create=True):
        store.save_locked(credential())
    previous = store.load()

    def fail(value, purpose):
        if purpose.endswith(":login_type"):
            raise CliError("AUTH_STORAGE_ERROR")
        return protect_fixture(value, purpose)

    store.protect = fail
    with pytest.raises(CliError), store.locked():
        store.save_locked(credential("new"))
    assert store.load().generation == previous.generation
    assert all(path.name.startswith(previous.generation) for path in store.directory.glob("*.dpapi"))


def test_status_without_verify_does_not_decrypt_or_do_network(store):
    with store.locked(create=True):
        store.save_locked(credential())

    def denied(*args):
        pytest.fail("local status decrypted credentials or called the SDK")

    store.unprotect = denied
    result = run(AuthWorkflow(store, request=denied).status(verify=False))
    assert result["structure_complete"] is True
    assert result["authentication"] == "unchecked"
    no_leak(result)


@pytest.mark.parametrize("expired,state", [(False, "valid"), (True, "expired")])
def test_online_verify_uses_local_credentials_and_only_returns_status(store, expired, state):
    with store.locked(create=True):
        store.save_locked(credential())

    async def request(action, value):
        assert action == "verify"
        if not value.is_valid():
            pytest.fail("missing synthetic credential")
        return expired

    result = run(AuthWorkflow(store, request=request).status(verify=True))
    assert result["authentication"] == state
    no_leak(result)


def test_verify_missing_is_read_only(store):
    result = run(AuthWorkflow(store).status(verify=True))
    assert result["authentication"] == "missing"
    assert not store.root.exists()


@pytest.mark.parametrize("login_type", ["qq", "wx"])
def test_qr_state_machine_encrypts_pending_and_returns_only_receipt(store, tmp_path, login_type):
    events = iter(["SCAN", "CONF", "DONE"])

    async def request(action, value):
        if action == "qr-start":
            assert value == login_type
            return pending_fixture(value)
        assert action == "qr-poll"
        if value.identifier != marker("pending"):
            pytest.fail("pending QR identifier was not recovered")
        state = next(events)
        return state, credential() if state == "DONE" else None

    auth = AuthWorkflow(store, request=request)
    out = tmp_path / "explicit" / "qr.png"
    ready = run(auth.qr_start(login_type, str(out)))
    assert ready["status"] == "qr_ready"
    assert ready["login_type"] == login_type
    assert 0 < ready["expires_in_seconds"] <= QR_TTL_SECONDS
    assert Path(ready["qr_path"]) == out
    assert out.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    if marker("pending").encode("ascii") in store.pending_path.read_bytes():
        pytest.fail("QR identifier was stored without protection")
    for status in ("SCAN", "CONF", "DONE"):
        event = run(auth.qr_poll(0))
        assert event["status"] == status
        no_leak(event)
    assert not out.exists() and not store.pending_path.exists()
    assert store.status()["structure_complete"] is True
    no_leak(ready)


@pytest.mark.parametrize("state", ["REFUSE", "TIMEOUT"])
def test_terminal_events_remove_pending_files(store, state):
    async def request(action, value):
        return pending_fixture() if action == "qr-start" else (state, None)

    auth = AuthWorkflow(store, request=request)
    run(auth.qr_start("qq", None))
    result = run(auth.qr_poll(0))
    assert result["status"] == state
    assert result["expires_in_seconds"] == 0
    assert not store.default_png.exists() and not store.pending_path.exists()
    assert store.load() is None


def test_locally_expired_qr_never_polls(store):
    now = [1_000]

    async def request(action, value):
        assert action == "qr-start"
        return pending_fixture()

    auth = AuthWorkflow(store, request=request, clock=lambda: now[0])
    run(auth.qr_start("qq", None))
    now[0] += QR_TTL_SECONDS
    assert run(auth.qr_poll(0))["status"] == "TIMEOUT"


def test_one_step_login_reuses_the_pending_workflow(store):
    seen = []

    async def request(action, value):
        seen.append(action)
        return pending_fixture() if action == "qr-start" else ("DONE", credential())

    result = run(AuthWorkflow(store, request=request).login("qq", None, 1))
    assert seen == ["qr-start", "qr-poll"]
    assert result["status"] == "DONE"
    no_leak(result)


def test_qr_output_will_not_overwrite_an_existing_file(store, tmp_path):
    path = tmp_path / "existing.png"
    path.write_bytes(b"unrelated")
    with pytest.raises(CliError) as error:
        run(AuthWorkflow(store).qr_start("qq", str(path)))
    assert error.value.code == "OUTPUT_EXISTS"
    assert path.read_bytes() == b"unrelated"
    assert not store.pending_path.exists()


def test_logout_cancels_a_qr_poll_already_waiting_for_network(store, tmp_path):
    cache = CatalogCache(tmp_path / "db")
    auth = None

    async def request(action, value):
        if action == "qr-start":
            return pending_fixture()
        await auth.logout(cache, remote=False)
        return "DONE", credential()

    auth = AuthWorkflow(store, request=request)
    run(auth.qr_start("qq", None))
    with pytest.raises(CliError) as error:
        run(auth.qr_poll(0))
    assert error.value.code == "AUTH_SESSION_CHANGED"
    assert store.load() is None


def test_refresh_replaces_generation_then_logout_clears_every_auth_entry(store, tmp_path):
    cache = CatalogCache(tmp_path / "db")
    with store.locked(create=True):
        store.save_locked(credential())
    old = store.load().generation
    cache.put("auth:" + old + ":fixture", {"scope": "account"}, 60)
    cache.put("anon:fixture", {"scope": "public"}, 60)

    async def request(action, value):
        assert action == "refresh"
        return Credential.model_validate({"musicid": value.musicid, "musickey": marker("new"), "loginType": 2})

    auth = AuthWorkflow(store, request=request)
    no_leak(run(auth.refresh()))
    updated = store.load()
    if updated.credential.encrypt_uin != marker("identity") or updated.credential.refresh_key != marker("refresh-primary"):
        pytest.fail("refresh lost required account context omitted by the upstream response")
    new = updated.generation
    assert new != old
    assert not list(store.directory.glob(old + ".*.dpapi"))
    cache.put("auth:" + new + ":fixture", {"scope": "current"}, 60)
    logged_out = run(auth.logout(cache, remote=False))
    assert logged_out == {"status": "logged_out", "cleared_cache_entries": 2, "remote_status": "not_requested"}
    assert cache.get("anon:fixture") == {"scope": "public"}
    assert cache.get("auth:" + new + ":fixture") is None
    assert cache.get("auth:" + old + ":fixture") is None
    assert store.load() is None and not list(store.directory.glob("*.dpapi"))


@pytest.mark.parametrize("remote_error", [None, "UPSTREAM_TIMEOUT"])
def test_remote_logout_reports_request_and_always_clears_local_data(store, tmp_path, remote_error):
    with store.locked(create=True):
        store.save_locked(credential())

    async def request(action, value):
        assert action == "logout"
        if not value.is_valid():
            pytest.fail("expected credentials for explicitly requested remote operation")
        if remote_error:
            raise CliError(remote_error)

    result = run(AuthWorkflow(store, request=request).logout(CatalogCache(tmp_path / "db"), remote=True))
    assert result["remote_status"] == ("failed" if remote_error else "requested")
    assert store.load() is None
    no_leak(result)


def test_cli_auth_stderr_and_stdout_diagnostics_are_discarded(capsys, monkeypatch):
    async def noisy(*_args):
        print(marker("primary"))
        print(marker("refresh-primary"), file=sys.stderr)
        raise RuntimeError(marker("identity"))

    monkeypatch.setattr(cli, "run_auth", noisy)
    assert cli.main(["auth", "refresh", "--raw"]) != 0
    result = capsys.readouterr()
    assert result.err == ""
    assert len(result.out.splitlines()) == 1
    assert json.loads(result.out)["error"]["code"] == "INTERNAL_ERROR"
    no_leak(result.out)


def test_qr_poll_continues_after_upstream_timeout_when_waiting(store, monkeypatch):
    async def fast_sleep(_seconds):
        return None

    monkeypatch.setattr("qqm_agent.auth.asyncio.sleep", fast_sleep)
    attempts = 0

    async def request(action, value):
        nonlocal attempts
        if action == "qr-start":
            return pending_fixture()
        attempts += 1
        if attempts == 1:
            raise CliError("UPSTREAM_TIMEOUT")
        return "DONE", credential()

    auth = AuthWorkflow(store, request=request)
    run(auth.qr_start("qq", None))
    with pytest.raises(CliError) as single:
        run(auth.qr_poll(0))
    assert single.value.code == "UPSTREAM_TIMEOUT"

    attempts = 0
    result = run(auth.qr_poll(5))
    assert result["status"] == "DONE"
    assert attempts == 2
    assert store.load() is not None


def test_qr_poll_preserves_done_credential_at_expiry_boundary(store):
    now = [1_000.0]

    async def request(action, value):
        if action == "qr-start":
            return pending_fixture()
        now[0] += QR_TTL_SECONDS + 1.0
        return "DONE", credential()

    auth = AuthWorkflow(store, request=request, clock=lambda: now[0])
    run(auth.qr_start("qq", None))
    result = run(auth.qr_poll(0))
    assert result["status"] == "DONE"
    assert store.load() is not None


def test_refresh_releases_lock_during_network_and_detects_concurrent_logout(store, tmp_path):
    cache = CatalogCache(tmp_path / "db")
    with store.locked(create=True):
        store.save_locked(credential())
    auth = None

    async def request(action, value):
        assert action == "refresh"
        await auth.logout(cache, remote=False)
        return Credential.model_validate({"musicid": value.musicid, "musickey": marker("new"), "loginType": 2})

    auth = AuthWorkflow(store, request=request)
    with pytest.raises(CliError) as error:
        run(auth.refresh())
    assert error.value.code == "AUTH_SESSION_CHANGED"
    assert store.load() is None


def test_save_locked_preserves_zero_optional_fields(store):
    cred = credential().model_copy(update={"first_login": 0, "bind_account_type": 0, "need_refresh_key_in": 0})
    with store.locked(create=True):
        store.save_locked(cred)
    generation = store.load().generation
    assert (store.directory / f"{generation}.first_login.dpapi").is_file()
    assert (store.directory / f"{generation}.bind_account_type.dpapi").is_file()
    assert (store.directory / f"{generation}.need_refresh_key_in.dpapi").is_file()
