"""Evidence-based listening summaries and a small, independent, explainable collection."""

from collections import Counter, defaultdict
from datetime import datetime

from ..tracks import RIGHTS, song_page
from .memory import track


def seed(mid, title, artist, album, genre, language, reason):
    return dict(track(locals()), reason=reason, learned=False, origin="seed")


# Editorial starting point, never counted as user history. Genre is left blank when unknown.
SHELF = (
    seed("001sYudk2vDSwI", "春が灯り - When Spring Glows", "米津玄師", "春が灯り - When Spring Glows",
         "Pop", "日语", "我想从米津玄师开始。光看歌名，就想把窗帘拉开一点。"),
    seed("0017iMJd4HEjTi", "叶有灯", "MyGO!!!!!", "叶有灯", "Animation", "日语",
         "我偏爱乐队的现场感。这首我想和你一起听鼓点。"),
    seed("000EnxGo4eoyWZ", "First Love", "宇多田光", "冬恋マジック - Winter Love Magic -", "Pop", "日语",
         "我喜欢宇多田光唱慢歌时的呼吸感。要不要留三分钟给她？"),
    seed("000Ay2p81HsbJj", "千年の祈り", "姬神", "姫神 45th Anniversary ULTIMATE BEST", "", "日语",
         "我想换个开阔一点的声音。听这首时，我会想起山里的风。"),
    seed("001xJbdb2MBaaz", "遇见", "孙燕姿", "The Moment", "Pop", "国语",
         "孙燕姿的声音是我想在回家路上听见的那一种。"),
    seed("000EPEhY2os1I0", "大梦归", "周深", "兰香如故 影视剧原声带", "", "国语",
         "我喜欢从原声带里挑歌，试试看不看画面能想到什么故事。"),
    seed("004Z5rVQ1H9vp6", "很长很长的夏天", "房东的猫", "电影《偷偷藏不住》影视原声带·藏不住的告白",
         "", "国语", "今天我想把夏天借回来一会儿，陪我听首房东的猫吧。"),
    seed("0039MnYb0qxYhV", "晴天", "周杰伦", "叶惠美", "Pop", "国语",
         "这次我选《叶惠美》里的版本。一起数数前奏那几拍？"),
)
BY_KEY = {song["key"]: song for song in SHELF}
TRACK_FIELDS = ("key", "title", "artist", "album", "genre", "language", "mid")


def top(counter, limit=5):
    return [{"name": name, "count": count} for name, count in counter.most_common(limit)]


def stats(rows):
    def counts(field):
        return Counter(row[field] for row in rows if row[field])
    songs = counts("key")
    most = songs.most_common(1)
    leader = next((r for r in rows if r["key"] == most[0][0]), None) if most else None
    return {
        "plays": len(rows), "distinct": len(songs), "together": sum(r["origin"] == "together" for r in rows),
        "artists": top(counts("artist")), "genres": top(counts("genre")), "languages": top(counts("language")),
        "tagged": sum(bool(r["genre"]) for r in rows),
        "late": sum(datetime.fromtimestamp(r["at"]).hour < 5 for r in rows),
        "most": {"title": leader["title"], "artist": leader["artist"], "count": most[0][1]} if leader else None,
    }


def reflection(week, previous, previous_genres):
    n, prev = week["plays"], previous["plays"]
    if not n:
        return "近七天还没有个人听歌记录。先挑一首，或者把过去听过的歌带进来吧。"
    if min(n, prev) >= 5 and week["late"] >= 3 and week["late"]/n - previous["late"]/prev >= .25:
        return (f"这七天有 {week['late']}/{n} 次在凌晨听歌，之前七天是 {previous['late']}/{prev} 次。"
                "最近在忙什么，还是想在夜里留点时间给自己？")
    most = week["most"]
    if most["count"] >= 3:
        return f"近七天《{most['title']}》出现了 {most['count']} 次。是哪一段让你想再听一遍？"
    if min(n, prev) >= 5 and week["tagged"] >= .7*n and previous["tagged"] >= .7*prev:
        genre = week["genres"][0]
        old = previous_genres[genre["name"]]
        if genre["count"]/n - old/prev >= .25:
            return f"最近七天 {genre['name']} 有 {genre['count']}/{n} 次，前七天是 {old}/{prev} 次。最近发现新歌了吗？"
    return f"近七天听了 {week['distinct']} 首歌。想继续听 {week['artists'][0]['name']}，还是让我来挑？"


def _share_shifts(cur_rows, prev_rows, field, min_coverage=0.6, min_delta_pp=15.0):
    cur_tagged = [r[field] for r in cur_rows if r[field]]
    prev_tagged = [r[field] for r in prev_rows if r[field]]
    if not cur_rows or not prev_rows:
        return []
    if len(cur_tagged) / len(cur_rows) < min_coverage or len(prev_tagged) / len(prev_rows) < min_coverage:
        return []
    cur_counts = Counter(cur_tagged)
    prev_counts = Counter(prev_tagged)
    shifts = []
    for name in set(cur_counts) | set(prev_counts):
        cur_pct = round(100 * cur_counts[name] / len(cur_tagged), 1)
        prev_pct = round(100 * prev_counts[name] / len(prev_tagged), 1)
        delta = round(cur_pct - prev_pct, 1)
        if abs(delta) >= min_delta_pp:
            shifts.append({
                "name": name,
                "current_percent": cur_pct,
                "previous_percent": prev_pct,
                "delta_pp": delta,
                "direction": "up" if delta > 0 else "down",
            })
    shifts.sort(key=lambda item: (-abs(item["delta_pp"]), 0 if item["direction"] == "up" else 1, item["name"]))
    return shifts[:3]


def build_evolution(rows, shelf):
    week_rows = [r for r in rows if 0 <= r["age"] < 7]
    prev_rows = [r for r in rows if 7 <= r["age"] < 14]
    month_rows = [r for r in rows if 0 <= r["age"] < 30]
    earlier_rows = [r for r in rows if r["age"] >= 30]

    recent_additions = [
        {
            "title": s["title"],
            "artist": s["artist"],
            "mid": s["mid"] or None,
            "origin": s["origin"],
            "source_name": s.get("source_name") or ("共同陪听安利" if s["origin"] == "offer" else "初始唱片架"),
        }
        for s in shelf if s["origin"] != "seed"
    ]
    shelf_growth = {
        "seed": sum(s["origin"] == "seed" for s in shelf),
        "from_offer": sum(s["origin"] == "offer" for s in shelf),
        "from_discover": sum(s["origin"] == "discover" for s in shelf),
        "total": len(shelf),
        "recent_additions": recent_additions[:6],
    }

    has_week_baseline = len(week_rows) >= 3 and len(prev_rows) >= 3
    has_long_baseline = len(month_rows) >= 5 and len(earlier_rows) >= 5
    long_emerging = []
    if has_long_baseline:
        m_artists = Counter(r["artist"] for r in month_rows)
        e_artists = Counter(r["artist"] for r in earlier_rows)
        long_emerging = [
            {"name": name, "current": count, "previous": e_artists[name], "delta": count - e_artists[name]}
            for name, count in m_artists.most_common()
            if count >= 3 and e_artists[name] == 0
        ][:3]

    if not has_week_baseline:
        if recent_additions:
            growth_note = f"唱片架已从初始 {shelf_growth['seed']} 首长到 {shelf_growth['total']} 首。"
        else:
            growth_note = ""
        return {
            "status": "insufficient_data",
            "basis": "week_vs_previous",
            "week_plays": len(week_rows),
            "previous_plays": len(prev_rows),
            "emerging_artists": [],
            "fading_artists": [],
            "language_shifts": [],
            "genre_shifts": [],
            "long_term_status": "ready" if has_long_baseline else "insufficient_data",
            "long_term_emerging_artists": long_emerging,
            "shelf_growth": shelf_growth,
            "summary": (growth_note + "近 7 天或前 7 天的个人记录还少于 3 次，等再多听几首再一起看口味变化。").strip(),
        }

    cur_artists = Counter(r["artist"] for r in week_rows)
    prev_artists = Counter(r["artist"] for r in prev_rows)
    emerging = [
        {"name": name, "current": count, "previous": prev_artists[name], "delta": count - prev_artists[name]}
        for name, count in cur_artists.most_common()
        if count >= 2 and (prev_artists[name] == 0 or count - prev_artists[name] >= 2)
    ][:3]
    fading = [
        {"name": name, "current": cur_artists[name], "previous": count, "delta": cur_artists[name] - count}
        for name, count in prev_artists.most_common()
        if count >= 2 and cur_artists[name] == 0
    ][:3]
    language_shifts = _share_shifts(week_rows, prev_rows, "language")
    genre_shifts = _share_shifts(week_rows, prev_rows, "genre")

    parts = []
    if emerging:
        top_e = emerging[0]
        if top_e["previous"] == 0:
            parts.append(f"近 7 天新冒头常听的是 {top_e['name']}（{top_e['current']} 次，前 7 天未出现）")
        else:
            parts.append(f"近 7 天听 {top_e['name']} 明显变多（{top_e['previous']} → {top_e['current']} 次）")
    if language_shifts:
        sh = language_shifts[0]
        verb = "升到" if sh["direction"] == "up" else "降到"
        parts.append(f"{sh['name']}占比从 {sh['previous_percent']}% {verb} {sh['current_percent']}%")
    elif genre_shifts:
        sh = genre_shifts[0]
        verb = "升到" if sh["direction"] == "up" else "降到"
        parts.append(f"{sh['name']} 占比从 {sh['previous_percent']}% {verb} {sh['current_percent']}%")
    if recent_additions:
        parts.append(f"我们的唱片架已从 {shelf_growth['seed']} 首长到 {shelf_growth['total']} 首")
    summary = "；".join(parts) + "。" if parts else f"近 7 天（{len(week_rows)} 次）和前 7 天（{len(prev_rows)} 次）听歌重心整体比较稳定。"

    return {
        "status": "ready",
        "basis": "week_vs_previous",
        "week_plays": len(week_rows),
        "previous_plays": len(prev_rows),
        "emerging_artists": emerging,
        "fading_artists": fading,
        "language_shifts": language_shifts,
        "genre_shifts": genre_shifts,
        "long_term_status": "ready" if has_long_baseline else "insufficient_data",
        "long_term_emerging_artists": long_emerging,
        "shelf_growth": shelf_growth,
        "summary": summary,
    }


def build(plays, choices, now, discoveries=None):
    discoveries = discoveries or {}
    rows = []
    days = defaultdict(set)
    today = datetime.fromtimestamp(now).date()
    for row in plays:
        if row["context"] != "personal" or row["at"] > now:
            continue
        key = row["key"]
        known = BY_KEY.get(key) or choices.get(key) or discoveries.get(key) or {}
        r = dict(row)
        for field in ("genre", "language"):
            r[field] = r[field] or known.get(field, "")
        r["age"] = (today - datetime.fromtimestamp(row["at"]).date()).days
        rows.append(r)
        if row["origin"] == "together":
            days[key].add(r["age"])
    windows = {name: stats([r for r in rows if start <= r["age"] < end])
               for name, start, end in (("today", 0, 1), ("week", 0, 7), ("previous", 7, 14), ("month", 0, 30))}
    windows["all"] = stats(rows)
    liked = {k for k, c in choices.items() if c["vote"] == "like" or (c["favorite"] and c["vote"] != "pass")}
    shelf = list(SHELF)
    shelf_keys = set(BY_KEY)
    for k, entry in choices.items():
        if k in shelf_keys:
            continue
        if entry["offered"] and len(days[k]) >= 2:
            shelf.append(dict({f: entry[f] for f in TRACK_FIELDS}, learned=True, origin="offer",
                              source_name="你的安利与共同陪听",
                              reason=f"你安利过这首，我们有 {len(days[k])} 天一起听过它。我也把它收进了唱片架。"))
            shelf_keys.add(k)
        elif k in discoveries and entry["vote"] == "like":
            disc = discoveries[k]
            src = disc.get("source_name") or "公开曲库发现"
            shelf.append(dict(
                {f: (entry[f] or disc.get(f, "")) for f in TRACK_FIELDS},
                learned=True,
                origin="discover",
                lane=disc.get("lane", "explore"),
                source_name=src,
                reason=f"这是我从「{src}」挑出的新歌，你也点了喜欢。我把它收进了唱片架。",
            ))
            shelf_keys.add(k)
    shared = liked.intersection(song["key"] for song in shelf)
    union = len(liked) + len(shelf) - len(shared)
    previous_genres = Counter(r["genre"] for r in rows if 7 <= r["age"] < 14)
    evolution = build_evolution(rows, shelf)
    report = {
        **windows, "observation": reflection(windows["week"], windows["previous"], previous_genres),
        "evolution": evolution,
        "discoveries_count": len(discoveries),
        "excluded_work": sum(r["context"] == "work" for r in plays),
        "favorites": sum(c["favorite"] for c in choices.values()), "likes": len(liked),
        "liked_artists": top(Counter(choices[k]["artist"] for k in sorted(liked))),
        "collection": len(shelf), "mutual": len(shared),
        "overlap_percent": round(100*len(shared)/union, 1) if liked else None,
        "offered": sum(c["offered"] for c in choices.values()), "rights": RIGHTS,
    }

    # Independent shelf first. Prefer a bridge to recent tastes, rotate overplayed songs down.
    recent = [r for r in rows if r["age"] < 7]
    repeats = Counter(r["key"] for r in recent)
    signals = recent + [choices[k] for k in liked]
    past = [r for r in rows if r["age"] >= 7]
    familiar = Counter(r["artist"] for r in past)
    usual = Counter(r["genre"] for r in past if r["genre"])
    artists = Counter(r["artist"] for r in signals)
    genres = Counter(r["genre"] for r in signals if r["genre"])
    languages = Counter(r["language"] for r in signals if r["language"])
    picks = []
    for song in shelf:
        key = song["key"]
        vote = choices.get(key, {}).get("vote", "")
        if vote == "pass":
            continue
        matches = [(artists[song["artist"]], song["artist"]), (genres[song["genre"]], song["genre"]),
                   (languages[song["language"]], song["language"])]
        score = sum(min(3, n) * w for (n, _), w in zip(matches, (3, 2, 1)))
        score += 4*(key in liked) + 4*song["learned"] - 6*repeats[key]
        score += min(3, familiar[song["artist"]]) + min(2, usual[song["genre"]])
        bridge = next((f"{name} · 近期播放或喜欢共 {n} 条" for n, name in matches if n), "来自陪听唱片架")
        if not any(n for n, _ in matches) and familiar[song["artist"]]:
            bridge = f"七天前的记录里，听过这位歌手 {familiar[song['artist']]} 次"
        picks.append(dict(song, score=score, bridge=bridge, rights=RIGHTS,
                          url=song_page(song["mid"]) if song["mid"] else None))
    picks.sort(key=lambda s: -s["score"])
    return report, picks, shelf
