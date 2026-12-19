"""SDK shapes and privacy projections for read-only playlist and account data."""

from itertools import zip_longest

from .errors import CliError
from .tracks import RIGHTS


def account_request(client, operation: str, args: tuple, credential):
    if operation == "playlist.show":
        playlist_id, limit, page = args
        return client.songlist.get_detail(playlist_id, num=limit, page=page)
    if credential is None:
        raise CliError("AUTH_REQUIRED")
    if operation == "me.info":
        return client.user.get_vip_info()
    if operation == "me.created":
        return client.user.get_created_songlist(credential.musicid)
    if not credential.encrypt_uin:
        raise CliError("AUTH_PROFILE_UNAVAILABLE")
    if operation == "me.fav":
        return client.user.get_fav_songlist(credential.encrypt_uin, page=1, num=args[0])
    if operation == "me.likes":
        limit, page = args
        return client.user.get_fav_song(credential.encrypt_uin, page=page, num=limit)
    raise ValueError("unknown account endpoint")


def number(value):
    return value if type(value) is int and value >= 0 else None


def playlist_owner(value: dict) -> dict:
    creator = value.get("creator")
    nickname = creator.get("nick") if isinstance(creator, dict) else None
    return {"creator_name": nickname} if isinstance(nickname, str) and nickname.strip() else {}


def playlist_summary(value: dict, kind: str, *, fallback_id: int | None = None) -> dict:
    identifier = number(value.get("id"))
    if not identifier and fallback_id is not None:
        identifier = fallback_id
    if identifier is None:
        raise CliError("UPSTREAM_SCHEMA_CHANGED")
    return {
        "playlist_id": str(identifier),
        "dirid": number(value.get("dirid")),
        "title": value.get("title") if isinstance(value.get("title"), str) else "",
        "song_count": number(value.get("songnum")),
        "kind": kind,
        **(playlist_owner(value) if kind == "playlist" else {}),
        "rights": RIGHTS,
    }


def project_account(operation: str, data: dict, args: tuple, song_view) -> dict:
    if operation == "me.info":
        identity = data.get("identity") or {}
        return {"vip": bool(identity.get("vip")), "svip": bool(data.get("svip")),
                "max_dir_num": number(data.get("max_dir_num")), "max_song_num": number(data.get("max_song_num"))}
    if operation in ("me.created", "me.fav"):
        kind = "created" if operation == "me.created" else "fav"
        return {"items": [playlist_summary(item, kind) for item in data["playlists"][:args[0]]],
                "total": number(data.get("total"))}

    limit, page = args[-2:]
    items = []
    unavailable = 0
    for item in data["songs"][:limit]:
        try:
            track, _ = song_view(item)
        except CliError as error:
            if error.code != "UPSTREAM_SCHEMA_CHANGED":
                raise
            unavailable += 1
        else:
            items.append(track)
    return {
        "playlist": playlist_summary(data["info"], "likes" if operation == "me.likes" else "playlist",
                                     fallback_id=0 if operation == "me.likes" else args[0]),
        "items": items,
        "page": page,
        "total": number(data.get("total")),
        "has_more": bool(data.get("hasmore")),
        "unavailable_count": unavailable,
        "rights": RIGHTS,
    }


async def playlists(catalog, kind: str, limit: int) -> tuple[dict, bool]:
    groups = {}
    cached = True
    for selected in ("created", "fav") if kind == "all" else (kind,):
        groups[selected], hit = await catalog.get("me." + selected, limit)
        cached = cached and hit
    if kind == "all":
        created, fav = (groups[key]["items"] for key in ("created", "fav"))
        items = [item for pair in zip_longest(created, fav) for item in pair if item is not None][:limit]
    else:
        items = groups[kind]["items"]
    return {"kind": kind, "items": items, "totals": {name: value["total"] for name, value in groups.items()},
            "rights": RIGHTS}, cached
