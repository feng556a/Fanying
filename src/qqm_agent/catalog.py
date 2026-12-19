"""Anonymous QQ Music metadata queries using the pinned SDK."""

import base64
import binascii
import importlib.metadata
import json
import re
from contextlib import nullcontext
from dataclasses import replace
from functools import lru_cache

from .errors import CliError
from .personal import account_request, project_account
from .sdk import COOLDOWN_SECONDS, client_scope
from .storage import CatalogCache
from .tracks import RIGHTS, TrackRef, song_page, track_ref, valid_mid

SEARCH_TYPES = {"song": (0, "song"), "singer": (1, "singer"), "playlist": (3, "songlist")}
TTL_SECONDS = {"search": 600, "info": 86400, "lyric": 86400, "comments": 300, "chart.list": 900, "chart.show": 900}
LRC_TIMESTAMP = re.compile(r"\[[0-9]{1,3}:[0-5][0-9](?:[.:][0-9]{1,3})?\]")
TTL_SECONDS.update({"me.info": 120, "me.created": 60, "me.fav": 60, "me.likes": 60, "playlist.show": 300})
_UNLOADED = object()


@lru_cache(maxsize=1)
def _sdk_cache_tag() -> str:
    try:
        version = importlib.metadata.version("qqmusic-api-python")
    except importlib.metadata.PackageNotFoundError:
        version = "unknown"
    return f"qqmusic-api-python/{version}"


async def sdk_request(operation: str, *args, credential=None) -> dict:
    async with client_scope(credential) as client:
        if operation == "search":
            kind, query, limit = args
            request = client.search.search_by_type(query, search_type=SEARCH_TYPES[kind][0], num=limit, highlight=False)
        elif operation == "info":
            ref, = args
            request = client.song.get_detail(ref.value)
            if ref.kind == "mid" and str(ref.value).isdecimal():
                request = replace(request, param={"song_mid": ref.value})
        elif operation == "lyric":
            ref, = args
            request = client.lyric.get_lyric(ref.value, qrc=False)
            identity = {"songMid": ref.value} if ref.kind == "mid" else {"songId": ref.value}
            params = {key: value for key, value in request.param.items() if key not in {"songId", "songMid"}}
            # Ask for unencrypted line timestamps and bypass the SDK QRC decoder.
            request = replace(request, param={**params, **identity, "crypt": 0}, response_model=None)
        elif operation == "comments":
            songid, = args
            request = client.comment.get_hot_comments(songid, page_size=10)
        elif operation == "chart.list":
            request = client.top.get_category()
        elif operation == "chart.show":
            top_id, limit = args
            request = client.top.get_detail(top_id, num=limit)
        else:
            request = account_request(client, operation, args, credential)
        response = await request
        return response.model_dump(mode="json") if hasattr(response, "model_dump") else response


def fields(item: dict, names: tuple[str, ...]) -> dict:
    """Select scalar public fields, excluding arbitrary payloads and URLs."""
    return {name: item[name] for name in names if type(item.get(name)) in (int, str, bool)}


def public_id(value: object) -> str | None:
    return str(value) if type(value) is int and value > 0 else None


def project_song(song: dict) -> tuple[dict, dict]:
    if not valid_mid(song.get("mid")) or public_id(song.get("id")) is None:
        raise CliError("UPSTREAM_SCHEMA_CHANGED", message="曲库歌曲缺少有效 ID 或 MID")
    artist_data = [fields(singer, ("id", "mid", "name")) for singer in song.get("singer", [])]
    album = fields(song.get("album") or {}, ("id", "mid", "name", "title"))
    pay = fields(song.get("pay") or {}, ("pay_play",))
    duration, bpm = song.get("interval"), song.get("bpm")
    raw = {
        **fields(song, ("id", "mid", "name", "title", "subtitle", "interval", "bpm", "time_public")),
        "id": public_id(song["id"]),
        "singer": [{**singer, "id": public_id(singer.get("id"))} for singer in artist_data],
        "album": {**album, "id": public_id(album.get("id"))},
        "pay": pay,
        "rights": RIGHTS,
    }
    data = {
        "kind": "song",
        "songid": raw["id"],
        "songmid": song["mid"],
        "title": song.get("name") or song.get("title") or "",
        "artists": [singer["name"] for singer in artist_data if singer.get("name")],
        "album": album.get("name") or album.get("title"),
        "duration_seconds": duration if type(duration) is int and duration > 0 else None,
        "bpm": bpm if type(bpm) is int and bpm > 0 else None,
        "vip": pay["pay_play"] > 0 if type(pay.get("pay_play")) is int else None,
        "url": song_page(song["mid"]),
        "rights": RIGHTS,
    }
    if isinstance(song.get("subtitle"), str) and song["subtitle"].strip():
        data["subtitle"] = song["subtitle"].strip()
    if valid_mid(album.get("mid")):
        data["cover_url"] = f"https://y.gtimg.cn/music/photo_new/T002R300x300M000{album['mid']}.jpg"
    return data, raw


def project_search_item(kind: str, item: dict) -> tuple[dict, dict]:
    if kind == "song":
        return project_song(item)
    raw = {**fields(item, ("mid", "name", "title", "songnum")), "id": public_id(item.get("id")), "rights": RIGHTS}
    return {
        "kind": kind, "id": raw["id"], "mid": raw.get("mid") or None,
        "title": raw.get("name") or raw.get("title") or "", "rights": RIGHTS,
    }, raw


def plain_lrc(value: object) -> str:
    if isinstance(value, str) and value:
        text = value.lstrip("\ufeff")
        if LRC_TIMESTAMP.search(text):
            return text
        try:
            decoded = base64.b64decode(text, validate=True).decode("utf-8-sig")
            if LRC_TIMESTAMP.search(decoded):
                return decoded
        except (ValueError, UnicodeError, binascii.Error):
            pass
    raise CliError("LYRIC_UNAVAILABLE")


def project(operation: str, payload: dict, args: tuple) -> tuple[dict, dict]:
    if operation == "search":
        kind, query, limit = args
        _, field = SEARCH_TYPES[kind]
        items = payload[field][:limit]
        projected = [project_search_item(kind, entry) for entry in items]
        summary = fields(payload, ("total_num", "nextpage", "perpage"))
        return (
            {"query": query, "type": kind, "total": summary.get("total_num"), "items": [p[0] for p in projected]},
            {**summary, field: [p[1] for p in projected]},
        )
    if operation == "info":
        data, raw = project_song(payload["track"])
        for source, field in (("genre", "genres"), ("lan", "languages")):
            data[field] = [item["value"].strip() for item in payload.get(source) or []
                           if isinstance(item, dict) and isinstance(item.get("value"), str)
                           and item["value"].strip()]
        return data, {"track": raw}
    if operation == "lyric":
        text = plain_lrc(payload.get("lyric"))
        songid = public_id(payload.get("songID", payload.get("songid")))
        raw = fields(payload, ("lrc_t", "qrc_t"))
        return (
            {"track_ref": args[0].key, "songid": songid, "format": "lrc", "lrc": text, "rights": RIGHTS},
            {**raw, "songid": songid, "rights": RIGHTS},
        )
    if operation == "comments":
        # Public comment content only. Omit comment author IDs and profile data.
        comments = [fields(item, ("content", "praise_num", "time")) for item in payload["comments"][:10]]
        return (
            {"songid": str(args[0]), "items": comments, "has_more": bool(payload.get("has_more")), "rights": RIGHTS},
            {**fields(payload, ("has_more", "total_count")), "comments": comments},
        )
    if operation == "chart.list":
        groups = []
        raw_groups = []
        for group in payload["group"]:
            info = fields(group, ("id", "name"))
            charts = [fields(item, ("id", "name", "period", "total_num")) for item in group["toplist"]]
            groups.append({**info, "charts": charts})
            raw_groups.append({**info, "toplist": charts})
        return {"groups": groups}, {"group": raw_groups}
    if operation == "chart.show":
        info = fields(payload["info"], ("id", "name", "period", "update_time", "total_num"))
        songs = [project_song(song) for song in payload["songs"][:args[1]]]
        return (
            {"chart": info, "items": [song[0] for song in songs]},
            {"info": info, "songs": [song[1] for song in songs]},
        )
    if operation.startswith("me.") or operation == "playlist.show":
        return project_account(operation, payload, args, project_song), {}
    raise ValueError("unknown catalog operation")


class Catalog:
    def __init__(self, cache: CatalogCache, *, request=sdk_request, no_cache: bool = False, raw: bool = False,
                 auth=None, auth_cache: CatalogCache | None = None):
        self.cache = cache
        self.request = request
        self.no_cache = no_cache
        self.raw = raw
        self.auth = auth
        self.auth_cache = auth_cache if auth_cache is not None else cache
        self.session = _UNLOADED

    async def get(self, operation: str, *args) -> tuple[dict, bool]:
        personal = operation.startswith("me.")
        if self.session is _UNLOADED:
            try:
                self.session = self.auth.load() if self.auth is not None else None
            except CliError as error:
                if personal or error.code not in ("AUTH_STORAGE_ERROR", "AUTH_STORAGE_UNAVAILABLE"):
                    raise
                self.session = None
        session = self.session
        if session is not None and session.expired_locally():
            session = None
        if personal and session is None:
            raise CliError("AUTH_REQUIRED")
        try:
            return await self._get(operation, args, session)
        except CliError as error:
            # A confirmed invalid account can fall back once on public reads.
            if (session is None or personal or error.code != "AUTH_REQUIRED"
                    or error.details.get("reason") != "credential_invalid"):
                raise
            self.session = None
            return await self._get(operation, args, None)

    def _guard(self, session):
        return self.auth.guard(session) if session is not None else nullcontext()

    async def _get(self, operation: str, args: tuple, session) -> tuple[dict, bool]:
        values = [arg.key if isinstance(arg, TrackRef) else arg for arg in args]
        projection_version = 2 if operation in ("playlist.show", "info") else 1
        suffix = json.dumps([_sdk_cache_tag(), "public", projection_version, operation, *values], ensure_ascii=True)
        key = ("auth:" + session.generation + ":" if session is not None else "anon:") + suffix
        response_cache = self.auth_cache if session is not None else self.cache
        with self._guard(session):
            body = None if self.no_cache else response_cache.get(key)
            if body is not None and isinstance(body.get("data"), dict) and isinstance(body.get("raw"), dict):
                return self._view(body), True
        await self.cache.acquire()
        try:
            opts = {"credential": session.credential} if session is not None else {}
            payload = await self.request(operation, *args, **opts)
        except CliError as exc:
            if exc.code == "RATE_LIMITED" and exc.details.get("source") == "upstream":
                self.cache.cooldown(COOLDOWN_SECONDS)
            raise
        try:
            data, raw = project(operation, payload, args)
        except (AttributeError, KeyError, TypeError, IndexError):
            raise CliError("UPSTREAM_SCHEMA_CHANGED") from None
        body = {"data": data, "raw": raw}
        with self._guard(session):
            if not self.no_cache:
                response_cache.put(key, body, TTL_SECONDS[operation])
            return self._view(body), False

    def _view(self, body: dict) -> dict:
        return {**body["data"], "raw": body["raw"]} if self.raw else body["data"]

    async def resolve_mid(self, ref: TrackRef) -> tuple[str, bool]:
        if ref.kind == "mid":
            return str(ref.value), False
        data, cached = await self.get("info", ref)
        return data["songmid"], cached

    async def resolve_query(self, query: str) -> tuple[str, bool]:
        data, cached = await self.get("search", "song", query, 10)
        if not data["items"]:
            raise CliError("TRACK_NOT_FOUND")
        exact = [item for item in data["items"] if item["title"].strip().casefold() == query.casefold()]
        if len(exact) == 1:
            return exact[0]["songmid"], cached
        raise CliError("TRACK_SELECTION_REQUIRED", candidates=data["items"])
