"""Operations shared by local control surface and CLI hosts."""

from pathlib import Path

from .. import player
from ..errors import CliError
from ..tracks import TrackRef, clean_query, valid_mid
from .discover import discover, list_shelf
from .memory import MAX_BYTES, Memory, catalog_track, invalid, track
from .taste import BY_KEY, SHELF, build


async def current():
    state = await player.now()
    if state.get("status") not in ("playing", "paused") or not state.get("title") or not state.get("artist"):
        raise CliError("PLAYER_NO_SESSION")
    return {**state, **track(state)}


async def react(memory, action, mid=None):
    if mid:
        song = next((item for item in SHELF if item["mid"] == mid), None)
        if not song:
            _, choices, discoveries = memory.read_all()
            song = next((item for item in choices.values() if item["mid"] == mid), None)
            if not song:
                song = next((item for item in discoveries.values() if item["mid"] == mid), None)
        if not song:
            invalid("请指定唱片架、本地收藏或近期发现中已有的 MID")
    else:
        song = await current()
        song = BY_KEY.get(song["key"], song)
    memory.react([song], action)
    return {"action": action, "title": song["title"], "artist": song["artist"], "mid": song.get("mid") or None}


async def detail(catalog, mid):
    if not valid_mid(mid):
        invalid("歌曲 MID 无效")
    info, _ = await catalog.get("info", TrackRef("mid", mid))
    if info["songmid"] != mid:
        raise CliError("DESKTOP_TARGET_NOT_FOUND")
    return catalog_track(info)


async def match(catalog, row):
    known = BY_KEY.get(row["key"])
    if known:
        return known
    query = clean_query(row["title"] + " " + row["artist"])
    results, _ = await catalog.get("search", "song", query, 8)
    matches = [item for item in results["items"] if item["title"] and item["artists"]
               and catalog_track(item)["key"] == row["key"]]
    if len(matches) != 1:
        raise CliError("TRACK_NOT_FOUND", message="找不到唯一匹配的歌名、歌手与专辑，请在 QQ 音乐中核对版本")
    song = await detail(catalog, matches[0]["songmid"])
    if song["key"] != row["key"]:
        raise CliError("TRACK_NOT_FOUND")
    return song


async def likes(memory, catalog, page):
    if type(page) is not int or not 1 <= page <= 1000000:
        invalid("页码无效")
    result, _ = await catalog.get("me.likes", 50, page)
    songs = [catalog_track(item) for item in result["items"] if item["artists"] and item["title"]]
    return {**memory.react(songs, "favorite"), "has_more": result["has_more"]}


async def command(args, catalog):
    memory = Memory()
    if args.command == "companion import":
        try:
            with Path(args.file).expanduser().open("rb") as src:
                content = src.read(MAX_BYTES + 1)
            return memory.import_text(content.decode("utf-8-sig"))
        except (OSError, UnicodeError):
            invalid("无法读取 UTF-8 历史文件")
    if args.command == "companion likes":
        return await likes(memory, catalog, args.page)
    if args.command == "companion react":
        if args.mid is not None and not valid_mid(args.mid):
            invalid("歌曲 MID 无效")
        return await react(memory, args.action, args.mid)
    if args.command == "companion discover":
        return await discover(memory, catalog, lane=args.lane, limit=args.limit, refresh=args.refresh,
                              persist=not args.no_save)
    if args.command == "companion shelf":
        return list_shelf(memory, include_passed=args.include_passed)
    plays, choices, discoveries = memory.read_all()
    report, picks, _ = build(plays, choices, memory.clock(), discoveries)
    if args.command == "companion report":
        return report
    return {"song": picks[args.offset % len(picks)] if picks else None, "available": len(picks)}
