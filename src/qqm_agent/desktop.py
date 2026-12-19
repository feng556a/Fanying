"""Play a verified catalog selection through the official QQ Music desktop UI."""

import asyncio
import re
import time
import unicodedata
from time import monotonic

from . import player
from ._desktop_uia import Client, wait_for
from .errors import CliError
from .tracks import RIGHTS, clean_query

ROUTE = "qqmusic_desktop_uia"
PLAY_ALL = "播放全部"
SIDEBAR_EXPAND = "\u52ce"
SIDEBAR_COLLAPSE = "\u52cf"
RETRYABLE_MEDIA = {"PLAYER_NOT_RUNNING", "PLAYER_NO_SESSION", "PLAYER_TIMEOUT"}
VARIANT_MARKER = re.compile(r"(?:live|dj|0\.\d+x|1\.\d+x|伴奏|纯音乐|remix|翻唱|加速|降速|片段|混音)", re.I)
SUBTITLE_PREFIX = ("《", "(", "[", "-", "—", "/", ":", " ", "原唱", "电影", "电视", "网剧", "动画", "动漫", "游戏", "主题曲", "片尾曲", "插曲")


def _text(value: str | None) -> str:
    return " ".join(unicodedata.normalize("NFKC", value or "").casefold().split())


def _artists_match(observed: list[str], expected: list[str]) -> bool:
    values = {_text(value) for value in observed if value}
    artists = {_text(value) for value in expected if value}
    if artists and values == artists:
        return True
    joined = {name.strip() for value in values
              for name in ([value] if value in artists else re.split(r"[/&,、，]", value))}
    return bool(artists) and joined == artists


def _title_match_level(observed_name: str | None, track: dict) -> int:
    """Return 2 for exact title/title+subtitle match, 1 for safe subtitle-suffix match, 0 otherwise."""
    observed = _text(observed_name)
    wanted = _text(track.get("title"))
    if not observed or not wanted:
        return 0
    if observed == wanted:
        return 2
    subtitle = _text(track.get("subtitle"))
    if subtitle:
        if observed in {wanted + subtitle, f"{wanted} {subtitle}", f"{wanted}({subtitle})", f"{wanted} ({subtitle})"}:
            return 2
    if not observed.startswith(wanted):
        return 0
    tail = observed[len(wanted):]
    if not tail:
        return 2
    stripped_tail = tail.lstrip()
    if not (tail.startswith(SUBTITLE_PREFIX) or stripped_tail.startswith(SUBTITLE_PREFIX)):
        return 0
    # Never allow subtitle fallback to match Live/DJ/Remix/0.8x variants unless requested in title/album.
    wanted_ctx = wanted + " " + _text(track.get("album"))
    if VARIANT_MARKER.search(tail) and not VARIANT_MARKER.search(wanted_ctx):
        return 0
    return 1


def _track_matches(state: dict, track: dict) -> bool:
    if _title_match_level(state.get("title"), track) == 0:
        return False
    if not _artists_match([state.get("artist") or ""], track.get("artists") or []):
        return False
    album = _text(track.get("album"))
    return not album or album == _text(state.get("album"))


def _unique(items, target: str):
    if not items:
        raise CliError("DESKTOP_TARGET_NOT_FOUND", target=target)
    if len(items) != 1:
        raise CliError("DESKTOP_TARGET_AMBIGUOUS", target=target, count=len(items))
    return items[0]


def _ancestors(client, element, limit: int):
    for _ in range(limit):
        element = client.walker.GetParentElement(element)
        if not element or client.automation.CompareElements(element, client.root):
            break
        yield element


def _song_row(client, element):
    for row in _ancestors(client, element, 4):
        names = [_text(child.CurrentName) for child in client.find(row) if child.CurrentName]
        artists = [name.removeprefix("歌手:") for name in names if name.startswith("歌手:")]
        if artists and any(name.startswith("时长:") for name in names):
            return row, names, artists
    return None


def _candidate_rows(client, track: dict, *, duration_tolerance: int = 0, allow_subtitle_prefix: bool = True):
    wanted = _text(track.get("title"))
    if not wanted:
        return []
    album = _text(track.get("album"))
    seconds = track.get("duration_seconds")
    wanted_durations = None
    if type(seconds) is int and seconds > 0:
        wanted_durations = {
            f"时长:{s // 60:02d}:{s % 60:02d}"
            for s in range(max(1, seconds - duration_tolerance), seconds + duration_tolerance + 1)
        }
    exact_rows = []
    prefix_rows = []
    for link in client.find(client.root, role=client.types.UIA_HyperlinkControlTypeId):
        level = _title_match_level(link.CurrentName, track)
        if level == 0 or (level == 1 and not allow_subtitle_prefix):
            continue
        result = _song_row(client, link)
        if result is None:
            continue
        row, names, artists = result
        if not _artists_match(artists, track.get("artists") or []):
            continue
        if album and f"专辑:{album}" not in names:
            continue
        if wanted_durations and not (wanted_durations & set(names)):
            continue
        bucket = exact_rows if level == 2 else prefix_rows
        if all(not client.automation.CompareElements(row, existing) for existing in bucket):
            bucket.append(row)
    return exact_rows if exact_rows else prefix_rows


def _button(client, name, root=None):
    root = client.root if root is None else root
    return client.find(root, role=client.types.UIA_ButtonControlTypeId, name=name)


def _visible_link_snapshot(client) -> tuple[str, ...]:
    links = client.find(client.root, role=client.types.UIA_HyperlinkControlTypeId)
    return tuple(_text(item.CurrentName) for item in links[:12] if item.CurrentName)


def _open_search(client, query: str, tab: str):
    had_results = bool(_button(client, "视频") or _button(client, "已选中 视频"))
    before_links = _visible_link_snapshot(client) if had_results else ()
    client.search(clean_query(query))
    if had_results:
        # Wait briefly so a consecutive search does not read stale rows from the previous query.
        time.sleep(0.3)
        wait_for(lambda: _visible_link_snapshot(client) != before_links, 1.5)
    if not wait_for(lambda: _button(client, "视频") or _button(client, "已选中 视频"), 5):
        raise CliError("DESKTOP_TARGET_NOT_FOUND", target="search_results")
    selected = f"已选中 {tab}"
    if not _button(client, selected):
        client.click(_unique(_button(client, tab), "search_tab"))
        if not wait_for(lambda: _button(client, selected), 5):
            raise CliError("DESKTOP_TARGET_NOT_FOUND", target="search_tab")
        time.sleep(0.25)


def _find_track_row_on_page(client, track: dict):
    rows = wait_for(lambda: _candidate_rows(client, track, duration_tolerance=0), 3.5)
    if not rows and type(track.get("duration_seconds")) is int and track["duration_seconds"] > 0:
        rows = _candidate_rows(client, track, duration_tolerance=1)
    if rows:
        return rows
    # If the track is ranked below the fold on smaller windows, scroll down once and re-check.
    if hasattr(client, "scroll_down"):
        client.scroll_down(6)
        time.sleep(0.35)
        rows = _candidate_rows(client, track, duration_tolerance=0)
        if not rows and type(track.get("duration_seconds")) is int and track["duration_seconds"] > 0:
            rows = _candidate_rows(client, track, duration_tolerance=1)
    return rows


def _select_row_blank(client, row):
    """Click a non-interactive spot (duration label) inside the row to activate TXGuiFoundation hover."""
    if not hasattr(client, "click_screen"):
        return
    for child in client.find(row, role=client.types.UIA_TextControlTypeId):
        if _text(child.CurrentName).startswith("时长:"):
            r = child.CurrentBoundingRectangle
            if r.right > r.left and r.bottom > r.top:
                client.click_screen((r.left + r.right) // 2, (r.top + r.bottom) // 2)
                time.sleep(0.15)
                return
    rect = row.CurrentBoundingRectangle
    if rect.right - rect.left < 120 or rect.bottom <= rect.top:
        return
    x = rect.right - min(60, (rect.right - rect.left) // 6)
    y = (rect.top + rect.bottom) // 2
    client.click_screen(x, y)
    time.sleep(0.15)


def _start_track(client, track):
    base_query = " ".join((track.get("title") or "", *(track.get("artists") or []))).strip()
    _open_search(client, base_query, "歌曲")
    rows = _find_track_row_on_page(client, track)
    album = (track.get("album") or "").strip()
    if not rows and album and _text(album) != _text(track.get("title")):
        album_query = f"{base_query} {album}".strip()
        if len(album_query) <= 120:
            _open_search(client, album_query, "歌曲")
            rows = _find_track_row_on_page(client, track)
    row = _unique(rows, "track")
    images = client.find(row, role=client.types.UIA_ImageControlTypeId)
    cover = _unique(images, "track_cover")
    last_error = None
    for _ in range(2):
        _select_row_blank(client, row)
        client.move_to(cover)
        buttons = wait_for(lambda: _button(client, "播放", row), 1.5)
        if buttons:
            try:
                client.click(_unique(buttons, "track_play_button"))
                return
            except CliError as exc:
                last_error = exc
                if exc.code != "DESKTOP_UNAVAILABLE":
                    raise
    if last_error is not None:
        raise last_error
    raise CliError("DESKTOP_TARGET_NOT_FOUND", target="track_play_button")


def _nav_entries(client, title, sidebar_edge, footer_top):
    entries = client.find(client.root, role=client.types.UIA_TextControlTypeId)
    matches = []
    for entry in entries:
        rect = entry.CurrentBoundingRectangle
        if rect.right <= sidebar_edge and rect.bottom < footer_top and _text(entry.CurrentName) == _text(title):
            matches.append(entry)
    return matches


def _sidebar_playlist(client, title):
    expand = _button(client, SIDEBAR_EXPAND)
    restore = len(expand) == 1
    if restore:
        client.click(expand[0])
    try:
        collapse = wait_for(lambda: _button(client, SIDEBAR_COLLAPSE), 1.2)
        if len(collapse) != 1:
            return False
        toggle = collapse[0]
        footer = client.walker.GetParentElement(toggle)
        sidebar = client.walker.GetParentElement(footer)
        edge = sidebar.CurrentBoundingRectangle.right
        top = footer.CurrentBoundingRectangle.top
        entries = _nav_entries(client, title, edge, top)
        if not entries:
            for group in ("收藏歌单", "自建歌单"):
                tabs = _button(client, group)
                if len(tabs) != 1:
                    continue
                client.click(tabs[0])
                entries = wait_for(lambda: _nav_entries(client, title, edge, top), 0.8)
                if entries:
                    break
        if not entries:
            return False
        client.click(_unique(entries, "library_playlist"), leading=True)
        return True
    finally:
        if restore:
            collapse = _button(client, SIDEBAR_COLLAPSE)
            if len(collapse) == 1:
                client.click(collapse[0])


def _favorites(client, playlist):
    if playlist.get("dirid") != 201 or _text(playlist.get("title")) not in {"我喜欢", "喜欢"}:
        return False
    count = playlist.get("song_count")
    panes = client.find(client.root, role=client.types.UIA_PaneControlTypeId)
    entries = [pane for pane in panes if pane.CurrentName.startswith("喜欢·")
               and (count is None or pane.CurrentName.removeprefix("喜欢·") == str(count))]
    if not entries:
        return False
    client.click(_unique(entries, "favorites"))
    return True


def _listed_playlists(client, playlist):
    title, count = _text(playlist.get("title")), playlist.get("song_count")
    creator = _text(playlist.get("creator_name"))
    matches = []
    for link in client.find(client.root, role=client.types.UIA_HyperlinkControlTypeId):
        if _text(link.CurrentName) != title:
            continue
        for parent in _ancestors(client, link, 3):
            labels = [_text(item.CurrentName) for item in client.find(parent) if item.CurrentName]
            sources = {label.removeprefix("来源:").strip() for label in labels if label.startswith("来源:")}
            if not sources:
                continue
            counts = {int(match[1].replace(",", "")) for label in labels
                      if (match := re.fullmatch(r"([0-9]+(?:,[0-9]{3})*)\s*首", label))}
            if (not creator or creator in sources) and (count is None or count in counts):
                matches.append(link)
            break
    return matches


def _header_play_button(client, names, tracks, creator=None):
    buttons = _button(client, PLAY_ALL)
    if len(buttons) != 1:
        return None
    play = buttons[0]
    rect = play.CurrentBoundingRectangle
    header = client.find(client.root, role=client.types.UIA_TextControlTypeId)
    if not any(_text(item.CurrentName) in names
               and item.CurrentBoundingRectangle.left >= rect.left - 24
               and item.CurrentBoundingRectangle.top < rect.top for item in header):
        return None
    if creator:
        buttons = client.find(client.root, role=client.types.UIA_ButtonControlTypeId)
        if not any(_text(item.CurrentName) == _text(creator)
                   and item.CurrentBoundingRectangle.left >= rect.left - 24
                   and item.CurrentBoundingRectangle.top < rect.top for item in buttons):
            return None
    expected = {_text(track.get("title")) for track in tracks if track.get("title")}
    links = client.find(client.root, role=client.types.UIA_HyperlinkControlTypeId)
    visible = {_text(link.CurrentName) for link in links
               if link.CurrentBoundingRectangle.top > rect.bottom}
    if not expected or len(expected & visible) < min(2, len(expected)):
        return None
    return play


def _start_playlist(client, playlist, tracks):
    title = playlist.get("title")
    if not title or not tracks:
        raise CliError("DESKTOP_TARGET_NOT_FOUND", target="playlist_or_tracks")
    names = {_text(title)}
    if _favorites(client, playlist):
        names.add("喜欢")
        play = wait_for(lambda: _header_play_button(client, names, tracks), 3)
        if play:
            client.click(play)
            return
    creator = playlist.get("creator_name")
    if creator and _sidebar_playlist(client, title):
        play = wait_for(lambda: _header_play_button(client, names, tracks, creator), 4)
        if play:
            client.click(play)
            return
    _open_search(client, title, "歌单")
    results = wait_for(lambda: _listed_playlists(client, playlist), 5)
    client.click(_unique(results, "playlist"), leading=True)
    play = wait_for(lambda: _header_play_button(client, names, tracks, creator), 5)
    if not play:
        raise CliError("DESKTOP_TARGET_NOT_FOUND", target="playlist_details")
    client.click(play)


async def _confirm_playback(tracks):
    deadline = monotonic() + 10
    status = "unavailable"
    verified = False
    while monotonic() < deadline:
        await asyncio.sleep(0.3)
        try:
            async with asyncio.timeout(max(0.05, deadline - monotonic())):
                state = await player.now()
        except TimeoutError:
            break
        except CliError as error:
            if error.code not in RETRYABLE_MEDIA:
                break
            continue
        status = state["status"]
        matching = status == "playing" and any(_track_matches(state, track) for track in tracks)
        if matching and verified:
            return state
        verified = matching
    raise CliError("DESKTOP_PLAYBACK_UNCONFIRMED", observed_status=status)


def _result(state, *, foreground_preserved=True, **target):
    return {
        "status": "playing_verified",
        "route": ROUTE,
        "played": True,
        "rights": RIGHTS,
        "evidence": {"mode": "background_window_message", "foreground_preserved": bool(foreground_preserved)},
        **target,
        "now_playing": state,
    }


async def play_track(track: dict, *, allow_launch: bool = True) -> dict:
    client = Client()
    with client.interaction():
        client.open(allow_launch=allow_launch)
        _start_track(client, track)
        state = await _confirm_playback([track])
    return _result(state, foreground_preserved=client.foreground_preserved, songmid=track.get("songmid"))


async def play_playlist(playlist: dict) -> dict:
    summary = playlist["playlist"]
    tracks = playlist["items"]
    client = Client()
    with client.interaction():
        client.open()
        _start_playlist(client, summary, tracks)
        state = await _confirm_playback(tracks)
    return _result(
        state,
        foreground_preserved=client.foreground_preserved,
        playlist_id=summary["playlist_id"],
        playlist_title=summary["title"],
        queue="play_all",
    )
