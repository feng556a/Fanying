"""Read and control QQ Music's existing Windows media session."""

import asyncio
import csv
import os
import subprocess
import sys
import webbrowser
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

from .errors import CliError
from .tracks import RIGHTS, song_page

CONTROL = {
    "play": ("is_play_enabled", "try_play_async"),
    "pause": ("is_pause_enabled", "try_pause_async"),
    "toggle": ("is_play_pause_toggle_enabled", "try_toggle_play_pause_async"),
    "next": ("is_next_enabled", "try_skip_next_async"),
    "prev": ("is_previous_enabled", "try_skip_previous_async"),
}
QQ_SOURCE_NAMES = {"qqmusic", "qqmusic.exe", "tencent.qqmusic"}


def executable() -> Path | None:
    override = os.environ.get("QQM_PLAYER_EXE")
    if override:
        path = Path(override).expanduser()
        return path.resolve() if path.is_absolute() and path.name.casefold() == "qqmusic.exe" and path.is_file() else None
    for name, default in (
        ("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        ("ProgramFiles", r"C:\Program Files"),
    ):
        candidate = Path(os.environ.get(name, default)) / "Tencent" / "QQMusic" / "QQMusic.exe"
        if candidate.is_file():
            return candidate
    return None


def is_running() -> bool | None:
    if sys.platform != "win32":
        return None
    tasklist = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "tasklist.exe"
    try:
        completed = subprocess.run(
            [str(tasklist), "/FI", "IMAGENAME eq QQMusic.exe", "/FO", "CSV", "/NH"],
            capture_output=True, encoding="oem", errors="replace", timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode:
        return None
    return any(row and row[0].casefold() == "qqmusic.exe" for row in csv.reader(completed.stdout.splitlines()))


def matches_source(source: str) -> bool:
    configured = os.environ.get("QQM_SMTC_SOURCE_ID", "").strip().casefold()
    if configured:
        return source.casefold() == configured
    if source.casefold() in QQ_SOURCE_NAMES:
        return True
    if PureWindowsPath(source).name.casefold() == "qqmusic.exe":
        path = executable()
        return path is not None and str(PureWindowsPath(source)).casefold() == str(path).casefold()
    return False


def media_error(exc: OSError) -> CliError:
    number = getattr(exc, "winerror", None)
    if isinstance(number, int) and number & 0xFFFFFFFF == 0x80070005:
        return CliError("PLAYER_ACCESS_DENIED")
    return CliError("SMTC_UNAVAILABLE", winerror=number)


async def manager():
    if sys.platform != "win32":
        raise CliError("SMTC_UNAVAILABLE")
    try:
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager

        return await asyncio.wait_for(GlobalSystemMediaTransportControlsSessionManager.request_async(), timeout=8)
    except ImportError:
        raise CliError("SMTC_UNAVAILABLE") from None
    except TimeoutError:
        raise CliError("PLAYER_TIMEOUT") from None
    except OSError as exc:
        raise media_error(exc) from None


async def sessions() -> list:
    try:
        return list((await manager()).get_sessions())
    except OSError as exc:
        raise media_error(exc) from None


async def qq_session():
    matches = [session for session in await sessions() if matches_source(session.source_app_user_model_id)]
    if not matches:
        raise CliError("PLAYER_NOT_RUNNING" if is_running() is False else "PLAYER_NO_SESSION")
    if len(matches) != 1:
        raise CliError("PLAYER_AMBIGUOUS", count=len(matches))
    return matches[0]


async def now() -> dict:
    session = await qq_session()
    try:
        media = await asyncio.wait_for(session.try_get_media_properties_async(), timeout=8)
        playback = session.get_playback_info()
        timeline = session.get_timeline_properties()
    except TimeoutError:
        raise CliError("PLAYER_TIMEOUT") from None
    except OSError as exc:
        raise media_error(exc) from None
    return {
        "source_app_user_model_id": session.source_app_user_model_id,
        "title": media.title if media else None,
        "artist": media.artist if media else None,
        "album": media.album_title if media else None,
        "status": playback.playback_status.name.lower(),
        "position_ms": round(timeline.position.total_seconds() * 1000),
        "start_ms": round(timeline.start_time.total_seconds() * 1000),
        "end_ms": round(timeline.end_time.total_seconds() * 1000),
        "timeline_updated_at": timeline.last_updated_time.isoformat(),
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "controls": {action: bool(getattr(playback.controls, flag)) for action, (flag, _) in CONTROL.items()},
        "rights": RIGHTS,
    }


async def control(action: str) -> dict:
    session = await qq_session()
    flag, method = CONTROL[action]
    try:
        if not getattr(session.get_playback_info().controls, flag):
            raise CliError("PLAYER_CONTROL_UNAVAILABLE", action=action)
        accepted = await asyncio.wait_for(getattr(session, method)(), timeout=8)
    except TimeoutError:
        raise CliError("PLAYER_TIMEOUT", action=action) from None
    except OSError as exc:
        raise media_error(exc) from None
    if not accepted:
        raise CliError("PLAYER_CONTROL_REJECTED", action=action)
    return {"action": action, "status": "accepted", "source_app_user_model_id": session.source_app_user_model_id}


async def status() -> dict:
    try:
        sources = [session.source_app_user_model_id for session in await sessions()]
        return {"available": True, "session_count": len(sources), "qq_sources": [s for s in sources if matches_source(s)]}
    except CliError as exc:
        return {"available": False, "error": exc.code}


def launch(*, background: bool = False) -> dict:
    path = executable()
    if path is None:
        raise CliError("PLAYER_NOT_INSTALLED")
    kwargs = {}
    if background and sys.platform == "win32":
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = 7  # SW_SHOWMINNOACTIVE: start minimized without stealing focus
        kwargs["startupinfo"] = startup
    try:
        proc = subprocess.Popen(
            [str(path)], cwd=path.parent, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            **kwargs,
        )
    except OSError:
        raise CliError("LAUNCH_FAILED") from None
    return {"status": "launch_requested", "pid": proc.pid}


def track_handoff(mid: str, *, open_link: bool = False) -> dict:
    url = song_page(mid)
    if open_link:
        try:
            opened = webbrowser.open(url)
        except (OSError, webbrowser.Error):
            opened = False
        if not opened:
            raise CliError("OPEN_LINK_FAILED", url=url)
    return {
        "status": "open_requested" if open_link else "link_ready",
        "route": "qqmusic_official_page",
        "songmid": mid,
        "url": url,
        "played": False,
        "rights": RIGHTS,
    }
