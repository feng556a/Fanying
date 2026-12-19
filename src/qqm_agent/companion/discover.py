"""Explainable new-song discovery across public QQ Music metadata with offline shelf fallback."""

import re
import unicodedata
from collections import Counter

from ..errors import CliError
from ..tracks import RIGHTS, TrackRef, clean_query, song_page
from .memory import catalog_track, invalid
from .taste import SHELF, build

LANES = ("auto", "xiya", "bridge", "explore")
LANE_LABELS = {
    "xiya": "唱片架偏好",
    "bridge": "贴近你近期口味",
    "explore": "值得一起试试",
}
LOCAL_STATUS_LABELS = {
    "unseen": "本地没见过",
    "favorited_only": "本地有收藏，未记录播放",
    "played": "本地更早听过",
    "on_shelf": "已在唱片架",
}

# Verified public QQ Music toplist IDs (from qqm chart list).
XIYA_CHARTS = (
    (17, "日本榜"),
    (72, "动漫音乐榜"),
    (29, "影视金曲榜"),
)
EXPLORE_CHARTS = (
    (62, "飙升榜"),
    (427, "新歌榜"),
    (26, "热歌榜"),
    (73, "游戏音乐榜"),
    (3, "欧美榜"),
)
LANGUAGE_CHARTS = {
    "日语": ((17, "日本榜"), (72, "动漫音乐榜")),
    "国语": ((5, "内地榜"), (61, "台湾地区榜"), (29, "影视金曲榜")),
    "粤语": ((59, "香港地区榜"),),
    "英语": ((3, "欧美榜"),),
    "韩语": ((16, "韩国榜"),),
}

NOISE_PATTERN = re.compile(
    r"(?:伴奏|off[\s_-]*vocal|instrumental|\binst\.?\b|karaoke|消音|"
    r"\bdj\s*版|\bdj\s*串烧|0\.8[05]?x|0\.9x|1\.[125]x|加速版|降速版|降调版|升调版|"
    r"铃声|高潮版|片段|试听版|抖音热播dj)",
    re.IGNORECASE,
)
STOP_ON_ERRORS = frozenset({"RATE_LIMITED", "AUTH_REQUIRED"})
RECOVERABLE_ERRORS = frozenset({
    "RATE_LIMITED", "AUTH_REQUIRED", "NETWORK_UNAVAILABLE",
    "UPSTREAM_TIMEOUT", "UPSTREAM_ERROR", "UPSTREAM_SCHEMA_CHANGED",
    "CATALOG_UNAVAILABLE", "TRACK_NOT_FOUND",
})
MIN_DURATION_SECONDS = 45
COOLDOWN_SECONDS = 7 * 86400
MAX_ENRICH_DETAILS = 4


def _norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text or "").casefold().split())


def _song_pair(title: str, artist: str) -> tuple[str, str]:
    primary_artist = (artist or "").split("/")[0]
    base_title = re.sub(r"[\(（\[【][^\)）\]】]*(?:live|版|ver\.?|remix|remaster)[^\)）\]】]*[\)）\]】]", "", title or "", flags=re.I)
    return _norm(base_title or title), _norm(primary_artist)


def is_clean_candidate(item: dict) -> bool:
    title = item.get("title") or ""
    artists = item.get("artists") or []
    album = item.get("album") or ""
    if not title or not artists or not item.get("songmid"):
        return False
    duration = item.get("duration_seconds")
    if isinstance(duration, int) and duration < MIN_DURATION_SECONDS:
        return False
    if NOISE_PATTERN.search(title) or NOISE_PATTERN.search(album):
        return False
    return True


def _user_profile(plays, choices, discoveries, now):
    report, picks, shelf = build(plays, choices, now, discoveries)
    personal_plays = [r for r in plays if r["context"] == "personal" and r["at"] <= now]
    recent_cutoff = now - 7 * 86400
    recent_plays = [r for r in personal_plays if r["at"] >= recent_cutoff]

    shelf_keys = {s["key"] for s in shelf}
    shelf_mids = {s["mid"] for s in shelf if s.get("mid")}
    shelf_artists = {_norm(s["artist"]) for s in shelf}

    passed_keys = {k for k, c in choices.items() if c["vote"] == "pass"}
    passed_mids = {c["mid"] for c in choices.values() if c["vote"] == "pass" and c.get("mid")}
    passed_artists = Counter(_norm(c["artist"]) for c in choices.values() if c["vote"] == "pass")

    liked_keys = {k for k, c in choices.items() if c["vote"] == "like" or (c["favorite"] and c["vote"] != "pass")}
    offered_keys = {k for k, c in choices.items() if c["offered"]}

    played_keys = {r["key"] for r in personal_plays}
    recent_played_keys = {r["key"] for r in recent_plays}
    recent_pairs = {_song_pair(r["title"], r["artist"]) for r in recent_plays}
    played_pairs = {_song_pair(r["title"], r["artist"]) for r in personal_plays}

    artist_weights = Counter()
    for r in recent_plays:
        artist_weights[r["artist"]] += 3
    for k in liked_keys | offered_keys:
        c = choices.get(k)
        if c and c["artist"]:
            artist_weights[c["artist"]] += 3
    for r in personal_plays:
        if r["at"] < recent_cutoff:
            artist_weights[r["artist"]] += 1

    # Penalize artists the listener explicitly passed repeatedly.
    seed_artists = []
    for artist, weight in artist_weights.most_common(10):
        primary = artist.split("/")[0].strip()
        if not primary:
            continue
        if passed_artists[_norm(artist)] >= 2 or passed_artists[_norm(primary)] >= 2:
            continue
        if primary not in seed_artists:
            seed_artists.append(primary)
        if len(seed_artists) >= 3:
            break

    top_languages = [entry["name"] for entry in (report["week"]["languages"] or report["month"]["languages"] or report["all"]["languages"])]
    top_genres = [entry["name"] for entry in (report["week"]["genres"] or report["month"]["genres"] or report["all"]["genres"])]
    recent_artist_counts = Counter(_norm(r["artist"]) for r in recent_plays)

    return {
        "report": report,
        "picks": picks,
        "shelf": shelf,
        "shelf_keys": shelf_keys,
        "shelf_mids": shelf_mids,
        "shelf_artists": shelf_artists,
        "passed_keys": passed_keys,
        "passed_mids": passed_mids,
        "passed_artists": passed_artists,
        "liked_keys": liked_keys,
        "played_keys": played_keys,
        "recent_played_keys": recent_played_keys,
        "recent_pairs": recent_pairs,
        "played_pairs": played_pairs,
        "seed_artists": seed_artists,
        "top_languages": top_languages,
        "top_genres": top_genres,
        "recent_artist_counts": recent_artist_counts,
        "has_personal_taste": bool(personal_plays or liked_keys or offered_keys),
    }


def _plan_sources(lane: str, profile: dict) -> list[dict]:
    sources = []
    seen = set()

    def add_chart(chart_id: int, label: str, purpose: str):
        token = ("chart", chart_id)
        if token in seen:
            return
        seen.add(token)
        sources.append({"kind": "chart", "id": chart_id, "label": label, "purpose": purpose, "limit": 20})

    def add_artist_search(artist: str, purpose: str):
        token = ("search", _norm(artist))
        if token in seen:
            return
        seen.add(token)
        sources.append({"kind": "search", "query": artist, "label": f"歌手线索 · {artist}", "purpose": purpose, "limit": 12})

    seeds = profile["seed_artists"]
    top_langs = profile["top_languages"]

    if lane == "xiya":
        add_chart(17, "日本榜", "xiya")
        add_chart(72, "动漫音乐榜", "xiya")
        add_chart(29, "影视金曲榜", "xiya")
    elif lane == "bridge":
        for artist in seeds[:2]:
            add_artist_search(artist, "bridge")
        lang_charts = LANGUAGE_CHARTS.get(top_langs[0], ()) if top_langs else ()
        if lang_charts:
            add_chart(lang_charts[0][0], lang_charts[0][1], "bridge")
        elif not seeds:
            add_chart(29, "影视金曲榜", "xiya")
            add_chart(5, "内地榜", "explore")
        else:
            add_chart(29, "影视金曲榜", "bridge")
    elif lane == "explore":
        add_chart(62, "飙升榜", "explore")
        add_chart(427, "新歌榜", "explore")
        # Pick a complementary chart outside the listener's most frequent language.
        if top_langs and top_langs[0] == "国语":
            add_chart(17, "日本榜", "explore")
        elif top_langs and top_langs[0] == "日语":
            add_chart(29, "影视金曲榜", "explore")
        else:
            add_chart(73, "游戏音乐榜", "explore")
    else:  # auto: balanced coverage across all three motives within a tight request budget.
        add_chart(17, "日本榜", "xiya")
        add_chart(62, "飙升榜", "explore")
        if seeds:
            add_artist_search(seeds[0], "bridge")
        else:
            add_chart(29, "影视金曲榜", "xiya")
        if top_langs and top_langs[0] in LANGUAGE_CHARTS:
            cid, cname = LANGUAGE_CHARTS[top_langs[0]][0]
            add_chart(cid, cname, "bridge")
        else:
            add_chart(72, "动漫音乐榜", "xiya")

    return sources


def _fallback_from_shelf(
    profile: dict, limit: int, lane: str, error_code: str,
    unavailable: list[dict], queried: list[dict] | None = None,
) -> dict:
    picks = profile["picks"][:limit]
    items = []
    for song in picks:
        items.append({
            "key": song["key"],
            "mid": song["mid"],
            "title": song["title"],
            "artist": song["artist"],
            "album": song["album"],
            "genre": song["genre"],
            "language": song["language"],
            "lane": "xiya",
            "lane_label": LANE_LABELS["xiya"],
            "local_status": "on_shelf",
            "local_status_label": "本地唱片架（离线兜底）",
            "source_kind": "shelf",
            "source_name": "本地唱片架",
            "reason": song["reason"],
            "evidence": (
                "本次公开候选都已在本地听过或略过，先从本地唱片架挑一首陪你听"
                if error_code == "NO_NEW_CANDIDATES"
                else f"公开曲库暂不可用（{error_code}），先从本地唱片架挑一首陪你听"
            ),
            "score": song["score"],
            "url": song.get("url") or (song_page(song["mid"]) if song.get("mid") else None),
            "rights": RIGHTS,
        })
    return {
        "lane": lane,
        "source_mode": "local_shelf_fallback",
        "degraded": True,
        "fallback_reason": error_code,
        "has_personal_taste": profile["has_personal_taste"],
        "sources_queried": list(queried or []),
        "unavailable_sources": unavailable,
        "items": items,
        "rights": RIGHTS,
    }


def _build_reason_and_evidence(
    cand: dict, assigned_lane: str, local_status: str,
    matched_seed_artist: str | None, profile: dict,
) -> tuple[str, str]:
    src = cand["source_name"]
    rank_text = f" #{cand['rank']}" if cand.get("rank") else ""
    status_label = LOCAL_STATUS_LABELS[local_status]
    artist = cand["artist"]
    title = cand["title"]

    if assigned_lane == "bridge":
        if matched_seed_artist:
            if local_status == "favorited_only":
                reason = f"你收藏过《{title}》，但我们还没记录一起听过；顺着你常听的 {matched_seed_artist}，我想先放这一首。"
            else:
                reason = f"顺着你最近常听或喜欢的 {matched_seed_artist} 往下翻，挑了这首本地还没记录过的《{title}》。"
            evidence = f"来源：{src}{rank_text} · 关联你的个人歌手线索「{matched_seed_artist}」 · {status_label}"
        else:
            lang = profile["top_languages"][0] if profile["top_languages"] else ""
            if lang:
                reason = f"结合你近期偏多的{lang}听歌习惯，从「{src}」挑了这首气氛接近的新歌。"
                evidence = f"来源：{src}{rank_text} · 贴近你近期的{lang}偏好 · {status_label}"
            else:
                reason = f"参考你最近的听歌记录，从「{src}」挑了这首比较顺耳的新曲。"
                evidence = f"来源：{src}{rank_text} · 贴近近期个人偏好 · {status_label}"
    elif assigned_lane == "xiya":
        primary_norm = _norm(artist.split("/")[0])
        if _norm(artist) in profile["shelf_artists"] or primary_norm in profile["shelf_artists"]:
            reason = f"{artist.split('/')[0]} 本来就在我的唱片架偏好里，这首《{title}》我想顺着自己的耳朵带给你听。"
            evidence = f"来源：{src}{rank_text} · 唱片架已有这位歌手的作品 · {status_label}"
        else:
            reason = f"从「{src}」里挑出的私藏候选，编曲和氛围很对我的胃口，想分你一只耳机试试。"
            evidence = f"来源：{src}{rank_text} · 贴近唱片架偏好 · {status_label}"
    else:
        if local_status == "favorited_only":
            reason = f"这首《{title}》躺在你的收藏里但本地还没听过，今天借着「{src}」重新拿出来一起听听？"
        else:
            reason = f"跳出最近常循环的歌手，从「{src}」找了一首新鲜度更高的《{title}》，想拉你一起尝鲜。"
        evidence = f"来源：{src}{rank_text} · 跨出近期循环区 · {status_label}"

    return reason, evidence


async def discover(
    memory,
    catalog,
    *,
    lane: str = "auto",
    limit: int = 6,
    refresh: bool = False,
    persist: bool = True,
) -> dict:
    if lane not in LANES:
        invalid("发现动机可选 auto、xiya、bridge 或 explore")
    if type(limit) is not int or not 1 <= limit <= 12:
        invalid("返回数量须在 1–12 之间")

    now = memory.clock()
    plays, choices, previous_discoveries = memory.read_all()
    profile = _user_profile(plays, choices, previous_discoveries, now)
    plan = _plan_sources(lane, profile)

    queried = []
    unavailable = []
    raw_candidates = []
    first_error = None
    stopped = False

    for idx, src in enumerate(plan):
        try:
            if src["kind"] == "chart":
                data, hit = await catalog.get("chart.show", src["id"], src["limit"])
                source_name = data.get("chart", {}).get("name") or src["label"]
                entries = data.get("items", [])
            else:
                query = clean_query(src["query"])
                data, hit = await catalog.get("search", "song", query, src["limit"])
                source_name = src["label"]
                entries = data.get("items", [])
        except CliError as error:
            if error.code not in RECOVERABLE_ERRORS:
                raise
            first_error = first_error or error
            unavailable.append({"source": src["label"], "code": error.code})
            if error.code in STOP_ON_ERRORS:
                stopped = True
                for later in plan[idx + 1:]:
                    unavailable.append({"source": later["label"], "code": "NOT_QUERIED"})
                break
            continue

        queried.append({
            "kind": src["kind"],
            "name": source_name,
            "purpose": src["purpose"],
            "returned": len(entries),
            "cached": bool(hit),
        })
        for rank, item in enumerate(entries, 1):
            if not is_clean_candidate(item):
                continue
            normalized = catalog_track(item)
            raw_candidates.append({
                **normalized,
                "source_kind": src["kind"],
                "source_name": source_name,
                "source_purpose": src["purpose"],
                "source_query": src.get("query"),
                "rank": rank,
                "duration_seconds": item.get("duration_seconds"),
            })

    if not raw_candidates and first_error is not None:
        return _fallback_from_shelf(profile, limit, lane, first_error.code, unavailable)

    seed_artist_norms = {_norm(a): a for a in profile["seed_artists"]}
    scored = []
    seen_keys = set()

    for cand in raw_candidates:
        key = cand["key"]
        mid = cand["mid"]
        if key in seen_keys:
            continue
        if key in profile["passed_keys"] or mid in profile["passed_mids"]:
            continue
        if key in profile["shelf_keys"] or mid in profile["shelf_mids"]:
            continue

        pair = _song_pair(cand["title"], cand["artist"])
        if key in profile["recent_played_keys"] or pair in profile["recent_pairs"]:
            continue

        if key in profile["played_keys"] or pair in profile["played_pairs"]:
            local_status = "played"
        elif key in profile["liked_keys"]:
            local_status = "favorited_only"
        else:
            local_status = "unseen"

        artist_norm = _norm(cand["artist"])
        artist_parts = [_norm(part) for part in cand["artist"].split("/") if part.strip()]
        primary_norm = artist_parts[0] if artist_parts else artist_norm
        matched_seed = seed_artist_norms.get(artist_norm) or next(
            (seed_artist_norms[p] for p in artist_parts if p in seed_artist_norms), None
        )
        if not matched_seed and cand["source_kind"] == "search" and cand.get("source_query"):
            q_norm = _norm(cand["source_query"])
            if q_norm in artist_norm:
                matched_seed = cand["source_query"]

        if lane != "auto":
            assigned_lane = lane
        elif matched_seed or cand["source_purpose"] == "bridge":
            assigned_lane = "bridge" if profile["has_personal_taste"] else "xiya"
        elif cand["source_purpose"] == "xiya" or artist_norm in profile["shelf_artists"]:
            assigned_lane = "xiya"
        else:
            assigned_lane = "explore"

        score = 30.0
        # Reward clean unseen tracks first, then favorited-but-unplayed, demote already played.
        if local_status == "unseen":
            score += 14.0
        elif local_status == "favorited_only":
            score += 8.0
        else:
            score -= 18.0

        # Chart/search position relevance.
        score += max(0.0, 10.0 - (cand["rank"] - 1) * 0.6)

        if assigned_lane == "bridge":
            if matched_seed:
                score += 18.0
            if cand["source_purpose"] == "bridge":
                score += 6.0
        elif assigned_lane == "xiya":
            if cand["source_purpose"] == "xiya":
                score += 10.0
            if artist_norm in profile["shelf_artists"] or primary_norm in profile["shelf_artists"]:
                score += 10.0
        else:  # explore
            if profile["recent_artist_counts"][artist_norm] == 0:
                score += 10.0
            else:
                score -= 8.0 * profile["recent_artist_counts"][artist_norm]

        # Explicit user pass feedback on the same artist suppresses similar picks immediately.
        artist_passes = profile["passed_artists"][artist_norm] + profile["passed_artists"][primary_norm]
        if artist_passes:
            score -= 12.0 * artist_passes

        # Cooldown for tracks already discovered recently so repeated runs feel fresh.
        prev_disc = previous_discoveries.get(key)
        if prev_disc:
            age = max(0, now - prev_disc.get("last_shown_at", 0))
            if age < COOLDOWN_SECONDS:
                penalty = 16.0 if refresh else 9.0
                score -= penalty + min(12.0, 3.0 * prev_disc.get("seen_count", 1))

        reason, evidence = _build_reason_and_evidence(cand, assigned_lane, local_status, matched_seed, profile)
        seen_keys.add(key)
        scored.append({
            "key": key,
            "mid": mid,
            "title": cand["title"],
            "artist": cand["artist"],
            "album": cand["album"],
            "genre": cand["genre"],
            "language": cand["language"],
            "lane": assigned_lane,
            "lane_label": LANE_LABELS[assigned_lane],
            "local_status": local_status,
            "local_status_label": LOCAL_STATUS_LABELS[local_status],
            "source_kind": cand["source_kind"],
            "source_name": cand["source_name"],
            "reason": reason,
            "evidence": evidence,
            "score": round(score, 2),
            "url": song_page(mid),
            "rights": RIGHTS,
            "_pair": pair,
            "_artist_norm": primary_norm,
        })

    scored.sort(key=lambda s: (-s["score"], s["title"], s["mid"]))

    # Deduplicate same (title, primary_artist) and cap same artist to keep the list diverse.
    selected = []
    used_pairs = set()
    artist_caps = Counter()

    def try_take(item, max_per_artist=2):
        if item["_pair"] in used_pairs:
            return False
        if artist_caps[item["_artist_norm"]] >= max_per_artist:
            return False
        used_pairs.add(item["_pair"])
        artist_caps[item["_artist_norm"]] += 1
        selected.append(item)
        return True

    if lane == "auto" and limit >= 3:
        # Guarantee round-robin representation across xiya, bridge, explore when available.
        buckets = {name: [item for item in scored if item["lane"] == name] for name in ("xiya", "bridge", "explore")}
        while len(selected) < limit:
            progressed = False
            for name in ("xiya", "bridge", "explore"):
                while buckets[name]:
                    nxt = buckets[name].pop(0)
                    if try_take(nxt, max_per_artist=2):
                        progressed = True
                        break
                if len(selected) >= limit:
                    break
            if not progressed:
                break
    else:
        for item in scored:
            if len(selected) >= limit:
                break
            try_take(item, max_per_artist=2)

    # Lightweight metadata tag enrichment for top untagged results, stopping immediately on rate-limit/auth.
    detail_attempts = 0
    for item in selected:
        if stopped or detail_attempts >= MAX_ENRICH_DETAILS:
            break
        if item["genre"] and item["language"]:
            continue
        detail_attempts += 1
        try:
            info, _ = await catalog.get("info", TrackRef("mid", item["mid"]))
        except CliError as error:
            if error.code in RECOVERABLE_ERRORS:
                if error.code in STOP_ON_ERRORS:
                    unavailable.append({"source": "单曲标签补全", "code": error.code})
                    break
                continue
            raise
        if info.get("songmid") != item["mid"]:
            continue
        genres = info.get("genres") or []
        languages = info.get("languages") or []
        if genres and not item["genre"]:
            item["genre"] = genres[0]
        if languages and not item["language"]:
            item["language"] = languages[0]

    for item in selected:
        item.pop("_pair", None)
        item.pop("_artist_norm", None)

    if not selected:
        return _fallback_from_shelf(profile, limit, lane, "NO_NEW_CANDIDATES", unavailable, queried=queried)

    if persist:
        memory.save_discoveries(selected, now=now)

    return {
        "lane": lane,
        "source_mode": "public_catalog",
        "degraded": bool(unavailable),
        "fallback_reason": unavailable[0]["code"] if unavailable else None,
        "has_personal_taste": profile["has_personal_taste"],
        "sources_queried": queried,
        "unavailable_sources": unavailable,
        "items": selected,
        "rights": RIGHTS,
    }


def list_shelf(memory, *, include_passed: bool = False) -> dict:
    plays, choices, discoveries = memory.read_all()
    report, picks, shelf = build(plays, choices, memory.clock(), discoveries)
    pick_map = {p["key"]: p for p in picks}
    items = []
    for song in shelf:
        choice = choices.get(song["key"], {})
        vote = choice.get("vote", "")
        if vote == "pass" and not include_passed:
            continue
        pick = pick_map.get(song["key"])
        items.append({
            "key": song["key"],
            "mid": song["mid"],
            "title": song["title"],
            "artist": song["artist"],
            "album": song["album"],
            "genre": song["genre"],
            "language": song["language"],
            "origin": song.get("origin", "seed"),
            "learned": bool(song.get("learned")),
            "source_name": song.get("source_name") or "初始唱片架",
            "reason": song["reason"],
            "bridge": pick["bridge"] if pick else "",
            "vote": vote,
            "favorite": bool(choice.get("favorite")),
            "offered": bool(choice.get("offered")),
            "url": song_page(song["mid"]) if song.get("mid") else None,
            "rights": RIGHTS,
        })
    return {
        "items": items,
        "total": len(shelf),
        "available": len(picks),
        "growth": report["evolution"]["shelf_growth"],
        "rights": RIGHTS,
    }
