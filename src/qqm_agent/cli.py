"""Agent-facing command-line entry point."""

import asyncio
import importlib.metadata
import io
import json
import platform
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from . import __version__, personal, player, studio, studio_flows
from .auth import AuthStore, AuthWorkflow, qr_output
from .catalog import Catalog
from .contract import COMMANDS, DESKTOP_ROUTE, parse_command, parse_global, schema
from .engines import EngineService, EngineTrackRef, default_registry, guard_real_playback, parse_track_ref, playback_mutex
from .errors import CliError
from .files import atomic_write
from .storage import CatalogCache, auth_cache_path, auth_status, cache_path
from .tracks import RIGHTS, TrackRef, clean_query, song_page, track_ref, valid_mid

DESKTOP_PLAYLIST_SAMPLE = 50

def success(data: dict, source: str = "local", cached: bool = False) -> dict:
    return {"ok": True, "data": data, "meta": {"source": source, "cached": cached}}


def package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


async def doctor(cache: CatalogCache) -> dict:
    path = player.executable()
    return {
        "python": {"version": platform.python_version(), "architecture": platform.machine(), "platform": platform.system()},
        "dependencies": {name: package_version(name) for name in ("qqmusic-api-python", "winrt-Windows.Media.Control", "winrt-runtime", "Pillow")},
        "smtc": await player.status(),
        "qqmusic": {"executable": str(path) if path else None, "running": player.is_running()},
        "cache": cache.status(),
    }


def play_target(raw: str | None) -> TrackRef | str | None:
    if raw is None:
        return None
    value = clean_query(raw)
    if value.lower().startswith(("id:", "mid:")) or (valid_mid(value) and not value.isdecimal()):
        return track_ref(value)
    return value


def dry_run(args, ref: TrackRef | None, target: TrackRef | str | None) -> dict:
    name = args.command
    parameters = {key: value for key, value in vars(args).items() if key != "command"}
    plan = {"planned": True, "command": name, "arguments": parameters, "route": "local"}
    if name in ("engine list", "engine status"):
        plan["route"] = "engine_registry"
    elif name == "engine use":
        plan["route"] = "engine_config"
    elif name == "now":
        plan["route"] = "engine_playback"
    elif name in ("play", "pause", "toggle", "next", "prev"):
        plan["route"] = "engine_playback"
    elif name == "recommend":
        plan["route"] = "local"
    elif name in ("companion likes", "companion discover"):
        plan["route"] = "catalog"
    elif name == "mcp":
        from .mcp_server import CompanionMcpServer
        summary = CompanionMcpServer(
            allow_feedback=args.allow_feedback,
            allow_desktop_control=args.allow_desktop_control,
        ).capabilities_summary()
        plan.update(route="mcp_stdio", **summary)
    elif name == "companion react" and not args.mid:
        plan["route"] = "smtc"
    elif name == "player play-playlist":
        parameters["playlist_id"] = str(args.playlist_id)
        plan.update(route=DESKTOP_ROUTE, lookup="playlist_detail")
    elif name == "player play" and args.desktop:
        lookup = "track_info" if isinstance(target, TrackRef) else "search_and_confirm"
        plan.update(route=DESKTOP_ROUTE, lookup=lookup)
    elif name == "player play" and target is not None:
        plan["route"] = "qqmusic_official_page"
        if isinstance(target, TrackRef) and target.kind == "mid":
            plan["url"] = song_page(str(target.value))
        else:
            plan["lookup"] = "track_info" if isinstance(target, TrackRef) else "search_and_confirm"
    elif name == "player launch":
        plan["route"] = "qqmusic_executable"
    elif name.startswith("player "):
        plan["route"] = "smtc"
    elif name == "song link" and ref and ref.kind == "mid":
        plan.update(route="qqmusic_official_page", url=song_page(str(ref.value)))
    elif name in ("auth qr-start", "auth login"):
        plan.update(route="protected_qr_login", qr_path=str(qr_output(AuthStore(), args.out)))
    elif name.startswith("auth "):
        plan["route"] = "protected_auth"
    elif name == "search" or name.startswith(("song ", "chart ", "studio ", "me ", "playlist ")):
        plan["route"] = "catalog"
    return plan


async def run_auth(name: str, args, store: AuthStore) -> dict:
    workflow = AuthWorkflow(store)
    if name == "auth status":
        return await workflow.status(verify=True)
    if name == "auth qr-start":
        return await workflow.qr_start(args.type, args.out)
    if name == "auth qr-poll":
        return await workflow.qr_poll(args.wait)
    if name == "auth login":
        return await workflow.login(args.type, args.out, args.timeout)
    if name == "auth refresh":
        return await workflow.refresh()
    return await workflow.logout(CatalogCache(auth_cache_path()), remote=args.remote)


def output_json_path(path: str | None) -> Path | None:
    if path is None:
        return None
    target = Path(path).expanduser().absolute()
    if target.suffix.lower() != ".json":
        raise CliError("INVALID_ARGUMENT", message="--out 需要 JSON 文件路径")
    return target


async def run_desktop(args, catalog: Catalog, target: TrackRef | str | None) -> dict:
    try:
        from . import desktop
    except ImportError:
        raise CliError("DESKTOP_UNAVAILABLE") from None
    playlist = args.command == "player play-playlist"
    play = getattr(desktop, "play_playlist" if playlist else "play_track", None)
    if not callable(play):
        raise CliError("DESKTOP_UNAVAILABLE")

    if playlist:
        item, cached = await catalog.get("playlist.show", args.playlist_id, DESKTOP_PLAYLIST_SAMPLE, 1)
        if item["playlist"]["playlist_id"] != str(args.playlist_id):
            raise CliError("DESKTOP_TARGET_NOT_FOUND", message="曲库返回的歌单 ID 与指定目标不一致")
    else:
        if isinstance(target, TrackRef) and target.kind == "mid":
            mid, resolved_hit = str(target.value), True
        else:
            mid, resolved_hit = await (catalog.resolve_mid(target) if isinstance(target, TrackRef) else catalog.resolve_query(target))
        item, detail_hit = await catalog.get("info", TrackRef("mid", mid))
        cached = resolved_hit and detail_hit
        if item["songmid"] != mid:
            raise CliError("DESKTOP_TARGET_NOT_FOUND", message="曲库返回的歌曲 MID 与指定目标不一致")

    result = await play(item)
    if (not isinstance(result, dict) or result.get("status") != "playing_verified"
            or result.get("played") is not True or result.get("route") != DESKTOP_ROUTE):
        raise CliError("DESKTOP_PLAYBACK_UNCONFIRMED")
    return success(result, DESKTOP_ROUTE, cached)


async def run(args, options) -> dict:
    name = args.command
    engine_opt = getattr(args, "engine", None)
    engine_ref: EngineTrackRef | None = None
    ref: TrackRef | None = None
    if hasattr(args, "track"):
        if name.startswith("song "):
            service_probe = EngineService(default_registry(no_cache=options.no_cache, raw=options.raw))
            default_for_parse = engine_opt or service_probe.default_engine_id
            engine_ref = parse_track_ref(args.track, default_engine=default_for_parse)
            service_probe.resolve_engine(engine_opt, ref=engine_ref)
            if engine_ref.engine == "qqmusic" and engine_ref.kind in ("id", "mid"):
                ref = TrackRef("id", int(engine_ref.id)) if engine_ref.kind == "id" else TrackRef("mid", engine_ref.id)
        else:
            ref = track_ref(args.track)
    target = play_target(args.target) if name == "player play" else None
    if name == "search":
        args.query = clean_query(args.query)
    desktop_requested = name == "player play-playlist" or (name == "player play" and args.desktop)
    if name == "player play":
        if args.open_link and args.desktop:
            raise CliError("INVALID_ARGUMENT", message="--desktop 和 --open-link 不能同时使用")
        if target is None and (args.open_link or args.desktop):
            flag = "--desktop" if args.desktop else "--open-link"
            raise CliError("INVALID_ARGUMENT", message=f"{flag} 需要指定曲目")
    if name == "schema":
        return success(schema(args.group))
    chart_ids = studio_flows.chart_ids(args.charts) if name == "studio trends" else ()
    out = output_json_path(getattr(args, "out", None)) if name.startswith("studio ") else None
    if options.dry_run:
        if name in ("play", "pause", "toggle", "next", "prev"):
            service = EngineService(default_registry(no_cache=options.no_cache, raw=options.raw))
            if name == "play":
                plan = await service.play(args.target, engine_id=engine_opt, dry_run=True)
            else:
                plan = await service.control(name, engine_id=engine_opt, dry_run=True)
            return success(plan, "plan")
        if name == "engine use":
            service = EngineService(default_registry(no_cache=options.no_cache, raw=options.raw))
            chosen = service.resolve_engine(args.engine_id).describe()
            if chosen.demo:
                raise CliError("ENGINE_DEMO_BLOCKED", message="离线演示不能设为全局默认引擎，请按会话显式选择")
        return success(dry_run(args, ref, target), "plan")

    if name == "auth status" and not args.verify:
        return success(auth_status())
    if name.startswith("auth "):
        return success(await run_auth(name, args, AuthStore()), "auth")
    cache = CatalogCache(cache_path())
    if name == "doctor":
        return success(await doctor(cache))
    if name == "recommend":
        from .companion.actions import command
        args.command = "companion pick"
        return success(await command(args, None), "companion")
    if name in ("engine list", "engine status", "engine use", "now", "play", "pause", "toggle", "next", "prev"):
        service = EngineService(default_registry(cache=cache, no_cache=options.no_cache, raw=options.raw))
        if name == "engine list":
            return success(service.list_engines(include_experimental=not args.hide_experimental), "engine")
        if name == "engine status":
            return success(await service.status(engine_opt), "engine")
        if name == "engine use":
            return success(service.select_default_engine(args.engine_id), "engine")
        if name == "now":
            return success(await service.now(engine_opt), "engine")
        if name == "play":
            return success(await service.play(args.target, engine_id=engine_opt), "engine")
        return success(await service.control(name, engine_id=engine_opt), "engine")
    if name == "player now":
        return success(await player.now(), "smtc")
    if name == "player launch":
        guard_real_playback(engine_id="qqmusic")
        with playback_mutex("qqmusic"):
            return success(player.launch(), "qqmusic_executable")
    if name.startswith("player ") and target is None and not desktop_requested:
        guard_real_playback(engine_id="qqmusic")
        with playback_mutex("qqmusic"):
            return success(await player.control(name.split()[1]), "smtc")

    if name in ("search", "song info", "song lyric", "song comments", "song link"):
        service = EngineService(default_registry(cache=cache, no_cache=options.no_cache, raw=options.raw))
        chosen_engine = service.resolve_engine(engine_opt, ref=engine_ref).describe().id
        if chosen_engine != "qqmusic":
            if name == "search":
                data, cached = await service.search(args.query, kind=args.type, limit=args.limit, engine_id=chosen_engine)
                return success(data, "engine", cached)
            if name == "song info":
                data, cached = await service.song_info(args.track, engine_id=chosen_engine)
                return success(data, "engine", cached)
            if name == "song lyric":
                data, cached = await service.song_lyric(args.track, engine_id=chosen_engine)
                return success(data, "engine", cached)
            if name == "song comments":
                data, cached = await service.song_comments(args.track, engine_id=chosen_engine)
                return success(data, "engine", cached)
            data, cached = await service.song_link(args.track, engine_id=chosen_engine)
            return success(data, "engine", cached)

    catalog = Catalog(cache, no_cache=options.no_cache, raw=options.raw and not desktop_requested,
                      auth=AuthStore(), auth_cache=CatalogCache(auth_cache_path()))
    if name.startswith("companion "):
        from .companion.actions import command
        return success(await command(args, catalog), "companion")
    if desktop_requested:
        guard_real_playback(engine_id="qqmusic")
        with playback_mutex("qqmusic"):
            return await run_desktop(args, catalog, target)
    if name == "player play":
        mid, cached = await (catalog.resolve_mid(target) if isinstance(target, TrackRef) else catalog.resolve_query(target))
        return success(player.track_handoff(mid, open_link=args.open_link), "official_link", cached)
    if name == "song link":
        mid, cached = await catalog.resolve_mid(ref)
        return success({"songmid": mid, "url": song_page(mid), "rights": RIGHTS}, "official_link", cached)

    if name == "search":
        data, cached = await catalog.get("search", args.type, args.query, args.limit)
    elif name == "chart list":
        data, cached = await catalog.get("chart.list")
    elif name == "chart show":
        data, cached = await catalog.get("chart.show", args.top_id, args.limit)
    elif name == "song comments":
        if ref.kind == "id":
            data, cached = await catalog.get("comments", ref.value)
        else:
            song, detail_hit = await catalog.get("info", ref)
            data, comments_hit = await catalog.get("comments", int(song["songid"]))
            cached = detail_hit and comments_hit
    elif name == "me info":
        data, cached = await catalog.get("me.info")
    elif name == "me playlists":
        data, cached = await personal.playlists(catalog, args.kind, args.limit)
    elif name == "me likes":
        data, cached = await catalog.get("me.likes", args.limit, args.page)
    elif name == "playlist show":
        data, cached = await catalog.get("playlist.show", args.playlist_id, args.limit, args.page)
    elif name == "studio brief":
        manifest = Path(args.local_bgm_manifest).expanduser() if args.local_bgm_manifest is not None else None
        data, cached = await studio_flows.song_brief(catalog, ref, with_lyrics=args.with_lyrics,
                                                    with_comments=args.with_comments, manifest=manifest)
    elif name == "studio playlist-brief":
        data, cached = await studio_flows.playlist_brief(catalog, args.playlist_id, args.limit)
    elif name == "studio trends":
        data, cached = await studio_flows.trends(catalog, chart_ids, args.limit)
    elif name == "studio chorus":
        lyric, cached = await catalog.get("lyric", ref)
        data = {**studio.chorus(lyric["lrc"]), "track_ref": ref.key}
    else:
        data, cached = await catalog.get(name.split()[1], ref)
    response = success(data, "catalog", cached)
    if out is not None:
        try:
            atomic_write(out, (json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8"))
        except OSError:
            raise CliError("OUTPUT_WRITE_FAILED") from None
        response["meta"]["output_path"] = str(out)
    return response


def main(argv: list[str] | None = None) -> int:
    output = sys.stdout
    pretty = False
    status = 0
    mcp_args = None
    try:
        # SDK diagnostics can contain request material. Leave only our envelope.
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            options, remaining = parse_global(sys.argv[1:] if argv is None else argv)
            pretty = options.pretty
            if options.version:
                if remaining:
                    raise CliError("INVALID_ARGUMENT", message="--version 不接收子命令")
                response = success({"version": __version__, "schema_version": 1})
            elif options.help:
                length = 2 if len(remaining) > 1 and " ".join(remaining[:2]) in COMMANDS else 1
                response = success(schema(" ".join(remaining[:length])))
            else:
                parsed = parse_command(remaining)
                if parsed.command == "mcp" and not options.dry_run:
                    mcp_args = parsed
                else:
                    response = asyncio.run(run(parsed, options))
    except CliError as exc:
        response, status = exc.as_json(), exc.exit_code
    except KeyboardInterrupt:
        exc = CliError("CANCELLED")
        response, status = exc.as_json(), exc.exit_code
    except Exception as error:
        exc = CliError("INTERNAL_ERROR", type=type(error).__name__)
        response, status = exc.as_json(), exc.exit_code
    if mcp_args is not None:
        from .mcp_server import serve
        return serve(
            allow_feedback=mcp_args.allow_feedback,
            allow_desktop_control=mcp_args.allow_desktop_control,
        )
    try:
        line = json.dumps(response, ensure_ascii=False, allow_nan=False, separators=(", ", ": ") if pretty else (",", ":"))
        line = line.replace("\u2028", r"\u2028").replace("\u2029", r"\u2029")
    except (TypeError, ValueError):
        exc = CliError("INTERNAL_ERROR", type="SerializationError")
        line, status = json.dumps(exc.as_json(), ensure_ascii=True), exc.exit_code
    if hasattr(output, "reconfigure"):
        output.reconfigure(encoding="utf-8", errors="backslashreplace", newline="\n")
    print(line, file=output)
    return status
