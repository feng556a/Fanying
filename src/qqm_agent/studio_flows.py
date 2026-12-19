"""Read-only catalog workflows that build production reference artifacts."""

from . import studio
from .errors import CliError

DEFAULT_CHARTS = "26,62,27"


def chart_ids(value: str) -> tuple[int, ...]:
    items = [part.strip() for part in value.split(",")]
    if not 1 <= len(items) <= 8 or any(not s.isascii() or not s.isdecimal() or len(s) > 10 for s in items):
        raise CliError("INVALID_ARGUMENT", message="榜单 ID 使用逗号分隔，最多 8 个")
    numbers = tuple(dict.fromkeys(int(item) for item in items))
    if any(number < 1 or number >= 2**31 for number in numbers):
        raise CliError("INVALID_ARGUMENT", message="榜单 ID 须为 1 至 2147483647")
    return numbers


async def song_brief(catalog, ref, *, with_lyrics, with_comments, manifest):
    track, cached = await catalog.get("info", ref)
    lrc = None
    comments = None
    dropped = {}
    if with_lyrics:
        try:
            lyric, hit = await catalog.get("lyric", ref)
        except CliError as error:
            if error.code not in ("LYRIC_UNAVAILABLE", "AUTH_REQUIRED", "RATE_LIMITED"):
                raise
            dropped["lyrics"] = error.code
            cached = False
        else:
            lrc = lyric["lrc"]
            cached = cached and hit
    if with_comments:
        if dropped.get("lyrics") in ("AUTH_REQUIRED", "RATE_LIMITED"):
            dropped["comments"] = dropped["lyrics"]
        else:
            try:
                result, hit = await catalog.get("comments", int(track["songid"]))
            except CliError as error:
                if error.code not in ("AUTH_REQUIRED", "RATE_LIMITED"):
                    raise
                dropped["comments"] = error.code
                cached = False
            else:
                comments = studio.comment_reference(result)
                cached = cached and hit
    return studio.brief(track, lrc=lrc, comments=comments, manifest=manifest, missing=dropped), cached


async def playlist_brief(catalog, playlist_id: int, limit: int) -> tuple[dict, bool]:
    data, cached = await catalog.get("playlist.show", playlist_id, limit, 1)
    return studio.brief_playlist(data), cached


async def trends(catalog, ids: tuple[int, ...], limit: int) -> tuple[dict, bool]:
    tracks = {}
    charts = []
    unavailable = []
    cached = True
    first_error = None
    for index, chart_id in enumerate(ids):
        try:
            data, hit = await catalog.get("chart.show", chart_id, limit)
        except CliError as error:
            first_error = first_error or error
            cached = False
            unavailable.append({"top_id": chart_id, "code": error.code})
            if error.code in ("RATE_LIMITED", "AUTH_REQUIRED"):
                unavailable.extend({"top_id": later, "code": "NOT_QUERIED"} for later in ids[index + 1:])
                break
            continue
        cached = cached and hit
        info = data["chart"]
        name = info.get("name", "")
        charts.append({"top_id": chart_id, "name": name, "period": info.get("period"), "update_time": info.get("update_time"),
                       "returned": len(data["items"])})
        for position, song in enumerate(data["items"], 1):
            entry = tracks.setdefault(song["songmid"], {**studio.track_reference(song), "chart_sources": []})
            entry["chart_sources"].append({"top_id": chart_id, "name": name, "rank": position})
    if not charts and first_error is not None:
        raise first_error
    return {
        "source_license": studio.LICENSE,
        "publish_allowed": False,
        "charts": charts,
        "unavailable_charts": unavailable,
        "items": list(tracks.values()),
    }, cached
